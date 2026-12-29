"""
FleetGuard — WhatsApp Event Log ORM Model

Tracks outbound WhatsApp alert/confirmation deliveries and deduplicates
inbound Meta Business Cloud API webhook messages by `wamid`.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, func
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from database import Base


class WhatsAppEventLog(Base):
    """Audit & idempotency log for WhatsApp Business Cloud API messages."""

    __tablename__ = "whatsapp_event_log"
    __table_args__ = (
        Index("ix_whatsapp_event_log_company_created", "company_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    company_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    wamid: Mapped[Optional[str]] = mapped_column(
        String(128),
        unique=True,
        nullable=True,
        index=True,
    )
    direction: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
    )  # OUTBOUND | INBOUND
    approval_id: Mapped[Optional[str]] = mapped_column(
        String(64),
        nullable=True,
        index=True,
    )
    phone_e164: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        index=True,
    )
    event_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
    )  # ALERT_SENT | BUTTON_REPLY | CONFIRMATION_SENT | IGNORED
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
