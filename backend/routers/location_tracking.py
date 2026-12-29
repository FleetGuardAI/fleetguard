"""
FleetGuard — Location Tracking & GPS Historical Playback API Router

Provides production-ready, company-scoped endpoints for:
- Driver location ingestion & live telemetry broadcast
- Driver list enriched with vehicle assignment, trip count & GPS freshness
- Driver trip history with GPS point counts & date filtering
- High-precision chronological historical GPS points with gaps & stops
- Deterministic operational analytics (distance, speeds, durations, gaps)
- Trip-specific route retrieval (by ID or business identifier)
"""

import logging
import hashlib
from datetime import datetime, timezone, timedelta
from typing import List, Optional, Dict, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import select, func, desc, or_, and_, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import noload
from routers.driver_mobile import get_current_driver

from database import get_db
from models.driver_domain import Driver, DutyStatus
from models.location_tracking import DriverLocation, LocationSource, VehicleCurrentLocation
from models.trip_domain import Trip, TripStatus
from models.vehicle_domain import Vehicle
from models.user import User, UserRole
from services.auth_service import require_any_permission
from services.subscription_service import require_feature
from utils.geo_analytics import (
    haversine_distance_meters,
    detect_gaps_and_stops,
    compute_bounding_box,
    downsample_gps_points,
    calculate_comprehensive_analytics,
)

logger = logging.getLogger("fleetguard.tracking")

router = APIRouter(tags=["Location Tracking"])

_require_tracking_view = require_any_permission(
    "gps_tracking.view", "gps_tracking.history", "gps_tracking.export"
)
_require_tracking_history = require_any_permission(
    "gps_tracking.history", "gps_tracking.view", "gps_tracking.export"
)
_require_gps_feature = require_feature("gps_tracking")
_require_route_history_feature = require_feature("route_history")


# ==========================================================================
# Pydantic Schemas
# ==========================================================================

class LocationPoint(BaseModel):
    latitude: float = Field(..., ge=-90.0, le=90.0, description="Latitude between -90 and 90 degrees")
    longitude: float = Field(..., ge=-180.0, le=180.0, description="Longitude between -180 and 180 degrees")
    speed: Optional[float] = Field(None, ge=0.0, le=300.0, description="Speed (non-negative)")
    heading: Optional[float] = Field(None, ge=0.0, le=360.0, description="Heading in degrees between 0 and 360")
    accuracy: Optional[float] = Field(None, ge=0.0, description="Accuracy in meters (non-negative)")
    timestamp: str
    battery_percent: Optional[int] = Field(None, ge=0, le=100)
    activity_state: Optional[str] = None
    altitude: Optional[float] = None
    device_id: Optional[str] = Field(None, max_length=100)
    sequence_number: Optional[int] = Field(None, ge=0)
    event_id: Optional[str] = Field(None, max_length=100)
    trip_id: Optional[str] = Field(None, max_length=255)
    vehicle_id: Optional[int] = Field(None, ge=1)


class LocationBatchRequest(BaseModel):
    driver_id: Optional[int] = None
    trip_id: Optional[str] = Field(None, max_length=255)
    vehicle_id: Optional[int] = Field(None, ge=1)
    locations: List[LocationPoint]


class LocationResponse(BaseModel):
    id: int
    driver_id: int
    latitude: float
    longitude: float
    speed: Optional[float] = None
    speed_kmh: Optional[float] = None
    heading: Optional[float] = None
    accuracy: Optional[float] = None
    timestamp: datetime
    received_at: datetime = Field(validation_alias="created_at")
    battery_percent: Optional[int] = None
    activity_state: Optional[str] = None
    source: str = "PHONE_GPS"
    trip_id: Optional[str] = None
    vehicle_id: Optional[int] = None
    device_id: Optional[str] = None
    altitude: Optional[float] = None
    sequence_number: Optional[int] = None

    model_config = ConfigDict(from_attributes=True)


class LiveDriverLocation(BaseModel):
    driver_id: Optional[int] = None
    driver_name: str = ""
    latitude: Optional[float] = Field(None, ge=-90.0, le=90.0)
    longitude: Optional[float] = Field(None, ge=-180.0, le=180.0)
    speed: Optional[float] = None
    speed_kmh: Optional[float] = None
    heading: Optional[float] = None
    battery_percent: Optional[int] = None
    duty_status: Optional[str] = None
    last_updated: Optional[datetime] = None
    vehicle_id: Optional[int] = None
    vehicle_registration: Optional[str] = None
    trip_id: Optional[str] = None
    source: Optional[str] = None
    freshness_status: Optional[str] = None


def classify_ping_freshness(
    ts: Optional[datetime],
    now_utc: Optional[datetime] = None,
) -> tuple[str, Optional[datetime]]:
    """
    Unified freshness standard:
      <= 15m -> LIVE
      > 15m and <= 24h -> STALE
      > 24h or None or future (> now + 2m) -> OFFLINE (future timestamps rejected)
    """
    if ts is None:
        return "OFFLINE", None
    ref_now = now_utc or datetime.now(timezone.utc)
    u = ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts.astimezone(timezone.utc)
    if u > ref_now + timedelta(minutes=2):
        return "OFFLINE", None
    age_sec = (ref_now - u).total_seconds()
    if age_sec <= 15 * 60:
        return "LIVE", u
    if age_sec <= 24 * 3600:
        return "STALE", u
    return "OFFLINE", u


def _is_valid_live_coord(lat: Optional[float], lng: Optional[float]) -> bool:
    if lat is None or lng is None:
        return False
    return (
        -90.0 <= lat <= 90.0
        and -180.0 <= lng <= 180.0
        and not (abs(lat) < 1e-6 and abs(lng) < 1e-6)
    )


class DriverLatestTrip(BaseModel):
    id: int
    trip_id: str
    status: str
    origin_location: Optional[str] = None
    destination_location: Optional[str] = None
    actual_start_time: Optional[datetime] = None
    actual_end_time: Optional[datetime] = None


class DriverSummaryResponse(BaseModel):
    id: int
    name: str
    phone_number: str
    avatar_url: Optional[str] = None
    employee_id: Optional[str] = None
    status: str
    duty_status: Optional[str] = None
    last_known_lat: Optional[float] = None
    last_known_lng: Optional[float] = None
    last_location_at: Optional[datetime] = None
    vehicle_id: Optional[int] = None
    vehicle_registration: Optional[str] = None
    vehicle_make: Optional[str] = None
    vehicle_model: Optional[str] = None
    total_trips: int = 0
    latest_trip: Optional[DriverLatestTrip] = None
    gps_point_count: int = 0


class DriverTripSummary(BaseModel):
    id: int
    trip_id: str
    status: str
    origin_location: Optional[str] = None
    destination_location: Optional[str] = None
    planned_start_time: Optional[datetime] = None
    actual_start_time: Optional[datetime] = None
    planned_end_time: Optional[datetime] = None
    actual_end_time: Optional[datetime] = None
    route_distance_km: Optional[float] = None
    actual_distance: Optional[float] = None
    vehicle_id: Optional[int] = None
    vehicle_registration: Optional[str] = None
    gps_point_count: int = 0
    has_gps_data: bool = False


class DetailedLocationPoint(BaseModel):
    id: int
    driver_id: int
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    speed_mps: Optional[float] = None
    speed_kmh: Optional[float] = None
    heading: Optional[float] = None
    accuracy: Optional[float] = None
    timestamp: datetime
    server_receipt_timestamp: datetime
    battery_percent: Optional[int] = None
    activity_state: Optional[str] = None
    source: str
    trip_id: Optional[str] = None
    vehicle_id: Optional[int] = None
    device_id: Optional[str] = None
    altitude: Optional[float] = None
    sequence_number: Optional[int] = None


class PaginatedLocationResponse(BaseModel):
    driver_id: int
    driver_name: str
    time_range: Dict[str, Optional[str]]
    trip_id: Optional[str] = None
    total_points: int
    returned_points: int
    page: int
    page_size: int
    total_pages: int
    has_more: bool
    is_downsampled: bool
    bounds: Optional[List[float]] = None
    points: List[DetailedLocationPoint]
    gaps: List[Dict[str, Any]]
    stops: List[Dict[str, Any]]


class DriverTrackingAnalytics(BaseModel):
    driver_id: int
    driver_name: str
    time_range: Dict[str, Optional[str]]
    trip_id: Optional[str] = None
    total_trips: int
    total_recorded_distance_km: Optional[float] = None
    total_duration_seconds: Optional[float] = None
    moving_duration_seconds: Optional[float] = None
    stationary_duration_seconds: Optional[float] = None
    average_speed_kmh: Optional[float] = None
    max_speed_kmh: Optional[float] = None
    valid_speed_samples: int = 0
    gps_coverage_pct: Optional[float] = None
    gps_gap_count: int = 0
    total_points_analyzed: int = 0
    first_recorded_point: Optional[Dict[str, Any]] = None
    last_recorded_point: Optional[Dict[str, Any]] = None
    last_known_location: Optional[Dict[str, Any]] = None


