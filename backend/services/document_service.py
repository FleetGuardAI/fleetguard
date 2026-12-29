"""
FleetGuard — Document Service

Handles business logic for document ingestion, storage, mandatory expiry enforcement,
signed URL resolution, and expiry status calculation.
"""

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Sequence, Optional, Tuple
from fastapi import HTTPException, UploadFile
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from models.document import Document, DocumentStorageStatus, DocumentVerificationStatus
from repositories.document_repository import DocumentRepository, DocumentNotFoundError
from schemas.document import DocumentCreate, DocumentResponse, DocumentUpdate
from services.document_expiry_service import compute_expiry_status
from services.document_taxonomy import (
    normalize_category_token,
    resolve_document_group,
    resolve_storage_folder,
)

# Categories where each upload adds a distinct gallery item rather than superseding the prior file
_MULTI_ITEM_CATEGORIES = frozenset({
    "DELIVERY_PHOTO",
    "DELIVERY_PHOTOS",
    "POD_PHOTO",
    "LOADING_PHOTO",
    "LOADING_PHOTOS",
    "UNLOADING_PHOTO",
    "TRIP_VEHICLE_ATTACHMENT",
    "OTHER",
})


class DocumentServiceError(Exception):
    """Base exception for document service errors."""
    pass


class DocumentNotFound(DocumentServiceError):
    """Raised when a document is not found."""
    def __init__(self, document_id: uuid.UUID) -> None:
        self.document_id = document_id
        super().__init__(f"Document '{document_id}' not found.")


def enrich_document_response(doc: Document, signed_url: Optional[str]) -> DocumentResponse:
    resp = DocumentResponse.model_validate(doc)
    resp.raw_storage_path = doc.storage_path
    resp.storage_path = signed_url if signed_url else doc.storage_path
    days_rem, exp_status = compute_expiry_status(
        doc.expiry_date,
        is_non_expiring=bool(doc.is_non_expiring),
        verification_status=doc.verification_status,
    )
    resp.days_remaining = days_rem
    resp.expiry_status = exp_status
    return resp


