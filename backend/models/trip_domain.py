"""
FleetGuard — Trip Domain ORM Models
Represents a trip's identity, status, locations, distance, and time.
"""

from sqlalchemy import Integer, String, Enum, DateTime, Float, ForeignKey, Column, Text, Boolean, JSON
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from typing import Optional, Any, TYPE_CHECKING
import enum
from datetime import datetime

from database import Base

if TYPE_CHECKING:
    from models.vehicle_domain import Vehicle
    from models.driver_domain import Driver
    from models.user import Company
    from models.route_domain import RouteVersion, RouteDeviationEvent


class TripStatus(str, enum.Enum):
    CREATED = "CREATED"
    ASSIGNED = "ASSIGNED"
    ACCEPTED = "ACCEPTED"
    IN_PROGRESS = "IN_PROGRESS"
    PAUSED = "PAUSED"
    ON_HOLD = "ON_HOLD"
    DELAYED = "DELAYED"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"



class Trip(Base):
    __tablename__ = "trips"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    
    # --- Identity & Status ---
    trip_id: Mapped[str] = mapped_column(
        String(255), unique=True, index=True, nullable=False,
        comment="Business identifier for the trip"
    )
    lr_number: Mapped[Optional[str]] = mapped_column(
        String(80), unique=True, index=True, nullable=True,
        comment="Unique Lorry Receipt (LR) number assigned when LR is generated"
    )
    status: Mapped[TripStatus] = mapped_column(
        Enum(TripStatus, native_enum=False, length=50),
        nullable=False, default=TripStatus.CREATED, index=True
    )

    # --- Locations ---
    # Routing & Location Fields
    origin_location = Column(String(255))
    origin_lat = Column(Float, nullable=True)
    origin_lng = Column(Float, nullable=True)
    origin_place_id = Column(String(255), nullable=True)
    origin_address = Column(String(500), nullable=True)

    destination_location = Column(String(255))
    destination_lat = Column(Float, nullable=True)
    destination_lng = Column(Float, nullable=True)
    destination_place_id = Column(String(255), nullable=True)
    destination_address = Column(String(500), nullable=True)

    route_distance_km = Column(Float, nullable=True)
    route_duration_hours = Column(Float, nullable=True)
    route_toll_estimate = Column(Float, nullable=True)
    route_provider = Column(String(50), nullable=True)
    route_polyline = Column(Text, nullable=True)
    waypoints: Mapped[Optional[list]] = mapped_column(
        JSON, nullable=True,
        comment="Ordered intermediate stops [{name, lat, lng, stop_type, notes}]"
    )
    approved_route_version_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("route_versions.id", ondelete="SET NULL", use_alter=True, name="fk_trips_approved_route_v"),
        nullable=True, index=True
    )
    route_status: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, default="PENDING")

    # --- Distance (in km or standard unit) ---
    planned_distance: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    actual_distance: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # --- Timing ---
    planned_start_time: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    actual_start_time: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    planned_end_time: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    actual_end_time: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # --- Assignments ---
    vehicle_id: Mapped[Optional[int]] = mapped_column(ForeignKey("vehicles.id"), nullable=True, index=True)
    driver_id: Mapped[Optional[int]] = mapped_column(ForeignKey("drivers.id"), nullable=True, index=True)

    vehicle: Mapped[Optional["Vehicle"]] = relationship("Vehicle", lazy="selectin", back_populates="trips")
    driver: Mapped[Optional["Driver"]] = relationship("Driver", lazy="selectin", back_populates="trips")
    start_selfies = relationship("TripStartSelfie", back_populates="trip", cascade="all, delete-orphan")
    start_selfie_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)

    route_versions: Mapped[list["RouteVersion"]] = relationship(
        "RouteVersion", foreign_keys="[RouteVersion.trip_id]", back_populates="trip", cascade="all, delete-orphan"
    )
    approved_route_version: Mapped[Optional["RouteVersion"]] = relationship(
        "RouteVersion", foreign_keys=[approved_route_version_id]
    )
    deviation_events: Mapped[list["RouteDeviationEvent"]] = relationship(
        "RouteDeviationEvent", foreign_keys="[RouteDeviationEvent.trip_id]", back_populates="trip", cascade="all, delete-orphan"
    )

    # --- Isolation ---
    company_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("companies.id"), nullable=False, index=True
    )
    company: Mapped[Optional["Company"]] = relationship("Company", lazy="selectin")

    # --- Financial ---
    revenue: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True,
        comment="Trip freight/revenue amount in base currency"
    )
    planned_cost: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True,
        comment="Estimated/budgeted total cost for this trip"
    )
    planned_fuel_liters: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True,
        comment="Planned fuel consumption in liters"
    )
    actual_fuel_liters: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True,
        comment="Measured or derived actual fuel consumed during the trip in liters"
    )
    cargo_weight: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True,
        comment="Cargo weight in tonnes"
    )
    cargo_category: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, default="GENERAL",
        comment="Cargo category e.g. GENERAL, PERISHABLE, HAZARDOUS, LIQUID, BULK"
    )
    required_vehicle_class: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True,
        comment="Mandatory vehicle class e.g. LIGHT_COMMERCIAL, MEDIUM_DUTY, HEAVY_DUTY, TRAILER, TANKER"
    )
    required_driver_qualification: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True,
        comment="Required qualification e.g. HGV, HMV, HAZMAT, TANKER"
    )
    cargo_temperature_required: Mapped[Optional[bool]] = mapped_column(
        Boolean, nullable=True, default=False, server_default="0",
        comment="Whether the cargo requires active temperature control / refrigeration"
    )

    # --- Trip Intelligence: Queryable Fields ---
    expected_revenue: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True,
        comment="Expected revenue at time of intelligence evaluation"
    )
    expected_cost: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True,
        comment="Expected total cost at time of intelligence evaluation"
    )
    expected_profit: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True,
        comment="Expected profit at time of intelligence evaluation"
    )
    expected_margin: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True,
        comment="Expected profit margin percentage at dispatch"
    )
    recommendation_decision: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True, index=True,
        comment="TAKE, REVIEW, or AVOID"
    )
    recommendation_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True,
        comment="When the intelligence evaluation was computed"
    )
    intelligence_version: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, default="trip-intelligence-v1",
        comment="Version of the calculation engine that produced this prediction"
    )
    confidence_level: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True,
        comment="HIGH, MEDIUM, LOW, INSUFFICIENT"
    )
    risk_level: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True,
        comment="LOW, MEDIUM, HIGH"
    )
    recommendation_outcome: Mapped[Optional[str]] = mapped_column(
        String(30), nullable=True,
        comment="OUTPERFORMED, MET_EXPECTATION, UNDERPERFORMED, LOSS, INSUFFICIENT_DATA"
    )

    # --- Intelligence: Immutable Snapshot ---
    intelligence_snapshot: Mapped[Optional[Any]] = mapped_column(
        JSONB, nullable=True,
        comment="Immutable pre-trip intelligence calculation preserved at dispatch"
    )

    # --- Customer / Booking Information ---
    customer_name: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True,
        comment="Customer/company name for this trip"
    )
    customer_phone: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True,
        comment="Customer contact phone number"
    )
    customer_contact_person: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True,
        comment="Contact person at customer site"
    )
    instructions: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True,
        comment="Delivery/handling instructions for the driver"
    )

    # --- Receiver Information ---
    receiver_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    receiver_phone: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    receiver_company: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    receiver_address: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    receiver_city: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    receiver_state: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    receiver_pincode: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    receiver_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # --- Public Consignee Tracking Share ---
    tracking_share_token: Mapped[Optional[str]] = mapped_column(String(64), unique=True, index=True, nullable=True)
    tracking_share_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # --- Traceability ---
    origin_type: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True,
        comment="Origin of this state (e.g., 'verified_event')"
    )
    origin_id: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True,
        comment="Reference ID from the origin (e.g., OperationalEvent ID)"
    )

    def __repr__(self) -> str:
        return f"<Trip(id={self.id}, trip_id='{self.trip_id}', status='{self.status.value}')>"
