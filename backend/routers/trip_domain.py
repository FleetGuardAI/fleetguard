"""
FleetGuard — Trip Domain API Router
Provides Read-Only REST APIs for the Trip Business Domain.
(Write operations are processed asynchronously via Operational Events).
"""

import asyncio
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from typing import List, Optional, Sequence
from utils.rate_limiter import limiter

from database import get_read_uow, get_db
from infrastructure.uow import AbstractUnitOfWork
from models.trip_domain import TripStatus
from services.trip_service import TripService
from services.trip_intelligence_service import TripIntelligenceService
from schemas.trip_domain import TripResponse, TripCreate, TripUpdated
from schemas.document import DocumentGenerateRequest, TripDocumentsListResponse
from schemas.trip_intelligence import TripIntelligenceResponse
from schemas.pre_trip_intelligence import (
    PreTripIntelligenceResponse,
    PreTripEvaluateRequest,
    AssetRecommendRequest,
    AssetRecommendationResponse,
    CompanyIntelligenceSettingsSchema,
)
from schemas.live_trip_intelligence import LiveTripIntelligenceResponse
from services.auth_service import get_current_user, requires_role, require_any_permission, require_permission
from services.subscription_service import require_feature
from models.user import User, UserRole
from sqlalchemy.ext.asyncio import AsyncSession
import secrets
import uuid

router = APIRouter(prefix="/v1", tags=["Trip Domain"])

_TRIP_OPS_ROLES = (
    UserRole.COMPANY_ADMIN,
    UserRole.FLEET_MANAGER,
    UserRole.DISPATCHER,
    UserRole.ADMIN,
    UserRole.SUPER_ADMIN,
)
_TRIP_FINANCE_ROLES = _TRIP_OPS_ROLES + (UserRole.ACCOUNTANT,)


def _is_valid_lat_lng(lat: Optional[float], lng: Optional[float]) -> bool:
    if lat is None or lng is None:
        return False
    try:
        la = float(lat)
        lo = float(lng)
    except (TypeError, ValueError):
        return False
    import math
    if not (math.isfinite(la) and math.isfinite(lo)):
        return False
    if not (-90.0 <= la <= 90.0 and -180.0 <= lo <= 180.0):
        return False
    if abs(la) < 1e-6 and abs(lo) < 1e-6:
        return False
    return True


async def _resolve_trip_endpoint_coords(
    *,
    location_text: Optional[str],
    address_text: Optional[str],
    place_id: Optional[str],
    lat: Optional[float],
    lng: Optional[float],
    label: str,
) -> tuple[Optional[float], Optional[float], Optional[str], Optional[str]]:
    """
    Validate explicit coordinates or resolve missing coordinates from place_id / address text
    using LocationProvider so trips aren't silently saved without geometry when resolvable.
    """
    if lat is not None or lng is not None:
        if not _is_valid_lat_lng(lat, lng):
            raise HTTPException(400, f"Invalid {label} coordinates: ({lat}, {lng})")
        return float(lat), float(lng), place_id, address_text

    from services.location_provider import LocationProvider
    provider = LocationProvider()
    if place_id:
        try:
            details = await provider.get_place_details(place_id)
            if details and _is_valid_lat_lng(details.lat, details.lng):
                return details.lat, details.lng, details.place_id or place_id, address_text or details.formatted_address
        except Exception:
            pass

    query_text = (address_text or location_text or "").strip()
    if len(query_text) >= 2:
        try:
            geo = await provider.forward_geocode(query_text)
            if geo and _is_valid_lat_lng(geo.lat, geo.lng):
                return geo.lat, geo.lng, place_id or geo.place_id, address_text or geo.formatted_address
        except Exception:
            pass

    return None, None, place_id, address_text


async def _broadcast_trip_event(company_id: int, event_name: str, trip) -> None:
    """Safely push real-time trip updates over company fleet WebSocket."""
    try:
        from routers.ws_driver import owner_ws_manager
        await owner_ws_manager.broadcast_to_company(company_id, {
            "type": event_name,
            "trip_id": trip.id,
            "trip_business_id": trip.trip_id,
            "status": trip.status.value if hasattr(trip.status, "value") else str(trip.status),
            "vehicle_id": trip.vehicle_id,
            "driver_id": trip.driver_id,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })
    except Exception:
        pass


async def _enrich_trip_responses(
    trips: Sequence["Trip"],
    session: Optional[AsyncSession],
    include_eta: bool = True,
    drawer_open: bool = False,
) -> List[TripResponse]:
    """Batch-enriches TripResponse objects with live coordinates, spatial progress, and throttled ETA."""
    if not trips:
        return []

    from models.location_tracking import VehicleCurrentLocation, DriverLocation
    from services.eta_service import EtaService
    from services.live_trip_intelligence import LiveTripIntelligenceService
    from sqlalchemy import select, desc

    active_trips = [t for t in trips if t.status in (TripStatus.IN_PROGRESS, TripStatus.PAUSED)]
    v_coords: dict[int, tuple[float, float]] = {}
    d_coords: dict[int, tuple[float, float]] = {}

    if session and active_trips:
        v_ids = [t.vehicle_id for t in active_trips if t.vehicle_id]
        d_ids = [t.driver_id for t in active_trips if t.driver_id]

        if v_ids:
            v_res = await session.execute(
                select(VehicleCurrentLocation).where(VehicleCurrentLocation.vehicle_id.in_(v_ids))
            )
            for v_loc in v_res.scalars().all():
                if v_loc.latitude is not None and v_loc.longitude is not None:
                    v_coords[v_loc.vehicle_id] = (v_loc.latitude, v_loc.longitude)

        missing_d_ids = [t.driver_id for t in active_trips if t.driver_id and (not t.vehicle_id or t.vehicle_id not in v_coords)]
        if missing_d_ids:
            # Query latest location per driver cleanly
            for d_id in set(missing_d_ids):
                d_res = await session.execute(
                    select(DriverLocation)
                    .where(DriverLocation.driver_id == d_id)
                    .order_by(desc(DriverLocation.timestamp))
                    .limit(1)
                )
                d_loc = d_res.scalars().first()
                if d_loc and d_loc.latitude is not None and d_loc.longitude is not None:
                    d_coords[d_id] = (d_loc.latitude, d_loc.longitude)

    # Pre-build responses & queue concurrent HTTP-only throttled ETA lookups (no shared AsyncSession in gather)
    responses: List[TripResponse] = []
    eta_tasks = []
    eta_indices = []
    eta_svc = EtaService(None) if (include_eta and any(t.status == TripStatus.IN_PROGRESS for t in trips)) else None

    for idx, t in enumerate(trips):
        resp = TripResponse.model_validate(t)
        if getattr(t, "vehicle", None) and getattr(t.vehicle, "registration_number", None):
            resp.truck_plate = t.vehicle.registration_number
        if getattr(t, "driver", None) and getattr(t.driver, "name", None):
            resp.driver_name = t.driver.name

        if t.status == TripStatus.COMPLETED:
            resp.progress_pct = 100.0
        elif t.status in (TripStatus.CREATED, TripStatus.CANCELLED):
            resp.progress_pct = 0.0
        else:
            curr_lat, curr_lng = (
                v_coords.get(t.vehicle_id)
                or d_coords.get(t.driver_id)
                or (t.origin_lat, t.origin_lng)
            )
            if curr_lat is not None and curr_lng is not None and t.status in (TripStatus.IN_PROGRESS, TripStatus.PAUSED):
                # Only surface live coords if we actually got telemetry (not just origin fallback)
                if (t.vehicle_id and t.vehicle_id in v_coords) or (t.driver_id and t.driver_id in d_coords):
                    resp.current_lat = curr_lat
                    resp.current_lng = curr_lng

                total_km = t.route_distance_km or t.planned_distance
                rem_km = LiveTripIntelligenceService._remaining_route_distance_km(
                    curr_lat, curr_lng, t.route_polyline, t.destination_lat, t.destination_lng
                )
                if total_km and total_km > 0 and rem_km is not None:
                    pct = max(0.0, min(99.0, ((total_km - rem_km) / total_km) * 100.0))
                    resp.progress_pct = round(pct, 1)

            if (
                eta_svc
                and t.status == TripStatus.IN_PROGRESS
                and curr_lat is not None
                and curr_lng is not None
                and t.destination_lat is not None
                and t.destination_lng is not None
            ):
                eta_indices.append(idx)
                eta_tasks.append(
                    eta_svc.calculate_eta_result_for_trip(
                        t,
                        curr_lat=curr_lat,
                        curr_lng=curr_lng,
                        drawer_open=drawer_open,
                    )
                )

        responses.append(resp)

    if eta_tasks:
        results = await asyncio.gather(*eta_tasks, return_exceptions=True)
        for resp_idx, est in zip(eta_indices, results):
            if not isinstance(est, Exception) and est:
                if getattr(est, "estimated_arrival_time", None) is not None:
                    responses[resp_idx].estimated_arrival_time = est.estimated_arrival_time
                responses[resp_idx].eta_stale = bool(getattr(est, "stale", False))

    return responses


@router.get("/trips", response_model=List[TripResponse])
async def list_trips(
    search: Optional[str] = Query(None),
    status: Optional[TripStatus] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    uow: AbstractUnitOfWork = Depends(get_read_uow),
    current_user: User = Depends(require_permission("trips.view")),
    _feature: User = Depends(require_feature("trip_management")),
) -> List[TripResponse]:
    """List all trips with optional status and search filters."""
    service = TripService(uow)
    trips = await service.search_trips(status=status, limit=limit, offset=offset, company_id=current_user.company_id, search=search)
    eta_session = getattr(uow, "session", getattr(uow, "_session", None))
    return await _enrich_trip_responses(trips, eta_session, include_eta=True)

