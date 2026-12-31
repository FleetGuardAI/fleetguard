"""
FleetGuard — Staged Upload ORM Model

Tracks temporary OCR uploads stored in `staging/{org_id}/{id}.{ext}` before
promotion to permanent entity-scoped Supabase Storage paths on form submission.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB as PG_JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from database import Base


class StagedUpload(Base):
    """Tenant-isolated temporary upload staged during OCR extraction."""

    __tablename__ = "staged_uploads"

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
    uploaded_by_user_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    doc_category: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        index=True,
        comment="RC, DL, AADHAAR, RECEIPT, OTHER",
    )
    storage_path: Mapped[str] = mapped_column(
        String(512),
        nullable=False,
    )
    mime_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )
    file_size_bytes: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )
    ocr_payload: Mapped[Optional[dict[str, Any]]] = mapped_column(
        JSON().with_variant(PG_JSONB(astext_type=Text()), "postgresql"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default="STAGED",
        server_default="STAGED",
        index=True,
        comment="STAGED, LINKED, EXPIRED",
    )
    linked_entity_type: Mapped[Optional[str]] = mapped_column(
        String(32),
        nullable=True,
    )
    linked_entity_id: Mapped[Optional[str]] = mapped_column(
        String(64),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