def _location_event_fingerprint(driver_id: int, point: LocationPoint, timestamp: datetime) -> str:
    identity = point.event_id or "|".join(
        (
            timestamp.isoformat(),
            format(point.latitude, ".7f"),
            format(point.longitude, ".7f"),
        )
    )
    return hashlib.sha256(f"{driver_id}|{identity}".encode("utf-8")).hexdigest()


# ==========================================================================
# Driver App Telemetry Ingestion
# ==========================================================================

@router.post("/api/v1/driver-app/location/batch", status_code=201)
@router.post("/v1/driver-app/location/batch", status_code=201, include_in_schema=False)
@router.post("/driver-app/location/batch", status_code=201, include_in_schema=False)
async def batch_upload_locations(
    payload: LocationBatchRequest,
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
):
    """
    Batch upload GPS locations from driver's phone.
    Accepts queued offline locations for sync.
    Associates with active IN_PROGRESS / PAUSED / DELAYED / ON_HOLD trips or validated hints.
    """
    if driver is None:
        raise HTTPException(404, "Driver not found")

    _ACTIVE_MATCH_STATUSES = [
        TripStatus.IN_PROGRESS,
        TripStatus.PAUSED,
        TripStatus.DELAYED,
        TripStatus.ON_HOLD,
    ]
    _MATCHABLE_STATUSES = [*_ACTIVE_MATCH_STATUSES, TripStatus.COMPLETED]
    _TRIP_MATCH_GRACE = timedelta(minutes=15)

    # Check for active trip and assigned vehicle scoped by company_id
    active_trip_res = await db.execute(
        select(Trip.trip_id, Trip.vehicle_id).where(
            Trip.driver_id == driver.id,
            Trip.company_id == driver.company_id,
            Trip.status == TripStatus.IN_PROGRESS,
        )
        .order_by(Trip.actual_start_time.desc().nullslast(), Trip.id.desc())
        .limit(2)
    )
    active_trip_rows = active_trip_res.all()
    has_ambiguous_active_trips = len(active_trip_rows) > 1
    if has_ambiguous_active_trips:
        logger.error("Multiple in-progress trips found for driver #%s", driver.id)
        current_trip_id = None
    else:
        active_trip_row = active_trip_rows[0] if active_trip_rows else None
        current_trip_id = active_trip_row[0] if active_trip_row else None

    assigned_veh_res = await db.execute(
        select(Vehicle).where(
            Vehicle.assigned_driver_id == driver.id,
            Vehicle.company_id == driver.company_id,
        ).limit(1)
    )
    assigned_vehicle = assigned_veh_res.scalar_one_or_none()
    assigned_vehicle_id = assigned_vehicle.id if assigned_vehicle else None
    vehicle_reg_by_id: Dict[int, str] = (
        {assigned_vehicle.id: assigned_vehicle.registration_number}
        if assigned_vehicle
        else {}
    )

    now = datetime.now(tz=timezone.utc)
    parsed_points = []
    dropped_count = 0
    for loc in payload.locations:
        try:
            ts = datetime.fromisoformat(loc.timestamp.replace("Z", "+00:00"))
        except (TypeError, ValueError):
            logger.warning("Skipping malformed GPS timestamp from driver #%s", driver.id)
            dropped_count += 1
            continue
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        else:
            ts = ts.astimezone(timezone.utc)

        if ts > now + timedelta(minutes=5):
            logger.warning("Skipping future GPS timestamp from driver #%s", driver.id)
            dropped_count += 1
            continue
        if ts < now - timedelta(days=7):
            logger.warning("Skipping stale GPS timestamp from driver #%s", driver.id)
            dropped_count += 1
            continue
        parsed_points.append((loc, ts, _location_event_fingerprint(driver.id, loc, ts)))

    if not parsed_points:
        return {
            "message": "0 locations recorded",
            "locations_added": 0,
            "duplicates": 0,
            "dropped_count": dropped_count,
            "rejected_count": dropped_count,
            "deviation": None,
        }

    first_sample_time = min(ts for _, ts, _ in parsed_points)
    last_sample_time = max(ts for _, ts, _ in parsed_points)

    # Collect explicit trip_id / vehicle_id hints to validate against driver + company ownership
    hinted_trip_strs: set[str] = set()
    hinted_trip_numeric_ids: set[int] = set()
    for candidate_tid in [payload.trip_id, *(loc.trip_id for loc, _, _ in parsed_points)]:
        if candidate_tid and str(candidate_tid).strip():
            tid_clean = str(candidate_tid).strip()
            hinted_trip_strs.add(tid_clean)
            if tid_clean.isdigit():
                hinted_trip_numeric_ids.add(int(tid_clean))

    trip_filter = and_(
        Trip.driver_id == driver.id,
        Trip.company_id == driver.company_id,
        Trip.status.in_(_MATCHABLE_STATUSES),
        or_(
            Trip.actual_end_time.is_(None),
            Trip.actual_end_time >= first_sample_time - _TRIP_MATCH_GRACE,
        ),
        func.coalesce(Trip.actual_start_time, Trip.planned_start_time) <= last_sample_time + _TRIP_MATCH_GRACE,
    )
    if hinted_trip_strs or hinted_trip_numeric_ids:
        hint_clauses = []
        if hinted_trip_strs:
            hint_clauses.append(Trip.trip_id.in_(hinted_trip_strs))
        if hinted_trip_numeric_ids:
            hint_clauses.append(Trip.id.in_(hinted_trip_numeric_ids))
        trip_filter = or_(
            trip_filter,
            and_(
                Trip.driver_id == driver.id,
                Trip.company_id == driver.company_id,
                Trip.status != TripStatus.CANCELLED,
                or_(*hint_clauses),
            ),
        )

    trip_result = await db.execute(
        select(Trip)
        .where(trip_filter)
        .order_by(Trip.actual_start_time.desc().nullslast(), Trip.id.desc())
    )
    trips = list(trip_result.scalars().all())
    trip_by_ref: Dict[str, Trip] = {}
    for t in trips:
        trip_by_ref[t.trip_id] = t
        trip_by_ref[str(t.id)] = t

    hinted_vehicle_ids = {
        int(vid)
        for vid in [payload.vehicle_id, *(loc.vehicle_id for loc, _, _ in parsed_points)]
        if vid is not None
    }
    valid_driver_vehicle_ids: set[int] = set(vehicle_reg_by_id.keys())
    for t in trips:
        if t.vehicle_id:
            valid_driver_vehicle_ids.add(int(t.vehicle_id))

    if hinted_vehicle_ids:
        hinted_vehs = (
            await db.execute(
                select(Vehicle).where(
                    Vehicle.id.in_(hinted_vehicle_ids),
                    Vehicle.company_id == driver.company_id,
                )
            )
        ).scalars().all()
        for hv in hinted_vehs:
            vehicle_reg_by_id[hv.id] = hv.registration_number
            if hv.assigned_driver_id == driver.id or hv.id in valid_driver_vehicle_ids:
                valid_driver_vehicle_ids.add(hv.id)

    missing_trip_vids = {
        int(t.vehicle_id)
        for t in trips
        if t.vehicle_id is not None and int(t.vehicle_id) not in vehicle_reg_by_id
    }
    if missing_trip_vids:
        extra_vehs = (
            await db.execute(
                select(Vehicle).where(
                    Vehicle.id.in_(missing_trip_vids),
                    Vehicle.company_id == driver.company_id,
                )
            )
        ).scalars().all()
        for ev in extra_vehs:
            vehicle_reg_by_id[ev.id] = ev.registration_number

    records = []
    seen_fingerprints = set()
    in_batch_duplicates = 0
    for loc, ts, fingerprint in parsed_points:
        if fingerprint in seen_fingerprints:
            in_batch_duplicates += 1
            continue
        seen_fingerprints.add(fingerprint)

        explicit_tid = (loc.trip_id or payload.trip_id or "").strip() or None
        explicit_trip = trip_by_ref.get(explicit_tid) if explicit_tid else None

        matching_trips = []
        for candidate in trips:
            trip_start = candidate.actual_start_time or candidate.planned_start_time
            trip_end = candidate.actual_end_time
            if trip_end is None and candidate.status in _ACTIVE_MATCH_STATUSES:
                trip_end = now
            elif trip_end is None:
                trip_end = candidate.planned_end_time

            if trip_start is None:
                continue
            if trip_start.tzinfo is None:
                trip_start = trip_start.replace(tzinfo=timezone.utc)
            if trip_end is not None and trip_end.tzinfo is None:
                trip_end = trip_end.replace(tzinfo=timezone.utc)
            if (trip_start - _TRIP_MATCH_GRACE) <= ts and (
                trip_end is None or ts <= (trip_end + _TRIP_MATCH_GRACE)
            ):
                matching_trips.append(candidate)

        if explicit_trip is not None:
            trip = explicit_trip
        elif len(matching_trips) == 1:
            trip = matching_trips[0]
        else:
            trip = None
            if len(matching_trips) > 1:
                logger.warning("Ambiguous trip association for GPS sample from driver #%s", driver.id)

        raw_veh_hint = loc.vehicle_id if loc.vehicle_id is not None else payload.vehicle_id
        validated_veh_hint = (
            int(raw_veh_hint)
            if raw_veh_hint is not None and int(raw_veh_hint) in valid_driver_vehicle_ids
            else None
        )

        resolved_vehicle_id = (
            trip.vehicle_id
            if trip and trip.vehicle_id
            else (
                validated_veh_hint
                or (
                    next((t.vehicle_id for t in matching_trips if t.vehicle_id), None)
                    if matching_trips
                    else None
                )
                or assigned_vehicle_id
            )
        )

        records.append({
            "driver_id": driver.id,
            "company_id": driver.company_id,
            "vehicle_id": resolved_vehicle_id,
            "device_id": loc.device_id,
            "latitude": loc.latitude,
            "longitude": loc.longitude,
            "speed": loc.speed,
            "heading": loc.heading,
            "accuracy": loc.accuracy,
            "altitude": loc.altitude,
            "sequence_number": loc.sequence_number,
            "timestamp": ts,
            "battery_percent": loc.battery_percent,
            "activity_state": loc.activity_state,
            "source": LocationSource.PHONE_GPS,
            "trip_id": trip.trip_id if trip else None,
            "event_fingerprint": fingerprint,
        })

    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        insert_statement = postgresql_insert(DriverLocation)
    elif dialect == "sqlite":
        insert_statement = sqlite_insert(DriverLocation)
    else:
        raise HTTPException(500, "Location ingestion is unsupported for this database")

    insert_result = await db.execute(
        insert_statement.values(records).on_conflict_do_nothing(index_elements=["event_fingerprint"])
    )
    locations_added = int(insert_result.rowcount or 0)
    duplicates = (len(records) - locations_added) + in_batch_duplicates

    latest_location = None
    if locations_added:
        saved_result = await db.execute(
            select(DriverLocation)
            .where(
                DriverLocation.company_id == driver.company_id,
                DriverLocation.driver_id == driver.id,
                DriverLocation.event_fingerprint.in_([record["event_fingerprint"] for record in records]),
            )
            .order_by(DriverLocation.timestamp.desc(), DriverLocation.id.desc())
        )
        persisted_points = list(saved_result.scalars().all())
        latest_location = persisted_points[0] if persisted_points else None

    should_broadcast = False
    if latest_location is not None:
        latest_ts = latest_location.timestamp
        if latest_ts.tzinfo is None:
            latest_ts = latest_ts.replace(tzinfo=timezone.utc)

        driver_update = await db.execute(
            update(Driver)
            .where(
                Driver.id == driver.id,
                Driver.company_id == driver.company_id,
                or_(
                    Driver.last_location_at.is_(None),
                    Driver.last_location_at < latest_ts,
                ),
            )
            .values(
                last_known_lat=latest_location.latitude,
                last_known_lng=latest_location.longitude,
                last_location_at=latest_ts,
            )
            .execution_options(synchronize_session=False)
        )
        should_broadcast = bool(driver_update.rowcount)
        if should_broadcast:
            await db.refresh(
                driver,
                attribute_names=["last_known_lat", "last_known_lng", "last_location_at"],
            )

            current_vehicle_id = latest_location.vehicle_id
            if current_vehicle_id:
                current_location_values = {
                    "vehicle_id": current_vehicle_id,
                    "source": LocationSource.PHONE_GPS,
                    "latitude": latest_location.latitude,
                    "longitude": latest_location.longitude,
                    "speed": latest_location.speed,
                    "heading": latest_location.heading,
                    "accuracy": latest_location.accuracy,
                    "last_timestamp": latest_ts,
                    "last_received_at": now,
                    "driver_id": driver.id,
                }
                current_location_insert = (
                    postgresql_insert(VehicleCurrentLocation)
                    if dialect == "postgresql"
                    else sqlite_insert(VehicleCurrentLocation)
                )
                excluded = current_location_insert.excluded
                await db.execute(
                    current_location_insert.values(current_location_values).on_conflict_do_update(
                        index_elements=["vehicle_id", "source"],
                        set_={
                            "latitude": excluded.latitude,
                            "longitude": excluded.longitude,
                            "speed": excluded.speed,
                            "heading": excluded.heading,
                            "accuracy": excluded.accuracy,
                            "last_timestamp": excluded.last_timestamp,
                            "last_received_at": excluded.last_received_at,
                            "driver_id": excluded.driver_id,
                        },
                        where=VehicleCurrentLocation.last_timestamp < excluded.last_timestamp,
                    )
                )

    await db.commit()

    # Route Deviation Evaluation on latest position for active trip
    deviation_info = None
    if should_broadcast and latest_location and latest_location.trip_id == current_trip_id:
        try:
            from services.deviation_service import RouteDeviationService
            dev_service = RouteDeviationService(db)
            deviation_info = await dev_service.evaluate_position(
                driver_id=driver.id,
                company_id=driver.company_id,
                latitude=latest_location.latitude,
                longitude=latest_location.longitude,
                accuracy=latest_location.accuracy,
                speed=latest_location.speed,
                timestamp=latest_location.timestamp,
                trip_id_hint=latest_location.trip_id,
            )
        except Exception as e:
            logger.error(f"Error evaluating route deviation during location batch: {e}")

    if should_broadcast and latest_location:
        from routers.ws_driver import owner_ws_manager
        broadcast_veh_id = latest_location.vehicle_id
        broadcast_veh_reg = (
            vehicle_reg_by_id.get(broadcast_veh_id) if broadcast_veh_id else None
        )
        if broadcast_veh_id and not broadcast_veh_reg:
            veh_row = await db.get(Vehicle, broadcast_veh_id)
            if veh_row and veh_row.company_id == driver.company_id:
                broadcast_veh_reg = veh_row.registration_number
        spd_mps = latest_location.speed
        spd_kmh = round(spd_mps * 3.6, 1) if spd_mps is not None else None
        await owner_ws_manager.broadcast_to_company(driver.company_id, {
            "type": "location_update",
            "driver_id": driver.id,
            "driver_name": driver.name,
            "vehicle_id": broadcast_veh_id,
            "vehicle_registration": broadcast_veh_reg,
            "latitude": latest_location.latitude,
            "longitude": latest_location.longitude,
            "speed": spd_mps,
            "speed_kmh": spd_kmh,
            "heading": latest_location.heading,
            "battery_percent": latest_location.battery_percent,
            "duty_status": driver.duty_status.value if driver.duty_status else None,
            "trip_id": latest_location.trip_id,
            "deviation_status": deviation_info.get("status") if deviation_info else None,
            "last_updated": latest_location.timestamp.isoformat(),
            "received_at": latest_location.created_at.isoformat(),
            "freshness_status": classify_ping_freshness(latest_location.timestamp)[0],
        })

    logger.info(
        "Driver %s: %s locations recorded, %s duplicates, %s dropped, deviation: %s",
        driver.id,
        locations_added,
        duplicates,
        dropped_count,
        deviation_info.get("status") if deviation_info else "N/A",
    )
    return {
        "message": f"{locations_added} locations recorded",
        "locations_added": locations_added,
        "duplicates": duplicates,
        "dropped_count": dropped_count,
        "rejected_count": dropped_count,
        "deviation": deviation_info,
    }