@router.post("/trips", response_model=TripResponse, status_code=201)
async def create_trip(
    payload: TripCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("trips.create")),
    _feature: User = Depends(require_feature("trip_management")),
) -> TripResponse:
    """Create a new trip explicitly with assignment validation and operational event emission."""
    from models.vehicle_domain import Vehicle, VehicleStatus
    from models.driver_domain import Driver, DriverStatus
    from models.trip_domain import Trip, TripStatus
    from services.trip_service import create_trip_operational_event
    from services.dispatch_suitability_service import DispatchSuitabilityService
    from models.operational_event import EventType
    from sqlalchemy import select

    if payload.vehicle_id or payload.driver_id or payload.cargo_weight or payload.required_vehicle_class or payload.required_driver_qualification:
        suitability_service = DispatchSuitabilityService(db)
        suit_res = await suitability_service.evaluate_dispatch_suitability(
            company_id=current_user.company_id,
            vehicle_id=payload.vehicle_id,
            driver_id=payload.driver_id,
            planned_start=payload.planned_start_time,
            planned_end=payload.planned_end_time,
            route_distance_km=payload.route_distance_km or payload.planned_distance,
            cargo_weight=payload.cargo_weight,
            cargo_category=payload.cargo_category,
            required_vehicle_class=payload.required_vehicle_class,
            required_driver_qualification=payload.required_driver_qualification,
            cargo_temperature_required=payload.cargo_temperature_required,
        )
        if suit_res.hard_failures:
            raise HTTPException(400, "; ".join(suit_res.hard_failures))
            
    # Validate required receiver fields if any receiver info is provided
    has_receiver_info = any([
        payload.receiver_name, payload.receiver_phone, payload.receiver_company,
        payload.receiver_address, payload.receiver_city, payload.receiver_state,
        payload.receiver_pincode, payload.receiver_notes
    ])
    if has_receiver_info:
        if not payload.receiver_name:
            raise HTTPException(400, "Receiver Name is required")
        if not payload.receiver_phone:
            raise HTTPException(400, "Receiver Phone Number is required")
        if not payload.receiver_address:
            raise HTTPException(400, "Receiver Address is required")
        if not payload.receiver_city:
            raise HTTPException(400, "Receiver City is required")
        if not payload.receiver_pincode:
            raise HTTPException(400, "Receiver Pincode is required")

    trip_id = f"TRP-{str(uuid.uuid4())[:8].upper()}"

    o_lat, o_lng, o_place_id, o_address = await _resolve_trip_endpoint_coords(
        location_text=payload.origin_location,
        address_text=payload.origin_address,
        place_id=payload.origin_place_id,
        lat=payload.origin_lat,
        lng=payload.origin_lng,
        label="origin",
    )
    d_lat, d_lng, d_place_id, d_address = await _resolve_trip_endpoint_coords(
        location_text=payload.destination_location,
        address_text=payload.destination_address,
        place_id=payload.destination_place_id,
        lat=payload.destination_lat,
        lng=payload.destination_lng,
        label="destination",
    )

    trip = Trip(
        trip_id=trip_id,
        status=TripStatus.CREATED,
        origin_location=payload.origin_location,
        origin_lat=o_lat,
        origin_lng=o_lng,
        origin_place_id=o_place_id,
        origin_address=o_address,
        
        destination_location=payload.destination_location,
        destination_lat=d_lat,
        destination_lng=d_lng,
        destination_place_id=d_place_id,
        destination_address=d_address,
        
        route_distance_km=payload.route_distance_km,
        route_duration_hours=payload.route_duration_hours,
        route_toll_estimate=payload.route_toll_estimate,
        route_provider=payload.route_provider,
        route_polyline=payload.route_polyline,
        waypoints=[w.model_dump() for w in payload.waypoints] if payload.waypoints else None,
        
        planned_distance=payload.planned_distance,
        planned_start_time=payload.planned_start_time,
        planned_end_time=payload.planned_end_time,
        vehicle_id=payload.vehicle_id,
        driver_id=payload.driver_id,
        company_id=current_user.company_id,
        revenue=payload.revenue,
        planned_cost=payload.planned_cost,
        planned_fuel_liters=payload.planned_fuel_liters,
        cargo_weight=payload.cargo_weight,
        cargo_category=payload.cargo_category or "GENERAL",
        required_vehicle_class=payload.required_vehicle_class,
        required_driver_qualification=payload.required_driver_qualification,
        cargo_temperature_required=payload.cargo_temperature_required or False,
        customer_name=payload.customer_name,
        customer_phone=payload.customer_phone,
        customer_contact_person=payload.customer_contact_person,
        instructions=payload.instructions,
        receiver_name=payload.receiver_name,
        receiver_phone=payload.receiver_phone,
        receiver_company=payload.receiver_company,
        receiver_address=payload.receiver_address,
        receiver_city=payload.receiver_city,
        receiver_state=payload.receiver_state,
        receiver_pincode=payload.receiver_pincode,
        receiver_notes=payload.receiver_notes,
        origin_type="rest_api"
    )
    
    # Run Pre-Trip Intelligence to capture snapshot
    try:
        from services.pre_trip_intelligence import PreTripIntelligenceService
        from schemas.pre_trip_intelligence import PreTripEvaluateRequest
        
        pre_req = PreTripEvaluateRequest(
            vehicle_id=payload.vehicle_id,
            driver_id=payload.driver_id,
            origin_location=payload.origin_location,
            destination_location=payload.destination_location,
            origin_lat=o_lat,
            origin_lng=o_lng,
            destination_lat=d_lat,
            destination_lng=d_lng,
            route_distance_km=payload.route_distance_km,
            route_duration_hours=payload.route_duration_hours,
            route_toll_estimate=payload.route_toll_estimate,
            route_polyline=payload.route_polyline,
            planned_distance=payload.planned_distance,
            planned_start_time=payload.planned_start_time,
            planned_end_time=payload.planned_end_time,
            revenue=payload.revenue,
            planned_cost=payload.planned_cost,
            planned_fuel_liters=payload.planned_fuel_liters,
            cargo_weight=payload.cargo_weight,
            cargo_category=payload.cargo_category,
            required_vehicle_class=payload.required_vehicle_class,
            required_driver_qualification=payload.required_driver_qualification,
            cargo_temperature_required=payload.cargo_temperature_required
        )
        
        pre_service = PreTripIntelligenceService(db)
        eval_resp = await pre_service.evaluate_trip(pre_req, current_user.company_id)
        
        trip.expected_revenue = eval_resp.expected_revenue
        trip.expected_cost = eval_resp.expected_total_cost
        trip.expected_profit = eval_resp.expected_profit
        trip.expected_margin = eval_resp.expected_margin_pct
        trip.recommendation_decision = eval_resp.recommendation.value
        trip.recommendation_at = eval_resp.calculated_at
        trip.intelligence_version = eval_resp.intelligence_version
        trip.confidence_level = eval_resp.confidence_level.value
        trip.risk_level = eval_resp.risk_level.value
        trip.intelligence_snapshot = eval_resp.model_dump(mode='json')

        # Backfill canonical planned baselines when caller did not explicitly set them
        if trip.planned_distance is None:
            trip.planned_distance = eval_resp.expected_distance or payload.route_distance_km
        if trip.planned_cost is None and eval_resp.expected_total_cost is not None:
            trip.planned_cost = eval_resp.expected_total_cost
        if trip.planned_fuel_liters is None and eval_resp.expected_fuel_liters is not None:
            trip.planned_fuel_liters = eval_resp.expected_fuel_liters
        if trip.route_duration_hours is None and eval_resp.expected_duration_hours is not None:
            trip.route_duration_hours = eval_resp.expected_duration_hours
        if trip.route_toll_estimate is None and eval_resp.expected_toll is not None:
            trip.route_toll_estimate = eval_resp.expected_toll
    except Exception as e:
        import logging
        logging.getLogger(__name__).error(f"Failed to calculate pre-trip intelligence: {e}")
        
    db.add(trip)
    await db.flush()

    # Automatically persist initial RouteVersion (v1) if coordinates are available
    if trip.origin_lat and trip.destination_lat:
        try:
            from services.route_version_service import RouteVersionService
            from models.route_domain import RouteVersionStatus
            version_service = RouteVersionService(db)
            route_option_data = {
                "polyline": trip.route_polyline or "",
                "distance_km": trip.route_distance_km or trip.planned_distance or 0.0,
                "duration_hours": trip.route_duration_hours or 0.0,
                "duration_seconds": int((trip.route_duration_hours or 0.0) * 3600),
                "toll_cost_estimate": trip.route_toll_estimate,
                "provider": trip.route_provider or "google",
                "category": "RECOMMENDED",
                "selection_reason": "Initial planned route on dispatch",
            }
            if not route_option_data["polyline"]:
                from services.routing.engine import RoutingEngine
                from services.routing.schemas import RouteCalculationInput
                r_engine = RoutingEngine()
                r_out = await r_engine.calculate_routes(RouteCalculationInput(
                    origin_lat=trip.origin_lat,
                    origin_lng=trip.origin_lng,
                    destination_lat=trip.destination_lat,
                    destination_lng=trip.destination_lng,
                    vehicle_id=trip.vehicle_id,
                ))
                rec = r_out.recommended_route
                route_option_data["polyline"] = rec.polyline
                route_option_data["distance_km"] = rec.distance_km
                route_option_data["duration_hours"] = rec.duration_hours
                route_option_data["duration_seconds"] = rec.duration_seconds
                route_option_data["toll_cost_estimate"] = rec.toll_estimate
                route_option_data["provider"] = rec.provider
                trip.route_polyline = rec.polyline
                if trip.route_distance_km is None and rec.distance_km is not None:
                    trip.route_distance_km = rec.distance_km
                if trip.planned_distance is None and rec.distance_km is not None:
                    trip.planned_distance = rec.distance_km
                if trip.route_duration_hours is None and rec.duration_hours is not None:
                    trip.route_duration_hours = rec.duration_hours
                if trip.route_provider is None and rec.provider:
                    trip.route_provider = rec.provider

            await version_service.persist_route_version(
                trip_id=trip.id,
                company_id=current_user.company_id,
                route_option_data=route_option_data,
                status=RouteVersionStatus.APPROVED,
                approved_by_user_id=current_user.id,
                selection_reason="Initial route created during trip dispatch."
            )
        except Exception as e:
            import logging
            logging.getLogger(__name__).warning(f"Could not persist initial route version for trip #{trip.id}: {e}")
    
    # Authoritative OperationalEvent emissions
    event_created = create_trip_operational_event(
        company_id=current_user.company_id,
        event_type=EventType.TRIP_CREATED,
        trip_business_id=trip.trip_id,
        payload={
            "origin_location": trip.origin_location,
            "origin_lat": trip.origin_lat,
            "origin_lng": trip.origin_lng,
            "origin_place_id": trip.origin_place_id,
            "origin_address": trip.origin_address,
            "destination_location": trip.destination_location,
            "destination_lat": trip.destination_lat,
            "destination_lng": trip.destination_lng,
            "destination_place_id": trip.destination_place_id,
            "destination_address": trip.destination_address,
            "route_distance_km": trip.route_distance_km,
            "route_duration_hours": trip.route_duration_hours,
            "route_toll_estimate": trip.route_toll_estimate,
            "route_provider": trip.route_provider,
            "route_polyline": trip.route_polyline,
            "waypoints": trip.waypoints,
            "vehicle_id": trip.vehicle_id,
            "driver_id": trip.driver_id,
            "planned_distance": trip.planned_distance,
            "revenue": trip.revenue,
            "planned_cost": trip.planned_cost,
        },
        created_by=str(current_user.id)
    )
    db.add(event_created)

    if payload.driver_id:
        event_driver = create_trip_operational_event(
            company_id=current_user.company_id,
            event_type=EventType.TRIP_DRIVER_ASSIGNED,
            trip_business_id=trip.trip_id,
            payload={"driver_id": payload.driver_id},
            created_by=str(current_user.id)
        )
        db.add(event_driver)

    if payload.vehicle_id:
        event_vehicle = create_trip_operational_event(
            company_id=current_user.company_id,
            event_type=EventType.TRIP_VEHICLE_ASSIGNED,
            trip_business_id=trip.trip_id,
            payload={"vehicle_id": payload.vehicle_id},
            created_by=str(current_user.id)
        )
        db.add(event_vehicle)
    
    if payload.driver_id:
        from models.driver_domain import Driver
        from models.notification import Notification, NotificationCategory
        driver_for_notif = await db.get(Driver, payload.driver_id)
        if driver_for_notif and driver_for_notif.user_id:
            notification = Notification(
                category=NotificationCategory.TRIP,
                title="New Trip Assigned",
                description=f"Trip {trip.origin_location} to {trip.destination_location} has been assigned to you.",
                company_id=current_user.company_id,
                user_id=driver_for_notif.user_id,
            )
            db.add(notification)
            
    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=current_user.company_id,
        actor_user=current_user,
        action="TRIP_CREATED",
        category="TRIP_MANAGEMENT",
        resource_type="TRIP",
        resource_id=str(trip.id),
        resource_name=trip.trip_id,
        new_value={
            "origin": trip.origin_location,
            "destination": trip.destination_location,
            "driver_id": trip.driver_id,
            "vehicle_id": trip.vehicle_id,
        },
    )
    await db.commit()
    await db.refresh(trip)

    await _broadcast_trip_event(current_user.company_id, "trip_created", trip)
    return TripResponse.model_validate(trip)



