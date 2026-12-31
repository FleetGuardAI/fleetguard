"""
FleetGuard — Vehicle Domain API Router
Provides REST APIs for Vehicle Business Domain CRUD operations.
"""

from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query, status, UploadFile, File, Form
from typing import List, Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db, get_read_uow
from infrastructure.uow import AbstractUnitOfWork
from services.vehicle_service import VehicleService
from models.vehicle_domain import Vehicle, VehicleStatus
from models.operational_event import OperationalEvent, EventType, EntityType, CaptureMethod
from models.location_tracking import VehicleCurrentLocation, VehicleLocation, LocationSource
from models.user import User, UserRole
from schemas.vehicle_domain import (
    BulkVehicleImportRequest,
    BulkVehicleImportResponse,
    ManualLocationCreate,
    ManualLocationResponse,
    VehicleCreate,
    VehicleResponse,
    VehicleStatusChanged,
    VehicleUpdated,
)
from schemas.vehicle_economics import VehicleEconomicsResponse, FleetRollUpResponse
from services.vehicle_economics_service import VehicleEconomicsService
from services.telemetry_resolver import TelemetryResolver
from services.auth_service import require_any_permission, require_permission
from services.subscription_service import enforce_vehicle_limit, require_feature

router = APIRouter(
    prefix="/v1",
    tags=["Vehicle Domain"],
    dependencies=[Depends(require_feature("fleet_management"))],
)


@router.get("/vehicles", response_model=List[VehicleResponse])
async def list_vehicles(
    is_active: Optional[bool] = Query(None),
    search: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    uow: AbstractUnitOfWork = Depends(get_read_uow),
    current_user: User = Depends(require_permission("vehicles.view"))
) -> List[VehicleResponse]:
    """List all vehicles with optional active, search, and status filters, enriched with live telemetry."""
    service = VehicleService(uow)
    vehicles = await service.search_vehicles(
        is_active=is_active,
        limit=limit,
        offset=offset,
        company_id=current_user.company_id,
        search=search,
        status=status
    )
    session = getattr(uow, "session", None) or getattr(uow, "_session", None)
    return await TelemetryResolver.resolve_vehicles_telemetry(session, vehicles, current_user.company_id)


@router.get("/vehicles/{vehicle_id}", response_model=VehicleResponse)
async def get_vehicle(
    vehicle_id: int,
    uow: AbstractUnitOfWork = Depends(get_read_uow),
    current_user: User = Depends(require_permission("vehicles.view"))
) -> VehicleResponse:
    """Get a single vehicle by ID enriched with multi-source live telemetry."""
    service = VehicleService(uow)
    vehicle = await service.get_vehicle(vehicle_id, company_id=current_user.company_id)
    if not vehicle:
        raise HTTPException(404, f"Vehicle {vehicle_id} not found")
    session = getattr(uow, "session", None) or getattr(uow, "_session", None)
    resolved = await TelemetryResolver.resolve_vehicles_telemetry(session, [vehicle], current_user.company_id)
    return resolved[0]


