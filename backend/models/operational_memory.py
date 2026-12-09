"""
FleetGuard — Operational Memory ORM Model

Stores manager acknowledgements, snoozes, and resolution explanations for
Fleet Intelligence / Morning Briefing findings, strictly isolated by company_id.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from database import Base


class FindingResolution(Base):
    """Persists manager resolution/snooze/acknowledgement state for a deterministic finding_key."""

    __tablename__ = "finding_resolutions"
    __table_args__ = (
        UniqueConstraint("company_id", "finding_key", name="uq_finding_resolutions_company_key"),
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
    finding_key: Mapped[str] = mapped_column(
        String(160),
        nullable=False,
        index=True,
    )
    domain: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_type: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    entity_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    reason_note: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    snooze_until: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        index=True,
    )
    created_by: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id"),
        nullable=False,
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