@router.get("/trips/search", response_model=List[TripResponse])
async def search_trips(
    search: Optional[str] = Query(None),
    status: Optional[TripStatus] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    uow: AbstractUnitOfWork = Depends(get_read_uow),
    current_user: User = Depends(require_permission("trips.view")),
    _feature: User = Depends(require_feature("trip_management")),
) -> List[TripResponse]:
    """Search for trips based on criteria."""
    service = TripService(uow)
    trips = await service.search_trips(status=status, limit=limit, offset=offset, company_id=current_user.company_id, search=search)
    return [TripResponse.model_validate(t) for t in trips]


@router.get("/trips/{trip_id}", response_model=TripResponse)
async def get_trip(
    trip_id: int, 
    uow: AbstractUnitOfWork = Depends(get_read_uow),
    current_user: User = Depends(require_permission("trips.view")),
    _feature: User = Depends(require_feature("trip_management")),
) -> TripResponse:
    """Get a single trip by ID."""
    service = TripService(uow)
    trip = await service.get_trip(trip_id)
    if not trip or trip.company_id != current_user.company_id:
        raise HTTPException(404, f"Trip {trip_id} not found")
        
    eta_session = getattr(uow, "session", getattr(uow, "_session", None))
    enriched = await _enrich_trip_responses([trip], eta_session, include_eta=True, drawer_open=True)
    return enriched[0]


@router.patch("/trips/{trip_id}", response_model=TripResponse)
async def update_trip(
    trip_id: int,
    payload: TripUpdated,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_permission("trips.update", "trips.assign")),
    _feature: User = Depends(require_feature("trip_management")),
) -> TripResponse:
    from models.trip_domain import Trip, TripStatus
    from models.vehicle_domain import Vehicle, VehicleStatus
    from models.driver_domain import Driver, DriverStatus
    from services.trip_service import validate_state_transition, create_trip_operational_event
    from models.operational_event import EventType
    from sqlalchemy import select
    from datetime import datetime, timezone

    # Lock trip row for update to ensure concurrency safety
    stmt = select(Trip).where(Trip.id == trip_id, Trip.company_id == current_user.company_id).with_for_update()
    result = await db.execute(stmt)
    trip = result.scalar_one_or_none()
    if not trip:
        raise HTTPException(404, f"Trip {trip_id} not found")

    # Terminal state protection
    if trip.status in (TripStatus.COMPLETED, TripStatus.CANCELLED):
        raise HTTPException(400, f"Cannot update a trip in terminal state '{trip.status.value}'")

    # State transition check
    if payload.status is not None and payload.status != trip.status:
        if not validate_state_transition(trip.status, payload.status):
            raise HTTPException(400, f"Invalid trip state transition from {trip.status.value} to {payload.status.value}")
        old_status = trip.status
        trip.status = payload.status
        if trip.status == TripStatus.IN_PROGRESS and not trip.actual_start_time:
            trip.actual_start_time = datetime.now(timezone.utc)
        elif trip.status == TripStatus.COMPLETED:
            if not trip.actual_end_time:
                trip.actual_end_time = datetime.now(timezone.utc)
            # Finalize telemetry immediately upon completion to freeze metrics (FG-SEC-035/052)
            from services.trip_completion_service import TripCompletionService
            completion_svc = TripCompletionService(db)
            await completion_svc.finalize_trip_telemetry(trip.id)

        # Emit corresponding event
        status_event_map = {
            TripStatus.IN_PROGRESS: EventType.TRIP_STARTED if old_status == TripStatus.CREATED else EventType.TRIP_RESUMED,
            TripStatus.PAUSED: EventType.TRIP_PAUSED,
            TripStatus.COMPLETED: EventType.TRIP_COMPLETED,
            TripStatus.CANCELLED: EventType.TRIP_CANCELLED,
        }
        event_type = status_event_map.get(payload.status)
        if event_type:
            event = create_trip_operational_event(
                company_id=current_user.company_id,
                event_type=event_type,
                trip_business_id=trip.trip_id,
                payload={"from_status": old_status.value, "to_status": payload.status.value},
                created_by=str(current_user.id)
            )
            db.add(event)

    # State checks for driver / vehicle reassignment while trip is active
    if payload.driver_id is not None and payload.driver_id != trip.driver_id:
        if trip.status in (TripStatus.IN_PROGRESS, TripStatus.PAUSED):
            raise HTTPException(400, "Cannot reassign driver while trip is active")

    if payload.vehicle_id is not None and payload.vehicle_id != trip.vehicle_id:
        if trip.status in (TripStatus.IN_PROGRESS, TripStatus.PAUSED):
            raise HTTPException(400, "Cannot reassign vehicle while trip is active")

    # Candidate values for assignment / cargo evaluation
    target_vehicle_id = payload.vehicle_id if payload.vehicle_id is not None else trip.vehicle_id
    target_driver_id = payload.driver_id if payload.driver_id is not None else trip.driver_id
    target_cargo_weight = payload.cargo_weight if payload.cargo_weight is not None else trip.cargo_weight
    target_cargo_category = payload.cargo_category if payload.cargo_category is not None else trip.cargo_category
    target_req_vc = payload.required_vehicle_class if payload.required_vehicle_class is not None else trip.required_vehicle_class
    target_req_dq = payload.required_driver_qualification if payload.required_driver_qualification is not None else trip.required_driver_qualification
    target_temp_req = payload.cargo_temperature_required if payload.cargo_temperature_required is not None else trip.cargo_temperature_required

    has_assignment_or_cargo_change = any([
        payload.vehicle_id is not None and payload.vehicle_id != trip.vehicle_id,
        payload.driver_id is not None and payload.driver_id != trip.driver_id,
        payload.cargo_weight is not None,
        payload.cargo_category is not None,
        payload.required_vehicle_class is not None,
        payload.required_driver_qualification is not None,
        payload.cargo_temperature_required is not None
    ])

    if has_assignment_or_cargo_change:
        from services.dispatch_suitability_service import DispatchSuitabilityService
        suitability_service = DispatchSuitabilityService(db)
        suit_res = await suitability_service.evaluate_dispatch_suitability(
            company_id=current_user.company_id,
            vehicle_id=target_vehicle_id,
            driver_id=target_driver_id,
            planned_start=trip.planned_start_time,
            planned_end=trip.planned_end_time,
            route_distance_km=trip.route_distance_km or trip.planned_distance,
            cargo_weight=target_cargo_weight,
            cargo_category=target_cargo_category,
            required_vehicle_class=target_req_vc,
            required_driver_qualification=target_req_dq,
            cargo_temperature_required=target_temp_req,
            exclude_trip_id=trip.id,
        )
        if suit_res.hard_failures:
            raise HTTPException(400, "; ".join(suit_res.hard_failures))

        if payload.cargo_weight is not None:
            trip.cargo_weight = payload.cargo_weight
        if payload.cargo_category is not None:
            trip.cargo_category = payload.cargo_category
        if payload.required_vehicle_class is not None:
            trip.required_vehicle_class = payload.required_vehicle_class
        if payload.required_driver_qualification is not None:
            trip.required_driver_qualification = payload.required_driver_qualification
        if payload.cargo_temperature_required is not None:
            trip.cargo_temperature_required = payload.cargo_temperature_required

    # Driver assignment / reassignment
    if payload.driver_id is not None and payload.driver_id != trip.driver_id:
        if trip.status in (TripStatus.IN_PROGRESS, TripStatus.PAUSED):
            raise HTTPException(400, "Cannot reassign driver while trip is active")

        driver = await db.get(Driver, payload.driver_id)
        if not driver or driver.company_id != current_user.company_id:
            raise HTTPException(400, "Invalid driver_id")
        if driver.status != DriverStatus.ACTIVE:
            raise HTTPException(400, f"Driver is not active (status is {driver.status.value})")

        stmt_d = select(Trip).where(
            Trip.driver_id == payload.driver_id,
            Trip.status.in_([TripStatus.IN_PROGRESS, TripStatus.PAUSED]),
            Trip.id != trip.id
        )
        if (await db.execute(stmt_d)).scalar_one_or_none():
            raise HTTPException(400, "Assigned driver already has an active trip in progress")

        trip.driver_id = payload.driver_id
        event = create_trip_operational_event(
            company_id=current_user.company_id,
            event_type=EventType.TRIP_DRIVER_ASSIGNED,
            trip_business_id=trip.trip_id,
            payload={"driver_id": payload.driver_id},
            created_by=str(current_user.id)
        )
        db.add(event)

    # Vehicle assignment / reassignment
    if payload.vehicle_id is not None and payload.vehicle_id != trip.vehicle_id:
        if trip.status in (TripStatus.IN_PROGRESS, TripStatus.PAUSED):
            raise HTTPException(400, "Cannot reassign vehicle while trip is active")

        vehicle = await db.get(Vehicle, payload.vehicle_id)
        if not vehicle or vehicle.company_id != current_user.company_id:
            raise HTTPException(400, "Invalid vehicle_id")
        if vehicle.status != VehicleStatus.ACTIVE:
            raise HTTPException(400, f"Vehicle is not eligible for dispatch (status is {vehicle.status.value})")

        stmt_v = select(Trip).where(
            Trip.vehicle_id == payload.vehicle_id,
            Trip.status.in_([TripStatus.IN_PROGRESS, TripStatus.PAUSED]),
            Trip.id != trip.id
        )
        if (await db.execute(stmt_v)).scalar_one_or_none():
            raise HTTPException(400, "Assigned vehicle already has an active trip in progress")

        trip.vehicle_id = payload.vehicle_id
        event = create_trip_operational_event(
            company_id=current_user.company_id,
            event_type=EventType.TRIP_VEHICLE_ASSIGNED,
            trip_business_id=trip.trip_id,
            payload={"vehicle_id": payload.vehicle_id},
            created_by=str(current_user.id)
        )
        db.add(event)

    if payload.waypoints is not None:
        trip.waypoints = [w.model_dump() for w in payload.waypoints]

    if payload.origin_location is not None:
        trip.origin_location = payload.origin_location
    if payload.origin_address is not None:
        trip.origin_address = payload.origin_address
    if payload.origin_place_id is not None:
        trip.origin_place_id = payload.origin_place_id
    if payload.origin_lat is not None or payload.origin_lng is not None or (
        payload.origin_place_id is not None and (trip.origin_lat is None or trip.origin_lng is None)
    ):
        o_lat, o_lng, o_pid, o_addr = await _resolve_trip_endpoint_coords(
            location_text=payload.origin_location or trip.origin_location,
            address_text=payload.origin_address or trip.origin_address,
            place_id=payload.origin_place_id or trip.origin_place_id,
            lat=payload.origin_lat,
            lng=payload.origin_lng,
            label="origin",
        )
        if o_lat is not None and o_lng is not None:
            trip.origin_lat = o_lat
            trip.origin_lng = o_lng
        if o_pid is not None:
            trip.origin_place_id = o_pid
        if o_addr is not None and trip.origin_address is None:
            trip.origin_address = o_addr

    if payload.destination_location is not None:
        trip.destination_location = payload.destination_location
    if payload.destination_address is not None:
        trip.destination_address = payload.destination_address
    if payload.destination_place_id is not None:
        trip.destination_place_id = payload.destination_place_id
    if payload.destination_lat is not None or payload.destination_lng is not None or (
        payload.destination_place_id is not None and (trip.destination_lat is None or trip.destination_lng is None)
    ):
        d_lat, d_lng, d_pid, d_addr = await _resolve_trip_endpoint_coords(
            location_text=payload.destination_location or trip.destination_location,
            address_text=payload.destination_address or trip.destination_address,
            place_id=payload.destination_place_id or trip.destination_place_id,
            lat=payload.destination_lat,
            lng=payload.destination_lng,
            label="destination",
        )
        if d_lat is not None and d_lng is not None:
            trip.destination_lat = d_lat
            trip.destination_lng = d_lng
        if d_pid is not None:
            trip.destination_place_id = d_pid
        if d_addr is not None and trip.destination_address is None:
            trip.destination_address = d_addr

    if payload.route_distance_km is not None:
        trip.route_distance_km = payload.route_distance_km
    if payload.route_duration_hours is not None:
        trip.route_duration_hours = payload.route_duration_hours
    if payload.route_toll_estimate is not None:
        trip.route_toll_estimate = payload.route_toll_estimate
    if payload.route_provider is not None:
        trip.route_provider = payload.route_provider
    if payload.route_polyline is not None:
        trip.route_polyline = payload.route_polyline
    if payload.planned_distance is not None:
        trip.planned_distance = payload.planned_distance

    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=current_user.company_id,
        actor_user=current_user,
        action="TRIP_UPDATED",
        category="TRIP_MANAGEMENT",
        resource_type="TRIP",
        resource_id=str(trip.id),
        resource_name=trip.trip_id,
        new_value={"status": trip.status.value if trip.status else None, "driver_id": trip.driver_id, "vehicle_id": trip.vehicle_id},
    )
    await db.commit()
    await db.refresh(trip)
    await _broadcast_trip_event(current_user.company_id, "trip_status_changed", trip)
    return TripResponse.model_validate(trip)