@router.post("/vehicles/{vehicle_id}/manual-location", response_model=ManualLocationResponse)
async def update_manual_location(
    vehicle_id: int,
    payload: ManualLocationCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_permission("vehicles.update", "gps_tracking.view")),
    _feature: User = Depends(require_feature("gps_tracking")),
) -> ManualLocationResponse:
    """
    Manually record or update a vehicle's location with explicit MANUAL source attribution.
    Enforces tenant isolation: vehicle must belong to current_user.company_id.
    """
    vehicle = await db.get(Vehicle, vehicle_id)
    if not vehicle or vehicle.company_id != current_user.company_id:
        raise HTTPException(status_code=404, detail=f"Vehicle {vehicle_id} not found")

    now = datetime.now(timezone.utc)
    obs_time = payload.timestamp or now
    if obs_time.tzinfo is None:
        obs_time = obs_time.replace(tzinfo=timezone.utc)

    # 1. Update or create VehicleCurrentLocation
    vcl_res = await db.execute(
        select(VehicleCurrentLocation).where(
            VehicleCurrentLocation.vehicle_id == vehicle_id,
            VehicleCurrentLocation.source == LocationSource.MANUAL
        ).limit(1)
    )
    vcl = vcl_res.scalar_one_or_none()
    meta = {
        "notes": payload.notes,
        "address": payload.address,
        "reported_by_user_id": current_user.id,
        "reported_by_email": current_user.email
    }

    if not vcl:
        vcl = VehicleCurrentLocation(
            vehicle_id=vehicle_id,
            source=LocationSource.MANUAL,
            latitude=payload.latitude,
            longitude=payload.longitude,
            speed=None,
            heading=None,
            accuracy=None,
            last_timestamp=obs_time,
            last_received_at=now,
            source_metadata=meta
        )
        db.add(vcl)
    else:
        vcl.latitude = payload.latitude
        vcl.longitude = payload.longitude
        vcl.speed = None
        vcl.heading = None
        vcl.accuracy = None
        vcl.last_timestamp = obs_time
        vcl.last_received_at = now
        vcl.source_metadata = meta

    # 2. Historical location audit log
    vl = VehicleLocation(
        vehicle_id=vehicle_id,
        company_id=current_user.company_id,
        latitude=payload.latitude,
        longitude=payload.longitude,
        speed=None,
        heading=None,
        accuracy=None,
        timestamp=obs_time,
        source=LocationSource.MANUAL,
        source_metadata=meta
    )
    db.add(vl)

    # 3. Log Operational Event
    event = OperationalEvent(
        company_id=current_user.company_id,
        event_type=EventType.VEHICLE_UPDATED,
        entity_type=EntityType.VEHICLE,
        entity_id=vehicle.registration_number,
        occurred_at=obs_time,
        capture_method=CaptureMethod.MANUAL_INPUT,
        payload={
            "action": "manual_location_update",
            "latitude": payload.latitude,
            "longitude": payload.longitude,
            "address": payload.address,
            "notes": payload.notes,
            "user_id": current_user.id
        }
    )
    db.add(event)

    await db.commit()

    return ManualLocationResponse(
        success=True,
        vehicle_id=vehicle.id,
        registration_number=vehicle.registration_number,
        latitude=payload.latitude,
        longitude=payload.longitude,
        address=payload.address,
        notes=payload.notes,
        source="MANUAL",
        timestamp=obs_time,
        message=f"Manual location recorded for vehicle {vehicle.registration_number}"
    )


@router.post("/vehicles", response_model=VehicleResponse, status_code=status.HTTP_201_CREATED)
async def create_vehicle(
    payload: VehicleCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("vehicles.create"))
) -> VehicleResponse:
    """Register a new vehicle in the database."""
    reg_num = payload.registration_number or payload.license_plate
    if not reg_num:
        raise HTTPException(status_code=400, detail="License plate / registration number is required")

    await enforce_vehicle_limit(db, company_id=current_user.company_id, additional_active=1)

    existing = await db.execute(select(Vehicle).where(Vehicle.registration_number == reg_num))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=400, detail=f"Vehicle with plate {reg_num} is already registered")

    chassis_val = payload.chassis_number or payload.vin
    vehicle = Vehicle(
        registration_number=reg_num,
        make=payload.make,
        model=payload.model,
        year=payload.year,
        vin=payload.vin or payload.chassis_number,
        chassis_number=chassis_val,
        engine_number=payload.engine_number,
        fuel_type=payload.fuel_type or "DIESEL",
        vehicle_class=payload.vehicle_class or payload.vehicle_type,
        tank_capacity=payload.tank_capacity or 400.0,
        expected_mileage_kmpl=payload.expected_mileage_kmpl,
        current_odometer=payload.current_odometer_km,
        current_odometer_km=payload.current_odometer_km,
        ownership_type=payload.ownership_type or "OWNED",
        insurance_expiry=payload.insurance_expiry,
        fitness_expiry=payload.fitness_expiry,
        puc_expiry=payload.puc_expiry,
        permit_expiry=payload.permit_expiry,
        status=VehicleStatus.ACTIVE,
        origin_type="rest_api",
        company_id=current_user.company_id
    )
    db.add(vehicle)
    await db.flush()

    staged_id = payload.rc_staged_upload_id or payload.staged_upload_id
    if staged_id:
        from services.document_link_service import promote_staged_upload
        await promote_staged_upload(
            db,
            org_id=current_user.company_id,
            upload_id=staged_id,
            entity_type="VEHICLE",
            entity_id=vehicle.id,
            doc_type="RC",
            uploaded_by=f"user_{current_user.id}",
            document_number=vehicle.registration_number,
        )

    # Log operational event
    event = OperationalEvent(
        company_id=current_user.company_id,
        event_type=EventType.VEHICLE_REGISTERED,
        entity_type=EntityType.VEHICLE,
        entity_id=vehicle.registration_number,
        occurred_at=datetime.now(timezone.utc),
        capture_method=CaptureMethod.API_INTEGRATION,
        payload={"make": vehicle.make, "registration_number": vehicle.registration_number},
    )
    db.add(event)
    await db.flush()
    from services.compliance_alert_service import scan_vehicle_compliance
    await scan_vehicle_compliance(
        db,
        org_id=current_user.company_id,
        vehicle_id=vehicle.id,
    )
    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=current_user.company_id,
        actor_user=current_user,
        action="VEHICLE_CREATED",
        category="FLEET_OPERATIONS",
        resource_type="VEHICLE",
        resource_id=str(vehicle.id),
        resource_name=vehicle.registration_number,
        new_value={"registration_number": vehicle.registration_number, "make": vehicle.make, "model": vehicle.model},
    )
    await db.commit()
    await db.refresh(vehicle)
    from services.owner_today_service import invalidate_today_feed_cache
    await invalidate_today_feed_cache(current_user.company_id)

    return VehicleResponse.model_validate(vehicle)


