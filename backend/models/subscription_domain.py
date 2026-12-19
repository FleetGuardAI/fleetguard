"""
FleetGuard — Subscription, Plan Entitlement, Request & Provisioning ORM Models

Centralizes:
  - SubscriptionPlan: Server-side plan definitions, per-vehicle INR pricing & feature codes.
  - CompanySubscription: Per-company (company_id) plan assignment, vehicle limit, and status.
  - SubscriptionHistory: Immutable audit trail of plan, vehicle limit, and status changes.
  - SubscriptionRequest: Public customer plan selection & provisioning intake queue + Google Sheets sync state.
"""

from __future__ import annotations

import enum
from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base


class SubscriptionStatus(str, enum.Enum):
    ACTIVE = "ACTIVE"
    TRIAL = "TRIAL"
    SUSPENDED = "SUSPENDED"
    EXPIRED = "EXPIRED"


class SubscriptionRequestStatus(str, enum.Enum):
    PENDING = "PENDING"
    UNDER_REVIEW = "UNDER_REVIEW"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    PROVISIONED = "PROVISIONED"


class GoogleSheetSyncStatus(str, enum.Enum):
    PENDING = "PENDING"
    SYNCED = "SYNCED"
    FAILED = "FAILED"
    DISABLED = "DISABLED"


class SubscriptionPlan(Base):
    """Master catalog of SaaS subscription plans."""

    __tablename__ = "subscription_plans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_code: Mapped[str] = mapped_column(String(50), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    tagline: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    badge: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    price_per_vehicle: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    currency: Mapped[str] = mapped_column(String(10), nullable=False, default="INR")
    gst_percent: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("18.00")
    )
    recommended_min_vehicles: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    recommended_max_vehicles: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    feature_entitlements: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    feature_highlights: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    display_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_public: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class CompanySubscription(Base):
    """Tenant subscription binding each company_id to a plan, vehicle_limit, and lifecycle status."""

    __tablename__ = "company_subscriptions"
    __table_args__ = (
        Index("ix_company_subscriptions_company_status", "company_id", "subscription_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    plan_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("subscription_plans.id"),
        nullable=False,
        index=True,
    )
    vehicle_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    subscription_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default=SubscriptionStatus.ACTIVE.value, index=True
    )
    start_date: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expiry_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    monthly_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    admin_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by_admin_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("admin_users.id", ondelete="SET NULL"), nullable=True
    )
    updated_by_admin_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("admin_users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    plan: Mapped["SubscriptionPlan"] = relationship("SubscriptionPlan", lazy="joined")


class SubscriptionHistory(Base):
    """Immutable log of subscription upgrades, downgrades, limit changes, suspensions, and reactivations."""

    __tablename__ = "subscription_history"
    __table_args__ = (
        Index("ix_subscription_history_company_created", "company_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    subscription_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("company_subscriptions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    plan_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("subscription_plans.id"), nullable=False
    )
    previous_plan_code: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    new_plan_code: Mapped[str] = mapped_column(String(50), nullable=False)
    previous_vehicle_limit: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    new_vehicle_limit: Mapped[int] = mapped_column(Integer, nullable=False)
    previous_status: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    new_status: Mapped[str] = mapped_column(String(30), nullable=False)
    monthly_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    change_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    changed_by_admin_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("admin_users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    plan: Mapped["SubscriptionPlan"] = relationship("SubscriptionPlan", lazy="joined")


class SubscriptionRequest(Base):
    """Customer subscription & provisioning request submitted from the public plan explorer."""

    __tablename__ = "subscription_requests"
    __table_args__ = (
        Index("ix_sub_requests_status_created", "request_status", "created_at"),
        Index("ix_sub_requests_dedupe_status", "dedupe_fingerprint", "request_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_id: Mapped[str] = mapped_column(String(40), nullable=False, unique=True, index=True)
    company_name: Mapped[str] = mapped_column(String(255), nullable=False)
    contact_person_name: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    phone_number: Mapped[str] = mapped_column(String(25), nullable=False, index=True)
    city: Mapped[str] = mapped_column(String(120), nullable=False)
    state: Mapped[str] = mapped_column(String(120), nullable=False)
    country: Mapped[str] = mapped_column(String(120), nullable=False, default="India")

    plan_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("subscription_plans.id"), nullable=False, index=True
    )
    plan_code: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    price_per_truck: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    requested_vehicle_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    estimated_monthly_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    additional_requirements: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    request_status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default=SubscriptionRequestStatus.PENDING.value,
        index=True,
    )
    created_company_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("companies.id", ondelete="SET NULL"), nullable=True, index=True
    )
    admin_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    processed_by_admin_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("admin_users.id", ondelete="SET NULL"), nullable=True
    )
    processed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    dedupe_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, index=True)

    # Google Sheets synchronization state (DB remains source of truth)
    google_sheet_sync_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default=GoogleSheetSyncStatus.PENDING.value
    )
    google_sheet_row_number: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    google_sheet_sync_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    google_sheet_last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    google_sheet_last_synced_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    plan: Mapped["SubscriptionPlan"] = relationship("SubscriptionPlan", lazy="joined")