@router.post("/trips/{trip_id}/cancel", response_model=TripResponse)
async def cancel_trip(
    trip_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("trips.cancel")),
    _feature: User = Depends(require_feature("trip_management")),
) -> TripResponse:
    """
    Cancel an active or planned trip.
    Validates company ownership, state machine, releases resources,
    and records an authoritative TRIP_CANCELLED operational event.
    """
    from models.trip_domain import Trip, TripStatus
    from services.trip_service import create_trip_operational_event
    from models.operational_event import EventType
    from sqlalchemy import select

    stmt = select(Trip).where(Trip.id == trip_id, Trip.company_id == current_user.company_id).with_for_update()
    result = await db.execute(stmt)
    trip = result.scalar_one_or_none()
    if not trip:
        raise HTTPException(404, f"Trip {trip_id} not found")

    if trip.status == TripStatus.COMPLETED:
        raise HTTPException(400, "Cannot cancel an already completed trip")

    if trip.status == TripStatus.CANCELLED:
        return TripResponse.model_validate(trip)

    prev_trip_status = trip.status.value if trip.status else None
    trip.status = TripStatus.CANCELLED

    event = create_trip_operational_event(
        company_id=current_user.company_id,
        event_type=EventType.TRIP_CANCELLED,
        trip_business_id=trip.trip_id,
        payload={"reason": "Cancelled by dispatcher/admin"},
        created_by=str(current_user.id)
    )
    db.add(event)
    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=current_user.company_id,
        actor_user=current_user,
        action="TRIP_CANCELLED",
        category="TRIP_MANAGEMENT",
        resource_type="TRIP",
        resource_id=str(trip.id),
        resource_name=trip.trip_id,
        previous_value={"status": prev_trip_status},
        new_value={"status": TripStatus.CANCELLED.value},
    )
    await db.commit()
    await db.refresh(trip)
    await _broadcast_trip_event(current_user.company_id, "trip_status_changed", trip)
    return TripResponse.model_validate(trip)



@router.post("/trips/intelligence/evaluate", response_model=PreTripIntelligenceResponse)
async def evaluate_trip_intelligence(
    payload: PreTripEvaluateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_permission("trips.create", "trips.view")),
    _feature: User = Depends(require_feature("operational_intelligence")),
) -> PreTripIntelligenceResponse:
    """
    Evaluate a potential trip before creation to determine economics, risk, and TAKE/REVIEW/AVOID decision.
    """
    from services.pre_trip_intelligence import PreTripIntelligenceService
    service = PreTripIntelligenceService(db)
    return await service.evaluate_trip(payload, current_user.company_id)


@router.get("/trips/{trip_id}/intelligence/live", response_model=LiveTripIntelligenceResponse)
async def get_live_trip_intelligence(
    trip_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("trips.view")),
    _feature: User = Depends(require_feature("operational_intelligence")),
) -> LiveTripIntelligenceResponse:
    """
    Get live health (ON_TRACK/AT_RISK/CRITICAL) and projected profitability for an IN_PROGRESS trip.
    """
    from models.trip_domain import Trip
    from services.live_trip_intelligence import LiveTripIntelligenceService
    
    trip = await db.get(Trip, trip_id)
    if not trip or trip.company_id != current_user.company_id:
        raise HTTPException(404, f"Trip {trip_id} not found")
        
    service = LiveTripIntelligenceService(db)
    return await service.compute_live_health(trip)


@router.get("/trips/{trip_id}/intelligence", response_model=TripIntelligenceResponse)
async def get_trip_intelligence(
    trip_id: int,
    uow: AbstractUnitOfWork = Depends(get_read_uow),
    current_user: User = Depends(require_permission("trips.view")),
    _feature: User = Depends(require_feature("operational_intelligence")),
) -> TripIntelligenceResponse:
    """
    Get Trip Intelligence analysis for a specific trip.
    Returns profitability, cost breakdown, efficiency score,
    anomaly insights, historical comparisons, and recommendations.
    Company-scoped.
    """
    trip_service = TripService(uow)
    trip = await trip_service.get_trip(trip_id)
    if not trip or trip.company_id != current_user.company_id:
        raise HTTPException(404, f"Trip {trip_id} not found")

    intelligence_service = TripIntelligenceService(uow)
    return await intelligence_service.compute_intelligence(trip)

@router.get("/trips/{trip_id}/intelligence/snapshot", response_model=PreTripIntelligenceResponse)
async def get_trip_intelligence_snapshot(
    trip_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("trips.view")),
    _feature: User = Depends(require_feature("operational_intelligence")),
) -> PreTripIntelligenceResponse:
    """
    Get the pre-trip intelligence snapshot that was saved when the trip was created.
    """
    from models.trip_domain import Trip
    trip = await db.get(Trip, trip_id)
    if not trip or trip.company_id != current_user.company_id:
        raise HTTPException(404, f"Trip {trip_id} not found")
        
    if not trip.intelligence_snapshot:
        raise HTTPException(404, f"No intelligence snapshot available for Trip {trip_id}")
        
    return PreTripIntelligenceResponse(**trip.intelligence_snapshot)

@router.get("/vehicles/{vehicle_id}/trips", response_model=List[TripResponse])
async def get_trips_by_vehicle(
    vehicle_id: int, 
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    uow: AbstractUnitOfWork = Depends(get_read_uow),
    current_user: User = Depends(require_permission("trips.view"))
) -> List[TripResponse]:
    """Get all trips associated with a specific vehicle."""
    service = TripService(uow)
    trips = await service.get_trips_by_vehicle(vehicle_id, limit=limit, offset=offset, company_id=current_user.company_id)
    return [TripResponse.model_validate(t) for t in trips]


@router.get("/drivers/{driver_id}/trips", response_model=List[TripResponse])
async def get_trips_by_driver(
    driver_id: int, 
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    uow: AbstractUnitOfWork = Depends(get_read_uow),
    current_user: User = Depends(require_permission("trips.view"))
) -> List[TripResponse]:
    """Get all trips associated with a specific driver."""
    service = TripService(uow)
    trips = await service.get_trips_by_driver(driver_id, limit=limit, offset=offset, company_id=current_user.company_id)
    return [TripResponse.model_validate(t) for t in trips]


@router.post("/trips/{trip_id}/retry-telemetry", response_model=TripResponse)
async def retry_trip_telemetry(
    trip_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("trips.update"))
) -> TripResponse:
    """Manually trigger telemetry finalization for a completed trip.
    This is an idempotent operation that recalculates canonical GPS and fuel distances if missing.
    """
    from models.trip_domain import Trip
    from services.trip_completion_service import TripCompletionService
    
    trip = await db.get(Trip, trip_id)
    if not trip or trip.company_id != current_user.company_id:
        raise HTTPException(status_code=404, detail="Trip not found")
        
    if trip.status != TripStatus.COMPLETED:
        raise HTTPException(status_code=400, detail="Only completed trips can have telemetry finalized.")
        
    svc = TripCompletionService(db)
    await svc.finalize_trip_telemetry(trip.id)
    await db.refresh(trip)
    
    return TripResponse.model_validate(trip)


# ===========================================================================
# Best Truck & Driver Recommender (Pre-Dispatch)
# ===========================================================================

@router.post("/trips/intelligence/recommend-assets", response_model=AssetRecommendationResponse)
async def recommend_dispatch_assets(
    payload: AssetRecommendRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_permission("trips.create", "trips.view")),
    _feature: User = Depends(require_feature("operational_intelligence")),
) -> AssetRecommendationResponse:
    """Rank eligible vehicles and drivers for a candidate trip."""
    from services.dispatch_recommender_service import DispatchRecommenderService
    svc = DispatchRecommenderService(db)
    return await svc.recommend_assets(payload, current_user.company_id)


# ===========================================================================
# Per-Tenant Intelligence Configuration
# ===========================================================================

