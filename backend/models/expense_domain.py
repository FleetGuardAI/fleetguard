"""
FleetGuard — Expense Domain ORM Models
Represents the financial records projection of fleet operations.
"""

import enum
from datetime import datetime
from typing import Optional, TYPE_CHECKING

from sqlalchemy import (
    Integer, String, Float, DateTime, Enum, Text, JSON
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from database import Base


class ExpenseCategory(str, enum.Enum):
    FUEL = "FUEL"
    MAINTENANCE = "MAINTENANCE"
    TYRE = "TYRE"
    TOLL = "TOLL"
    PARKING = "PARKING"
    SALARY = "SALARY"
    ALLOWANCE = "ALLOWANCE"
    PENALTY = "PENALTY"
    LOADING = "LOADING"
    UNLOADING = "UNLOADING"
    DRIVER_ADVANCE = "DRIVER_ADVANCE"
    DETENTION = "DETENTION"
    MISCELLANEOUS = "MISCELLANEOUS"


class ExpenseStatus(str, enum.Enum):
    RECORDED = "RECORDED"
    CANCELLED = "CANCELLED"
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class Expense(Base):
    """
    Aggregate Root for the Expense Domain.
    A single financial record generated from a fleet operation.
    """
    __tablename__ = "expenses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    
    # Financial fields
    category: Mapped[ExpenseCategory] = mapped_column(Enum(ExpenseCategory, native_enum=False, length=50), nullable=False, index=True)
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    status: Mapped[ExpenseStatus] = mapped_column(Enum(ExpenseStatus, native_enum=False, length=50), nullable=False, default=ExpenseStatus.RECORDED, index=True)
    
    expense_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    
    # Optional Supporting Document Reference
    receipt_reference: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    
    # Fuel Specific Detail Attributes
    fuel_liters: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="Liters purchased if fuel expense")
    fuel_type: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, default="DIESEL", comment="Fuel type (DIESEL, PETROL, CNG)")
    price_per_liter: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="Price paid per liter")
    fuel_station: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="Station or vendor name")
    odometer: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="Odometer reading at refuel time")
    expense_metadata: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="Extensible expense attributes")
    
    # Multi-tenancy
    company_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    
    # Linked Business Entities (References only - no deep relationships for decoupling)
    business_id: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    vehicle_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    driver_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    trip_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    maintenance_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    
    # Traceability
    origin_type: Mapped[str] = mapped_column(String(100), nullable=False, default="verified_event")
    origin_id: Mapped[str] = mapped_column(String(255), nullable=False)
    
    # Approval/Rejection Tracking
    reviewed_by: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="User ID of the admin who approved/rejected")
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True, comment="Timestamp of approval/rejection")
    rejection_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="Reason for rejection, required when rejecting")
    
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    def __repr__(self) -> str:
        return f"<Expense(id={self.id}, category='{self.category.value}', amount={self.amount}, status='{self.status.value}')>"
