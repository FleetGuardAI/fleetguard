"""
FleetGuard — Copilot Approval Queue ORM Model

Staging layer for driver-submitted receipts, PODs, incidents, and trip updates
awaiting fleet manager 1-tap approval before writing authoritative domain rows.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB as PG_JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from database import Base


class CopilotApprovalQueueItem(Base):
    """Tenant-isolated staging item awaiting owner/manager approval or rejection."""

    __tablename__ = "copilot_approval_queue"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "idempotency_key",
            name="uq_approval_queue_company_idempotency",
        ),
        Index(
            "ix_approval_queue_pending_company_created",
            "company_id",
            "created_at",
            postgresql_ops={"created_at": "DESC"},
            postgresql_where=text("status = 'PENDING'"),
        ),
        Index(
            "ix_approval_queue_company_bill_number",
            "company_id",
            "bill_number",
        ),
        Index(
            "ix_approval_queue_company_odo_sha256",
            "company_id",
            "odometer_image_sha256",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    company_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    submission_type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default="PENDING",
    )
    driver_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("drivers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    vehicle_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("vehicles.id", ondelete="SET NULL"),
        nullable=True,
    )
    trip_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("trips.id", ondelete="SET NULL"),
        nullable=True,
    )
    source_channel: Mapped[str] = mapped_column(String(32), nullable=False)
    draft_payload: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(PG_JSONB, "postgresql"),
        nullable=False,
    )
    attachment_document_id: Mapped[Optional[str]] = mapped_column(
        String(64),
        nullable=True,
    )
    attachment_sha256: Mapped[Optional[str]] = mapped_column(
        String(64),
        nullable=True,
        index=True,
    )
    bill_number: Mapped[Optional[str]] = mapped_column(
        String(64),
        nullable=True,
        index=True,
    )
    audit_flags: Mapped[Optional[list[str]]] = mapped_column(
        JSON().with_variant(PG_JSONB, "postgresql"),
        nullable=True,
    )
    rupee_impact_inr: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )
    explanation: Mapped[Optional[str]] = mapped_column(
        String(500),
        nullable=True,
    )
    audit_metadata: Mapped[Optional[dict[str, Any]]] = mapped_column(
        JSON().with_variant(PG_JSONB, "postgresql"),
        nullable=True,
    )
    gps_lat: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    gps_lng: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    odometer_km: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    odometer_image_url: Mapped[Optional[str]] = mapped_column(
        String(512),
        nullable=True,
    )
    odometer_image_sha256: Mapped[Optional[str]] = mapped_column(
        String(64),
        nullable=True,
    )
    odometer_ocr_raw: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
    )
    captured_lat: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    captured_lng: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    captured_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    reviewed_by: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    rejection_reason: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
    )
    committed_entity_type: Mapped[Optional[str]] = mapped_column(
        String(32),
        nullable=True,
    )
    committed_entity_id: Mapped[Optional[str]] = mapped_column(
        String(64),
        nullable=True,
    )
    committed_event_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("operational_events.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
