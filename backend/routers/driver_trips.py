"""
FleetGuard — Driver Trips & Assigned Vehicle Router

Provides endpoints for driver trip management, assigned vehicle viewing, and trip lifecycle actions.
Includes strict fleet isolation and mandatory selfie-with-truck verification.
"""

import logging
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status, UploadFile, File, Form, BackgroundTasks
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models.driver_domain import Driver
from models.trip_domain import Trip, TripStatus
from models.vehicle_domain import Vehicle
from models.trip_start_selfie import TripStartSelfie
from routers.driver_mobile import get_current_driver
from services.file_upload_service import storage_service
from services.trip_completion_service import TripCompletionService

logger = logging.getLogger("fleetguard.driver_trips")

router = APIRouter(prefix="/api/v1/driver-app", tags=["Driver Trips"])


# --- Schemas ---

class VehicleDetailResponse(BaseModel):
    id: int
    registration_number: str
    make: str
    model: Optional[str] = None
    year: Optional[int] = None
    tank_capacity: float
    vin: Optional[str] = None
    fuel_type: str = "DIESEL"
    insurance_status: str = "VALID"
    fitness_status: str = "VALID"
    puc_status: str = "VALID"
    permit_status: str = "NATIONAL_PERMIT"
    assigned_dispatcher: str = "Fleet Operations Center"
    image_url: Optional[str] = None
    status: str

    model_config = {"from_attributes": True}


class StopPoint(BaseModel):
    location: str
    stop_order: int
    status: str = "PENDING"  # PENDING / REACHED / COMPLETED
    lat: Optional[float] = None
    lng: Optional[float] = None


class DriverTripResponse(BaseModel):
    id: int
    trip_id: str
    status: str
    origin_location: Optional[str] = None
    destination_location: Optional[str] = None
    origin_lat: Optional[float] = None
    origin_lng: Optional[float] = None
    origin_address: Optional[str] = None
    destination_lat: Optional[float] = None
    destination_lng: Optional[float] = None
    destination_address: Optional[str] = None
    planned_distance: Optional[float] = None
    actual_distance: Optional[float] = None
    planned_start_time: Optional[datetime] = None
    actual_start_time: Optional[datetime] = None
    planned_end_time: Optional[datetime] = None
    actual_end_time: Optional[datetime] = None
    vehicle_id: Optional[int] = None
    driver_id: Optional[int] = None
    customer_name: Optional[str] = None
    customer_phone: Optional[str] = None
    customer_contact_person: Optional[str] = None
    instructions: Optional[str] = None
    eta_minutes: Optional[int] = None
    distance_remaining_km: Optional[float] = None
    stops: List[StopPoint] = []
    start_selfie_url: Optional[str] = None
    route_polyline: Optional[str] = None
    route_distance_km: Optional[float] = None
    route_duration_hours: Optional[float] = None
    route_toll_estimate: Optional[float] = None
    route_status: Optional[str] = None
    approved_route_version_id: Optional[int] = None

    model_config = {"from_attributes": True}


class DelayReportRequest(BaseModel):
    reason: str = Field(..., min_length=3)
    estimated_delay_minutes: Optional[int] = Field(None, ge=1, le=2880)


