"""
FleetGuard — Vehicle Domain Schemas
Defines value objects for vehicle operations and read-models for API responses.
"""

from typing import Optional, Union, List
from datetime import datetime, date
from pydantic import BaseModel, Field, field_serializer
from models.vehicle_domain import VehicleStatus


# ===========================================================================
# Read Models
# ===========================================================================

class VehicleResponse(BaseModel):
    id: int
    registration_number: str
    vin: Optional[str] = None
    engine_number: Optional[str] = None
    make: Optional[str] = "Unknown"
    model: Optional[str] = None
    year: Optional[int] = None
    tank_capacity: Optional[float] = 400.0
    fuel_type: Optional[str] = "DIESEL"
    current_odometer: Optional[float] = 0.0
    status: VehicleStatus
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
    engine_number: Optional[str] = None
    tank_capacity: Optional[float] = 400.0
    vehicle_class: Optional[str] = None
    payload_capacity_tonnes: Optional[float] = None
    gross_vehicle_weight_tonnes: Optional[float] = None
    supported_cargo_categories: Optional[list[str]] = None
    body_type: Optional[str] = None
    temperature_controlled: Optional[bool] = False
    hazardous_certified: Optional[bool] = False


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
    tank_capacity: Optional[float] = None
    ownership_info: Optional[str] = None
    driver_id: Optional[int] = None
    status: Optional[VehicleStatus] = None
    vehicle_class: Optional[str] = None
    payload_capacity_tonnes: Optional[float] = None
    gross_vehicle_weight_tonnes: Optional[float] = None
    supported_cargo_categories: Optional[list[str]] = None
    body_type: Optional[str] = None
    temperature_controlled: Optional[bool] = None
    hazardous_certified: Optional[bool] = None


class VehicleStatusChanged(BaseModel):
    status: VehicleStatus


class BulkVehicleImportRequest(BaseModel):
    vehicles: list[VehicleCreate] = Field(..., min_length=1, max_length=250)


class BulkVehicleImportResponse(BaseModel):
    imported_count: int
    vehicles: list[VehicleResponse]
