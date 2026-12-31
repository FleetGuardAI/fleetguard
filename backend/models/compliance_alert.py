"""
FleetGuard — Vehicle Compliance Alert ORM Model

Tracks automated vehicle compliance expiry alerts (`INSURANCE`, `FITNESS`, `PUC`,
`PERMIT`) scoped strictly by `org_id` with deduplication across `(org_id,
vehicle_id, doc_type, expiry_date)`, snooze support, and resolution audit trail.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import Optional

from sqlalchemy import (
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ComplianceAlert(Base):
    """Tenant-isolated vehicle compliance expiry alert."""

    __tablename__ = "compliance_alerts"
    __table_args__ = (
        UniqueConstraint(
            "org_id",
            "vehicle_id",
            "doc_type",
            "expiry_date",
            name="uq_compliance_alerts_org_veh_doc_exp",
        ),
        Index(
            "ix_compliance_alerts_org_status_snooze",
            "org_id",
            "status",
            "snoozed_until",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    org_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    vehicle_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("vehicles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    doc_type: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        comment="INSURANCE | FITNESS | PUC | PERMIT",
    )
    expiry_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default="EXPIRING_SOON",
        index=True,
        comment="EXPIRING_SOON | URGENT | EXPIRED | RESOLVED",
    )
    severity: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="MEDIUM",
        comment="MEDIUM | HIGH | CRITICAL",
    )
    days_remaining: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    message: Mapped[str] = mapped_column(String(500), nullable=False)
    snoozed_until: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    last_notified_severity: Mapped[Optional[str]] = mapped_column(
        String(16),
        nullable=True,
    )
    last_notified_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    resolved_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    resolved_by_user_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        server_default=func.now(),
        onupdate=_utcnow,
    )

    def __repr__(self) -> str:
        return (
            f"<ComplianceAlert(id={self.id}, org_id={self.org_id}, "
            f"vehicle_id={self.vehicle_id}, doc_type={self.doc_type}, "
            f"status={self.status}, severity={self.severity})>"
        )