# ==========================================================================
# Fleet Owner Trip History & GPS Tracking Endpoints
# ==========================================================================

@router.get("/api/v1/tracking/drivers", response_model=List[DriverSummaryResponse])
@router.get("/v1/tracking/drivers", response_model=List[DriverSummaryResponse], include_in_schema=False)
@router.get("/api/tracking/drivers", response_model=List[DriverSummaryResponse], include_in_schema=False)
async def list_tracking_drivers(
    search: Optional[str] = Query(None, description="Search by name, phone, employee ID, or vehicle registration"),
    duty_status: Optional[str] = Query(None, description="Filter by duty status: ON_DUTY, OFF_DUTY, ON_BREAK"),
    has_trips: Optional[bool] = Query(None, description="Filter drivers with trip history"),
    sort_by: str = Query("latest_activity", description="Sort by: name, latest_activity, trips_count, gps_points"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_tracking_view),
    _feature: User = Depends(_require_gps_feature),
):
    """
    List all drivers for the authenticated fleet owner's company, enriched with:
    - Assigned vehicle details (registration plate, make, model)
    - Real-time/historical duty status and last GPS timestamp
    - Total completed and active trips count
    - Most recent trip metadata
    - Total recorded GPS points count
    Enforces strict tenant isolation.
    """
    company_id = current_user.company_id

    # Base query for drivers
    query = (
        select(Driver, Vehicle)
        .outerjoin(
            Vehicle,
            and_(
                Vehicle.assigned_driver_id == Driver.id,
                Vehicle.company_id == Driver.company_id,
            ),
        )
        .where(Driver.company_id == company_id)
    )

    if duty_status:
        try:
            ds_enum = DutyStatus(duty_status.upper())
            query = query.where(Driver.duty_status == ds_enum)
        except ValueError:
            pass

    if search:
        search_term = f"%{search.strip()}%"
        query = query.where(
            or_(
                Driver.name.ilike(search_term),
                Driver.phone_number.ilike(search_term),
                Driver.employee_id.ilike(search_term),
                Vehicle.registration_number.ilike(search_term),
            )
        )

    # Fetch drivers and vehicles
    result = await db.execute(query)
    driver_vehicle_rows = result.all()

    if not driver_vehicle_rows:
        return []

    driver_ids = [d.id for d, _ in driver_vehicle_rows]

    # Batch query trip counts per driver
    trip_counts_query = (
        select(Trip.driver_id, func.count(Trip.id).label("trip_count"))
        .where(Trip.company_id == company_id, Trip.driver_id.in_(driver_ids))
        .group_by(Trip.driver_id)
    )
    trip_counts_res = await db.execute(trip_counts_query)
    trip_counts_map = dict(trip_counts_res.all())

    # Batch query GPS point counts per driver
    gps_counts_query = (
        select(DriverLocation.driver_id, func.count(DriverLocation.id).label("gps_count"))
        .where(DriverLocation.company_id == company_id, DriverLocation.driver_id.in_(driver_ids))
        .group_by(DriverLocation.driver_id)
    )
    gps_counts_res = await db.execute(gps_counts_query)
    gps_counts_map = dict(gps_counts_res.all())

    # Batch query most recent trip for each driver
    latest_trips_query = (
        select(Trip)
        .where(Trip.company_id == company_id, Trip.driver_id.in_(driver_ids))
        .order_by(Trip.actual_start_time.desc().nullslast(), Trip.id.desc())
    )
    latest_trips_res = await db.execute(latest_trips_query)
    latest_trips = latest_trips_res.scalars().all()
    latest_trips_map: Dict[int, Trip] = {}
    for t in latest_trips:
        if t.driver_id not in latest_trips_map:
            latest_trips_map[t.driver_id] = t

    active_vehicle_result = await db.execute(
        select(Trip.driver_id, Vehicle)
        .join(Vehicle, and_(Vehicle.id == Trip.vehicle_id, Vehicle.company_id == company_id))
        .where(
            Trip.company_id == company_id,
            Trip.driver_id.in_(driver_ids),
            Trip.status == TripStatus.IN_PROGRESS,
        )
    )
    active_vehicle_rows: Dict[int, List[Vehicle]] = {}
    for driver_id, vehicle in active_vehicle_result.all():
        active_vehicle_rows.setdefault(driver_id, []).append(vehicle)

    active_vehicles = {}
    ambiguous_active_drivers = set()
    for driver_id, vehicles in active_vehicle_rows.items():
        if len(vehicles) == 1:
            active_vehicles[driver_id] = vehicles[0]
        else:
            ambiguous_active_drivers.add(driver_id)
            logger.error("Multiple active trip vehicles found for driver #%s", driver_id)

    # Build response list
    drivers_list: List[DriverSummaryResponse] = []
    for d, v in driver_vehicle_rows:
        t_count = trip_counts_map.get(d.id, 0)
        gps_count = gps_counts_map.get(d.id, 0)

        if has_trips is True and t_count == 0:
            continue
        if has_trips is False and t_count > 0:
            continue

        l_trip = latest_trips_map.get(d.id)
        display_vehicle = (
            None
            if d.id in ambiguous_active_drivers
            else active_vehicles.get(d.id) or v
        )
        latest_trip_obj = None
        if l_trip:
            latest_trip_obj = DriverLatestTrip(
                id=l_trip.id,
                trip_id=l_trip.trip_id,
                status=l_trip.status.value if l_trip.status else "UNKNOWN",
                origin_location=l_trip.origin_location,
                destination_location=l_trip.destination_location,
                actual_start_time=l_trip.actual_start_time,
                actual_end_time=l_trip.actual_end_time,
            )

        resp = DriverSummaryResponse(
            id=d.id,
            name=d.name,
            phone_number=d.phone_number,
            avatar_url=d.avatar_url,
            employee_id=d.employee_id,
            status=d.status.value if d.status else "ACTIVE",
            duty_status=d.duty_status.value if d.duty_status else None,
            last_known_lat=d.last_known_lat,
            last_known_lng=d.last_known_lng,
            last_location_at=d.last_location_at,
            vehicle_id=display_vehicle.id if display_vehicle else None,
            vehicle_registration=display_vehicle.registration_number if display_vehicle else None,
            vehicle_make=display_vehicle.make if display_vehicle else None,
            vehicle_model=display_vehicle.model if display_vehicle else None,
            total_trips=t_count,
            latest_trip=latest_trip_obj,
            gps_point_count=gps_count,
        )
        drivers_list.append(resp)

    # Sort
    if sort_by == "name":
        drivers_list.sort(key=lambda x: x.name.lower())
    elif sort_by == "trips_count":
        drivers_list.sort(key=lambda x: x.total_trips, reverse=True)
    elif sort_by == "gps_points":
        drivers_list.sort(key=lambda x: x.gps_point_count, reverse=True)
    else:  # latest_activity
        # Priority: drivers with recent location or recent trips
        def get_activity_key(item: DriverSummaryResponse):
            loc_time = item.last_location_at or datetime.min.replace(tzinfo=timezone.utc)
            trip_time = (
                item.latest_trip.actual_start_time or datetime.min.replace(tzinfo=timezone.utc)
                if item.latest_trip else datetime.min.replace(tzinfo=timezone.utc)
            )
            return max(loc_time, trip_time)
        drivers_list.sort(key=get_activity_key, reverse=True)

    # Paginate in memory
    return drivers_list[offset: offset + limit]