@router.post("/vehicles/bulk-import", response_model=BulkVehicleImportResponse, status_code=status.HTTP_201_CREATED)
async def bulk_import_vehicles(
    payload: BulkVehicleImportRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("vehicles.create")),
) -> BulkVehicleImportResponse:
    """Atomically import a batch of active vehicles while enforcing subscription vehicle capacity."""
    reg_nums: list[str] = []
    seen_plates: set[str] = set()
    for item in payload.vehicles:
        plate = (item.registration_number or item.license_plate or "").strip()
        if not plate:
            raise HTTPException(status_code=400, detail="Every vehicle in bulk import requires a registration number.")
        norm_plate = plate.upper()
        if norm_plate in seen_plates:
            raise HTTPException(status_code=400, detail=f"Duplicate registration number '{plate}' in import batch.")
        seen_plates.add(norm_plate)
        reg_nums.append(plate)

    await enforce_vehicle_limit(db, company_id=current_user.company_id, additional_active=len(payload.vehicles))

    existing_rows = (
        await db.execute(select(Vehicle.registration_number).where(Vehicle.registration_number.in_(reg_nums)))
    ).scalars().all()
    if existing_rows:
        raise HTTPException(
            status_code=400,
            detail=f"Vehicles already registered: {', '.join(sorted(existing_rows))}",
        )

    created_vehicles: list[Vehicle] = []
    for item, plate in zip(payload.vehicles, reg_nums):
        v = Vehicle(
            registration_number=plate,
            make=item.make,
            model=item.model,
            year=item.year,
            vin=item.vin,
            engine_number=item.engine_number,
            tank_capacity=item.tank_capacity or 400.0,
            status=VehicleStatus.ACTIVE,
            origin_type="bulk_import",
            company_id=current_user.company_id,
        )
        db.add(v)
        created_vehicles.append(v)

    await db.flush()
    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=current_user.company_id,
        actor_user=current_user,
        action="VEHICLES_BULK_IMPORTED",
        category="FLEET_OPERATIONS",
        resource_type="VEHICLE",
        resource_id=f"batch:{len(created_vehicles)}",
        new_value={"imported_count": len(created_vehicles), "plates": reg_nums},
    )
    await db.commit()
    for v in created_vehicles:
        await db.refresh(v)

    return BulkVehicleImportResponse(
        imported_count=len(created_vehicles),
        vehicles=[VehicleResponse.model_validate(v) for v in created_vehicles],
    )