@router.get("/trips/intelligence/settings", response_model=CompanyIntelligenceSettingsSchema)
async def get_company_intelligence_settings(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("trips.view")),
    _feature: User = Depends(require_feature("operational_intelligence")),
) -> CompanyIntelligenceSettingsSchema:
    """Get company-level Trip Intelligence thresholds & assumptions."""
    from services.trip_intelligence_config import load_company_intelligence_config
    cfg = await load_company_intelligence_config(db, current_user.company_id)
    return CompanyIntelligenceSettingsSchema(
        take_margin_pct=cfg.take_margin_pct,
        review_margin_pct=cfg.review_margin_pct,
        target_margin_pct=cfg.target_margin_pct,
        default_fuel_efficiency_kmpl=cfg.default_fuel_efficiency_kmpl,
        default_fuel_price_per_liter=cfg.default_fuel_price_per_liter,
        default_toll_rate_per_km=cfg.default_toll_rate_per_km,
        default_operating_cost_per_km=cfg.default_operating_cost_per_km,
        default_driver_cost_per_day=cfg.default_driver_cost_per_day,
        default_avg_speed_kmph=cfg.default_avg_speed_kmph,
        fuel_variance_warning_pct=cfg.fuel_variance_warning_pct,
        fuel_variance_critical_pct=cfg.fuel_variance_critical_pct,
        duration_variance_warning_pct=cfg.duration_variance_warning_pct,
        duration_variance_critical_pct=cfg.duration_variance_critical_pct,
        distance_variance_warning_pct=cfg.distance_variance_warning_pct,
        cost_variance_warning_pct=cfg.cost_variance_warning_pct,
        profit_erosion_warning_pct=cfg.profit_erosion_warning_pct,
        profit_erosion_critical_pct=cfg.profit_erosion_critical_pct,
        enable_empty_return_analysis=cfg.enable_empty_return_analysis,
        enable_compliance_hard_block=cfg.enable_compliance_hard_block,
    )


@router.put("/trips/intelligence/settings", response_model=CompanyIntelligenceSettingsSchema)
async def update_company_intelligence_settings(
    payload: CompanyIntelligenceSettingsSchema,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_permission("trips.update", "company_settings.update")),
    _feature: User = Depends(require_feature("operational_intelligence")),
) -> CompanyIntelligenceSettingsSchema:
    """Update company-level Trip Intelligence thresholds & cost assumptions."""
    from sqlalchemy import select
    from models.company_intelligence_config import CompanyIntelligenceConfig

    stmt = select(CompanyIntelligenceConfig).where(
        CompanyIntelligenceConfig.company_id == current_user.company_id
    )
    row = (await db.execute(stmt)).scalars().first()
    data = payload.model_dump()
    if row is None:
        row = CompanyIntelligenceConfig(company_id=current_user.company_id, **data)
        db.add(row)
    else:
        for k, v in data.items():
            setattr(row, k, v)
    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=current_user.company_id,
        actor_user=current_user,
        action="INTELLIGENCE_SETTINGS_UPDATED",
        category="COMPANY_SETTINGS",
        resource_type="COMPANY_SETTINGS",
        resource_id=str(current_user.company_id),
        new_value=data,
    )
    await db.commit()
    await db.refresh(row)
    return CompanyIntelligenceSettingsSchema.model_validate(row)


# ===========================================================================
# Corridor Benchmark Leaderboard (25km Lane Clustering)
# ===========================================================================

@router.get("/trips/intelligence/corridor-benchmark")
async def get_corridor_benchmark(
    origin_lat: float = Query(..., ge=-90, le=90),
    origin_lng: float = Query(..., ge=-180, le=180),
    destination_lat: float = Query(..., ge=-90, le=90),
    destination_lng: float = Query(..., ge=-180, le=180),
    radius_km: float = Query(25.0, ge=1.0, le=150.0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("trips.view")),
    _feature: User = Depends(require_feature("operational_intelligence")),
):
    """Aggregate completed trip performance, avg margin, detention frequency, and top truck/driver pairs along a corridor."""
    from sqlalchemy import select, desc
    from models.trip_domain import Trip
    from models.expense_domain import Expense, ExpenseCategory, ExpenseStatus
    from models.vehicle_domain import Vehicle
    from models.driver_domain import Driver
    from services.deviation_service import haversine_distance

    stmt = (
        select(Trip)
        .where(
            Trip.company_id == current_user.company_id,
            Trip.status == TripStatus.COMPLETED,
            Trip.origin_lat.isnot(None),
            Trip.destination_lat.isnot(None),
        )
        .order_by(desc(Trip.id))
        .limit(300)
    )
    candidates = list((await db.execute(stmt)).scalars().all())

    lane_trips = []
    for t in candidates:
        o_dist = haversine_distance(origin_lat, origin_lng, t.origin_lat, t.origin_lng) / 1000.0
        d_dist = haversine_distance(destination_lat, destination_lng, t.destination_lat, t.destination_lng) / 1000.0
        if o_dist <= radius_km and d_dist <= radius_km:
            lane_trips.append(t)

    if not lane_trips:
        return {
            "sample_trips": 0,
            "radius_km": radius_km,
            "avg_distance_km": None,
            "avg_duration_hours": None,
            "avg_revenue": None,
            "avg_cost": None,
            "avg_profit": None,
            "avg_margin_pct": None,
            "detention_rate_pct": 0.0,
            "top_vehicles": [],
            "top_drivers": [],
        }

    lane_ids = [t.id for t in lane_trips]
    exp_rows = (
        await db.execute(
            select(Expense).where(
                Expense.trip_id.in_(lane_ids),
                Expense.status != ExpenseStatus.REJECTED,
            )
        )
    ).scalars().all()

    exp_by_trip: dict[int, float] = {}
    detention_trips: set[int] = set()
    for e in exp_rows:
        amt = float(e.approved_amount if (e.status == ExpenseStatus.APPROVED and e.approved_amount is not None) else e.amount or 0.0)
        exp_by_trip[e.trip_id] = exp_by_trip.get(e.trip_id, 0.0) + amt
        if e.category == ExpenseCategory.DETENTION:
            detention_trips.add(e.trip_id)

    dists, durs, revs, costs, profits, margins = [], [], [], [], [], []
    veh_stats: dict[int, dict] = {}
    drv_stats: dict[int, dict] = {}

    for t in lane_trips:
        dist = t.actual_distance or t.route_distance_km or t.planned_distance
        if dist and dist > 0:
            dists.append(float(dist))
        if t.actual_start_time and t.actual_end_time:
            s_t = t.actual_start_time.replace(tzinfo=timezone.utc) if t.actual_start_time.tzinfo is None else t.actual_start_time
            e_t = t.actual_end_time.replace(tzinfo=timezone.utc) if t.actual_end_time.tzinfo is None else t.actual_end_time
            hrs = max(0.0, (e_t - s_t).total_seconds() / 3600.0)
            if hrs > 0:
                durs.append(hrs)
        rev = float(t.revenue) if t.revenue is not None else None
        cost = exp_by_trip.get(t.id)
        if cost is None and t.planned_cost is not None:
            cost = float(t.planned_cost)
        if rev is not None:
            revs.append(rev)
        if cost is not None:
            costs.append(cost)
        margin_val = None
        if rev is not None and cost is not None and rev > 0:
            prof = rev - cost
            margin_val = (prof / rev) * 100.0
            profits.append(prof)
            margins.append(margin_val)

        if t.vehicle_id:
            vs = veh_stats.setdefault(t.vehicle_id, {"trips": 0, "margins": [], "cpks": []})
            vs["trips"] += 1
            if margin_val is not None:
                vs["margins"].append(margin_val)
            if cost is not None and dist and dist > 0:
                vs["cpks"].append(cost / dist)

        if t.driver_id:
            ds = drv_stats.setdefault(t.driver_id, {"trips": 0, "margins": []})
            ds["trips"] += 1
            if margin_val is not None:
                ds["margins"].append(margin_val)

    veh_map = {}
    if veh_stats:
        v_rows = (await db.execute(select(Vehicle).where(Vehicle.id.in_(list(veh_stats.keys()))))).scalars().all()
        veh_map = {v.id: v.registration_number for v in v_rows}

    drv_map = {}
    if drv_stats:
        d_rows = (await db.execute(select(Driver).where(Driver.id.in_(list(drv_stats.keys()))))).scalars().all()
        drv_map = {d.id: d.name for d in d_rows}

    top_vehicles = [
        {
            "vehicle_id": vid,
            "registration_number": veh_map.get(vid, f"Truck #{vid}"),
            "trips": st["trips"],
            "avg_margin_pct": round(sum(st["margins"]) / len(st["margins"]), 1) if st["margins"] else None,
            "avg_cost_per_km": round(sum(st["cpks"]) / len(st["cpks"]), 1) if st["cpks"] else None,
        }
        for vid, st in veh_stats.items()
    ]
    top_vehicles.sort(key=lambda x: (x["avg_margin_pct"] if x["avg_margin_pct"] is not None else -999, -(x["avg_cost_per_km"] or 999)), reverse=True)

    top_drivers = [
        {
            "driver_id": did,
            "name": drv_map.get(did, f"Driver #{did}"),
            "trips": st["trips"],
            "avg_margin_pct": round(sum(st["margins"]) / len(st["margins"]), 1) if st["margins"] else None,
        }
        for did, st in drv_stats.items()
    ]
    top_drivers.sort(key=lambda x: (x["avg_margin_pct"] if x["avg_margin_pct"] is not None else -999, x["trips"]), reverse=True)

    return {
        "sample_trips": len(lane_trips),
        "radius_km": radius_km,
        "avg_distance_km": round(sum(dists) / len(dists), 1) if dists else None,
        "avg_duration_hours": round(sum(durs) / len(durs), 1) if durs else None,
        "avg_revenue": round(sum(revs) / len(revs), 2) if revs else None,
        "avg_cost": round(sum(costs) / len(costs), 2) if costs else None,
        "avg_profit": round(sum(profits) / len(profits), 2) if profits else None,
        "avg_margin_pct": round(sum(margins) / len(margins), 1) if margins else None,
        "detention_rate_pct": round((len(detention_trips) / len(lane_trips)) * 100.0, 1),
        "top_vehicles": top_vehicles[:3],
        "top_drivers": top_drivers[:3],
    }


# ===========================================================================
# Chronological GPS Breadcrumb Replay & Stop Pins
# ===========================================================================

