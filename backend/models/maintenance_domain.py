"""
FleetGuard — Maintenance Domain ORM Models
Represents maintenance records and tasks.
"""

from sqlalchemy import Integer, String, Enum, DateTime, ForeignKey, Boolean, Text, Float, JSON
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
import uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship
from typing import Optional, List, TYPE_CHECKING
import enum
from datetime import datetime

from database import Base

if TYPE_CHECKING:
    from models.vehicle_domain import Vehicle
    from models.driver_domain import Driver
    from models.trip_domain import Trip
    from models.expense_domain import Expense
    from models.user import Company


class MaintenanceStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    CREATED = "CREATED"
    SCHEDULED = "SCHEDULED"
    CONFIRMED = "CONFIRMED"
    STARTED = "STARTED"
    IN_PROGRESS = "IN_PROGRESS"
    ON_HOLD = "ON_HOLD"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"

    @classmethod
    def normalize(cls, val: Optional[str]) -> "MaintenanceStatus":
        if not val:
            return cls.SCHEDULED
        cleaned = str(val).strip().upper().replace(" ", "_")
        aliases = {
            "OPEN": cls.SCHEDULED,
            "PENDING": cls.SCHEDULED,
            "ACTIVE": cls.IN_PROGRESS,
        }
        if cleaned in aliases:
            return aliases[cleaned]
        for member in cls:
            if member.value == cleaned:
                return member
        return cls.SCHEDULED


class MaintenanceCategory(str, enum.Enum):
    PREVENTIVE = "PREVENTIVE"
    CORRECTIVE = "CORRECTIVE"
    EMERGENCY = "EMERGENCY"
    INSPECTION = "INSPECTION"
    SCHEDULED = "SCHEDULED"
    BREAKDOWN = "BREAKDOWN"
    REPAIR = "REPAIR"
    TYRE = "TYRE"
    OIL_CHANGE = "OIL_CHANGE"
    BODY_WORK = "BODY_WORK"
    ELECTRICAL = "ELECTRICAL"
    ENGINE = "ENGINE"
    OTHER = "OTHER"