@router.patch("/vehicles/{vehicle_id}", response_model=VehicleResponse)
async def update_vehicle(
    vehicle_id: int,
    payload: VehicleUpdated,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("vehicles.update"))
) -> VehicleResponse:
    """Update vehicle details."""
    vehicle = await db.get(Vehicle, vehicle_id)
    if not vehicle or vehicle.company_id != current_user.company_id:
        raise HTTPException(404, f"Vehicle {vehicle_id} not found")

    if payload.status is not None:
        if payload.status == VehicleStatus.ACTIVE and vehicle.status != VehicleStatus.ACTIVE:
            await enforce_vehicle_limit(db, company_id=current_user.company_id, additional_active=1)
        vehicle.status = payload.status

    if payload.license_plate:
        vehicle.registration_number = payload.license_plate
    if payload.make:
        vehicle.make = payload.make
    if payload.model:
        vehicle.model = payload.model
    if payload.year is not None:
        vehicle.year = payload.year
    if payload.tank_capacity is not None:
        vehicle.tank_capacity = payload.tank_capacity
    if payload.chassis_number is not None:
        vehicle.chassis_number = payload.chassis_number
        if not vehicle.vin:
            vehicle.vin = payload.chassis_number
    if payload.engine_number is not None:
        vehicle.engine_number = payload.engine_number
    if payload.fuel_type is not None:
        vehicle.fuel_type = payload.fuel_type
    if payload.vehicle_type is not None:
        vehicle.vehicle_class = payload.vehicle_type
    if payload.expected_mileage_kmpl is not None:
        vehicle.expected_mileage_kmpl = payload.expected_mileage_kmpl
    if payload.current_odometer_km is not None:
        vehicle.current_odometer_km = payload.current_odometer_km
        vehicle.current_odometer = payload.current_odometer_km
    if payload.ownership_type is not None:
        vehicle.ownership_type = payload.ownership_type
    if payload.ownership_info:
        vehicle.ownership_info = payload.ownership_info
    if payload.insurance_expiry is not None:
        vehicle.insurance_expiry = payload.insurance_expiry
    if payload.fitness_expiry is not None:
        vehicle.fitness_expiry = payload.fitness_expiry
    if payload.puc_expiry is not None:
        vehicle.puc_expiry = payload.puc_expiry
    if payload.permit_expiry is not None:
        vehicle.permit_expiry = payload.permit_expiry

    staged_id = payload.rc_staged_upload_id or payload.staged_upload_id
    if staged_id:
        from services.document_link_service import promote_staged_upload
        await promote_staged_upload(
            db,
            org_id=current_user.company_id,
            upload_id=staged_id,
            entity_type="VEHICLE",
            entity_id=vehicle.id,
            doc_type="RC",
            uploaded_by=f"user_{current_user.id}",
            document_number=vehicle.registration_number,
        )
    if payload.driver_id is not None:
        from models.driver_domain import Driver
        driver = await db.get(Driver, payload.driver_id)
        if not driver or driver.company_id != current_user.company_id:
            raise HTTPException(400, "Invalid driver_id or driver belongs to another company")
        vehicle.assigned_driver_id = payload.driver_id

    await db.flush()
    from services.compliance_alert_service import scan_vehicle_compliance
    await scan_vehicle_compliance(
        db,
        org_id=current_user.company_id,
        vehicle_id=vehicle.id,
    )

    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=current_user.company_id,
        actor_user=current_user,
        action="VEHICLE_UPDATED",
        category="FLEET_OPERATIONS",
        resource_type="VEHICLE",
        resource_id=str(vehicle.id),
        resource_name=vehicle.registration_number,
        new_value={
            "make": vehicle.make,
            "model": vehicle.model,
            "assigned_driver_id": vehicle.assigned_driver_id,
            "status": vehicle.status.value if hasattr(vehicle.status, "value") else str(vehicle.status),
        },
    )
    await db.commit()
    await db.refresh(vehicle)
    from services.owner_today_service import invalidate_today_feed_cache
    await invalidate_today_feed_cache(current_user.company_id)
    return VehicleResponse.model_validate(vehicle)