@router.get("/trips/{trip_id}/telemetry-breadcrumbs")
async def get_trip_telemetry_breadcrumbs(
    trip_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("trips.view")),
    _feature: User = Depends(require_feature("gps_tracking")),
):
    """Return chronological GPS breadcrumbs and detected stationary stops during the trip window."""
    from sqlalchemy import select, asc
    from models.trip_domain import Trip
    from models.location_tracking import DriverLocation, VehicleLocation

    trip = await db.get(Trip, trip_id)
    if not trip or trip.company_id != current_user.company_id:
        raise HTTPException(404, f"Trip {trip_id} not found")

    start_ts = trip.actual_start_time or trip.planned_start_time
    if not start_ts:
        return {"trip_id": trip.id, "total_points": 0, "points": [], "stops": []}
    if start_ts.tzinfo is None:
        start_ts = start_ts.replace(tzinfo=timezone.utc)

    end_ts = trip.actual_end_time or datetime.now(timezone.utc)
    if end_ts.tzinfo is None:
        end_ts = end_ts.replace(tzinfo=timezone.utc)

    raw_rows = []
    if trip.vehicle_id:
        stmt_v = (
            select(VehicleLocation)
            .where(
                VehicleLocation.company_id == current_user.company_id,
                VehicleLocation.vehicle_id == trip.vehicle_id,
                VehicleLocation.timestamp >= start_ts,
                VehicleLocation.timestamp <= end_ts,
            )
            .order_by(asc(VehicleLocation.timestamp))
            .limit(2000)
        )
        raw_rows = list((await db.execute(stmt_v)).scalars().all())

    if not raw_rows and trip.driver_id:
        stmt_d = (
            select(DriverLocation)
            .where(
                DriverLocation.company_id == current_user.company_id,
                DriverLocation.driver_id == trip.driver_id,
                DriverLocation.timestamp >= start_ts,
                DriverLocation.timestamp <= end_ts,
            )
            .order_by(asc(DriverLocation.timestamp))
            .limit(2000)
        )
        raw_rows = list((await db.execute(stmt_d)).scalars().all())

    # Detect stationary dwell windows (>= 10 min at <= 2 km/h)
    stops = []
    dwell_start = None
    dwell_prev = None
    for row in raw_rows:
        spd = float(row.speed or 0.0)
        ts = row.timestamp.replace(tzinfo=timezone.utc) if row.timestamp.tzinfo is None else row.timestamp
        if spd <= 2.0:
            if dwell_start is None:
                dwell_start = (row, ts)
            dwell_prev = (row, ts)
        else:
            if dwell_start and dwell_prev:
                dur_min = (dwell_prev[1] - dwell_start[1]).total_seconds() / 60.0
                if dur_min >= 10.0:
                    stops.append({
                        "lat": dwell_start[0].latitude,
                        "lng": dwell_start[0].longitude,
                        "started_at": dwell_start[1].isoformat(),
                        "ended_at": dwell_prev[1].isoformat(),
                        "duration_minutes": round(dur_min, 1),
                    })
            dwell_start = None
            dwell_prev = None

    if dwell_start and dwell_prev:
        dur_min = (dwell_prev[1] - dwell_start[1]).total_seconds() / 60.0
        if dur_min >= 10.0:
            stops.append({
                "lat": dwell_start[0].latitude,
                "lng": dwell_start[0].longitude,
                "started_at": dwell_start[1].isoformat(),
                "ended_at": dwell_prev[1].isoformat(),
                "duration_minutes": round(dur_min, 1),
            })

    # Downsample to <= 250 points for smooth map polyline rendering
    total = len(raw_rows)
    step = max(1, (total + 249) // 250)
    sampled = raw_rows[::step]
    if total > 1 and sampled[-1] is not raw_rows[-1]:
        sampled.append(raw_rows[-1])

    points = [
        {
            "lat": p.latitude,
            "lng": p.longitude,
            "speed": p.speed,
            "timestamp": p.timestamp.isoformat() if p.timestamp else None,
        }
        for p in sampled
    ]
    return {
        "trip_id": trip.id,
        "total_points": total,
        "points": points,
        "stops": stops,
    }


# ===========================================================================
# Trip Driver Advance, Wallet & Payment Settlement Summary
# ===========================================================================

@router.get("/trips/{trip_id}/settlement")
async def get_trip_settlement_summary(
    trip_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("trips.view")),
):
    """Return trip-linked driver advances, wallet payouts, expense approvals, and customer invoice balance."""
    from sqlalchemy import select, or_, desc
    from models.trip_domain import Trip
    from models.expense_domain import Expense, ExpenseStatus
    from models.payment_domain import (
        DriverAdvance,
        PaymentLifecycleStatus,
        PaymentTransaction,
        PaymentTransactionType,
    )
    from models.driver_wallet import TransactionStatus, WalletTransaction
    from models.proof_of_delivery import ProofOfDelivery

    trip = await db.get(Trip, trip_id)
    if not trip or trip.company_id != current_user.company_id:
        raise HTTPException(404, f"Trip {trip_id} not found")

    expenses = list(
        (await db.execute(select(Expense).where(Expense.trip_id == trip.id, Expense.company_id == current_user.company_id)))
        .scalars()
        .all()
    )
    approved_expenses_total = round(
        sum(float(e.approved_amount if e.approved_amount is not None else e.amount or 0.0) for e in expenses if e.status == ExpenseStatus.APPROVED),
        2,
    )
    pending_expenses_total = round(
        sum(float(e.amount or 0.0) for e in expenses if e.status in (ExpenseStatus.PENDING, ExpenseStatus.SUBMITTED)),
        2,
    )
    rejected_expenses_total = round(
        sum(float(e.amount or 0.0) for e in expenses if e.status == ExpenseStatus.REJECTED),
        2,
    )

    advances = list(
        (
            await db.execute(
                select(DriverAdvance)
                .where(DriverAdvance.company_id == current_user.company_id, DriverAdvance.trip_id == trip.id)
                .order_by(desc(DriverAdvance.created_at))
            )
        )
        .scalars()
        .all()
    )
    advance_disbursed_total = round(sum(float(a.disbursed_amount or a.amount or 0.0) for a in advances), 2)

    wallet_rows = []
    if trip.driver_id:
        wallet_rows = list(
            (
                await db.execute(
                    select(WalletTransaction)
                    .where(
                        WalletTransaction.company_id == current_user.company_id,
                        WalletTransaction.driver_id == trip.driver_id,
                        or_(
                            WalletTransaction.reference_id == trip.trip_id,
                            WalletTransaction.reference_id == str(trip.id),
                        ),
                    )
                    .order_by(desc(WalletTransaction.created_at))
                )
            )
            .scalars()
            .all()
        )
    wallet_advance_total = round(
        sum(
            float(w.amount or 0.0)
            for w in wallet_rows
            if w.status in (TransactionStatus.APPROVED, TransactionStatus.COMPLETED)
            and w.transaction_type.value == "ADVANCE"
        ),
        2,
    )
    total_driver_advances = round(advance_disbursed_total + wallet_advance_total, 2)

    payments = list(
        (
            await db.execute(
                select(PaymentTransaction)
                .where(PaymentTransaction.company_id == current_user.company_id, PaymentTransaction.trip_id == trip.id)
                .order_by(desc(PaymentTransaction.transaction_date))
            )
        )
        .scalars()
        .all()
    )
    completed_pay_statuses = {
        PaymentLifecycleStatus.COMPLETED,
    }
    driver_settled_total = round(
        sum(
            float(p.net_amount or 0.0)
            for p in payments
            if p.transaction_type in (PaymentTransactionType.DRIVER_SETTLEMENT, PaymentTransactionType.EXPENSE_REIMBURSEMENT)
            and p.status in completed_pay_statuses
        ),
        2,
    )
    customer_received_total = round(
        sum(
            float(p.net_amount or 0.0)
            for p in payments
            if p.transaction_type == PaymentTransactionType.CUSTOMER_RECEIPT
            and p.status in completed_pay_statuses
        ),
        2,
    )

    net_driver_payable = round(approved_expenses_total - total_driver_advances - driver_settled_total, 2)
    rev = float(trip.revenue) if trip.revenue is not None else None
    customer_receivable_balance = round(max(0.0, rev - customer_received_total), 2) if rev is not None else None

    pod_submitted = (
        await db.execute(select(ProofOfDelivery.id).where(ProofOfDelivery.trip_id == trip.id))
    ).scalar_one_or_none() is not None

    return {
        "trip_id": trip.id,
        "trip_business_id": trip.trip_id,
        "pod_submitted": pod_submitted,
        "approved_expenses_total": approved_expenses_total,
        "pending_expenses_total": pending_expenses_total,
        "rejected_expenses_total": rejected_expenses_total,
        "advance_disbursed_total": total_driver_advances,
        "driver_settled_total": driver_settled_total,
        "net_driver_payable": net_driver_payable,
        "revenue": rev,
        "customer_received_total": customer_received_total,
        "customer_receivable_balance": customer_receivable_balance,
        "advances": [
            {
                "id": a.id,
                "business_id": a.business_id,
                "amount": float(a.amount or 0.0),
                "disbursed_amount": float(a.disbursed_amount or 0.0),
                "purpose": a.purpose.value if hasattr(a.purpose, "value") else str(a.purpose),
                "status": a.status.value if hasattr(a.status, "value") else str(a.status),
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in advances
        ],
        "wallet_transactions": [
            {
                "id": w.id,
                "transaction_type": w.transaction_type.value if hasattr(w.transaction_type, "value") else str(w.transaction_type),
                "amount": float(w.amount or 0.0),
                "status": w.status.value if hasattr(w.status, "value") else str(w.status),
                "description": w.description,
                "created_at": w.created_at.isoformat() if w.created_at else None,
            }
            for w in wallet_rows
        ],
        "payment_transactions": [
            {
                "id": p.id,
                "business_id": p.business_id,
                "transaction_type": p.transaction_type.value if hasattr(p.transaction_type, "value") else str(p.transaction_type),
                "recipient_name": p.recipient_name,
                "net_amount": float(p.net_amount or 0.0),
                "status": p.status.value if hasattr(p.status, "value") else str(p.status),
                "transaction_date": p.transaction_date.isoformat() if p.transaction_date else None,
            }
            for p in payments
        ],
    }


# ===========================================================================
# Verification Bundle (POD, Start Selfie, Inspections)
# ===========================================================================

@router.get("/trips/{trip_id}/verification")
async def get_trip_verification_bundle(
    trip_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("trips.view")),
):
    """Retrieve Proof of Delivery, start selfie, and vehicle inspections for a trip."""
    from sqlalchemy import select, desc
    from models.trip_domain import Trip
    from models.proof_of_delivery import ProofOfDelivery
    from models.trip_start_selfie import TripStartSelfie
    from models.vehicle_inspection import VehicleInspection

    trip = await db.get(Trip, trip_id)
    if not trip or trip.company_id != current_user.company_id:
        raise HTTPException(404, f"Trip {trip_id} not found")

    pod_row = (
        await db.execute(
            select(ProofOfDelivery).where(
                ProofOfDelivery.trip_id == trip.id,
                ProofOfDelivery.company_id == current_user.company_id,
            )
        )
    ).scalars().first()

    selfie_row = (
        await db.execute(
            select(TripStartSelfie)
            .where(
                TripStartSelfie.trip_id == trip.id,
                TripStartSelfie.company_id == current_user.company_id,
            )
            .order_by(desc(TripStartSelfie.captured_at))
            .limit(1)
        )
    ).scalars().first()

    inspections = []
    if trip.vehicle_id:
        ref_start = (trip.actual_start_time or trip.planned_start_time or trip.created_at or datetime.now(timezone.utc)) - timedelta(hours=24)
        insp_stmt = (
            select(VehicleInspection)
            .where(
                VehicleInspection.vehicle_id == trip.vehicle_id,
                VehicleInspection.company_id == current_user.company_id,
                VehicleInspection.created_at >= ref_start,
            )
            .order_by(desc(VehicleInspection.created_at))
            .limit(5)
        )
        inspections = [
            {
                "id": ins.id,
                "inspection_type": ins.inspection_type.value if hasattr(ins.inspection_type, "value") else str(ins.inspection_type),
                "overall_status": ins.overall_status.value if hasattr(ins.overall_status, "value") else str(ins.overall_status),
                "items": ins.items or [],
                "notes": ins.notes,
                "created_at": ins.created_at.isoformat() if ins.created_at else None,
            }
            for ins in (await db.execute(insp_stmt)).scalars().all()
        ]

    from services.file_upload_service import storage_service

    def _sign_if_needed(val: Optional[str]) -> Optional[str]:
        if not val:
            return None
        if not str(val).startswith("http://") and not str(val).startswith("https://"):
            return storage_service.create_signed_url(val, expected_company_id=current_user.company_id) or val
        return val

    pod_data = None
    if pod_row:
        pod_data = {
            "id": pod_row.id,
            "signature_url": _sign_if_needed(pod_row.signature_url),
            "photos": [_sign_if_needed(p) for p in (pod_row.photos or []) if p],
            "invoice_url": _sign_if_needed(pod_row.invoice_url),
            "remarks": pod_row.remarks,
            "receiver_name": pod_row.receiver_name,
            "created_at": pod_row.created_at.isoformat() if getattr(pod_row, "created_at", None) else None,
        }

    selfie_url = _sign_if_needed(selfie_row.selfie_url if selfie_row else trip.start_selfie_url)
    selfie_data = (
        {
            "selfie_url": selfie_url,
            "verification_status": selfie_row.verification_status if selfie_row else "RECORDED",
            "captured_at": selfie_row.captured_at.isoformat() if selfie_row and selfie_row.captured_at else None,
        }
        if selfie_url
        else None
    )

    missing_items = []
    if not pod_data:
        missing_items.append("Proof of Delivery (POD)")
    elif not pod_data.get("signature_url") and not pod_data.get("invoice_url"):
        missing_items.append("Customer Signature or Delivery Invoice")

    return {
        "trip_id": trip.id,
        "trip_business_id": trip.trip_id,
        "pod": pod_data,
        "start_selfie": selfie_data,
        "inspections": inspections,
        "settlement_readiness": {
            "ready": len(missing_items) == 0,
            "missing_items": missing_items,
        },
    }


