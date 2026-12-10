"""
FleetGuard — Fuel Domain Pydantic Schemas
Defines value objects for fuel operations and read-models for API responses.
"""

from datetime import datetime
import uuid
from pydantic import BaseModel, Field
from typing import Optional

from models.fuel_domain import FuelTransactionType, FuelSource, FuelStateReliability


# ===========================================================================
# Value Objects / Internal Commands
# ===========================================================================

class FuelFill(BaseModel):
    """Internal value object representing a fuel fill action."""
    vehicle_id: int
    amount_liters: float = Field(..., gt=0)
    timestamp: datetime
    description: Optional[str] = None


class FuelAdjustment(BaseModel):
    """Internal value object representing a manual fuel adjustment."""
    vehicle_id: int
    amount_liters: float = Field(..., description="Can be positive or negative")
    timestamp: datetime
    description: Optional[str] = None


# ===========================================================================
# Response Schemas (Read Models)
# ===========================================================================

class FuelTransactionCreate(BaseModel):
    vehicle_id: int
    driver_id: Optional[int] = None
    trip_id: Optional[int] = None
    fuel_type: Optional[str] = "DIESEL"
    quantity_liters: float = Field(..., gt=0)
    price_per_liter: float = Field(..., ge=0)
    odometer: Optional[float] = Field(None, ge=0)
    station: Optional[str] = None
    receipt_url: Optional[str] = None
    occurred_at: Optional[datetime] = None
    description: Optional[str] = None
    receipt_document_id: Optional[str] = None
    receipt_sha256: Optional[str] = Field(None, max_length=64)
    idempotency_key: Optional[str] = Field(None, max_length=128)

class FuelTransactionResponse(BaseModel):
    id: int
    company_id: int
    vehicle_id: int
    driver_id: Optional[int] = None
    trip_id: Optional[int] = None
    expense_id: Optional[int] = None
    transaction_type: FuelTransactionType
    amount_liters: float
    fuel_type: Optional[str] = None
    price_per_liter: Optional[float] = None
    total_cost: Optional[float] = None
    odometer: Optional[float] = None
    station: Optional[str] = None
    receipt_url: Optional[str] = None
    
    # Reconciliation
    reconciliation_status: Optional[str] = None
    reconciled_sensor_liters: Optional[float] = None
    variance_liters: Optional[float] = None
    
    origin_type: Optional[str] = None
    origin_id: Optional[str] = None
    operational_event_id: Optional[uuid.UUID] = None
    timestamp: datetime
    description: Optional[str] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class FuelStateResponse(BaseModel):
    id: int
    vehicle_id: int
    current_level: float
    source: FuelSource
    reliability: FuelStateReliability
    last_operational_event_id: Optional[str] = None
    last_updated_at: datetime

    model_config = {"from_attributes": True}


class CurrentFuelState(BaseModel):
    """
    Domain object used by Validation Engine and business logic.
    Provides a complete view of the current fuel state without requiring DB queries.
    """
    vehicle_id: int
    current_fuel_liters: float
    capacity_liters: float
    source: FuelSource
    reliability: FuelStateReliability
    last_updated: datetime
    last_operational_event_id: Optional[str] = None


class FuelHistoryResponse(BaseModel):
    """Wraps a list of transactions to form the history."""
    vehicle_id: int
    history: list[FuelTransactionResponse]


class FuelDashboardKPIs(BaseModel):
    total_fuel_expenditure: float = 0.0
    total_fuel_purchased_liters: float = 0.0
    average_price_per_liter: float = 0.0
    average_km_per_liter: float = 0.0
    active_fuel_sensors: int = 0
    fuel_theft_alerts: int = 0
    pending_fuel_expenses: int = 0
    fuel_consumed_today_liters: float = 0.0


class FuelTransactionWithDetails(BaseModel):
    id: int
    company_id: int
    vehicle_id: int
    vehicle_plate: Optional[str] = None
    driver_id: Optional[int] = None
    driver_name: Optional[str] = None
    trip_id: Optional[int] = None
    expense_id: Optional[int] = None
    transaction_type: str = "FILL"
    amount_liters: float
    fuel_type: Optional[str] = "DIESEL"
    price_per_liter: Optional[float] = None
    total_cost: Optional[float] = None
    odometer: Optional[float] = None
    station: Optional[str] = None
    receipt_url: Optional[str] = None
    origin_type: Optional[str] = "MANUAL_ENTRY"
    origin_id: Optional[str] = None
    reconciliation_status: Optional[str] = None
    timestamp: datetime
    description: Optional[str] = None
    created_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class FuelVehicleStatus(BaseModel):
    vehicle_id: int
    registration_number: str
    model: Optional[str] = None
    fuel_type: Optional[str] = "DIESEL"
    tank_capacity: float = 400.0
    current_level_liters: float = 0.0
    current_level_percentage: float = 0.0
    sensor_status: str = "NOT_INSTALLED"  # ACTIVE, OFFLINE, NOT_INSTALLED
    sensor_id: Optional[int] = None
    sensor_model: Optional[str] = None
    last_reading_time: Optional[datetime] = None
    last_refuel_liters: Optional[float] = None
    last_refuel_date: Optional[datetime] = None
    average_consumption_km_per_liter: Optional[float] = None
    is_stale: bool = False


class FuelSensorCreateRequest(BaseModel):
    vehicle_id: Optional[int] = None
    sensor_name: str
    sensor_model: Optional[str] = "OMNICOMM_LLS"
    imei: Optional[str] = None
    serial_number: Optional[str] = None
    connection_type: str = "DIRECT_HARDWARE"
    protocol: Optional[str] = "RS485_DUT_E"
    tank_capacity_litres: float = 400.0
    tank_count: int = 1
    empty_tank_raw: Optional[float] = 0.0
    full_tank_raw: Optional[float] = 4095.0
    calibration_points: Optional[list[dict]] = None
    host: Optional[str] = None
    port: Optional[int] = None


class FuelSensorCalibrationRequest(BaseModel):
    empty_tank_raw: float = 0.0
    full_tank_raw: float = 4095.0
    calibration_table: list[dict] = []


class FuelTheftAlertItem(BaseModel):
    id: int
    vehicle_id: int
    truck_plate: Optional[str] = None
    timestamp: datetime
    fuel_drop_liters: float
    estimated_cost: float = 0.0
    filtered_level_before: float
    filtered_level_after: float
    speed: float = 0.0
    latitude: float = 0.0
    longitude: float = 0.0
    status: str = "CRITICAL"  # CRITICAL, ACKNOWLEDGED, RESOLVED
    resolution_notes: Optional[str] = None
    created_at: Optional[datetime] = None