@router.patch("/vehicles/{vehicle_id}/status", response_model=VehicleResponse)
async def change_vehicle_status(
    vehicle_id: int,
    payload: VehicleStatusChanged,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("vehicles.update")),
) -> VehicleResponse:
    """Activate, deactivate, or mark a vehicle under maintenance while enforcing active vehicle capacity."""
    vehicle = await db.get(Vehicle, vehicle_id)
    if not vehicle or vehicle.company_id != current_user.company_id:
        raise HTTPException(404, f"Vehicle {vehicle_id} not found")

    if payload.status == VehicleStatus.ACTIVE and vehicle.status != VehicleStatus.ACTIVE:
        await enforce_vehicle_limit(db, company_id=current_user.company_id, additional_active=1)

    prev_status = vehicle.status.value if hasattr(vehicle.status, "value") else str(vehicle.status)
    vehicle.status = payload.status
    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=current_user.company_id,
        actor_user=current_user,
        action="VEHICLE_STATUS_CHANGED",
        category="FLEET_OPERATIONS",
        resource_type="VEHICLE",
        resource_id=str(vehicle.id),
        resource_name=vehicle.registration_number,
        previous_value={"status": prev_status},
        new_value={"status": payload.status.value},
    )
    await db.commit()
    await db.refresh(vehicle)
    return VehicleResponse.model_validate(vehicle)


@router.delete("/vehicles/{vehicle_id}", status_code=status.HTTP_200_OK)
async def delete_vehicle(
    vehicle_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("vehicles.delete"))
):
    """Delete/archive a vehicle."""
    vehicle = await db.get(Vehicle, vehicle_id)
    if not vehicle or vehicle.company_id != current_user.company_id:
        raise HTTPException(404, f"Vehicle {vehicle_id} not found")

    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=current_user.company_id,
        actor_user=current_user,
        action="VEHICLE_DELETED",
        category="FLEET_OPERATIONS",
        resource_type="VEHICLE",
        resource_id=str(vehicle.id),
        resource_name=vehicle.registration_number,
        previous_value={"registration_number": vehicle.registration_number, "make": vehicle.make},
    )
    await db.delete(vehicle)
    await db.commit()
    return {"message": f"Vehicle {vehicle_id} deleted successfully"}


@router.post("/vehicles/{vehicle_id}/upload-document")
async def upload_vehicle_document(
    vehicle_id: int,
    document_type: str = Form(..., description="rc, insurance, puc, fitness_certificate, permit"),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_permission("vehicles.update", "documents.upload"))
):
    """
    Upload a vehicle document (RC, Insurance, PUC, Fitness, Permit).
    Uses the unified document pipeline to upload, OCR, and store metadata/expiry.
    """
    vehicle = await db.get(Vehicle, vehicle_id)
    if not vehicle or vehicle.company_id != current_user.company_id:
        raise HTTPException(404, f"Vehicle {vehicle_id} not found")

    valid_types = ["rc", "insurance", "puc", "fitness_certificate", "permit"]
    if document_type not in valid_types:
        raise HTTPException(400, f"Invalid document type. Must be one of: {valid_types}")

    from services.unified_pipeline_service import UnifiedPipelineService
    from models.operational_event import EntityType
    
    pipeline = UnifiedPipelineService(db)
    
    try:
        url, extracted_fields = await pipeline.process_document(
            file=file,
            document_type=document_type,
            entity_type=EntityType.VEHICLE,
            entity_id=str(vehicle.id),
            uploaded_by=f"user_{current_user.id}",
            company_id=current_user.company_id
        )
    except Exception as e:
        import logging
        logger = logging.getLogger("fleetguard.vehicle_domain")
        logger.error(f"Failed to process vehicle document upload: {e}")
        raise HTTPException(500, "Failed to upload and process document")

    # Update vehicle record (fitness_certificate maps to Vehicle.fitness_url)
    url_attr = "fitness_url" if document_type == "fitness_certificate" else f"{document_type}_url"
    setattr(vehicle, url_attr, url)

    await db.commit()
    await db.refresh(vehicle)

    return {
        "message": f"{document_type} uploaded successfully",
        "url": url,
        "extracted_fields": extracted_fields
    }


