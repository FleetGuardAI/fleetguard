"""
FleetGuard — Document Domain Model

Represents any physical or digital document uploaded to the platform
(e.g., fuel receipts, toll tickets, invoices, driver licenses).
Serves as the foundation for the Document Intelligence Pipeline.
"""

import enum
import uuid
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import String, Enum, Integer, Boolean, Text, DateTime, ForeignKey, Index, func
from sqlalchemy.types import JSON
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from database import Base


class DocumentStorageStatus(str, enum.Enum):
    """
    Infrastructure lifecycle status of a stored document.
    """
    UPLOADED = "UPLOADED"       # Upload received, file in temp buffer
    STORED = "STORED"           # File saved to physical storage
    AVAILABLE = "AVAILABLE"     # File is accessible to other modules
    FAILED = "FAILED"           # Storage encountered an error


class DocumentVerificationStatus(str, enum.Enum):
    """
    Business-level verification status of a document.
    """
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class Document(Base):
    """
    Domain model for all documents ingested into FleetGuard.
    """
    __tablename__ = "documents"
    __table_args__ = (
        Index("ix_documents_company_trip_current", "company_id", "trip_id", "is_current"),
        Index("ix_documents_company_target_current", "company_id", "target_type", "target_id", "is_current"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True,
    )
    
    original_filename: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        doc="The name of the file as uploaded by the user.",
    )
    
    mime_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        doc="MIME type (e.g., image/jpeg, application/pdf).",
    )
    
    storage_path: Mapped[str] = mapped_column(
        String(1024),
        nullable=False,
        doc="Location of the physical file (local path or cloud URI).",
    )
    
    status: Mapped[DocumentStorageStatus] = mapped_column(
        Enum(DocumentStorageStatus, native_enum=False, length=50),
        nullable=False,
        default=DocumentStorageStatus.UPLOADED,
        index=True,
    )
    
    uploaded_by: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        doc="ID of the user or system that uploaded the document.",
    )
    
    company_id: Mapped[int | None] = mapped_column(
        nullable=True,
        index=True,
        doc="ID of the company that owns the document.",
    )

    name: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        doc="The user-provided title/name for the document.",
    )

    category: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        doc="Document category (e.g., Registration, Permit, License, Insurance).",
    )

    expiry_date: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        doc="Expiration date if applicable (YYYY-MM-DD).",
    )

    document_number: Mapped[str | None] = mapped_column(
        String(150),
        nullable=True,
        index=True,
        doc="Document/Certificate/Policy/License number.",
    )

    issue_date: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        doc="Document issue/effective date (YYYY-MM-DD).",
    )

    issuing_authority: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        doc="Issuing authority, RTO, insurer, or board.",
    )

    is_non_expiring: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        doc="Explicitly marked as non-expiring by authorized personnel.",
    )

    non_expiring_justification: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        doc="Mandatory written justification when expiry_date is omitted.",
    )

    non_expiring_authorized_by: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        doc="Role/User identifier authorizing non-expiring status.",
    )

    document_metadata: Mapped[dict | None] = mapped_column(
        JSON,
        nullable=True,
        doc="Structured category-specific metadata and OCR extraction payload.",
    )

    version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        doc="Document revision number.",
    )

    previous_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        nullable=True,
        doc="Previous Document UUID superseded by this upload.",
    )

    target_id: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        index=True,
        doc="ID of the entity this document is associated with (e.g., vehicle_id, driver_id).",
    )

    target_type: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        index=True,
        doc="Type of the associated entity (e.g., VEHICLE, DRIVER, TRIP, PERMIT_ENTITY).",
    )

    trip_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("trips.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        doc="Direct FK link for trip-centric documents (LR, POD, signatures, invoices, photos).",
    )

    driver_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("drivers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        doc="Direct FK link to Driver when associated with a driver.",
    )

    vehicle_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("vehicles.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        doc="Direct FK link to Vehicle when associated with a vehicle.",
    )

    document_group: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        index=True,
        doc="Functional group (DISPATCH, FINANCIAL, DRIVER, LOADING, DELIVERY, COMPLIANCE, IDENTITY, ONBOARDING, REGISTRATION, INSURANCE, PERMITS).",
    )

    file_size: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        doc="File size in bytes.",
    )

    checksum_sha256: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        doc="SHA-256 hex digest of stored file bytes for integrity verification.",
    )

    is_current: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default="1",
        index=True,
        doc="Whether this row is the latest active version in its revision chain.",
    )

    superseded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        doc="Timestamp when a newer version superseded this version.",
    )

    is_generated: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="0",
        doc="True when generated server-side (e.g. LR, Challan, Freight Invoice PDF).",
    )

    needs_manual_review: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="0",
        index=True,
        doc="True for legacy misclassified documents whose trip association could not be safely inferred.",
    )

    verification_code: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        index=True,
        doc="Server-generated verification token encoded in generated PDF QR codes.",
    )

    document_status: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        doc="Workflow state (GENERATED, UPLOADED, CAPTURED, VERIFIED, SUPERSEDED, NEEDS_REVIEW).",
    )
    
    verification_status: Mapped[DocumentVerificationStatus] = mapped_column(
        Enum(DocumentVerificationStatus, native_enum=False, length=50),
        nullable=False,
        default=DocumentVerificationStatus.PENDING,
        index=True,
        doc="Business verification status (e.g. pending, approved, rejected)."
    )
    
    rejection_reason: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
        doc="Reason why the document was rejected by an admin."
    )
    
    verified_by: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        doc="ID of the admin who verified or rejected the document."
    )
    
    verified_at: Mapped[datetime | None] = mapped_column(
        nullable=True,
        doc="Timestamp when the document was verified."
    )
    
    created_at: Mapped[datetime] = mapped_column(
        server_default=func.now(),
        nullable=False,
    )
    
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    @property
    def metadata_extracted(self) -> Optional[dict]:
        """Compatibility alias for legacy readers accessing metadata_extracted."""
        return self.document_metadata

    def __repr__(self) -> str:
        return f"<Document id={self.id} status={self.status.value}>"


class DocumentExpiryConfig(Base):
    """Per-company configuration for automated document expiry reminders."""
    __tablename__ = "document_expiry_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(Integer, ForeignKey("companies.id", ondelete="CASCADE"), unique=True, nullable=False, index=True)
    reminder_days: Mapped[list] = mapped_column(JSON, nullable=False, default=lambda: [30, 15, 7, 1, 0])
    auto_notify_driver: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    auto_notify_owner: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_by: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class DocumentExpiryAlert(Base):
    """Deduplication and audit trail for scheduled document expiry threshold notifications."""
    __tablename__ = "document_expiry_alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    document_id: Mapped[Optional[str]] = mapped_column(String(120), nullable=True, index=True)
    target_type: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    target_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    category: Mapped[str] = mapped_column(String(100), nullable=False)
    expiry_date: Mapped[str] = mapped_column(String(50), nullable=False)
    threshold_days: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="EXPIRING_SOON")
    notified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    acknowledged_by: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    acknowledged_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
