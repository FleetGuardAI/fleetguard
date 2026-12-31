"""
FleetGuard — Expense Domain ORM Models
Represents the authoritative financial records projection of fleet operations.
"""

import enum
import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    Integer, String, Float, DateTime, Enum, Text, JSON, ForeignKey
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from database import Base


class ExpenseCategory(str, enum.Enum):
    FUEL = "FUEL"
    MAINTENANCE = "MAINTENANCE"
    REPAIR = "REPAIR"
    TYRE = "TYRE"
    TOLL = "TOLL"
    PARKING = "PARKING"
    FINE = "FINE"
    PENALTY = "PENALTY"
    SALARY = "SALARY"
    ALLOWANCE = "ALLOWANCE"
    FOOD_ALLOWANCE = "FOOD_ALLOWANCE"
    LOADING = "LOADING"
    UNLOADING = "UNLOADING"
    DRIVER_ADVANCE = "DRIVER_ADVANCE"
    DETENTION = "DETENTION"
    MISCELLANEOUS = "MISCELLANEOUS"
    OTHER = "OTHER"

    @classmethod
    def normalize(cls, val: Optional[str]) -> "ExpenseCategory":
        """Normalize varied user/client inputs to canonical ExpenseCategory."""
        if not val:
            return cls.MISCELLANEOUS
        cleaned = str(val).strip().upper().replace(" ", "_")
        aliases = {
            "REPAIRS": cls.REPAIR,
            "MAINTENANCE_&_REPAIRS": cls.MAINTENANCE,
            "FOOD": cls.FOOD_ALLOWANCE,
            "FOOD_&_ALLOWANCE": cls.FOOD_ALLOWANCE,
            "FINES": cls.FINE,
            "CHALLAN": cls.FINE,
            "TOLLS": cls.TOLL,
            "FASTAG": cls.TOLL,
            "MISC": cls.MISCELLANEOUS,
        }
        if cleaned in aliases:
            return aliases[cleaned]
        for member in cls:
            if member.value == cleaned:
                return member
        return cls.OTHER


class ExpenseStatus(str, enum.Enum):
    SUBMITTED = "SUBMITTED"
    PENDING = "PENDING"
    PENDING_REVIEW = "PENDING_REVIEW"
    UNDER_REVIEW = "UNDER_REVIEW"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
    RECORDED = "RECORDED"
    REVERSED = "REVERSED"

    @classmethod
    def normalize(cls, val: Optional[str]) -> "ExpenseStatus":
        if not val:
            return cls.PENDING
        cleaned = str(val).strip().upper()
        for member in cls:
            if member.value == cleaned:
                return member
        return cls.PENDING


class PaymentStatus(str, enum.Enum):
    UNPAID = "UNPAID"
    PAYMENT_PENDING = "PAYMENT_PENDING"
    PAID = "PAID"
    REVERSED = "REVERSED"


class VerificationStatus(str, enum.Enum):
    UNVERIFIED = "UNVERIFIED"
    OCR_PENDING = "OCR_PENDING"
    OCR_SUCCESS = "OCR_SUCCESS"
    OCR_FAILED = "OCR_FAILED"
    MANUAL_VERIFIED = "MANUAL_VERIFIED"
    REJECTED = "REJECTED"


class Expense(Base):
    """
    Aggregate Root for the Expense Domain.
    A single authoritative financial claim/record generated from a fleet operation.
    """
    __tablename__ = "expenses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    
    # Financial fields
    category: Mapped[ExpenseCategory] = mapped_column(Enum(ExpenseCategory, native_enum=False, length=50), nullable=False, index=True)
    amount: Mapped[float] = mapped_column(Float, nullable=False, comment="Claimed amount")
    approved_amount: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="Authorized amount upon approval")
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    
    # Lifecycle & Status
    status: Mapped[ExpenseStatus] = mapped_column(Enum(ExpenseStatus, native_enum=False, length=50), nullable=False, default=ExpenseStatus.PENDING, index=True)
    payment_status: Mapped[PaymentStatus] = mapped_column(Enum(PaymentStatus, native_enum=False, length=50), nullable=False, default=PaymentStatus.UNPAID, index=True)
    verification_status: Mapped[VerificationStatus] = mapped_column(Enum(VerificationStatus, native_enum=False, length=50), nullable=False, default=VerificationStatus.UNVERIFIED, index=True)
    
    title: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    expense_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    
    # Supporting Document & OCR Reference
    receipt_reference: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    receipt_url: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    ocr_data: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="Full structured OCR extraction details")
    
    # Category Specific Detail Attributes
    fuel_liters: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="Liters purchased if fuel expense")
    fuel_type: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, default="DIESEL", comment="Fuel type (DIESEL, PETROL, CNG)")
    price_per_liter: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="Price paid per liter")
    fuel_station: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="Station or vendor name")
    odometer: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="Odometer reading at refuel time")
    expense_metadata: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="Extensible dynamic attributes: workshop, toll plaza, fine challan, etc.")
    
    # Multi-tenancy & Entity Links
    company_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    business_id: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    vehicle_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    driver_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    trip_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    maintenance_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    
    # Traceability & Creators
    submitted_by: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="Identity/role of submitter (driver_{id}, owner, admin)")
    origin_type: Mapped[str] = mapped_column(String(100), nullable=False, default="driver_app")
    origin_id: Mapped[str] = mapped_column(String(255), nullable=False)
    operational_event_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("operational_events.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        comment="Link to originating or approving OperationalEvent in OES",
    )
    
    # Approval/Rejection Tracking
    reviewed_by: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="User ID of the reviewer")
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True, comment="Timestamp of approval/rejection")
    rejection_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="Mandatory reason when rejected")
    reviewer_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="Optional reviewer remarks or correction notes")
    
    # Payment Execution Tracking
    payment_reference: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="Transaction reference or UTR")
    paid_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    paid_by: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    # Deduplication
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True, comment="Client deduplication key for mobile/offline retries")
    
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    def __repr__(self) -> str:
        return f"<Expense(id={self.id}, business_id='{self.business_id}', category='{self.category.value}', amount={self.amount}, status='{self.status.value}')>"