# ===========================================================================
# Shareable Live Consignee Tracking Link
# ===========================================================================

@router.post("/trips/{trip_id}/tracking-link")
async def create_or_get_tracking_link(
    trip_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("trips.update")),
    _feature: User = Depends(require_feature("route_history")),
):
    """Generate or retrieve a scoped read-only public tracking link for consignee visibility."""
    from models.trip_domain import Trip
    trip = await db.get(Trip, trip_id)
    if not trip or trip.company_id != current_user.company_id:
        raise HTTPException(404, f"Trip {trip_id} not found")

    now = datetime.now(timezone.utc)
    exp = trip.tracking_share_expires_at
    if exp and exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)

    if not trip.tracking_share_token or (exp and exp < now):
        trip.tracking_share_token = secrets.token_urlsafe(24)
        trip.tracking_share_expires_at = now + timedelta(days=7)
        await db.commit()
        await db.refresh(trip)

    return {
        "token": trip.tracking_share_token,
        "expires_at": trip.tracking_share_expires_at.isoformat() if trip.tracking_share_expires_at else None,
        "share_path": f"/track/{trip.tracking_share_token}",
    }


@router.delete("/trips/{trip_id}/tracking-link")
async def revoke_tracking_link(
    trip_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("trips.update")),
    _feature: User = Depends(require_feature("route_history")),
):
    """Revoke the public tracking link for a trip."""
    from models.trip_domain import Trip
    trip = await db.get(Trip, trip_id)
    if not trip or trip.company_id != current_user.company_id:
        raise HTTPException(404, f"Trip {trip_id} not found")

    trip.tracking_share_token = None
    trip.tracking_share_expires_at = None
    await db.commit()
    return {"revoked": True}


@limiter.limit("30/minute")
async def _public_track_rate_limit(request: Request) -> None:
    """Enforce per-IP rate limit on unauthenticated tracking links without breaking direct Python callers."""
    return None


@router.get("/public/track/{token}")
async def public_track_trip(
    token: str,
    db: AsyncSession = Depends(get_db),
    _: None = Depends(_public_track_rate_limit),
):
    """Public unauthenticated read-only consignee tracking view strictly scoped by token."""
    from sqlalchemy import select
    from models.trip_domain import Trip
    from models.proof_of_delivery import ProofOfDelivery

    if not token or len(token) < 16:
        raise HTTPException(404, "Invalid tracking token")

    trip = (
        await db.execute(select(Trip).where(Trip.tracking_share_token == token))
    ).scalars().first()
    if not trip:
        raise HTTPException(404, "Tracking link not found or revoked")

    now = datetime.now(timezone.utc)
    exp = trip.tracking_share_expires_at
    if exp:
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp < now:
            raise HTTPException(410, "Tracking link has expired")

    enriched = (await _enrich_trip_responses([trip], db, include_eta=True))[0]
    pod_exists = (
        await db.execute(
            select(ProofOfDelivery.id).where(ProofOfDelivery.trip_id == trip.id)
        )
    ).scalar_one_or_none() is not None

    # Strictly return only safe consignee shipment tracking metadata (zero financials/PII)
    return {
        "trip_id": trip.trip_id,
        "status": trip.status.value,
        "origin_location": trip.origin_location,
        "origin_lat": trip.origin_lat,
        "origin_lng": trip.origin_lng,
        "destination_location": trip.destination_location,
        "destination_lat": trip.destination_lat,
        "destination_lng": trip.destination_lng,
        "route_polyline": trip.route_polyline,
        "distance_km": trip.actual_distance or trip.route_distance_km or trip.planned_distance,
        "progress_pct": enriched.progress_pct,
        "current_lat": enriched.current_lat,
        "current_lng": enriched.current_lng,
        "estimated_arrival_time": enriched.estimated_arrival_time.isoformat() if enriched.estimated_arrival_time else None,
        "actual_start_time": trip.actual_start_time.isoformat() if trip.actual_start_time else None,
        "actual_end_time": trip.actual_end_time.isoformat() if trip.actual_end_time else None,
        "planned_end_time": trip.planned_end_time.isoformat() if trip.planned_end_time else None,
        "receiver_city": trip.receiver_city,
        "truck_plate": enriched.truck_plate,
        "pod_submitted": pod_exists,
    }


# ===========================================================================
# Centralized Trip Document Management & Server-Side PDF Generation
# ===========================================================================

_TRIP_SUPPORTED_PDF_TEMPLATES = [
    {"template_type": "LORRY_RECEIPT", "label": "Lorry Receipt (LR)", "group": "DISPATCH", "category": "LR"},
    {"template_type": "DELIVERY_CHALLAN", "label": "Delivery / Dispatch Challan", "group": "DISPATCH", "category": "DISPATCH_CHALLAN"},
    {"template_type": "DRIVER_TRIP_SHEET", "label": "Driver Trip Sheet", "group": "DISPATCH", "category": "DRIVER_TRIP_SHEET"},
    {"template_type": "FREIGHT_INVOICE", "label": "Tax / Freight Invoice", "group": "FINANCIAL", "category": "FREIGHT_INVOICE"},
    {"template_type": "EXPENSE_REPORT", "label": "Expense Report", "group": "FINANCIAL", "category": "EXPENSE_REPORT"},
    {"template_type": "LOADING_UNLOADING_REPORT", "label": "Loading & Unloading Report", "group": "LOADING", "category": "LOADING_UNLOADING_REPORT"},
    {"template_type": "POD_CERTIFICATE", "label": "Proof of Delivery (POD)", "group": "DELIVERY", "category": "POD_CERTIFICATE"},
    {"template_type": "TRIP_SUMMARY", "label": "Trip Summary", "group": "DELIVERY", "category": "TRIP_SUMMARY"},
]

_AVAILABILITY_CATALOG = [
    ("LR", "Lorry Receipt (LR)", "DISPATCH", True, "LORRY_RECEIPT"),
    ("DISPATCH_CHALLAN", "Dispatch / Delivery Challan", "DISPATCH", True, "DELIVERY_CHALLAN"),
    ("DRIVER_TRIP_SHEET", "Driver Trip Sheet", "DISPATCH", True, "DRIVER_TRIP_SHEET"),
    ("FREIGHT_INVOICE", "Freight Invoice", "FINANCIAL", True, "FREIGHT_INVOICE"),
    ("EXPENSE_REPORT", "Expense Report", "FINANCIAL", True, "EXPENSE_REPORT"),
    ("TRIP_SELFIE", "Trip Start Selfie", "DRIVER", False, None),
    ("DRIVER_SIGNATURE", "Driver Signature", "DRIVER", False, None),
    ("LOADING_PHOTO", "Loading Photos", "LOADING", False, None),
    ("LOADING_UNLOADING_REPORT", "Loading & Unloading Report", "LOADING", True, "LOADING_UNLOADING_REPORT"),
    ("POD", "Proof of Delivery (POD)", "DELIVERY", True, "POD_CERTIFICATE"),
    ("RECEIVER_SIGNATURE", "Receiver Signature", "DELIVERY", False, None),
    ("DELIVERY_PHOTO", "Delivery Photos", "DELIVERY", False, None),
    ("TRIP_SUMMARY", "Trip Summary", "DELIVERY", True, "TRIP_SUMMARY"),
    ("EWAY_BILL", "E-Way Bill", "COMPLIANCE", False, None),
]