class MaintenancePriority(str, enum.Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class TaskStatus(str, enum.Enum):
    PENDING = "PENDING"
    COMPLETED = "COMPLETED"
    SKIPPED = "SKIPPED"


class TaskType(str, enum.Enum):
    OIL_CHANGE = "OIL_CHANGE"
    TYRE_ROTATION = "TYRE_ROTATION"
    BRAKE_INSPECTION = "BRAKE_INSPECTION"
    ENGINE_DIAGNOSTIC = "ENGINE_DIAGNOSTIC"
    FILTER_REPLACEMENT = "FILTER_REPLACEMENT"
    GENERAL_INSPECTION = "GENERAL_INSPECTION"
    OTHER = "OTHER"


class MaintenanceRecord(Base):
    __tablename__ = "maintenance_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    
    # --- Identity & Status ---
    business_id: Mapped[str] = mapped_column(
        String(255), unique=True, index=True, nullable=False,
        comment="Business identifier for the maintenance event"
    )
    status: Mapped[MaintenanceStatus] = mapped_column(
        Enum(MaintenanceStatus, native_enum=False, length=50),
        nullable=False, default=MaintenanceStatus.CREATED, index=True
    )
    category: Mapped[MaintenanceCategory] = mapped_column(
        Enum(MaintenanceCategory, native_enum=False, length=50),
        nullable=False, default=MaintenanceCategory.PREVENTIVE, index=True
    )

    # --- Vehicle Association ---
    vehicle_id: Mapped[Optional[int]] = mapped_column(ForeignKey("vehicles.id"), nullable=True, index=True)
    vehicle: Mapped[Optional["Vehicle"]] = relationship("Vehicle", lazy="selectin")

    # --- Location & Provider ---
    # Stored as string for now, conceptually designed for future foreign key relationships
    workshop: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    service_provider: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    # --- Timing ---
    scheduled_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    started_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    downtime_hours: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    next_service_due_km: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    next_service_due_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # --- Financial & Operational ---
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    driver_id: Mapped[Optional[int]] = mapped_column(ForeignKey("drivers.id"), nullable=True, index=True)
    trip_id: Mapped[Optional[int]] = mapped_column(ForeignKey("trips.id"), nullable=True, index=True)
    expense_id: Mapped[Optional[int]] = mapped_column(ForeignKey("expenses.id"), nullable=True, index=True)
    vendor_id: Mapped[Optional[int]] = mapped_column(ForeignKey("vendors.id", ondelete="SET NULL"), nullable=True, index=True)
    breakdown_ticket_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)

    service_type: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    priority: Mapped[str] = mapped_column(String(20), nullable=False, default="MEDIUM")
    invoice_number: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    odometer: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    cost: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    parts_cost: Mapped[float] = mapped_column(Float, default=0.0)
    labour_cost: Mapped[float] = mapped_column(Float, default=0.0)
    other_cost: Mapped[float] = mapped_column(Float, default=0.0)
    created_by: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    updated_by: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    company: Mapped[Optional["Company"]] = relationship("Company", lazy="selectin")
    driver: Mapped[Optional["Driver"]] = relationship("Driver", lazy="selectin")
    trip: Mapped[Optional["Trip"]] = relationship("Trip", lazy="selectin")
    expense: Mapped[Optional["Expense"]] = relationship("Expense", lazy="selectin")

    # --- Traceability ---
    origin_type: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    origin_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    # --- Aggregate Child Entities ---
    tasks: Mapped[list["MaintenanceTask"]] = relationship(
        "MaintenanceTask", back_populates="maintenance_record",
        lazy="selectin", cascade="all, delete-orphan"
    )
    
    parts: Mapped[list["MaintenancePart"]] = relationship(
        "MaintenancePart", back_populates="maintenance_record",
        lazy="selectin", cascade="all, delete-orphan"
    )
    
    labour: Mapped[list["MaintenanceLabour"]] = relationship(
        "MaintenanceLabour", back_populates="maintenance_record",
        lazy="selectin", cascade="all, delete-orphan"
    )
    
    documents: Mapped[list["MaintenanceDocument"]] = relationship(
        "MaintenanceDocument", back_populates="maintenance_record",
        lazy="selectin", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<MaintenanceRecord(id={self.id}, business_id='{self.business_id}', status='{self.status.value}')>"


class MaintenanceTask(Base):
    __tablename__ = "maintenance_tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    
    maintenance_record_id: Mapped[int] = mapped_column(
        ForeignKey("maintenance_records.id"), nullable=False, index=True
    )
    maintenance_record: Mapped["MaintenanceRecord"] = relationship(
        "MaintenanceRecord", back_populates="tasks"
    )

    task_type: Mapped[TaskType] = mapped_column(
        Enum(TaskType, native_enum=False, length=50),
        nullable=False, default=TaskType.OTHER
    )
    description: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[TaskStatus] = mapped_column(
        Enum(TaskStatus, native_enum=False, length=50),
        nullable=False, default=TaskStatus.PENDING
    )
    
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    performed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    
    # --- Traceability ---
    origin_type: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    origin_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    def __repr__(self) -> str:
        return f"<MaintenanceTask(id={self.id}, type='{self.task_type.value}', status='{self.status.value}')>"

class MaintenancePart(Base):
    __tablename__ = "maintenance_parts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    maintenance_record_id: Mapped[int] = mapped_column(ForeignKey("maintenance_records.id", ondelete="CASCADE"), nullable=False, index=True)
    maintenance_record: Mapped["MaintenanceRecord"] = relationship("MaintenanceRecord", back_populates="parts")
    spare_part_id: Mapped[Optional[int]] = mapped_column(ForeignKey("spare_parts.id", ondelete="SET NULL"), nullable=True, index=True)
    stock_deducted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    part_number: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    unit_cost: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    total_cost: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    
class MaintenanceLabour(Base):
    __tablename__ = "maintenance_labour"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    maintenance_record_id: Mapped[int] = mapped_column(ForeignKey("maintenance_records.id", ondelete="CASCADE"), nullable=False, index=True)
    maintenance_record: Mapped["MaintenanceRecord"] = relationship("MaintenanceRecord", back_populates="labour")
    
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    hours: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    hourly_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    total_cost: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)