@router.get("/api/v1/tracking/driver/{driver_id}/trips", response_model=List[DriverTripSummary])
@router.get("/v1/tracking/driver/{driver_id}/trips", response_model=List[DriverTripSummary], include_in_schema=False)
@router.get("/api/tracking/driver/{driver_id}/trips", response_model=List[DriverTripSummary], include_in_schema=False)
async def list_driver_trips(
    driver_id: int,
    start_time: Optional[datetime] = Query(None),
    end_time: Optional[datetime] = Query(None),
    status: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_tracking_history),
    _feature: User = Depends(_require_route_history_feature),
):
    """
    Fetch all trips for a specific driver with GPS point counts and vehicle assignments.
    Enforces tenant isolation: driver must belong to current_user's company.
    """
    driver = await db.get(Driver, driver_id)
    if driver is None or driver.company_id != current_user.company_id:
        raise HTTPException(404, "Driver not found in your fleet")

    query = (
        select(Trip, Vehicle)
        .outerjoin(
            Vehicle,
            and_(Vehicle.id == Trip.vehicle_id, Vehicle.company_id == Trip.company_id),
        )
        .where(
            Trip.driver_id == driver_id,
            Trip.company_id == current_user.company_id,
        )
    )

    if status and status.upper() != "ALL":
        try:
            status_enum = TripStatus(status.upper())
            query = query.where(Trip.status == status_enum)
        except ValueError:
            pass

    if start_time:
        query = query.where(
            or_(
                Trip.actual_start_time >= start_time,
                Trip.planned_start_time >= start_time
            )
        )
    if end_time:
        query = query.where(
            or_(
                Trip.actual_end_time <= end_time,
                Trip.planned_end_time <= end_time,
                Trip.actual_start_time <= end_time
            )
        )

    query = query.order_by(
        Trip.actual_start_time.desc().nullslast(),
        Trip.id.desc()
    ).limit(limit).offset(offset)

    result = await db.execute(query)
    rows = result.all()

    trip_ids = [trip.trip_id for trip, _ in rows if trip.trip_id]
    direct_counts: Dict[str, int] = {}
    if trip_ids:
        direct_res = await db.execute(
            select(DriverLocation.trip_id, func.count(DriverLocation.id))
            .where(
                DriverLocation.company_id == current_user.company_id,
                DriverLocation.driver_id == driver_id,
                DriverLocation.trip_id.in_(trip_ids),
            )
            .group_by(DriverLocation.trip_id)
        )
        direct_counts = {str(tid): int(cnt) for tid, cnt in direct_res.all() if tid is not None}

    null_trip_timestamps: List[datetime] = []
    if rows:
        null_res = await db.execute(
            select(DriverLocation.timestamp).where(
                DriverLocation.company_id == current_user.company_id,
                DriverLocation.driver_id == driver_id,
                DriverLocation.trip_id.is_(None),
            )
        )
        null_trip_timestamps = [
            ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts
            for ts in null_res.scalars().all()
            if ts is not None
        ]

    now_utc = datetime.now(timezone.utc)
    trips_response: List[DriverTripSummary] = []
    for trip, veh in rows:
        point_count = direct_counts.get(trip.trip_id, 0) if trip.trip_id else 0
        t_start = trip.actual_start_time or trip.planned_start_time
        t_end = trip.actual_end_time or now_utc
        if t_start and null_trip_timestamps:
            t_start_utc = t_start.replace(tzinfo=timezone.utc) if t_start.tzinfo is None else t_start
            t_end_utc = t_end.replace(tzinfo=timezone.utc) if t_end.tzinfo is None else t_end
            point_count += sum(1 for ts in null_trip_timestamps if t_start_utc <= ts <= t_end_utc)

        trips_response.append(DriverTripSummary(
            id=trip.id,
            trip_id=trip.trip_id,
            status=trip.status.value if trip.status else "UNKNOWN",
            origin_location=trip.origin_location,
            destination_location=trip.destination_location,
            planned_start_time=trip.planned_start_time,
            actual_start_time=trip.actual_start_time,
            planned_end_time=trip.planned_end_time,
            actual_end_time=trip.actual_end_time,
            route_distance_km=trip.route_distance_km,
            actual_distance=trip.actual_distance,
            vehicle_id=veh.id if veh else trip.vehicle_id,
            vehicle_registration=veh.registration_number if veh else None,
            gps_point_count=point_count,
            has_gps_data=point_count > 0,
        ))

    return trips_response


