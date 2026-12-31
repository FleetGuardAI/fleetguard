"""
FleetGuard — Vehicle Domain Schemas
Defines value objects for vehicle operations and read-models for API responses.
"""

from typing import Optional, Union, List, Literal
from datetime import datetime, date
from pydantic import BaseModel, Field, field_serializer, field_validator
from models.vehicle_domain import VehicleStatus


# ===========================================================================
# Read Models
# ===========================================================================

class VehicleResponse(BaseModel):
    id: int
    registration_number: str
    vin: Optional[str] = None
    chassis_number: Optional[str] = None
    engine_number: Optional[str] = None
    make: Optional[str] = "Unknown"
    model: Optional[str] = None
    year: Optional[int] = None
    tank_capacity: Optional[float] = 400.0
    fuel_type: Optional[str] = "DIESEL"
    vehicle_type: Optional[str] = None
    current_odometer: Optional[float] = 0.0
    current_odometer_km: Optional[float] = None
    expected_mileage_kmpl: Optional[float] = None
    status: VehicleStatus
    ownership_type: Optional[str] = "OWNED"
    ownership_info: Optional[str] = None
    origin_type: Optional[str] = None
    origin_id: Optional[str] = None
    assigned_driver_id: Optional[int] = None

    # --- Capability & Cargo Specifications ---
    vehicle_class: Optional[str] = None
    payload_capacity_tonnes: Optional[float] = None
    gross_vehicle_weight_tonnes: Optional[float] = None
    supported_cargo_categories: Optional[list[str]] = None
    body_type: Optional[str] = None
    temperature_controlled: Optional[bool] = False
    hazardous_certified: Optional[bool] = False

    # --- Vehicle Documents (Supporting both Date and String formats) ---
    rc_url: Optional[str] = None
    insurance_url: Optional[str] = None
    insurance_expiry: Optional[Union[str, date, datetime]] = None
    puc_url: Optional[str] = None
    puc_expiry: Optional[Union[str, date, datetime]] = None
    fitness_url: Optional[str] = None
    fitness_expiry: Optional[Union[str, date, datetime]] = None
    permit_url: Optional[str] = None
    permit_expiry: Optional[Union[str, date, datetime]] = None

    @field_serializer("insurance_expiry", "puc_expiry", "fitness_expiry", "permit_expiry")
    def serialize_doc_expiry(self, v: Optional[Union[str, date, datetime]]) -> Optional[str]:
        if v is None:
            return None
        return str(v)

    # --- Universal Telemetry & Legacy Vehicle Support (Phase 10) ---
    telemetry_source: Optional[str] = "NONE"
    telemetry_status: Optional[str] = "NO_DEVICE"
    last_known_lat: Optional[float] = None
    last_known_lng: Optional[float] = None
    last_known_speed: Optional[float] = None
    last_known_ignition: Optional[bool] = None
    last_telemetry_at: Optional[str] = None
    telemetry_message: Optional[str] = None
    manual_location_notes: Optional[str] = None

    model_config = {
        "from_attributes": True
    }


# ===========================================================================
# Write Models / Commands
# ===========================================================================

class ManualLocationCreate(BaseModel):
    latitude: float = Field(..., ge=-90.0, le=90.0, description="Latitude between -90 and 90 degrees")
    longitude: float = Field(..., ge=-180.0, le=180.0, description="Longitude between -180 and 180 degrees")
    timestamp: Optional[datetime] = Field(None, description="Time of observation (defaults to current UTC)")
    address: Optional[str] = Field(None, max_length=500, description="Place or address name")
    notes: Optional[str] = Field(None, max_length=500, description="Reason / note, e.g. 'Parked at yard'")


class ManualLocationResponse(BaseModel):
    success: bool = True
    vehicle_id: int
    registration_number: str
    latitude: float
    longitude: float
    address: Optional[str] = None
    notes: Optional[str] = None
    source: str = "MANUAL"
    timestamp: datetime
    message: str = "Manual location recorded successfully"

