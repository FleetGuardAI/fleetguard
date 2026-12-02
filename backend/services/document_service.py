"""
FleetGuard — Document Service

Handles business logic for document ingestion, storage, mandatory expiry enforcement,
signed URL resolution, and expiry status calculation.
"""

import uuid
from typing import Any, Dict, Sequence, Optional
from fastapi import HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.document import Document, DocumentStorageStatus
from repositories.document_repository import DocumentRepository, DocumentNotFoundError
from schemas.document import DocumentCreate, DocumentResponse, DocumentUpdate
from services.document_expiry_service import compute_expiry_status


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
    ) -> DocumentResponse:
        """Save uploaded file to storage and create an authoritative Document record."""
        file_ext = ""
        if file.filename and "." in file.filename:
            file_ext = "." + file.filename.split(".")[-1]

        document_id = uuid.uuid4()
        storage_filename = f"{document_id}{file_ext}"

        from services.file_upload_service import storage_service
        try:
            storage_path = await storage_service.upload_file(
                file=file,
                folder="documents",
                filename=storage_filename,
                company_id=company_id,
            )
        except HTTPException:
            raise
        except Exception as e:
            raise DocumentServiceError(f"Failed to upload document to storage: {e}")

        # Determine revision version if superseding an active document of same category/target
        version = 1
        prev_id = None
        if company_id and target_type and target_id and category:
            prev_doc = (
                await self._db.execute(
                    select(Document)
                    .where(
                        Document.company_id == company_id,
                        Document.target_type == target_type,
                        Document.target_id == target_id,
                        Document.category == category,
                    )
                    .order_by(Document.version.desc(), Document.created_at.desc())
                )
            ).scalars().first()
            if prev_doc:
                version = (prev_doc.version or 1) + 1
                prev_id = prev_doc.id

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
            target_type=target_type,
        )

        try:
            doc = await self._repo.create(create_schema)
            signed_url = storage_service.create_signed_url(doc.storage_path, expected_company_id=doc.company_id)
            return enrich_document_response(doc, signed_url)
        except Exception as e:
            await storage_service.delete_file(storage_path)
            raise DocumentServiceError(f"Failed to save document record: {e}")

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
        category: Optional[str] = None,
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
            category=category,
            limit=limit,
            offset=offset,
        )
        from services.file_upload_service import storage_service
        results = []
        for doc in docs:
            signed_url = storage_service.create_signed_url(doc.storage_path, expected_company_id=doc.company_id)
            results.append(enrich_document_response(doc, signed_url))
        return results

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