@router.get("/api/v1/tracking/driver/{driver_id}/locations", response_model=PaginatedLocationResponse)
@router.get("/v1/tracking/driver/{driver_id}/locations", response_model=PaginatedLocationResponse, include_in_schema=False)
@router.get("/api/tracking/driver/{driver_id}/locations", response_model=PaginatedLocationResponse, include_in_schema=False)
async def get_driver_locations_paginated(
    driver_id: int,
    start_time: Optional[datetime] = Query(None, description="Start time (UTC)"),
    end_time: Optional[datetime] = Query(None, description="End time (UTC)"),
    trip_id: Optional[str] = Query(None, description="Trip ID or business identifier"),
    page: int = Query(1, ge=1),
    page_size: int = Query(2000, ge=10, le=5000),
    downsample_max: Optional[int] = Query(None, ge=50, le=2000, description="Max points to return for map rendering"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_tracking_history),
    _feature: User = Depends(_require_route_history_feature),
):
    """
    Retrieve chronological historical GPS points for a selected driver and time window.
    Features:
    - Chronological ascending sort (first point to last point)
    - Automatically bounds start_time and end_time if a trip_id is specified
    - Detects GPS signal gaps and prolonged stationary periods
    - Computes bounding box for immediate map fitting
    - Optional smart route downsampling for optimal rendering of dense datasets
    - Company-scoped tenant boundary protection
    """
    driver = await db.get(Driver, driver_id)
    if driver is None or driver.company_id != current_user.company_id:
        raise HTTPException(404, "Driver not found in your fleet")

    # If trip_id is provided, resolve the trip
    selected_trip = None
    if trip_id:
        # Check by numeric ID or business string
        trip_query = select(Trip).where(Trip.company_id == current_user.company_id)
        if trip_id.isdigit():
            trip_query = trip_query.where(or_(Trip.id == int(trip_id), Trip.trip_id == trip_id))
        else:
            trip_query = trip_query.where(Trip.trip_id == trip_id)

        t_res = await db.execute(trip_query)
        selected_trip = t_res.scalar_one_or_none()
        if not selected_trip:
            raise HTTPException(404, f"Trip {trip_id} not found in your company")
        if selected_trip.driver_id != driver_id:
            raise HTTPException(404, f"Trip {trip_id} is not assigned to this driver")

        if not start_time:
            start_time = selected_trip.actual_start_time or selected_trip.planned_start_time
        if not end_time and selected_trip.actual_end_time:
            end_time = selected_trip.actual_end_time

    # Build SQL filter for driver_locations
    conditions = [
        DriverLocation.driver_id == driver_id,
        DriverLocation.company_id == current_user.company_id,
        DriverLocation.latitude >= -90.0,
        DriverLocation.latitude <= 90.0,
        DriverLocation.longitude >= -180.0,
        DriverLocation.longitude <= 180.0,
    ]

    if selected_trip:
        trip_conditions = [DriverLocation.trip_id == selected_trip.trip_id]
        if start_time:
            time_filter = DriverLocation.timestamp >= start_time
            if end_time:
                time_filter = and_(
                    DriverLocation.trip_id.is_(None),
                    DriverLocation.timestamp >= start_time,
                    DriverLocation.timestamp <= end_time,
                )
            else:
                time_filter = and_(DriverLocation.trip_id.is_(None), time_filter)
            trip_conditions.append(time_filter)
        conditions.append(or_(*trip_conditions))
    else:
        if start_time:
            conditions.append(DriverLocation.timestamp >= start_time)
        if end_time:
            conditions.append(DriverLocation.timestamp <= end_time)

    # Count total matching points in database
    count_stmt = select(func.count(DriverLocation.id)).where(and_(*conditions))
    total_count_res = await db.execute(count_stmt)
    total_points = total_count_res.scalar_one() or 0

    if total_points == 0:
        return PaginatedLocationResponse(
            driver_id=driver.id,
            driver_name=driver.name,
            time_range={
                "start_time": start_time.isoformat() if start_time else None,
                "end_time": end_time.isoformat() if end_time else None,
            },
            trip_id=selected_trip.trip_id if selected_trip else None,
            total_points=0,
            returned_points=0,
            page=page,
            page_size=page_size,
            total_pages=0,
            has_more=False,
            is_downsampled=False,
            bounds=None,
            points=[],
            gaps=[],
            stops=[],
        )

    # Query chronological points with pagination
    offset = (page - 1) * page_size
    query = (
        select(DriverLocation)
        .where(and_(*conditions))
        .order_by(DriverLocation.timestamp.asc(), DriverLocation.id.asc())
        .offset(offset)
        .limit(page_size)
    )
    result = await db.execute(query)
    raw_points = result.scalars().all()

    # Convert to dictionary format for analytics & processing
    processed_dicts = []
    for p in raw_points:
        spd_mps = p.speed
        spd_kmh = round(spd_mps * 3.6, 1) if spd_mps is not None else None
        processed_dicts.append({
            "id": p.id,
            "driver_id": p.driver_id,
            "latitude": p.latitude,
            "longitude": p.longitude,
            "speed": spd_mps,
            "speed_mps": spd_mps,
            "speed_kmh": spd_kmh,
            "heading": p.heading,
            "accuracy": p.accuracy,
            "timestamp": p.timestamp,
            "server_receipt_timestamp": p.created_at,
            "battery_percent": p.battery_percent,
            "activity_state": p.activity_state,
            "source": p.source.value if hasattr(p.source, "value") else str(p.source),
            "trip_id": p.trip_id,
            "vehicle_id": p.vehicle_id,
            "device_id": p.device_id,
            "altitude": p.altitude,
            "sequence_number": p.sequence_number,
        })

    # Detect gaps and stops on the raw chronological slice
    gaps, stops = detect_gaps_and_stops(processed_dicts)
    bounds = compute_bounding_box(processed_dicts)

    is_downsampled = False
    final_points_data = processed_dicts

    if downsample_max and len(processed_dicts) > downsample_max:
        final_points_data = downsample_gps_points(processed_dicts, max_points=downsample_max)
        is_downsampled = True

    detailed_points = [
        DetailedLocationPoint(
            id=d["id"],
            driver_id=d["driver_id"],
            latitude=d["latitude"],
            longitude=d["longitude"],
            speed_mps=d["speed_mps"],
            speed_kmh=d["speed_kmh"],
            heading=d["heading"],
            accuracy=d["accuracy"],
            timestamp=d["timestamp"],
            server_receipt_timestamp=d["server_receipt_timestamp"],
            battery_percent=d["battery_percent"],
            activity_state=d["activity_state"],
            source=d["source"],
            trip_id=d["trip_id"],
            vehicle_id=d["vehicle_id"],
            device_id=d["device_id"],
            altitude=d["altitude"],
            sequence_number=d["sequence_number"],
        )
        for d in final_points_data
    ]

    total_pages = (total_points + page_size - 1) // page_size

    return PaginatedLocationResponse(
        driver_id=driver.id,
        driver_name=driver.name,
        time_range={
            "start_time": start_time.isoformat() if start_time else None,
            "end_time": end_time.isoformat() if end_time else None,
        },
        trip_id=selected_trip.trip_id if selected_trip else None,
        total_points=total_points,
        returned_points=len(detailed_points),
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        has_more=page < total_pages,
        is_downsampled=is_downsampled,
        bounds=bounds,
        points=detailed_points,
        gaps=gaps,
        stops=stops,
    )