class VehicleCreate(BaseModel):
    license_plate: Optional[str] = Field(None, description="Registration license plate")
    registration_number: Optional[str] = Field(None, description="Registration number")
    make: str = Field(..., description="Manufacturer make")
    model: Optional[str] = None
    year: Optional[int] = None
    vin: Optional[str] = None
    chassis_number: Optional[str] = None
    engine_number: Optional[str] = None
    fuel_type: Optional[str] = "DIESEL"
    vehicle_type: Optional[str] = None
    tank_capacity: Optional[float] = 400.0
    expected_mileage_kmpl: Optional[float] = Field(None, ge=0)
    current_odometer_km: Optional[float] = Field(None, ge=0)
    ownership_type: Optional[Literal["OWNED", "ATTACHED"]] = "OWNED"
    insurance_expiry: Optional[date] = None
    fitness_expiry: Optional[date] = None
    puc_expiry: Optional[date] = None
    permit_expiry: Optional[date] = None
    rc_staged_upload_id: Optional[str] = None
    staged_upload_id: Optional[str] = None
    vehicle_class: Optional[str] = None
    payload_capacity_tonnes: Optional[float] = None
    gross_vehicle_weight_tonnes: Optional[float] = None
    supported_cargo_categories: Optional[list[str]] = None
    body_type: Optional[str] = None
    temperature_controlled: Optional[bool] = False
    hazardous_certified: Optional[bool] = False

    @field_validator("ownership_type", mode="before")
    @classmethod
    def _normalize_ownership_type(cls, v):
        if v is None or str(v).strip() == "":
            return "OWNED"
        up = str(v).strip().upper()
        if up in ("ATTACHED", "MARKET", "ATTACHED / MARKET"):
            return "ATTACHED"
        if up == "OWNED":
            return "OWNED"
        raise ValueError("ownership_type must be 'OWNED' or 'ATTACHED'")


class VehicleRegistered(BaseModel):
    registration_number: str
    vin: Optional[str] = None
    make: str
    model: Optional[str] = None


class VehicleUpdated(BaseModel):
    license_plate: Optional[str] = None
    make: Optional[str] = None
    model: Optional[str] = None
    year: Optional[int] = None
    chassis_number: Optional[str] = None
    engine_number: Optional[str] = None
    fuel_type: Optional[str] = None
    vehicle_type: Optional[str] = None
    tank_capacity: Optional[float] = None
    expected_mileage_kmpl: Optional[float] = Field(None, ge=0)
    current_odometer_km: Optional[float] = Field(None, ge=0)
    ownership_type: Optional[Literal["OWNED", "ATTACHED"]] = None
    ownership_info: Optional[str] = None
    insurance_expiry: Optional[date] = None
    fitness_expiry: Optional[date] = None
    puc_expiry: Optional[date] = None
    permit_expiry: Optional[date] = None
    rc_staged_upload_id: Optional[str] = None
    staged_upload_id: Optional[str] = None
    driver_id: Optional[int] = None
    status: Optional[VehicleStatus] = None
    vehicle_class: Optional[str] = None
    payload_capacity_tonnes: Optional[float] = None
    gross_vehicle_weight_tonnes: Optional[float] = None
    supported_cargo_categories: Optional[list[str]] = None
    body_type: Optional[str] = None
    temperature_controlled: Optional[bool] = None
    hazardous_certified: Optional[bool] = None

    @field_validator("ownership_type", mode="before")
    @classmethod
    def _normalize_update_ownership_type(cls, v):
        if v is None or str(v).strip() == "":
            return None
        up = str(v).strip().upper()
        if up in ("ATTACHED", "MARKET", "ATTACHED / MARKET"):
            return "ATTACHED"
        if up == "OWNED":
            return "OWNED"
        raise ValueError("ownership_type must be 'OWNED' or 'ATTACHED'")


class VehicleStatusChanged(BaseModel):
    status: VehicleStatus


class BulkVehicleImportRequest(BaseModel):
    vehicles: list[VehicleCreate] = Field(..., min_length=1, max_length=250)


class BulkVehicleImportResponse(BaseModel):
    imported_count: int
    vehicles: list[VehicleResponse]