class MaintenanceDocument(Base):
    __tablename__ = "maintenance_documents"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    maintenance_record_id: Mapped[int] = mapped_column(ForeignKey("maintenance_records.id", ondelete="CASCADE"), nullable=False, index=True)
    maintenance_record: Mapped["MaintenanceRecord"] = relationship("MaintenanceRecord", back_populates="documents")
    
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)


class SparePart(Base):
    """Fleet spare parts & consumables SKU inventory."""
    __tablename__ = "spare_parts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    sku: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(80), nullable=False, default="GENERAL", index=True)
    unit: Mapped[str] = mapped_column(String(30), nullable=False, default="PCS")
    current_stock: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    reorder_level: Mapped[float] = mapped_column(Float, nullable=False, default=5.0)
    min_stock: Mapped[float] = mapped_column(Float, nullable=False, default=2.0)
    unit_cost: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    supplier_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    vendor_id: Mapped[Optional[int]] = mapped_column(ForeignKey("vendors.id", ondelete="SET NULL"), nullable=True, index=True)
    warehouse_location: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    compatible_models: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, default=list)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class SparePartMovement(Base):
    """Audit ledger of every stock movement (purchase, issue, return, adjustment, consumption)."""
    __tablename__ = "spare_part_movements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    spare_part_id: Mapped[int] = mapped_column(ForeignKey("spare_parts.id", ondelete="CASCADE"), nullable=False, index=True)
    movement_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    quantity_delta: Mapped[float] = mapped_column(Float, nullable=False)
    previous_stock: Mapped[float] = mapped_column(Float, nullable=False)
    new_stock: Mapped[float] = mapped_column(Float, nullable=False)
    unit_cost: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    reference_type: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    reference_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    vehicle_id: Mapped[Optional[int]] = mapped_column(ForeignKey("vehicles.id", ondelete="SET NULL"), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    performed_by: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class MaintenanceSchedule(Base):
    """Preventive Maintenance Engine service interval rules per vehicle."""
    __tablename__ = "maintenance_schedules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    service_type: Mapped[str] = mapped_column(String(100), nullable=False, default="PREVENTIVE_SERVICE")
    interval_km: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    interval_days: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    last_performed_odometer: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    last_performed_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    next_due_odometer: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    next_due_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    estimated_cost: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    reminder_km_before: Mapped[float] = mapped_column(Float, nullable=False, default=500.0)
    reminder_days_before: Mapped[int] = mapped_column(Integer, nullable=False, default=7)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class BreakdownTicket(Base):
    """Breakdown & Roadside Incident Tickets reported by drivers or fleet managers."""
    __tablename__ = "breakdown_tickets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    business_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"), nullable=False, index=True)
    driver_id: Mapped[Optional[int]] = mapped_column(ForeignKey("drivers.id", ondelete="SET NULL"), nullable=True, index=True)
    trip_id: Mapped[Optional[int]] = mapped_column(ForeignKey("trips.id", ondelete="SET NULL"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(String(30), nullable=False, default="HIGH", index=True)
    status: Mapped[str] = mapped_column(String(40), nullable=False, default="REPORTED", index=True)
    latitude: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    longitude: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    location_text: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    odometer: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    photo_urls: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, default=list)
    assigned_mechanic: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    assigned_vendor_id: Mapped[Optional[int]] = mapped_column(ForeignKey("vendors.id", ondelete="SET NULL"), nullable=True)
    maintenance_record_id: Mapped[Optional[int]] = mapped_column(ForeignKey("maintenance_records.id", ondelete="SET NULL"), nullable=True, index=True)
    resolution_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    estimated_cost: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    reported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    acknowledged_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class MaintenanceAuditLog(Base):
    """Immutable audit log of maintenance and breakdown workflow transitions."""
    __tablename__ = "maintenance_audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    maintenance_record_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    breakdown_ticket_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    actor: Mapped[str] = mapped_column(String(120), nullable=False)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    previous_status: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    new_status: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
