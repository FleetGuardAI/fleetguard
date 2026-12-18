"""
FleetGuard — Document Repository
Handles database operations for the Document model.
"""

import uuid
from datetime import datetime, timezone
from typing import Sequence, Optional

from sqlalchemy import select, or_, and_, func, update
from sqlalchemy.ext.asyncio import AsyncSession

from models.document import Document, DocumentStorageStatus
from schemas.document import DocumentCreate, DocumentUpdate
from services.document_taxonomy import TRIP_ONLY_CATEGORIES, is_trip_specific_category


class DocumentNotFoundError(Exception):
    """Raised when a document is not found by ID."""
    def __init__(self, document_id: uuid.UUID) -> None:
        self.document_id = document_id
        super().__init__(f"Document '{document_id}' not found.")


class DocumentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, payload: DocumentCreate) -> Document:
        """Create a new Document record."""
        doc = Document(
            original_filename=payload.original_filename,
            mime_type=payload.mime_type,
            storage_path=payload.storage_path,
            uploaded_by=payload.uploaded_by,
            company_id=payload.company_id,
            name=payload.name,
            category=payload.category,
            expiry_date=payload.expiry_date,
            document_number=payload.document_number,
            issue_date=payload.issue_date,
            issuing_authority=payload.issuing_authority,
            is_non_expiring=payload.is_non_expiring,
            non_expiring_justification=payload.non_expiring_justification,
            non_expiring_authorized_by=payload.non_expiring_authorized_by,
            document_metadata=payload.document_metadata,
            version=payload.version,
            previous_version_id=payload.previous_version_id,
            target_id=payload.target_id,
            target_type=payload.target_type,
            trip_id=payload.trip_id,
            driver_id=payload.driver_id,
            vehicle_id=payload.vehicle_id,
            document_group=payload.document_group,
            file_size=payload.file_size,
            checksum_sha256=payload.checksum_sha256,
            is_current=payload.is_current,
            superseded_at=payload.superseded_at,
            is_generated=payload.is_generated,
            needs_manual_review=payload.needs_manual_review,
            verification_code=payload.verification_code,
            document_status=payload.document_status,
        )
        self._session.add(doc)
        await self._session.flush()
        return doc

    async def mark_superseded(self, doc: Document) -> None:
        """Mark an existing version as superseded while preserving it in history."""
        doc.is_current = False
        doc.superseded_at = datetime.now(timezone.utc)
        if not doc.document_status or doc.document_status in ("GENERATED", "UPLOADED", "AVAILABLE"):
            doc.document_status = "SUPERSEDED"
        self._session.add(doc)
        await self._session.flush()

    async def get_by_id(self, document_id: uuid.UUID, company_id: Optional[int] = None) -> Document:
        stmt = select(Document).where(Document.id == document_id)
        if company_id is not None:
            stmt = stmt.where(Document.company_id == company_id)

        result = await self._session.execute(stmt)
        doc = result.scalar_one_or_none()
        if not doc:
            raise DocumentNotFoundError(document_id)
        return doc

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
        limit: int = 1000,
        offset: int = 0
    ) -> Sequence[Document]:
        stmt = select(Document).order_by(Document.created_at.desc())

        if status:
            stmt = stmt.where(Document.status == status)
        if company_id is not None:
            stmt = stmt.where(Document.company_id == company_id)
        if not include_superseded:
            stmt = stmt.where(Document.is_current == True)
        if needs_manual_review is not None:
            stmt = stmt.where(Document.needs_manual_review == needs_manual_review)
        if trip_id is not None:
            stmt = stmt.where(
                or_(
                    Document.trip_id == trip_id,
                    and_(
                        func.upper(Document.target_type) == "TRIP",
                        Document.target_id == str(trip_id),
                    ),
                )
            )
        if target_type:
            stmt = stmt.where(func.lower(Document.target_type) == target_type.lower())
        if target_id:
            stmt = stmt.where(Document.target_id == target_id)
        if category:
            stmt = stmt.where(func.upper(Document.category) == category.strip().upper())
        if document_group:
            stmt = stmt.where(func.upper(Document.document_group) == document_group.strip().upper())

        if exclude_trip_from_driver and (target_type or "").strip().lower() == "driver":
            stmt = stmt.where(
                Document.needs_manual_review == False,
                Document.trip_id.is_(None),
            )

        if driver_user_id is not None:
            target_ids = list(driver_target_ids or [])
            if target_ids:
                stmt = stmt.where(
                    or_(
                        Document.uploaded_by == driver_user_id,
                        and_(
                            func.lower(Document.target_type) == "driver",
                            Document.target_id.in_(target_ids)
                        )
                    )
                )
            else:
                stmt = stmt.where(Document.uploaded_by == driver_user_id)

        stmt = stmt.limit(limit).offset(offset)
        result = await self._session.execute(stmt)
        rows = list(result.scalars().all())
        if exclude_trip_from_driver:
            # Ensure trip-only categories never leak under target_type=='DRIVER'
            rows = [
                d for d in rows
                if not (
                    (d.target_type or "").strip().upper() == "DRIVER"
                    and (d.needs_manual_review or is_trip_specific_category(d.category))
                )
            ]
        return rows

    async def get_version_history(
        self,
        document_id: uuid.UUID,
        company_id: Optional[int] = None,
    ) -> Sequence[Document]:
        """Return all versions linked to this document's revision chain or logical key."""
        anchor = await self.get_by_id(document_id, company_id=company_id)

        # Walk backward and forward via previous_version_id plus matching logical key
        if anchor.trip_id is not None and anchor.category:
            stmt = (
                select(Document)
                .where(
                    Document.trip_id == anchor.trip_id,
                    func.upper(Document.category) == anchor.category.strip().upper(),
                )
            )
            if company_id is not None:
                stmt = stmt.where(Document.company_id == company_id)
            stmt = stmt.order_by(Document.version.desc(), Document.created_at.desc())
            res = await self._session.execute(stmt)
            rows = list(res.scalars().all())
            if rows:
                return rows

        if anchor.target_type and anchor.target_id and anchor.category:
            stmt = (
                select(Document)
                .where(
                    func.upper(Document.target_type) == anchor.target_type.strip().upper(),
                    Document.target_id == anchor.target_id,
                    func.upper(Document.category) == anchor.category.strip().upper(),
                )
            )
            if company_id is not None:
                stmt = stmt.where(Document.company_id == company_id)
            stmt = stmt.order_by(Document.version.desc(), Document.created_at.desc())
            res = await self._session.execute(stmt)
            rows = list(res.scalars().all())
            if rows:
                return rows

        return [anchor]

    async def update(self, document_id: uuid.UUID, payload: DocumentUpdate, company_id: Optional[int] = None) -> Document:
        doc = await self.get_by_id(document_id, company_id=company_id)

        for field in (
            "status", "verification_status", "rejection_reason", "verified_by", "verified_at",
            "name", "category", "expiry_date", "document_number", "issue_date",
            "issuing_authority", "is_non_expiring", "non_expiring_justification",
            "non_expiring_authorized_by", "document_metadata", "target_id", "target_type",
            "trip_id", "driver_id", "vehicle_id", "document_group", "file_size",
            "checksum_sha256", "is_current", "superseded_at", "needs_manual_review",
            "document_status",
        ):
            val = getattr(payload, field, None)
            if val is not None:
                setattr(doc, field, val)

        await self._session.flush()
        await self._session.refresh(doc)
        return doc