@router.get("/api/v1/tracking/driver/{driver_id}/analytics", response_model=DriverTrackingAnalytics)
@router.get("/v1/tracking/driver/{driver_id}/analytics", response_model=DriverTrackingAnalytics, include_in_schema=False)
@router.get("/api/tracking/driver/{driver_id}/analytics", response_model=DriverTrackingAnalytics, include_in_schema=False)
async def get_driver_tracking_analytics(
    driver_id: int,
    start_time: Optional[datetime] = Query(None),
    end_time: Optional[datetime] = Query(None),
    trip_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_tracking_history),
    _feature: User = Depends(_require_route_history_feature),
):
    """
    Compute rigorous operational and geospatial analytics for a driver's GPS track:
    - Total recorded driving distance (haversine sum without telemetry jumps)
    - Total duration, moving time vs stationary time
    - Average and maximum recorded speeds
    - Data coverage percentage and GPS signal gaps count
    - First and last recorded position
    """
    driver = await db.get(Driver, driver_id)
    if driver is None or driver.company_id != current_user.company_id:
        raise HTTPException(404, "Driver not found in your fleet")

    selected_trip = None
    if trip_id:
        trip_query = select(Trip).where(Trip.company_id == current_user.company_id)
        if trip_id.isdigit():
            trip_query = trip_query.where(or_(Trip.id == int(trip_id), Trip.trip_id == trip_id))
        else:
            trip_query = trip_query.where(Trip.trip_id == trip_id)

        t_res = await db.execute(trip_query)
        selected_trip = t_res.scalar_one_or_none()
        if not selected_trip:
            raise HTTPException(404, f"Trip {trip_id} not found in your company")
        if selected_trip.driver_id != driver_id:
            raise HTTPException(404, f"Trip {trip_id} is not assigned to this driver")

        if not start_time:
            start_time = selected_trip.actual_start_time or selected_trip.planned_start_time
        if not end_time and selected_trip.actual_end_time:
            end_time = selected_trip.actual_end_time

    # Fetch total trips count in this time range
    if selected_trip:
        total_trips_count = 1
    else:
        trip_count_query = select(func.count(Trip.id)).where(
            Trip.company_id == current_user.company_id,
            Trip.driver_id == driver_id
        )
        if start_time:
            trip_count_query = trip_count_query.where(Trip.actual_start_time >= start_time)
        if end_time:
            trip_count_query = trip_count_query.where(Trip.actual_start_time <= end_time)
        trips_count_res = await db.execute(trip_count_query)
        total_trips_count = trips_count_res.scalar_one() or 0

    # Query chronological points (up to 5000 points for analytics)
    conditions = [
        DriverLocation.driver_id == driver_id,
        DriverLocation.company_id == current_user.company_id,
        DriverLocation.latitude >= -90.0,
        DriverLocation.latitude <= 90.0,
        DriverLocation.longitude >= -180.0,
        DriverLocation.longitude <= 180.0,
    ]
    if selected_trip:
        trip_conditions = [DriverLocation.trip_id == selected_trip.trip_id]
        if start_time:
            time_filter = DriverLocation.timestamp >= start_time
            if end_time:
                time_filter = and_(
                    DriverLocation.trip_id.is_(None),
                    DriverLocation.timestamp >= start_time,
                    DriverLocation.timestamp <= end_time,
                )
            else:
                time_filter = and_(DriverLocation.trip_id.is_(None), time_filter)
            trip_conditions.append(time_filter)
        conditions.append(or_(*trip_conditions))
    else:
        if start_time:
            conditions.append(DriverLocation.timestamp >= start_time)
        if end_time:
            conditions.append(DriverLocation.timestamp <= end_time)

    query = (
        select(DriverLocation)
        .where(and_(*conditions))
        .order_by(DriverLocation.timestamp.asc())
        .limit(5000)
    )
    result = await db.execute(query)
    raw_points = result.scalars().all()

    points_dicts = [
        {
            "id": p.id,
            "latitude": p.latitude,
            "longitude": p.longitude,
            "speed": p.speed,
            "speed_kmh": round(p.speed * 3.6, 1) if p.speed is not None else None,
            "heading": p.heading,
            "timestamp": p.timestamp,
        }
        for p in raw_points
    ]

    metrics = calculate_comprehensive_analytics(points_dicts, total_trips=total_trips_count)

    # Attach driver's last known location from Driver profile if points empty
    if not metrics.get("last_known_location") and driver.last_known_lat:
        metrics["last_known_location"] = {
            "latitude": driver.last_known_lat,
            "longitude": driver.last_known_lng,
            "timestamp": driver.last_location_at.isoformat() if driver.last_location_at else None,
            "speed_kmh": 0.0,
            "heading": 0.0,
        }

    return DriverTrackingAnalytics(
        driver_id=driver.id,
        driver_name=driver.name,
        time_range={
            "start_time": start_time.isoformat() if start_time else None,
            "end_time": end_time.isoformat() if end_time else None,
        },
        trip_id=selected_trip.trip_id if selected_trip else None,
        **metrics
    )


# ==========================================================================
# Legacy & Backwards Compatible Endpoints
# ==========================================================================

@router.get("/api/v1/tracking/driver/{driver_id}/live", response_model=LiveDriverLocation)
@router.get("/v1/tracking/driver/{driver_id}/live", response_model=LiveDriverLocation, include_in_schema=False)
@router.get("/api/tracking/driver/{driver_id}/live", response_model=LiveDriverLocation, include_in_schema=False)
async def get_driver_live_location(
    driver_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_tracking_view),
    _feature: User = Depends(_require_gps_feature),
):
    """Get a driver's latest known location (for dashboard map). Company-scoped."""
    driver = await db.get(Driver, driver_id)
    if driver is None or driver.company_id != current_user.company_id:
        raise HTTPException(404, "Driver not found")

    # Also resolve assigned vehicle and active trip if any
    v_res = await db.execute(
        select(Vehicle).where(
            Vehicle.assigned_driver_id == driver.id,
            Vehicle.company_id == current_user.company_id,
        ).limit(1)
    )
    veh = v_res.scalar_one_or_none()

    t_res = await db.execute(
        select(Trip)
        .where(
            Trip.driver_id == driver.id,
            Trip.company_id == current_user.company_id,
            Trip.status == TripStatus.IN_PROGRESS,
        )
        .order_by(Trip.actual_start_time.desc().nullslast(), Trip.id.desc())
        .limit(2)
    )
    active_trips = list(t_res.scalars().all())
    has_ambiguous_active_trips = len(active_trips) > 1
    if has_ambiguous_active_trips:
        logger.error("Multiple active trips found for driver #%s", driver.id)
    trip = active_trips[0] if len(active_trips) == 1 else None
    trip_vehicle = None
    if trip and trip.vehicle_id:
        trip_vehicle_result = await db.execute(
            select(Vehicle).where(
                Vehicle.id == trip.vehicle_id,
                Vehicle.company_id == current_user.company_id,
            )
        )
        trip_vehicle = trip_vehicle_result.scalar_one_or_none()
    display_vehicle = (
        None if has_ambiguous_active_trips else trip_vehicle or veh
    )

    # Get speed from latest location point if available
    latest_pt_res = await db.execute(
        select(DriverLocation.speed, DriverLocation.heading, DriverLocation.battery_percent)
        .where(
            DriverLocation.driver_id == driver.id,
            DriverLocation.company_id == current_user.company_id,
        )
        .order_by(DriverLocation.timestamp.desc())
        .limit(1)
    )
    latest_pt = latest_pt_res.first()

    speed_mps = latest_pt[0] if latest_pt else None
    speed_kmh = round(speed_mps * 3.6, 1) if speed_mps is not None else None
    heading = latest_pt[1] if latest_pt else None
    battery = latest_pt[2] if latest_pt else None

    return LiveDriverLocation(
        driver_id=driver.id,
        driver_name=driver.name,
        latitude=driver.last_known_lat,
        longitude=driver.last_known_lng,
        speed=speed_mps,
        speed_kmh=speed_kmh,
        heading=heading,
        battery_percent=battery,
        duty_status=driver.duty_status.value if driver.duty_status else None,
        last_updated=driver.last_location_at,
        vehicle_id=display_vehicle.id if display_vehicle else None,
        vehicle_registration=display_vehicle.registration_number if display_vehicle else None,
        trip_id=trip.trip_id if trip else None,
    )