def _build_trip_response(trip: Trip, driver: Optional[Driver] = None) -> DriverTripResponse:
    waypoints = getattr(trip, "waypoints", None) or []
    stops: List[StopPoint] = [
        StopPoint(
            location=trip.origin_location or "Pickup",
            stop_order=1,
            status="COMPLETED" if trip.status in (TripStatus.IN_PROGRESS, TripStatus.PAUSED, TripStatus.DELAYED, TripStatus.COMPLETED) else "PENDING",
        )
    ]
    for idx, wp in enumerate(waypoints, start=2):
        if isinstance(wp, dict):
            wp_label = wp.get("location") or wp.get("address") or wp.get("name")
            wp_lat = wp.get("lat")
            wp_lng = wp.get("lng")
        else:
            wp_label = str(wp)
            wp_lat = None
            wp_lng = None
        stops.append(
            StopPoint(
                location=wp_label or f"Stop {idx}",
                stop_order=idx,
                status="PENDING",
                lat=wp_lat,
                lng=wp_lng,
            )
        )
    stops.append(
        StopPoint(
            location=trip.destination_location or "Delivery",
            stop_order=len(stops) + 1,
            status="COMPLETED" if trip.status == TripStatus.COMPLETED else "PENDING",
        )
    )

    signed_selfie = None
    if trip.start_selfie_url:
        signed_selfie = storage_service.create_signed_url(trip.start_selfie_url) or trip.start_selfie_url

    dist_rem: Optional[float] = None
    eta_min: Optional[int] = None
    if (
        driver is not None
        and driver.last_known_lat is not None
        and driver.last_known_lng is not None
        and trip.destination_lat is not None
        and trip.destination_lng is not None
        and trip.status in (TripStatus.IN_PROGRESS, TripStatus.PAUSED, TripStatus.DELAYED, TripStatus.ACCEPTED, TripStatus.CREATED, TripStatus.ASSIGNED)
    ):
        from infrastructure.intelligence.route_domain.checks.deviation import haversine_distance
        dist_m = haversine_distance(
            float(driver.last_known_lat),
            float(driver.last_known_lng),
            float(trip.destination_lat),
            float(trip.destination_lng),
        )
        dist_rem = round(dist_m / 1000.0, 2)
        eta_min = max(1, int(round((dist_rem / 45.0) * 60)))

    return DriverTripResponse(
        id=trip.id,
        trip_id=trip.trip_id,
        status=trip.status.value if trip.status else "CREATED",
        origin_location=trip.origin_location,
        destination_location=trip.destination_location,
        origin_lat=trip.origin_lat,
        origin_lng=trip.origin_lng,
        origin_address=trip.origin_address,
        destination_lat=trip.destination_lat,
        destination_lng=trip.destination_lng,
        destination_address=trip.destination_address,
        planned_distance=trip.planned_distance,
        actual_distance=trip.actual_distance,
        planned_start_time=trip.planned_start_time,
        actual_start_time=trip.actual_start_time,
        planned_end_time=trip.planned_end_time,
        actual_end_time=trip.actual_end_time,
        vehicle_id=trip.vehicle_id,
        driver_id=trip.driver_id,
        customer_name=trip.customer_name,
        customer_phone=trip.customer_phone,
        customer_contact_person=trip.customer_contact_person,
        instructions=trip.instructions,
        eta_minutes=eta_min,
        distance_remaining_km=dist_rem,
        stops=stops,
        start_selfie_url=signed_selfie,
        route_polyline=trip.route_polyline,
        route_distance_km=trip.route_distance_km,
        route_duration_hours=trip.route_duration_hours,
        route_toll_estimate=trip.route_toll_estimate,
        route_status=trip.route_status or "APPROVED",
        approved_route_version_id=trip.approved_route_version_id,
    )


@router.get("/trips/today", response_model=List[DriverTripResponse])
async def get_today_trips(
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
):
    """
    Get active and today's assigned trips for the authenticated driver.
    """
    from sqlalchemy import or_
    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    result = await db.execute(
        select(Trip)
        .where(
            Trip.driver_id == driver.id,
            Trip.company_id == driver.company_id,
            or_(
                Trip.status.in_([
                    TripStatus.CREATED,
                    TripStatus.ASSIGNED,
                    TripStatus.ACCEPTED,
                    TripStatus.IN_PROGRESS,
                    TripStatus.PAUSED,
                    TripStatus.DELAYED,
                    TripStatus.ON_HOLD,
                ]),
                Trip.planned_start_time >= today_start,
                Trip.actual_end_time >= today_start,
            ),
        )
        .order_by(Trip.id.desc())
    )
    trips = result.scalars().all()
    return [_build_trip_response(trip, driver=driver) for trip in trips]


