"""
FleetGuard — ULIP Compliance & FASTag Toll ORM Models

Stores PII-minimized VAHAN/SARATHI verification records and reconciled FASTag
toll transactions strictly isolated per company_id with Postgres RLS support.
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
)
from sqlalchemy.dialects.postgresql import JSONB as PG_JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from database import Base


class ULIPVerificationRecord(Base):
    """PII-scrubbed VAHAN / SARATHI compliance snapshot scoped to a tenant."""

    __tablename__ = "ulip_verification_records"
    __table_args__ = (
        Index(
            "ix_ulip_verif_company_entity_fetched",
            "company_id",
            "source",
            "entity_type",
            "entity_id",
            "fetched_at",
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
    source: Mapped[str] = mapped_column(String(16), nullable=False)  # VAHAN | SARATHI
    entity_type: Mapped[str] = mapped_column(String(16), nullable=False)  # vehicle | driver
    entity_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    lookup_key_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False
    )  # VALID | EXPIRING_SOON | EXPIRED | MISMATCH
    verified_payload: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(PG_JSONB, "postgresql"),
        nullable=False,
        default=dict,
    )
    expires_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    operational_event_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("operational_events.id", ondelete="SET NULL"),
        nullable=True,
    )


class FastagTollTransaction(Base):
    """Reconciled ULIP FASTag toll plaza crossing tied to vehicle/trip/OES."""

    __tablename__ = "fastag_toll_transactions"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "external_txn_id",
            name="uq_fastag_company_external_txn",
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
    vehicle_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("vehicles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    trip_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("trips.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    plaza_code: Mapped[str] = mapped_column(String(64), nullable=False)
    plaza_name: Mapped[str] = mapped_column(String(160), nullable=False)
    plaza_lat: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    plaza_lng: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    toll_amount_inr: Mapped[float] = mapped_column(Float, nullable=False)
    crossed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
    )
    external_txn_id: Mapped[str] = mapped_column(String(128), nullable=False)
    reconciliation_status: Mapped[str] = mapped_column(
        String(24), nullable=False
    )  # MATCHED | UNASSIGNED | GHOST_TOLL
    operational_event_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("operational_events.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