@router.get("/api/v1/tracking/driver/{driver_id}/history", response_model=List[LocationResponse])
@router.get("/v1/tracking/driver/{driver_id}/history", response_model=List[LocationResponse], include_in_schema=False)
@router.get("/api/tracking/driver/{driver_id}/history", response_model=List[LocationResponse], include_in_schema=False)
async def get_driver_location_history(
    driver_id: int,
    start_time: Optional[datetime] = Query(None),
    end_time: Optional[datetime] = Query(None),
    limit: int = Query(1000, ge=1, le=5000),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_tracking_history),
    _feature: User = Depends(_require_route_history_feature),
):
    """
    Get driver's location history in chronological order.
    Fixes the prior bug where reverse ordering truncated the beginning of the period.
    """
    driver = await db.get(Driver, driver_id)
    if driver is None or driver.company_id != current_user.company_id:
        raise HTTPException(404, "Driver not found")

    query = select(DriverLocation).where(
        DriverLocation.driver_id == driver_id,
        DriverLocation.company_id == current_user.company_id,
        DriverLocation.latitude >= -90.0,
        DriverLocation.latitude <= 90.0,
        DriverLocation.longitude >= -180.0,
        DriverLocation.longitude <= 180.0,
    )
    if start_time:
        query = query.where(DriverLocation.timestamp >= start_time)
    if end_time:
        query = query.where(DriverLocation.timestamp <= end_time)

    # Order chronologically ascending!
    query = query.order_by(DriverLocation.timestamp.asc()).limit(limit)
    result = await db.execute(query)
    locations = list(result.scalars().all())

    responses = []
    for loc in locations:
        resp = LocationResponse.model_validate(loc)
        resp.speed_kmh = round(loc.speed * 3.6, 1) if loc.speed is not None else None
        responses.append(resp)

    return responses


@router.get("/api/v1/tracking/trip/{trip_id}/route", response_model=List[LocationResponse])
@router.get("/v1/tracking/trip/{trip_id}/route", response_model=List[LocationResponse], include_in_schema=False)
@router.get("/api/tracking/trip/{trip_id}/route", response_model=List[LocationResponse], include_in_schema=False)
async def get_trip_route_history(
    trip_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_tracking_history),
    _feature: User = Depends(_require_route_history_feature),
):
    """
    Get the actual GPS route for a specific trip based on trip_id or numeric ID.
    Returns points in chronological ascending order.
    """
    trip_query = select(Trip).where(Trip.company_id == current_user.company_id)
    if trip_id.isdigit():
        trip_query = trip_query.where(or_(Trip.id == int(trip_id), Trip.trip_id == trip_id))
    else:
        trip_query = trip_query.where(Trip.trip_id == trip_id)

    result = await db.execute(trip_query)
    trip = result.scalar_one_or_none()

    if trip is None:
        raise HTTPException(404, "Trip not found")

    start_time = trip.actual_start_time or trip.planned_start_time
    end_time = trip.actual_end_time or datetime.now(tz=timezone.utc)

    # Search by explicit trip_id association OR by driver time window
    conditions = [
        DriverLocation.company_id == current_user.company_id,
        DriverLocation.latitude >= -90.0,
        DriverLocation.latitude <= 90.0,
        DriverLocation.longitude >= -180.0,
        DriverLocation.longitude <= 180.0,
    ]

    trip_or_time = []
    if trip.driver_id is not None:
        trip_or_time.append(
            and_(
                DriverLocation.trip_id == trip.trip_id,
                DriverLocation.driver_id == trip.driver_id,
            )
        )
    else:
        trip_or_time.append(DriverLocation.trip_id == trip.trip_id)
    if start_time and trip.driver_id:
        trip_or_time.append(
            and_(
                DriverLocation.driver_id == trip.driver_id,
                DriverLocation.trip_id.is_(None),
                DriverLocation.timestamp >= start_time,
                DriverLocation.timestamp <= end_time
            )
        )
    conditions.append(or_(*trip_or_time))

    query = (
        select(DriverLocation)
        .where(and_(*conditions))
        .order_by(DriverLocation.timestamp.asc())
        .limit(3000)
    )
    loc_res = await db.execute(query)
    locations = loc_res.scalars().all()

    responses = []
    for loc in locations:
        resp = LocationResponse.model_validate(loc)
        resp.speed_kmh = round(loc.speed * 3.6, 1) if loc.speed is not None else None
        responses.append(resp)

    return responses