@router.get("/trips/history", response_model=List[DriverTripResponse])
async def get_trip_history(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
):
    """Get full trip history for the authenticated driver."""
    result = await db.execute(
        select(Trip)
        .where(Trip.driver_id == driver.id, Trip.company_id == driver.company_id)
        .order_by(Trip.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return [_build_trip_response(t, driver=driver) for t in result.scalars().all()]


@router.get("/trips/{trip_id}", response_model=DriverTripResponse)
async def get_driver_trip(
    trip_id: int,
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
):
    """Get single assigned trip details for authenticated driver."""
    trip = await db.get(Trip, trip_id)
    if not trip or trip.driver_id != driver.id or trip.company_id != driver.company_id:
        raise HTTPException(status_code=404, detail="Trip not found")
    return _build_trip_response(trip, driver=driver)


@router.post("/trips/{trip_id}/accept", response_model=DriverTripResponse)
async def accept_trip(
    trip_id: int,
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
):
    """Acknowledge and accept an assigned trip."""
    stmt = select(Trip).where(
        Trip.id == trip_id,
        Trip.driver_id == driver.id,
        Trip.company_id == driver.company_id,
    ).with_for_update()
    trip = (await db.execute(stmt)).scalar_one_or_none()
    if trip is None:
        raise HTTPException(404, "Trip not found")
    if trip.status == TripStatus.ACCEPTED:
        return _build_trip_response(trip, driver=driver)
    if trip.status not in (TripStatus.CREATED, TripStatus.ASSIGNED):
        raise HTTPException(400, f"Cannot accept trip in status '{trip.status.value}'")

    trip.status = TripStatus.ACCEPTED
    from services.realtime_sync import emit_realtime_notification
    from models.notification import NotificationCategory
    await emit_realtime_notification(
        db,
        company_id=driver.company_id,
        category=NotificationCategory.TRIP,
        title=f"Trip {trip.trip_id} Accepted",
        description=f"Driver {driver.name} accepted trip {trip.trip_id}.",
        event_type="trip_accepted",
        payload={"trip_id": trip.id, "driver_id": driver.id, "status": "ACCEPTED"},
        reference_type="trip",
        reference_id=trip.id,
    )
    from services.audit_service import record_driver_audit_event
    await record_driver_audit_event(
        db, driver=driver, action="TRIP_ACCEPTED", category="TRIP_MANAGEMENT",
        resource_type="TRIP", resource_id=str(trip.id), resource_name=trip.trip_id,
        new_value={"status": "ACCEPTED"},
    )
    await db.commit()
    await db.refresh(trip)
    return _build_trip_response(trip, driver=driver)


@router.post("/trips/{trip_id}/delay", response_model=DriverTripResponse)
async def report_trip_delay(
    trip_id: int,
    payload: DelayReportRequest,
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
):
    """Report a delay on an assigned/in-progress trip and notify fleet management."""
    stmt = select(Trip).where(
        Trip.id == trip_id,
        Trip.driver_id == driver.id,
        Trip.company_id == driver.company_id,
    ).with_for_update()
    trip = (await db.execute(stmt)).scalar_one_or_none()
    if trip is None:
        raise HTTPException(404, "Trip not found")
    if trip.status in (TripStatus.COMPLETED, TripStatus.CANCELLED):
        raise HTTPException(400, f"Cannot report delay for {trip.status.value} trip")

    trip.status = TripStatus.DELAYED
    delay_note = payload.reason.strip()
    if payload.estimated_delay_minutes:
        delay_note = f"{delay_note} (Est. +{payload.estimated_delay_minutes} min)"

    from services.realtime_sync import emit_realtime_notification
    from models.notification import NotificationCategory
    await emit_realtime_notification(
        db,
        company_id=driver.company_id,
        category=NotificationCategory.ALERT,
        title=f"Trip {trip.trip_id} Delayed",
        description=f"Driver {driver.name} reported delay: {delay_note}",
        event_type="trip_delayed",
        payload={"trip_id": trip.id, "driver_id": driver.id, "reason": delay_note, "status": "DELAYED"},
        reference_type="trip",
        reference_id=trip.id,
    )
    await db.commit()
    await db.refresh(trip)
    return _build_trip_response(trip, driver=driver)


@router.post("/trips/{trip_id}/start-selfie")
async def upload_trip_start_selfie(
    trip_id: int,
    file: UploadFile = File(...),
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
):
    """Upload mandatory selfie-with-truck before starting a trip."""
    trip = await db.get(Trip, trip_id)
    if not trip or trip.driver_id != driver.id or trip.company_id != driver.company_id:
        raise HTTPException(status_code=404, detail="Trip not found")

    if trip.status in (TripStatus.COMPLETED, TripStatus.CANCELLED):
        raise HTTPException(status_code=400, detail=f"Cannot upload start selfie for trip in status '{trip.status.value}'")

    if not trip.vehicle_id:
        raise HTTPException(status_code=400, detail="No vehicle assigned to this trip")

    vehicle = await db.get(Vehicle, trip.vehicle_id)
    if not vehicle or vehicle.company_id != driver.company_id:
        raise HTTPException(status_code=400, detail="Assigned vehicle not found")

    # Upload selfie scoped to company & trip
    url, file_size, sha256_hex = await storage_service.upload_file_with_metadata(
        file=file,
        folder=f"trips/{trip_id}/driver",
        company_id=driver.company_id,
    )

    # Create verification record
    selfie_record = TripStartSelfie(
        trip_id=trip.id,
        driver_id=driver.id,
        vehicle_id=vehicle.id,
        company_id=driver.company_id,
        registration_number=vehicle.registration_number,
        selfie_url=url,
        verification_status="COMPLETED"
    )
    db.add(selfie_record)

    # Link into centralized Trip Documents repository
    import uuid
    from models.document import Document, DocumentStorageStatus, DocumentVerificationStatus
    selfie_doc = Document(
        id=uuid.uuid4(),
        original_filename=file.filename or f"trip_{trip.id}_start_selfie.jpg",
        mime_type=file.content_type or "image/jpeg",
        storage_path=url,
        status=DocumentStorageStatus.AVAILABLE,
        verification_status=DocumentVerificationStatus.APPROVED,
        uploaded_by=f"driver_{driver.id}",
        company_id=driver.company_id,
        name=f"Trip Start Selfie ({trip.trip_id})",
        category="TRIP_SELFIE",
        is_non_expiring=True,
        non_expiring_justification="Trip start driver identity verification",
        target_id=str(trip.id),
        target_type="TRIP",
        trip_id=trip.id,
        driver_id=driver.id,
        vehicle_id=vehicle.id,
        document_group="DRIVER",
        file_size=file_size,
        checksum_sha256=sha256_hex,
        is_current=True,
        is_generated=False,
        needs_manual_review=False,
        document_status="CAPTURED",
    )
    db.add(selfie_doc)
    
    trip.start_selfie_url = url
    await db.commit()

    return {"message": "Selfie uploaded successfully", "url": url}


@router.post("/trips/{trip_id}/start", response_model=DriverTripResponse)
async def start_trip(
    trip_id: int,
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
):
    """Start an assigned trip, requiring prior selfie verification."""
    stmt = select(Trip).where(
        Trip.id == trip_id, 
        Trip.driver_id == driver.id, 
        Trip.company_id == driver.company_id
    ).with_for_update()
    result = await db.execute(stmt)
    trip = result.scalar_one_or_none()
    if trip is None:
        raise HTTPException(404, "Trip not found")

    # Idempotent return if already IN_PROGRESS
    if trip.status == TripStatus.IN_PROGRESS:
        return _build_trip_response(trip, driver=driver)

    # Can start from CREATED, ASSIGNED, or ACCEPTED
    if trip.status not in (TripStatus.CREATED, TripStatus.ASSIGNED, TripStatus.ACCEPTED):
        raise HTTPException(400, f"Cannot start trip with status '{trip.status.value}'")

    # Check for active trips for this driver
    active_result = await db.execute(
        select(Trip).where(
            Trip.driver_id == driver.id, 
            Trip.status.in_([TripStatus.IN_PROGRESS, TripStatus.PAUSED]),
            Trip.id != trip.id
        )
    )
    if active_result.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Another trip is currently in progress")

    # Check assigned vehicle and vehicle suitability/availability
    if not trip.vehicle_id:
        raise HTTPException(status_code=400, detail="No vehicle assigned to this trip")

    from models.vehicle_domain import Vehicle, VehicleStatus
    vehicle = await db.get(Vehicle, trip.vehicle_id)
    if not vehicle or vehicle.company_id != driver.company_id:
        raise HTTPException(status_code=400, detail="Assigned vehicle not found")
    if vehicle.status != VehicleStatus.ACTIVE:
        raise HTTPException(status_code=400, detail=f"Assigned vehicle is not available for dispatch (status is {vehicle.status.value})")

    # Check active trips for this vehicle
    active_v_result = await db.execute(
        select(Trip).where(
            Trip.vehicle_id == trip.vehicle_id,
            Trip.status.in_([TripStatus.IN_PROGRESS, TripStatus.PAUSED]),
            Trip.id != trip.id
        )
    )
    if active_v_result.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Assigned vehicle is currently in use on another active trip")

    # Ensure canonical dispatch suitability (qualifications, vehicle capability, cargo compatibility, maintenance)
    from services.dispatch_suitability_service import DispatchSuitabilityService
    suitability_service = DispatchSuitabilityService(db)
    suit_res = await suitability_service.evaluate_dispatch_suitability(
        company_id=driver.company_id,
        vehicle_id=trip.vehicle_id,
        driver_id=driver.id,
        planned_start=trip.planned_start_time or datetime.now(timezone.utc),
        planned_end=trip.planned_end_time,
        route_distance_km=trip.route_distance_km or trip.planned_distance,
        cargo_weight=trip.cargo_weight,
        cargo_category=trip.cargo_category,
        required_vehicle_class=trip.required_vehicle_class,
        required_driver_qualification=trip.required_driver_qualification,
        cargo_temperature_required=trip.cargo_temperature_required,
        exclude_trip_id=trip.id,
    )
    if suit_res.hard_failures:
        raise HTTPException(status_code=400, detail="; ".join(suit_res.hard_failures))

    # Ensure selfie verification is complete
    if not trip.start_selfie_url:
        raise HTTPException(status_code=400, detail="Mandatory trip-start selfie is missing. Please upload selfie with truck first.")

    trip.status = TripStatus.IN_PROGRESS
    trip.actual_start_time = datetime.now(timezone.utc)

    from services.trip_service import create_trip_operational_event
    from models.operational_event import EventType
    event = create_trip_operational_event(
        company_id=driver.company_id,
        event_type=EventType.TRIP_STARTED,
        trip_business_id=trip.trip_id,
        payload={"actual_start_time": trip.actual_start_time.isoformat()},
        created_by=f"driver:{driver.id}"
    )
    db.add(event)
    from services.audit_service import record_driver_audit_event
    await record_driver_audit_event(
        db, driver=driver, action="TRIP_STARTED", category="TRIP_MANAGEMENT",
        resource_type="TRIP", resource_id=str(trip.id), resource_name=trip.trip_id,
        new_value={"status": "IN_PROGRESS"},
    )

    await db.commit()
    await db.refresh(trip)

    logger.info(f"Trip {trip_id} started by driver {driver.id}")
    return _build_trip_response(trip, driver=driver)


@router.post("/trips/{trip_id}/pause", response_model=DriverTripResponse)
async def pause_trip(
    trip_id: int,
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
):
    """Pause an ongoing trip."""
    stmt = select(Trip).where(
        Trip.id == trip_id, 
        Trip.driver_id == driver.id, 
        Trip.company_id == driver.company_id
    ).with_for_update()
    result = await db.execute(stmt)
    trip = result.scalar_one_or_none()
    if trip is None:
        raise HTTPException(404, "Trip not found")

    if trip.status == TripStatus.PAUSED:
        return _build_trip_response(trip, driver=driver)

    if trip.status not in (TripStatus.IN_PROGRESS, TripStatus.DELAYED):
        raise HTTPException(400, f"Cannot pause trip in status '{trip.status.value}'")

    trip.status = TripStatus.PAUSED

    from services.trip_service import create_trip_operational_event
    from models.operational_event import EventType
    event = create_trip_operational_event(
        company_id=driver.company_id,
        event_type=EventType.TRIP_PAUSED,
        trip_business_id=trip.trip_id,
        payload={},
        created_by=f"driver:{driver.id}"
    )
    db.add(event)

    await db.commit()
    await db.refresh(trip)

    return _build_trip_response(trip, driver=driver)


@router.post("/trips/{trip_id}/resume", response_model=DriverTripResponse)
async def resume_trip(
    trip_id: int,
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
):
    """Resume a paused or delayed trip."""
    stmt = select(Trip).where(
        Trip.id == trip_id, 
        Trip.driver_id == driver.id, 
        Trip.company_id == driver.company_id
    ).with_for_update()
    result = await db.execute(stmt)
    trip = result.scalar_one_or_none()
    if trip is None:
        raise HTTPException(404, "Trip not found")

    if trip.status == TripStatus.IN_PROGRESS:
        return _build_trip_response(trip, driver=driver)

    if trip.status not in (TripStatus.PAUSED, TripStatus.DELAYED, TripStatus.ON_HOLD):
        raise HTTPException(400, f"Cannot resume trip in status '{trip.status.value}'")

    trip.status = TripStatus.IN_PROGRESS

    from services.trip_service import create_trip_operational_event
    from models.operational_event import EventType
    event = create_trip_operational_event(
        company_id=driver.company_id,
        event_type=EventType.TRIP_RESUMED,
        trip_business_id=trip.trip_id,
        payload={},
        created_by=f"driver:{driver.id}"
    )
    db.add(event)

    await db.commit()
    await db.refresh(trip)

    return _build_trip_response(trip, driver=driver)


@router.post("/trips/{trip_id}/complete", response_model=DriverTripResponse)
async def complete_trip(
    trip_id: int,
    background_tasks: BackgroundTasks,
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
):
    """Complete a trip and finalize server-verified telemetry."""
    stmt = select(Trip).where(
        Trip.id == trip_id, 
        Trip.driver_id == driver.id, 
        Trip.company_id == driver.company_id
    ).with_for_update()
    result = await db.execute(stmt)
    trip = result.scalar_one_or_none()
    if trip is None:
        raise HTTPException(404, "Trip not found")

    # Idempotent return if already COMPLETED (no duplicate side-effects)
    if trip.status == TripStatus.COMPLETED:
        return _build_trip_response(trip, driver=driver)

    if trip.status not in (TripStatus.IN_PROGRESS, TripStatus.PAUSED, TripStatus.DELAYED, TripStatus.ON_HOLD):
        raise HTTPException(400, f"Cannot complete trip in status '{trip.status.value}'")

    trip.status = TripStatus.COMPLETED
    trip.actual_end_time = datetime.now(timezone.utc)

    from services.trip_service import create_trip_operational_event
    from models.operational_event import EventType
    from services.realtime_sync import emit_realtime_notification
    from models.notification import NotificationCategory
    event = create_trip_operational_event(
        company_id=driver.company_id,
        event_type=EventType.TRIP_COMPLETED,
        trip_business_id=trip.trip_id,
        payload={
            "actual_end_time": trip.actual_end_time.isoformat(),
            "actual_distance": trip.actual_distance,
        },
        created_by=f"driver:{driver.id}"
    )
    db.add(event)
    await emit_realtime_notification(
        db,
        company_id=driver.company_id,
        category=NotificationCategory.TRIP,
        title=f"Trip {trip.trip_id} Completed",
        description=f"Driver {driver.name} completed trip {trip.trip_id}.",
        event_type="trip_completed",
        payload={"trip_id": trip.id, "driver_id": driver.id, "status": "COMPLETED"},
        reference_type="trip",
        reference_id=trip.id,
    )
    from services.audit_service import record_driver_audit_event
    await record_driver_audit_event(
        db, driver=driver, action="TRIP_COMPLETED", category="TRIP_MANAGEMENT",
        resource_type="TRIP", resource_id=str(trip.id), resource_name=trip.trip_id,
        new_value={"status": "COMPLETED", "actual_distance": trip.actual_distance},
    )

    await db.commit()
    await db.refresh(trip)
    
    # Run canonical telemetry calculation in background
    background_tasks.add_task(
        TripCompletionService.run_telemetry_finalization_task,
        trip.id,
        trip.company_id,
    )

    logger.info(f"Trip {trip_id} completed by driver {driver.id}")
    return _build_trip_response(trip, driver=driver)



@router.get("/vehicle", response_model=VehicleDetailResponse)
async def get_assigned_vehicle(
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
):
    """
    Get the vehicle currently assigned to the authenticated driver.
    """
    result = await db.execute(
        select(Vehicle).where(
            Vehicle.assigned_driver_id == driver.id,
            Vehicle.company_id == driver.company_id
        ).limit(1)
    )
    vehicle = result.scalar_one_or_none()

    if vehicle is None:
        raise HTTPException(404, "No vehicle assigned to this driver")

    from services.document_expiry_service import compute_entity_doc_compliance_status

    return VehicleDetailResponse(
        id=vehicle.id,
        registration_number=vehicle.registration_number,
        make=vehicle.make,
        model=vehicle.model,
        year=vehicle.year,
        tank_capacity=vehicle.tank_capacity,
        vin=vehicle.vin,
        fuel_type=vehicle.fuel_type or "DIESEL",
        insurance_status=compute_entity_doc_compliance_status(vehicle.insurance_url, vehicle.insurance_expiry),
        fitness_status=compute_entity_doc_compliance_status(vehicle.fitness_url, vehicle.fitness_expiry),
        puc_status=compute_entity_doc_compliance_status(vehicle.puc_url, vehicle.puc_expiry),
        permit_status=compute_entity_doc_compliance_status(vehicle.permit_url, vehicle.permit_expiry),
        assigned_dispatcher="Fleet Operations Center",
        image_url=None,
        status=vehicle.status.value if vehicle.status else "ACTIVE",
    )