@router.get("/trips/{trip_id}/documents")
async def list_trip_documents(
    trip_id: int,
    include_superseded: bool = Query(False),
    group: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    include_signed_urls: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_permission("trips.view", "documents.view")),
):
    """
    List all documents belonging exclusively to this trip, grouped by category,
    along with an availability matrix (Generated / Uploaded / Captured / Pending).
    Reads strictly from database metadata (no storage binary downloads or blocking signed-URL calls by default).
    """
    import time
    import logging
    from sqlalchemy import select
    from models.trip_domain import Trip
    from models.driver_domain import Driver
    from models.proof_of_delivery import ProofOfDelivery
    from schemas.document import TripDocumentsListResponse, TripDocumentAvailabilityItem
    from services.document_service import DocumentService
    from services.document_taxonomy import (
        TRIP_DOCUMENT_GROUPS,
        normalize_category_token,
        resolve_trip_group,
    )

    started = time.perf_counter()
    trip_row = (
        await db.execute(
            select(Trip.id, Trip.trip_id, Trip.lr_number, Trip.company_id, Trip.driver_id).where(Trip.id == trip_id)
        )
    ).first()
    if not trip_row or (current_user.role != UserRole.SUPER_ADMIN and trip_row.company_id != current_user.company_id):
        raise HTTPException(status_code=404, detail=f"Trip {trip_id} not found")

    if current_user.role == UserRole.DRIVER:
        drv_id = (
            await db.execute(select(Driver.id).where(Driver.user_id == current_user.id))
        ).scalar_one_or_none()
        if not drv_id or trip_row.driver_id != drv_id:
            raise HTTPException(status_code=403, detail="Drivers can only view documents for their assigned trips.")

    doc_service = DocumentService(db)
    all_trip_docs = await doc_service.list_documents(
        company_id=trip_row.company_id,
        trip_id=trip_row.id,
        include_superseded=include_superseded,
        exclude_trip_from_driver=False,
        include_signed_urls=include_signed_urls,
        limit=500,
    )

    # Filter view list if optional category/group/search filters provided
    filtered_docs = list(all_trip_docs)
    if group and group.upper() != "ALL":
        grp_u = group.strip().upper()
        filtered_docs = [
            d for d in filtered_docs
            if (d.document_group or resolve_trip_group(d.category)).upper() == grp_u
        ]
    if category and category.upper() != "ALL":
        cat_u = normalize_category_token(category)
        filtered_docs = [d for d in filtered_docs if normalize_category_token(d.category) == cat_u]
    if search and search.strip():
        q = search.strip().lower()
        filtered_docs = [
            d for d in filtered_docs
            if q in (d.name or "").lower()
            or q in (d.original_filename or "").lower()
            or q in (d.category or "").lower()
            or q in (d.document_number or "").lower()
        ]

    # Build group buckets using current documents
    grouped: dict[str, list] = {g: [] for g in TRIP_DOCUMENT_GROUPS}
    for d in filtered_docs:
        grp = (d.document_group or resolve_trip_group(d.category)).upper()
        if grp not in grouped:
            grouped[grp] = []
        grouped[grp].append(d)

    # Build availability summary from active (is_current) docs
    current_docs = [d for d in all_trip_docs if d.is_current]
    has_pod_record = (
        await db.execute(select(ProofOfDelivery.id).where(ProofOfDelivery.trip_id == trip_row.id).limit(1))
    ).scalar_one_or_none() is not None

    availability = []
    for key, label, grp, can_gen, tpl in _AVAILABILITY_CATALOG:
        alias_set = {key}
        if key == "POD":
            alias_set.update({"POD", "POD_CERTIFICATE", "POD_PDF", "PROOF_OF_DELIVERY"})
        elif key == "RECEIVER_SIGNATURE":
            alias_set.update({"RECEIVER_SIGNATURE", "SIGNATURE", "CUSTOMER_SIGNATURE"})
        elif key == "DELIVERY_PHOTO":
            alias_set.update({"DELIVERY_PHOTO", "DELIVERY_PHOTOS", "POD_PHOTO"})
        elif key == "LOADING_PHOTO":
            alias_set.update({"LOADING_PHOTO", "LOADING_PHOTOS"})
        elif key == "DISPATCH_CHALLAN":
            alias_set.update({"DISPATCH_CHALLAN", "DELIVERY_CHALLAN", "CHALLAN"})
        elif key == "FREIGHT_INVOICE":
            alias_set.update({"FREIGHT_INVOICE", "TAX_INVOICE", "INVOICE"})
        elif key == "LR":
            alias_set.update({"LR", "LORRY_RECEIPT", "LR_PDF"})

        matched = [d for d in current_docs if normalize_category_token(d.category) in alias_set]
        if matched:
            latest = matched[0]
            if latest.is_generated:
                status_str = "GENERATED"
            elif key in ("RECEIVER_SIGNATURE", "DRIVER_SIGNATURE", "TRIP_SELFIE"):
                status_str = "CAPTURED"
            else:
                status_str = "UPLOADED"
            availability.append(
                TripDocumentAvailabilityItem(
                    key=key,
                    label=label,
                    group=grp,
                    status=status_str,
                    count=len(matched),
                    latest_document_id=latest.id,
                    version=latest.version,
                    can_generate=can_gen,
                    template_type=tpl,
                )
            )
        elif key == "POD" and has_pod_record:
            availability.append(
                TripDocumentAvailabilityItem(
                    key=key,
                    label=label,
                    group=grp,
                    status="UPLOADED",
                    count=1,
                    can_generate=can_gen,
                    template_type=tpl,
                )
            )
        else:
            availability.append(
                TripDocumentAvailabilityItem(
                    key=key,
                    label=label,
                    group=grp,
                    status="PENDING",
                    count=0,
                    can_generate=can_gen,
                    template_type=tpl,
                )
            )

    elapsed_ms = (time.perf_counter() - started) * 1000.0
    logging.getLogger("fleetguard.trip_docs").info(
        "Listed trip documents trip_id=%s count=%d elapsed_ms=%.1f",
        trip_row.id,
        len(filtered_docs),
        elapsed_ms,
    )

    return TripDocumentsListResponse(
        trip_id=trip_row.id,
        trip_business_id=trip_row.trip_id,
        lr_number=trip_row.lr_number,
        documents=filtered_docs,
        groups=grouped,
        availability=availability,
        supported_templates=_TRIP_SUPPORTED_PDF_TEMPLATES,
    )


@router.post("/trips/{trip_id}/documents/generate")
async def generate_trip_document(
    trip_id: int,
    payload: "DocumentGenerateRequest",
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_permission("trips.update", "documents.upload")),
):
    """
    Generate a genuine A4 PDF document (LR, Challan, Freight Invoice, POD Certificate,
    Trip Summary, Loading/Unloading Report, Expense Report, or Driver Trip Sheet)
    from authoritative backend records and link it to the trip with version history.
    """
    from sqlalchemy import select, func
    from models.trip_domain import Trip
    from models.document import Document
    from services.document_service import DocumentService, enrich_document_response
    from services.document_taxonomy import (
        TEMPLATE_TO_DOCUMENT_CATEGORY,
        canonicalize_pdf_template,
    )
    from services.pdf_generation_service import PdfGenerationService, PdfValidationError
    from services.file_upload_service import storage_service

    if current_user.role == UserRole.DRIVER:
        raise HTTPException(status_code=403, detail="Drivers cannot generate official company trip documents.")

    trip = await db.get(Trip, trip_id)
    if not trip or (current_user.role != UserRole.SUPER_ADMIN and trip.company_id != current_user.company_id):
        raise HTTPException(status_code=404, detail=f"Trip {trip_id} not found")

    canon_tpl = canonicalize_pdf_template(payload.template_type)
    if not canon_tpl:
        raise HTTPException(status_code=400, detail=f"Unsupported PDF template '{payload.template_type}'.")

    target_category = TEMPLATE_TO_DOCUMENT_CATEGORY[canon_tpl]

    existing_current = (
        await db.execute(
            select(Document)
            .where(
                Document.company_id == trip.company_id,
                Document.trip_id == trip.id,
                func.upper(Document.category) == target_category,
                Document.is_current == True,
            )
            .order_by(Document.version.desc(), Document.created_at.desc())
            .limit(1)
        )
    ).scalars().first()

    if existing_current and not payload.force_regenerate:
        signed = storage_service.create_signed_url(
            existing_current.storage_path, expected_company_id=existing_current.company_id
        )
        return enrich_document_response(existing_current, signed)

    next_version = (existing_current.version + 1) if existing_current else 1
    pdf_service = PdfGenerationService(db)
    actor_name = getattr(current_user, "name", None) or getattr(current_user, "email", None) or f"User #{current_user.id}"

    try:
        generated = await pdf_service.generate_trip_pdf(
            trip_id=trip.id,
            company_id=trip.company_id,
            template_type=canon_tpl,
            generated_by_name=actor_name,
            version=next_version,
            options=payload.model_dump(exclude={"template_type", "force_regenerate"}, exclude_none=True),
        )
    except PdfValidationError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    doc_service = DocumentService(db)
    doc_resp = await doc_service.create_from_bytes(
        data=generated.pdf_bytes,
        filename=generated.filename,
        content_type="application/pdf",
        uploaded_by=str(current_user.id),
        company_id=trip.company_id,
        name=generated.title,
        category=generated.category,
        target_type="TRIP",
        target_id=str(trip.id),
        trip_id=trip.id,
        driver_id=trip.driver_id,
        vehicle_id=trip.vehicle_id,
        document_number=generated.document_number,
        verification_code=generated.verification_code,
        is_generated=True,
        document_metadata={
            "template_type": generated.template_type,
            "lr_number": trip.lr_number,
            "trip_business_id": trip.trip_id,
            "generated_by": actor_name,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "options": payload.model_dump(exclude={"force_regenerate"}, exclude_none=True),
        },
        document_status="GENERATED",
    )

    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=trip.company_id,
        actor_user=current_user,
        action="DOCUMENT_GENERATED",
        category="DOCUMENTS_COMPLIANCE",
        resource_type="DOCUMENT",
        resource_id=str(doc_resp.id),
        resource_name=doc_resp.name,
        new_value={
            "trip_id": trip.id,
            "template_type": generated.template_type,
            "version": doc_resp.version,
            "document_number": generated.document_number,
        },
    )
    await db.commit()
    return doc_resp


@router.post("/trips/{trip_id}/documents/upload", status_code=status.HTTP_201_CREATED)
async def upload_trip_document(
    trip_id: int,
    file: UploadFile = File(...),
    category: str = Form("OTHER"),
    name: Optional[str] = Form(None),
    document_number: Optional[str] = Form(None),
    notes: Optional[str] = Form(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Upload a physical document or photo directly linked to a specific trip."""
    from models.trip_domain import Trip
    from models.driver_domain import Driver
    from services.document_service import DocumentService
    from services.document_taxonomy import normalize_category_token, resolve_trip_group

    trip = await db.get(Trip, trip_id)
    if not trip or (current_user.role != UserRole.SUPER_ADMIN and trip.company_id != current_user.company_id):
        raise HTTPException(status_code=404, detail=f"Trip {trip_id} not found")

    if current_user.role == UserRole.DRIVER:
        from sqlalchemy import select
        drv = (
            await db.execute(select(Driver).where(Driver.user_id == current_user.id))
        ).scalars().first()
        if not drv or trip.driver_id != drv.id:
            raise HTTPException(status_code=403, detail="Drivers can only upload documents to their own assigned trips.")
    elif current_user.role not in _TRIP_FINANCE_ROLES:
        # Fallback RBAC check for custom company roles
        perm_check = require_any_permission("documents.upload", "trips.update")
        await perm_check(user=current_user, db=db)

    if not file.filename:
        raise HTTPException(status_code=400, detail="File must have a filename.")

    norm_cat = normalize_category_token(category) or "OTHER"
    group = resolve_trip_group(norm_cat)
    doc_service = DocumentService(db)
    doc_resp = await doc_service.upload_document(
        file=file,
        uploaded_by=str(current_user.id),
        company_id=trip.company_id,
        name=name or f"{norm_cat.replace('_', ' ').title()} ({trip.trip_id})",
        category=norm_cat,
        target_id=str(trip.id),
        target_type="TRIP",
        trip_id=trip.id,
        driver_id=trip.driver_id,
        vehicle_id=trip.vehicle_id,
        document_number=document_number.strip() if document_number else None,
        is_non_expiring=True,
        non_expiring_justification="Trip operational attachment",
        non_expiring_authorized_by=f"{current_user.role.value}:{current_user.id}",
        document_metadata={"notes": notes} if notes else None,
        document_group=group,
        document_status="UPLOADED",
    )

    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=trip.company_id,
        actor_user=current_user,
        action="TRIP_DOCUMENT_UPLOADED",
        category="DOCUMENTS_COMPLIANCE",
        resource_type="DOCUMENT",
        resource_id=str(doc_resp.id),
        resource_name=doc_resp.name,
        new_value={"trip_id": trip.id, "category": norm_cat, "group": group},
    )
    await db.commit()
    return doc_resp