@router.get("/api/v1/tracking/fleet/live", response_model=List[LiveDriverLocation])
@router.get("/v1/tracking/fleet/live", response_model=List[LiveDriverLocation], include_in_schema=False)
@router.get("/api/tracking/fleet/live", response_model=List[LiveDriverLocation], include_in_schema=False)
async def get_fleet_live_locations(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_tracking_view),
    _feature: User = Depends(_require_gps_feature),
):
    """
    Get live locations across active drivers (PHONE_GPS) and hardware-tracked
    vehicles (VehicleCurrentLocation / HARDWARE_GPS) in the company.
    Used by dashboard live maps and fleet overviews.
    """
    def _utc(dt: Optional[datetime]) -> Optional[datetime]:
        if dt is None:
            return None
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)

    query = (
        select(Driver, Vehicle, Trip)
        .outerjoin(
            Vehicle,
            and_(
                Vehicle.assigned_driver_id == Driver.id,
                Vehicle.company_id == Driver.company_id,
            ),
        )
        .outerjoin(
            Trip,
            and_(
                Trip.driver_id == Driver.id,
                Trip.company_id == Driver.company_id,
                Trip.status == TripStatus.IN_PROGRESS,
            ),
        )
        .options(noload("*"))
        .where(
            Driver.last_known_lat.isnot(None),
            Driver.last_known_lng.isnot(None),
            Driver.company_id == current_user.company_id,
        )
    )

    result = await db.execute(query)
    rows = result.all()

    driver_ids = list({d.id for d, _, _ in rows})
    active_trip_vehicle_ids = {t.vehicle_id for _, _, t in rows if t is not None and t.vehicle_id is not None}
    active_vehicles: Dict[int, Vehicle] = {}
    if active_trip_vehicle_ids:
        active_vehicle_result = await db.execute(
            select(Vehicle)
            .options(noload("*"))
            .where(
                Vehicle.id.in_(active_trip_vehicle_ids),
                Vehicle.company_id == current_user.company_id,
            )
        )
        active_vehicles = {vehicle.id: vehicle for vehicle in active_vehicle_result.scalars().all()}

    now_utc = datetime.now(timezone.utc)
    # Query strictly latest DriverLocation row per driver via window function bounded to recent 30d
    latest_points_map: Dict[int, tuple[Optional[float], Optional[float], Optional[int]]] = {}
    if driver_ids:
        pts_cutoff = now_utc - timedelta(days=30)
        ranked_pts = (
            select(
                DriverLocation.driver_id.label("driver_id"),
                DriverLocation.speed.label("speed"),
                DriverLocation.heading.label("heading"),
                DriverLocation.battery_percent.label("battery_percent"),
                func.row_number()
                .over(
                    partition_by=DriverLocation.driver_id,
                    order_by=[DriverLocation.timestamp.desc(), DriverLocation.id.desc()],
                )
                .label("rn"),
            )
            .where(
                DriverLocation.driver_id.in_(driver_ids),
                DriverLocation.company_id == current_user.company_id,
                DriverLocation.timestamp >= pts_cutoff,
            )
        ).subquery()
        latest_pts_res = await db.execute(
            select(
                ranked_pts.c.driver_id,
                ranked_pts.c.speed,
                ranked_pts.c.heading,
                ranked_pts.c.battery_percent,
            ).where(ranked_pts.c.rn == 1)
        )
        for d_id, spd, hdg, bat in latest_pts_res.all():
            latest_points_map[int(d_id)] = (spd, hdg, bat)

    # Load company VehicleCurrentLocation state (HARDWARE_GPS / PHONE_GPS) with noload("*")
    vcl_rows = (
        await db.execute(
            select(VehicleCurrentLocation, Vehicle)
            .join(Vehicle, Vehicle.id == VehicleCurrentLocation.vehicle_id)
            .options(noload("*"))
            .where(Vehicle.company_id == current_user.company_id)
        )
    ).all()

    hw_by_vehicle_id: Dict[int, tuple[VehicleCurrentLocation, Vehicle]] = {}
    for vcl, veh in vcl_rows:
        src_val = vcl.source.value if hasattr(vcl.source, "value") else str(vcl.source)
        existing = hw_by_vehicle_id.get(veh.id)
        if existing is None:
            hw_by_vehicle_id[veh.id] = (vcl, veh)
        else:
            prev_vcl, _ = existing
            prev_src = prev_vcl.source.value if hasattr(prev_vcl.source, "value") else str(prev_vcl.source)
            prev_ts = _utc(prev_vcl.last_timestamp)
            cur_ts = _utc(vcl.last_timestamp)
            if cur_ts is not None and (
                prev_ts is None
                or cur_ts > prev_ts
                or (cur_ts == prev_ts and src_val == LocationSource.HARDWARE_GPS.value and prev_src != LocationSource.HARDWARE_GPS.value)
            ):
                hw_by_vehicle_id[veh.id] = (vcl, veh)

    now_utc = now_utc if "now_utc" in locals() else datetime.now(timezone.utc)
    locations: List[LiveDriverLocation] = []
    seen_driver_ids: set[int] = set()
    represented_vehicle_ids: set[int] = set()

    for d, v, t in rows:
        if d.id in seen_driver_ids:
            continue
        seen_driver_ids.add(d.id)

        pt_info = latest_points_map.get(d.id, (None, None, None))
        spd_mps = pt_info[0]
        spd_kmh = round(spd_mps * 3.6, 1) if spd_mps is not None else None
        heading = pt_info[1]
        battery = pt_info[2]
        display_vehicle = active_vehicles.get(t.vehicle_id) if t and t.vehicle_id else None
        display_vehicle = display_vehicle or v

        lat = d.last_known_lat
        lng = d.last_known_lng
        last_updated = d.last_location_at
        src_label = LocationSource.PHONE_GPS.value

        if display_vehicle is not None:
            represented_vehicle_ids.add(display_vehicle.id)
            hw_entry = hw_by_vehicle_id.get(display_vehicle.id)
            if hw_entry is not None:
                hw_vcl, _ = hw_entry
                hw_ts = _utc(hw_vcl.last_timestamp)
                drv_ts = _utc(last_updated)
                if hw_ts is not None and (drv_ts is None or hw_ts > drv_ts) and _is_valid_live_coord(hw_vcl.latitude, hw_vcl.longitude):
                    lat = hw_vcl.latitude
                    lng = hw_vcl.longitude
                    last_updated = hw_vcl.last_timestamp
                    if hw_vcl.speed is not None:
                        spd_mps = hw_vcl.speed
                        spd_kmh = round(spd_mps * 3.6, 1)
                    if hw_vcl.heading is not None:
                        heading = hw_vcl.heading
                    src_label = hw_vcl.source.value if hasattr(hw_vcl.source, "value") else str(hw_vcl.source)

        if not _is_valid_live_coord(lat, lng):
            continue
        freshness, valid_ts = classify_ping_freshness(last_updated, now_utc)
        locations.append(LiveDriverLocation(
            driver_id=d.id,
            driver_name=d.name,
            latitude=lat,
            longitude=lng,
            speed=spd_mps,
            speed_kmh=spd_kmh,
            heading=heading,
            battery_percent=battery,
            duty_status=d.duty_status.value if d.duty_status else None,
            last_updated=valid_ts,
            vehicle_id=display_vehicle.id if display_vehicle else None,
            vehicle_registration=display_vehicle.registration_number if display_vehicle else None,
            trip_id=t.trip_id if t else None,
            source=src_label,
            freshness_status=freshness,
        ))

    # Append hardware-tracked vehicles not already emitted via Driver.last_known_*
    remaining_vids = [vid for vid in hw_by_vehicle_id.keys() if vid not in represented_vehicle_ids]
    if remaining_vids:
        veh_trips_res = await db.execute(
            select(Trip)
            .options(noload("*"))
            .where(
                Trip.company_id == current_user.company_id,
                Trip.vehicle_id.in_(remaining_vids),
                Trip.status == TripStatus.IN_PROGRESS,
            )
            .order_by(Trip.actual_start_time.desc().nullslast(), Trip.id.desc())
        )
        active_trip_by_vid: Dict[int, Trip] = {}
        for tr in veh_trips_res.scalars().all():
            if tr.vehicle_id is not None and tr.vehicle_id not in active_trip_by_vid:
                active_trip_by_vid[tr.vehicle_id] = tr

        candidate_driver_ids: set[int] = set()
        for vid in remaining_vids:
            vcl, veh = hw_by_vehicle_id[vid]
            if vcl.driver_id:
                candidate_driver_ids.add(vcl.driver_id)
            if veh.assigned_driver_id:
                candidate_driver_ids.add(veh.assigned_driver_id)
            if vid in active_trip_by_vid and active_trip_by_vid[vid].driver_id:
                candidate_driver_ids.add(active_trip_by_vid[vid].driver_id)

        drivers_by_id: Dict[int, Driver] = {}
        if candidate_driver_ids:
            d_rows = (
                await db.execute(
                    select(Driver)
                    .options(noload("*"))
                    .where(
                        Driver.id.in_(candidate_driver_ids),
                        Driver.company_id == current_user.company_id,
                    )
                )
            ).scalars().all()
            drivers_by_id = {dr.id: dr for dr in d_rows}

        for vid in remaining_vids:
            vcl, veh = hw_by_vehicle_id[vid]
            if not _is_valid_live_coord(vcl.latitude, vcl.longitude):
                continue
            active_trip = active_trip_by_vid.get(vid)
            linked_drv_id = (
                (active_trip.driver_id if active_trip and active_trip.driver_id else None)
                or vcl.driver_id
                or veh.assigned_driver_id
            )
            linked_drv = drivers_by_id.get(linked_drv_id) if linked_drv_id else None
            spd_mps = vcl.speed
            spd_kmh = round(spd_mps * 3.6, 1) if spd_mps is not None else None
            src_val = vcl.source.value if hasattr(vcl.source, "value") else str(vcl.source)
            freshness, valid_ts = classify_ping_freshness(vcl.last_timestamp, now_utc)
            locations.append(LiveDriverLocation(
                driver_id=linked_drv.id if linked_drv else None,
                driver_name=linked_drv.name if linked_drv else veh.registration_number,
                latitude=vcl.latitude,
                longitude=vcl.longitude,
                speed=spd_mps,
                speed_kmh=spd_kmh,
                heading=vcl.heading,
                battery_percent=None,
                duty_status=linked_drv.duty_status.value if linked_drv and linked_drv.duty_status else None,
                last_updated=valid_ts,
                vehicle_id=veh.id,
                vehicle_registration=veh.registration_number,
                trip_id=active_trip.trip_id if active_trip else None,
                source=src_val,
                freshness_status=freshness,
            ))

    return locations


@router.post("/api/v1/tracking/compare-gps")
@router.post("/v1/tracking/compare-gps", include_in_schema=False)
@router.post("/api/tracking/compare-gps", include_in_schema=False)
async def compare_gps_sources(
    driver_id: int,
    truck_lat: float,
    truck_lng: float,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_tracking_view),
    _feature: User = Depends(_require_gps_feature),
):
    """
    Compare truck hardware GPS with driver phone GPS.
    Alert when they significantly differ (>500m).
    Company-scoped: validates driver ownership.
    """
    driver = await db.get(Driver, driver_id)
    if driver is None or driver.company_id != current_user.company_id:
        raise HTTPException(404, "Driver not found")
    if driver.last_known_lat is None:
        raise HTTPException(404, "Driver location not available")

    distance = haversine_distance_meters(
        driver.last_known_lat, driver.last_known_lng,
        truck_lat, truck_lng
    )

    drift_detected = distance > 500.0  # 500m threshold

    return {
        "distance_meters": round(distance, 1),
        "drift_detected": drift_detected,
        "phone_gps": {"lat": driver.last_known_lat, "lng": driver.last_known_lng},
        "truck_gps": {"lat": truck_lat, "lng": truck_lng},
        "message": "GPS drift alert!" if drift_detected else "GPS sources consistent",
    }