class DocumentService:
    """Coordinates document uploads, storage, and retrieval."""

    def __init__(self, db: AsyncSession) -> None:
        self._db = db
        self._repo = DocumentRepository(db)

    async def upload_document(
        self,
        file: UploadFile,
        uploaded_by: Optional[str] = None,
        company_id: Optional[int] = None,
        name: Optional[str] = None,
        category: Optional[str] = None,
        expiry_date: Optional[str] = None,
        target_id: Optional[str] = None,
        target_type: Optional[str] = None,
        document_number: Optional[str] = None,
        issue_date: Optional[str] = None,
        issuing_authority: Optional[str] = None,
        is_non_expiring: bool = False,
        non_expiring_justification: Optional[str] = None,
        non_expiring_authorized_by: Optional[str] = None,
        document_metadata: Optional[Dict[str, Any]] = None,
        trip_id: Optional[int] = None,
        driver_id: Optional[int] = None,
        vehicle_id: Optional[int] = None,
        document_group: Optional[str] = None,
        document_status: Optional[str] = None,
        verification_status: Optional[DocumentVerificationStatus] = None,
        supersede_existing: Optional[bool] = None,
    ) -> DocumentResponse:
        """Save uploaded file to storage and create an authoritative Document record."""
        file_ext = ""
        if file.filename and "." in file.filename:
            file_ext = "." + file.filename.split(".")[-1]

        document_id = uuid.uuid4()
        storage_filename = f"{document_id}{file_ext}"

        norm_target_type = target_type.strip().upper() if target_type else None
        if trip_id is not None and not norm_target_type:
            norm_target_type = "TRIP"
            target_id = str(trip_id)

        if target_id and str(target_id).isdigit():
            tid_int = int(target_id)
            if norm_target_type == "TRIP" and trip_id is None:
                trip_id = tid_int
            elif norm_target_type == "DRIVER" and driver_id is None:
                driver_id = tid_int
            elif norm_target_type == "VEHICLE" and vehicle_id is None:
                vehicle_id = tid_int

        resolved_group = document_group or resolve_document_group(norm_target_type, category)
        target_folder = resolve_storage_folder(
            norm_target_type,
            target_id=target_id or (str(trip_id) if trip_id else None),
            category=category,
            is_generated=False,
        )

        from services.file_upload_service import storage_service
        try:
            storage_path, file_size, sha256_hex = await storage_service.upload_file_with_metadata(
                file=file,
                folder=target_folder,
                filename=storage_filename,
                company_id=company_id,
            )
        except HTTPException:
            raise
        except Exception as e:
            raise DocumentServiceError(f"Failed to upload document to storage: {e}")

        norm_cat = normalize_category_token(category)
        should_supersede = supersede_existing if supersede_existing is not None else (norm_cat not in _MULTI_ITEM_CATEGORIES)

        version = 1
        prev_id = None
        if should_supersede and company_id and norm_target_type and target_id and category:
            prev_doc = (
                await self._db.execute(
                    select(Document)
                    .where(
                        Document.company_id == company_id,
                        func.upper(Document.target_type) == norm_target_type,
                        Document.target_id == str(target_id),
                        func.upper(Document.category) == category.strip().upper(),
                        Document.is_current == True,
                    )
                    .order_by(Document.version.desc(), Document.created_at.desc())
                )
            ).scalars().first()
            if prev_doc:
                version = (prev_doc.version or 1) + 1
                prev_id = prev_doc.id
                await self._repo.mark_superseded(prev_doc)

        create_schema = DocumentCreate(
            original_filename=file.filename or "unknown",
            mime_type=file.content_type or "application/octet-stream",
            storage_path=storage_path,
            uploaded_by=uploaded_by,
            company_id=company_id,
            name=name,
            category=category,
            expiry_date=expiry_date,
            document_number=document_number,
            issue_date=issue_date,
            issuing_authority=issuing_authority,
            is_non_expiring=is_non_expiring,
            non_expiring_justification=non_expiring_justification,
            non_expiring_authorized_by=non_expiring_authorized_by,
            document_metadata=document_metadata,
            version=version,
            previous_version_id=prev_id,
            target_id=target_id,
            target_type=norm_target_type or target_type,
            trip_id=trip_id,
            driver_id=driver_id,
            vehicle_id=vehicle_id,
            document_group=resolved_group,
            file_size=file_size,
            checksum_sha256=sha256_hex,
            is_current=True,
            is_generated=False,
            needs_manual_review=False,
            document_status=document_status or "UPLOADED",
        )

        try:
            doc = await self._repo.create(create_schema)
            doc.status = DocumentStorageStatus.AVAILABLE
            if verification_status is not None:
                doc.verification_status = verification_status
            await self._db.flush()
            await self._db.refresh(doc)
            signed_url = storage_service.create_signed_url(doc.storage_path, expected_company_id=doc.company_id)
            return enrich_document_response(doc, signed_url)
        except Exception as e:
            await storage_service.delete_file(storage_path)
            raise DocumentServiceError(f"Failed to save document record: {e}")

    async def create_from_bytes(
        self,
        *,
        data: bytes,
        filename: str,
        content_type: str = "application/pdf",
        uploaded_by: Optional[str],
        company_id: int,
        name: str,
        category: str,
        target_type: str,
        target_id: str,
        trip_id: Optional[int] = None,
        driver_id: Optional[int] = None,
        vehicle_id: Optional[int] = None,
        document_number: Optional[str] = None,
        verification_code: Optional[str] = None,
        is_generated: bool = True,
        document_metadata: Optional[Dict[str, Any]] = None,
        document_status: str = "GENERATED",
    ) -> DocumentResponse:
        """Store server-generated bytes (e.g. PDFs) as a versioned Document record without overwriting prior versions."""
        norm_target_type = target_type.strip().upper()
        resolved_group = resolve_document_group(norm_target_type, category)
        target_folder = resolve_storage_folder(
            norm_target_type,
            target_id=target_id,
            category=category,
            is_generated=is_generated,
        )

        from services.file_upload_service import storage_service
        storage_path, file_size, sha256_hex = await storage_service.upload_bytes_with_metadata(
            data=data,
            folder=target_folder,
            filename=filename,
            content_type=content_type,
            company_id=company_id,
        )

        version = 1
        prev_id = None
        prev_doc = (
            await self._db.execute(
                select(Document)
                .where(
                    Document.company_id == company_id,
                    func.upper(Document.target_type) == norm_target_type,
                    Document.target_id == str(target_id),
                    func.upper(Document.category) == category.strip().upper(),
                    Document.is_current == True,
                )
                .order_by(Document.version.desc(), Document.created_at.desc())
            )
        ).scalars().first()
        if prev_doc:
            version = (prev_doc.version or 1) + 1
            prev_id = prev_doc.id
            await self._repo.mark_superseded(prev_doc)

        create_schema = DocumentCreate(
            original_filename=filename,
            mime_type=content_type,
            storage_path=storage_path,
            uploaded_by=uploaded_by,
            company_id=company_id,
            name=name,
            category=category,
            document_number=document_number,
            is_non_expiring=True,
            non_expiring_justification="System-generated trip operational document",
            non_expiring_authorized_by=uploaded_by or "system",
            document_metadata=document_metadata,
            version=version,
            previous_version_id=prev_id,
            target_id=str(target_id),
            target_type=norm_target_type,
            trip_id=trip_id,
            driver_id=driver_id,
            vehicle_id=vehicle_id,
            document_group=resolved_group,
            file_size=file_size,
            checksum_sha256=sha256_hex,
            is_current=True,
            is_generated=is_generated,
            needs_manual_review=False,
            verification_code=verification_code,
            document_status=document_status,
        )

        try:
            doc = await self._repo.create(create_schema)
            doc.status = DocumentStorageStatus.AVAILABLE
            doc.verification_status = DocumentVerificationStatus.APPROVED
            await self._db.flush()
            await self._db.refresh(doc)
            signed_url = storage_service.create_signed_url(doc.storage_path, expected_company_id=doc.company_id)
            return enrich_document_response(doc, signed_url)
        except Exception as e:
            await storage_service.delete_file(storage_path)
            raise DocumentServiceError(f"Failed to persist generated document: {e}")

    async def replace_document(
        self,
        *,
        document_id: uuid.UUID,
        file: UploadFile,
        uploaded_by: str,
        company_id: Optional[int] = None,
        notes: Optional[str] = None,
    ) -> DocumentResponse:
        """Upload a replacement attachment creating a new incremented version while keeping previous versions intact."""
        try:
            prev_doc = await self._repo.get_by_id(document_id, company_id=company_id)
        except DocumentNotFoundError:
            raise DocumentNotFound(document_id)

        target_folder = resolve_storage_folder(
            prev_doc.target_type,
            target_id=prev_doc.target_id or (str(prev_doc.trip_id) if prev_doc.trip_id else None),
            category=prev_doc.category,
            is_generated=False,
        )
        from services.file_upload_service import storage_service
        storage_path, file_size, sha256_hex = await storage_service.upload_file_with_metadata(
            file=file,
            folder=target_folder,
            company_id=prev_doc.company_id,
        )

        new_meta = dict(prev_doc.document_metadata) if isinstance(prev_doc.document_metadata, dict) else {}
        if notes:
            new_meta["replacement_notes"] = notes

        await self._repo.mark_superseded(prev_doc)

        create_schema = DocumentCreate(
            original_filename=file.filename or prev_doc.original_filename,
            mime_type=file.content_type or prev_doc.mime_type,
            storage_path=storage_path,
            uploaded_by=uploaded_by,
            company_id=prev_doc.company_id,
            name=prev_doc.name,
            category=prev_doc.category,
            expiry_date=prev_doc.expiry_date,
            document_number=prev_doc.document_number,
            issue_date=prev_doc.issue_date,
            issuing_authority=prev_doc.issuing_authority,
            is_non_expiring=bool(prev_doc.is_non_expiring),
            non_expiring_justification=prev_doc.non_expiring_justification,
            non_expiring_authorized_by=prev_doc.non_expiring_authorized_by,
            document_metadata=new_meta,
            version=(prev_doc.version or 1) + 1,
            previous_version_id=prev_doc.id,
            target_id=prev_doc.target_id,
            target_type=prev_doc.target_type,
            trip_id=prev_doc.trip_id,
            driver_id=prev_doc.driver_id,
            vehicle_id=prev_doc.vehicle_id,
            document_group=prev_doc.document_group,
            file_size=file_size,
            checksum_sha256=sha256_hex,
            is_current=True,
            is_generated=False,
            needs_manual_review=False,
            document_status="UPLOADED",
        )
        try:
            doc = await self._repo.create(create_schema)
            doc.status = DocumentStorageStatus.AVAILABLE
            await self._db.flush()
            await self._db.refresh(doc)
            signed_url = storage_service.create_signed_url(doc.storage_path, expected_company_id=doc.company_id)
            return enrich_document_response(doc, signed_url)
        except Exception as e:
            await storage_service.delete_file(storage_path)
            raise DocumentServiceError(f"Failed to replace document: {e}")

    async def get_document_versions(
        self,
        document_id: uuid.UUID,
        company_id: Optional[int] = None,
    ) -> list[DocumentResponse]:
        try:
            versions = await self._repo.get_version_history(document_id, company_id=company_id)
        except DocumentNotFoundError:
            raise DocumentNotFound(document_id)
        from services.file_upload_service import storage_service
        return [
            enrich_document_response(
                d,
                storage_service.create_signed_url(d.storage_path, expected_company_id=d.company_id),
            )
            for d in versions
        ]

    async def download_document_bytes(
        self,
        document_id: uuid.UUID,
        company_id: Optional[int] = None,
    ) -> Tuple[Document, bytes]:
        try:
            doc = await self._repo.get_by_id(document_id, company_id=company_id)
        except DocumentNotFoundError:
            raise DocumentNotFound(document_id)
        from services.file_upload_service import storage_service
        content = await storage_service.download_bytes_async(doc.storage_path, expected_company_id=doc.company_id)
        return doc, content

    async def get_document(self, document_id: uuid.UUID, company_id: Optional[int] = None) -> DocumentResponse:
        try:
            doc = await self._repo.get_by_id(document_id, company_id=company_id)
            from services.file_upload_service import storage_service
            signed_url = storage_service.create_signed_url(doc.storage_path, expected_company_id=doc.company_id)
            return enrich_document_response(doc, signed_url)
        except DocumentNotFoundError:
            raise DocumentNotFound(document_id)

    async def list_documents(
        self,
        *,
        status: Optional[DocumentStorageStatus] = None,
        company_id: Optional[int] = None,
        driver_user_id: Optional[str] = None,
        driver_target_ids: Optional[Sequence[str]] = None,
        target_type: Optional[str] = None,
        target_id: Optional[str] = None,
        trip_id: Optional[int] = None,
        category: Optional[str] = None,
        document_group: Optional[str] = None,
        include_superseded: bool = False,
        needs_manual_review: Optional[bool] = None,
        exclude_trip_from_driver: bool = True,
        include_signed_urls: bool = True,
        limit: int = 1000,
        offset: int = 0
    ) -> list[DocumentResponse]:
        docs = await self._repo.list_documents(
            status=status,
            company_id=company_id,
            driver_user_id=driver_user_id,
            driver_target_ids=driver_target_ids,
            target_type=target_type,
            target_id=target_id,
            trip_id=trip_id,
            category=category,
            document_group=document_group,
            include_superseded=include_superseded,
            needs_manual_review=needs_manual_review,
            exclude_trip_from_driver=exclude_trip_from_driver,
            limit=limit,
            offset=offset,
        )
        if not include_signed_urls or not docs:
            return [enrich_document_response(doc, None) for doc in docs]

        from services.file_upload_service import storage_service

        paths_by_company: dict[Optional[int], list[str]] = {}
        for doc in docs:
            if doc.storage_path:
                paths_by_company.setdefault(doc.company_id, []).append(doc.storage_path)

        signed_by_path: dict[tuple[Optional[int], str], Optional[str]] = {}
        for cid, paths in paths_by_company.items():
            batch_res = await storage_service.create_signed_urls_batch_async(
                paths,
                expected_company_id=cid,
            )
            for p, url in batch_res.items():
                signed_by_path[(cid, p)] = url

        return [
            enrich_document_response(
                doc,
                signed_by_path.get((doc.company_id, doc.storage_path))
                if doc.storage_path
                else None,
            )
            for doc in docs
        ]

    async def update_document_status(
        self,
        document_id: uuid.UUID,
        status: DocumentStorageStatus,
        company_id: Optional[int] = None
    ) -> DocumentResponse:
        update_schema = DocumentUpdate(status=status)
        try:
            doc = await self._repo.update(document_id, update_schema, company_id=company_id)
            from services.file_upload_service import storage_service
            signed_url = storage_service.create_signed_url(doc.storage_path, expected_company_id=doc.company_id)
            return enrich_document_response(doc, signed_url)
        except DocumentNotFoundError:
            raise DocumentNotFound(document_id)