@router.post("/vehicles/{vehicle_id}/assign-driver", response_model=VehicleResponse)
async def assign_driver_to_vehicle(
    vehicle_id: int,
    driver_id: int = Query(..., description="Driver ID to assign to this vehicle"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_permission("vehicles.assign", "vehicles.update"))
) -> VehicleResponse:
    """Explicitly assign a driver to a vehicle, with fleet isolation checks."""
    vehicle = await db.get(Vehicle, vehicle_id)
    if not vehicle or vehicle.company_id != current_user.company_id:
        raise HTTPException(404, f"Vehicle {vehicle_id} not found")
        
    from models.driver_domain import Driver
    driver = await db.get(Driver, driver_id)
    if not driver or driver.company_id != current_user.company_id:
        raise HTTPException(400, "Invalid driver or driver belongs to another fleet")

    vehicle.assigned_driver_id = driver_id
    
    from models.notification import Notification, NotificationCategory
    if driver.user_id:
        notification = Notification(
            category=NotificationCategory.VEHICLE,
            title="Vehicle Assigned",
            description=f"You have been assigned to vehicle {vehicle.registration_number}.",
            company_id=current_user.company_id,
            user_id=driver.user_id,
        )
        db.add(notification)

    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=current_user.company_id,
        actor_user=current_user,
        action="VEHICLE_DRIVER_ASSIGNED",
        category="FLEET_OPERATIONS",
        resource_type="VEHICLE",
        resource_id=str(vehicle.id),
        resource_name=vehicle.registration_number,
        new_value={"driver_id": driver_id, "driver_name": driver.name},
    )
    await db.commit()
    await db.refresh(vehicle)
    return VehicleResponse.model_validate(vehicle)


@router.delete("/vehicles/{vehicle_id}/unassign-driver", response_model=VehicleResponse)
async def unassign_driver_from_vehicle(
    vehicle_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_permission("vehicles.assign", "vehicles.update"))
) -> VehicleResponse:
    """Remove driver assignment from a vehicle."""
    vehicle = await db.get(Vehicle, vehicle_id)
    if not vehicle or vehicle.company_id != current_user.company_id:
        raise HTTPException(404, f"Vehicle {vehicle_id} not found")

    old_driver_id = vehicle.assigned_driver_id
    vehicle.assigned_driver_id = None
    
    if old_driver_id:
        from models.driver_domain import Driver
        from models.notification import Notification, NotificationCategory
        driver = await db.get(Driver, old_driver_id)
        if driver and driver.user_id:
            notification = Notification(
                category=NotificationCategory.VEHICLE,
                title="Vehicle Unassigned",
                description=f"You have been unassigned from vehicle {vehicle.registration_number}.",
                company_id=current_user.company_id,
                user_id=driver.user_id,
            )
            db.add(notification)

    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=current_user.company_id,
        actor_user=current_user,
        action="VEHICLE_DRIVER_UNASSIGNED",
        category="FLEET_OPERATIONS",
        resource_type="VEHICLE",
        resource_id=str(vehicle.id),
        resource_name=vehicle.registration_number,
        previous_value={"driver_id": old_driver_id},
        new_value={"driver_id": None},
    )
    await db.commit()
    await db.refresh(vehicle)
    return VehicleResponse.model_validate(vehicle)


@router.get("/vehicles/{vehicle_id}/economics", response_model=VehicleEconomicsResponse)
async def get_vehicle_economics(
    vehicle_id: int,
    start_date: Optional[datetime] = Query(None, description="Start of accounting period"),
    end_date: Optional[datetime] = Query(None, description="End of accounting period"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_permission("payments.view", "reports.view"))
) -> VehicleEconomicsResponse:
    """Fetch authoritative vehicle-level economic metrics."""
    service = VehicleEconomicsService(db)
    econ = await service.get_vehicle_economics(
        vehicle_id=vehicle_id,
        company_id=current_user.company_id,
        start_date=start_date,
        end_date=end_date
    )
    if not econ:
        raise HTTPException(404, f"Vehicle {vehicle_id} not found or unauthorized")
    return econ


@router.get("/fleet/economics", response_model=FleetRollUpResponse)
async def get_fleet_economics(
    start_date: Optional[datetime] = Query(None, description="Start of accounting period"),
    end_date: Optional[datetime] = Query(None, description="End of accounting period"),
    include_vehicles: bool = Query(True, description="Whether to include per-vehicle breakdown"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_permission("payments.view", "reports.view"))
) -> FleetRollUpResponse:
    """Fetch authoritative fleet-level rolled-up financial and operational economics."""
    service = VehicleEconomicsService(db)
    return await service.get_fleet_roll_up(
        company_id=current_user.company_id,
        start_date=start_date,
        end_date=end_date,
        include_vehicles=include_vehicles
    )
