"""
FleetGuard — Vehicle Domain ORM Models
Represents a vehicle and its state in the fleet.
"""

from sqlalchemy import Integer, String, Float, Enum, ForeignKey, Date, DateTime, Boolean, JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship
from typing import Optional, TYPE_CHECKING
import enum
import datetime

from database import Base

if TYPE_CHECKING:
    from models.ticket import Ticket
    from models.fuel_log import FuelLog
    from models.user import Company
    from models.driver_domain import Driver


class VehicleStatus(str, enum.Enum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    MAINTENANCE = "MAINTENANCE"


class Vehicle(Base):
    __tablename__ = "vehicles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    registration_number: Mapped[str] = mapped_column(
        String(20), unique=True, nullable=False, index=True,
        comment="Vehicle license plate / registration"
    )
    vin: Mapped[Optional[str]] = mapped_column(
        String(50), unique=True, nullable=True, index=True,
        comment="Vehicle Identification Number / Chassis Number"
    )
    chassis_number: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True,
        comment="Chassis Number from RC"
    )
    engine_number: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True,
        comment="Engine Number"
    )
    
    # --- Specifications ---
    make: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    model: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    year: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    tank_capacity: Mapped[float] = mapped_column(
        Float, nullable=False, default=400.0,
        comment="Fuel tank capacity in liters"
    )

    # --- Capability & Cargo Specifications ---
    vehicle_class: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, index=True,
        comment="Vehicle class: LIGHT_COMMERCIAL, MEDIUM_DUTY, HEAVY_DUTY, TRAILER, TANKER"
    )
    payload_capacity_tonnes: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True,
        comment="Maximum permitted cargo payload capacity in metric tonnes"
    )
    gross_vehicle_weight_tonnes: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True,
        comment="Gross Vehicle Weight (GVW) in metric tonnes"
    )
    supported_cargo_categories: Mapped[Optional[list]] = mapped_column(
        JSON, nullable=True, default=list,
        comment="Permitted cargo categories e.g. ['GENERAL', 'PERISHABLE', 'HAZARDOUS', 'LIQUID', 'BULK']"
    )
    body_type: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True,
        comment="Body/trailer type e.g. FLATBED, CONTAINER, REFRIGERATED, TANKER, OPEN"
    )
    temperature_controlled: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, server_default="0",
        comment="Whether vehicle has refrigeration/reefer equipment"
    )
    hazardous_certified: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, server_default="0",
        comment="Whether vehicle has hazardous material transport certification"
    )
    
    current_odometer: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    current_odometer_km: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    expected_mileage_kmpl: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    maintenance_interval_km: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    maintenance_interval_days: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    
    maintenance_status: Mapped[str] = mapped_column(String(50), nullable=False, default="NOT_DUE")
    last_service_date: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_service_odometer: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    last_odometer_update_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    
    # --- Business Status ---
    status: Mapped[VehicleStatus] = mapped_column(
        Enum(VehicleStatus, native_enum=False, length=50),
        nullable=False, default=VehicleStatus.ACTIVE, index=True
    )
    ownership_info: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True,
        comment="Details about ownership (Leased, Owned, etc.)"
    )
    ownership_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="OWNED", server_default="OWNED",
        comment="OWNED or ATTACHED"
    )
    
    # --- Traceability ---
    origin_type: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True,
        comment="Origin of this state (e.g., 'verified_event', 'system')"
    )
    origin_id: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True,
        comment="Reference ID from the origin (e.g., OperationalEvent ID)"
    )

    # --- Isolation ---
    company_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("companies.id"), nullable=False, index=True
    )
    company: Mapped["Company"] = relationship("Company", lazy="selectin")

    # --- Vehicle Documents ---
    rc_url: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    fuel_type: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    insurance_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    insurance_expiry: Mapped[Optional[datetime.date]] = mapped_column(Date, nullable=True)
    puc_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    puc_expiry: Mapped[Optional[datetime.date]] = mapped_column(Date, nullable=True)
    fitness_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    fitness_expiry: Mapped[Optional[datetime.date]] = mapped_column(Date, nullable=True)
    permit_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    permit_expiry: Mapped[Optional[datetime.date]] = mapped_column(Date, nullable=True)

    # --- Driver Assignment ---
    assigned_driver_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("drivers.id", ondelete="SET NULL"), nullable=True, index=True,
        comment="Currently assigned driver"
    )
    assigned_driver: Mapped[Optional["Driver"]] = relationship("Driver", lazy="selectin", foreign_keys=[assigned_driver_id])

    # --- Relationships ---
    tickets: Mapped[list["Ticket"]] = relationship(
        "Ticket", back_populates="vehicle", lazy="selectin"
    )
    fuel_logs: Mapped[list["FuelLog"]] = relationship(
        "FuelLog", back_populates="vehicle", lazy="selectin"
    )
    trips: Mapped[list["Trip"]] = relationship("Trip", back_populates="vehicle")

    def __repr__(self) -> str:
        return f"<Vehicle(id={self.id}, reg='{self.registration_number}', make='{self.make}')>"
