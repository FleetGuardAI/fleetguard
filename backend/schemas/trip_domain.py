"""
FleetGuard — Trip Domain Pydantic Schemas
Defines value objects for trip operations and read-models for API responses.
"""

from typing import Optional, List
from pydantic import BaseModel, Field
from datetime import datetime
from models.trip_domain import TripStatus


class TripWaypoint(BaseModel):
    name: str
    lat: Optional[float] = None
    lng: Optional[float] = None
    stop_type: Optional[str] = "STOP"  # STOP, PICKUP, DROPOFF, FUEL, WEIGHBRIDGE
    notes: Optional[str] = None


# ===========================================================================
# Read Models
# ===========================================================================

class TripResponse(BaseModel):
    id: int
    trip_id: str
    lr_number: Optional[str] = None
    status: TripStatus
    
    # --- Locations ---
    origin_location: Optional[str] = None
    origin_lat: Optional[float] = None
    origin_lng: Optional[float] = None
    origin_place_id: Optional[str] = None
    origin_address: Optional[str] = None
    
    destination_location: Optional[str] = None
    destination_lat: Optional[float] = None
    destination_lng: Optional[float] = None
    destination_place_id: Optional[str] = None
    destination_address: Optional[str] = None

    # --- Routing ---
    route_distance_km: Optional[float] = None
    route_duration_hours: Optional[float] = None
    route_toll_estimate: Optional[float] = None
    route_provider: Optional[str] = None
    route_polyline: Optional[str] = None
    waypoints: Optional[List[TripWaypoint]] = None

    # --- Distance ---
    planned_distance: Optional[float] = None
    actual_distance: Optional[float] = None
    progress_pct: Optional[float] = None

    # --- Live Telemetry Position ---
    current_lat: Optional[float] = None
    current_lng: Optional[float] = None

    # --- Timing ---
    planned_start_time: Optional[datetime] = None
    actual_start_time: Optional[datetime] = None
    planned_end_time: Optional[datetime] = None
    actual_end_time: Optional[datetime] = None
    estimated_arrival_time: Optional[datetime] = None
    eta_stale: bool = False

    # --- Assignments ---
    vehicle_id: Optional[int] = None
    driver_id: Optional[int] = None
    truck_plate: Optional[str] = None
    driver_name: Optional[str] = None

    # --- Financial ---
    revenue: Optional[float] = None
    planned_cost: Optional[float] = None
    planned_fuel_liters: Optional[float] = None
    actual_fuel_liters: Optional[float] = None
    cargo_weight: Optional[float] = None
    cargo_category: Optional[str] = "GENERAL"
    required_vehicle_class: Optional[str] = None
    required_driver_qualification: Optional[str] = None
    cargo_temperature_required: Optional[bool] = False
    # --- Customer / Booking ---
    customer_name: Optional[str] = None
    customer_phone: Optional[str] = None
    customer_contact_person: Optional[str] = None
    instructions: Optional[str] = None
    
    # --- Receiver Information ---
    receiver_name: Optional[str] = None
    receiver_phone: Optional[str] = None
    receiver_company: Optional[str] = None
    receiver_address: Optional[str] = None
    receiver_city: Optional[str] = None
    receiver_state: Optional[str] = None
    receiver_pincode: Optional[str] = None
    receiver_notes: Optional[str] = None
    
    # --- Intelligence Summary ---
    expected_cost: Optional[float] = None
    expected_profit: Optional[float] = None
    expected_margin: Optional[float] = None
    recommendation_decision: Optional[str] = None
    risk_level: Optional[str] = None

    # --- Public Consignee Tracking Share ---
    tracking_share_token: Optional[str] = None
    tracking_share_expires_at: Optional[datetime] = None

    origin_type: Optional[str] = None
    origin_id: Optional[str] = None

    model_config = {
        "from_attributes": True
    }


# ===========================================================================
# Write Models / Commands
# ===========================================================================

class TripCreate(BaseModel):
    origin_location: str
    destination_location: str
    
    # Optional routing and precise location
    origin_lat: Optional[float] = None
    origin_lng: Optional[float] = None
    origin_place_id: Optional[str] = None
    origin_address: Optional[str] = None
    
    destination_lat: Optional[float] = None
    destination_lng: Optional[float] = None
    destination_place_id: Optional[str] = None
    destination_address: Optional[str] = None
    
    route_distance_km: Optional[float] = None
    route_duration_hours: Optional[float] = None
    route_toll_estimate: Optional[float] = None
    route_provider: Optional[str] = None
    route_polyline: Optional[str] = None
    waypoints: Optional[List[TripWaypoint]] = None
    
    # Assignments (now optional at creation)
    vehicle_id: Optional[int] = None
    driver_id: Optional[int] = None
    
    planned_distance: Optional[float] = None
    planned_start_time: Optional[datetime] = None
    planned_end_time: Optional[datetime] = None
    # --- Intelligence / Financial Inputs ---
    revenue: Optional[float] = None
    planned_cost: Optional[float] = None
    planned_fuel_liters: Optional[float] = None
    actual_fuel_liters: Optional[float] = None
    cargo_weight: Optional[float] = None
    cargo_category: Optional[str] = "GENERAL"
    required_vehicle_class: Optional[str] = None
    required_driver_qualification: Optional[str] = None
    cargo_temperature_required: Optional[bool] = False
    # --- Customer / Booking ---
    customer_name: Optional[str] = None
    customer_phone: Optional[str] = None
    customer_contact_person: Optional[str] = None
    instructions: Optional[str] = None

    # --- Receiver Information ---
    receiver_name: Optional[str] = None
    receiver_phone: Optional[str] = None
    receiver_company: Optional[str] = None
    receiver_address: Optional[str] = None
    receiver_city: Optional[str] = None
    receiver_state: Optional[str] = None
    receiver_pincode: Optional[str] = None
    receiver_notes: Optional[str] = None

class TripUpdated(BaseModel):
    status: Optional[TripStatus] = None
    vehicle_id: Optional[int] = None
    driver_id: Optional[int] = None
    cargo_weight: Optional[float] = None
    cargo_category: Optional[str] = None
    required_vehicle_class: Optional[str] = None
    required_driver_qualification: Optional[str] = None
    cargo_temperature_required: Optional[bool] = None
    waypoints: Optional[List[TripWaypoint]] = None
    origin_location: Optional[str] = None
    origin_lat: Optional[float] = None
    origin_lng: Optional[float] = None
    origin_place_id: Optional[str] = None
    origin_address: Optional[str] = None
    destination_location: Optional[str] = None
    destination_lat: Optional[float] = None
    destination_lng: Optional[float] = None
    destination_place_id: Optional[str] = None
    destination_address: Optional[str] = None
    route_distance_km: Optional[float] = None
    route_duration_hours: Optional[float] = None
    route_toll_estimate: Optional[float] = None
    route_provider: Optional[str] = None
    route_polyline: Optional[str] = None
    planned_distance: Optional[float] = None

class TripCreated(BaseModel):
    trip_id: str
    origin_location: Optional[str] = None
    origin_lat: Optional[float] = None
    origin_lng: Optional[float] = None
    origin_place_id: Optional[str] = None
    origin_address: Optional[str] = None
    destination_location: Optional[str] = None
    destination_lat: Optional[float] = None
    destination_lng: Optional[float] = None
    destination_place_id: Optional[str] = None
    destination_address: Optional[str] = None
    route_distance_km: Optional[float] = None
    route_duration_hours: Optional[float] = None
    route_toll_estimate: Optional[float] = None
    route_provider: Optional[str] = None
    route_polyline: Optional[str] = None
    waypoints: Optional[List[TripWaypoint]] = None
    planned_distance: Optional[float] = None
    planned_start_time: Optional[datetime] = None
    planned_end_time: Optional[datetime] = None
    vehicle_id: Optional[int] = None
    driver_id: Optional[int] = None


class TripStarted(BaseModel):
    actual_start_time: Optional[datetime] = None


class TripPaused(BaseModel):
    pass


class TripResumed(BaseModel):
    pass


class TripCompleted(BaseModel):
    actual_end_time: Optional[datetime] = None
    actual_distance: Optional[float] = None


class TripCancelled(BaseModel):
    pass


class TripDriverAssigned(BaseModel):
    driver_id: int


class TripVehicleAssigned(BaseModel):
    vehicle_id: int
