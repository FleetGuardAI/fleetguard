"""
FleetGuard — Driver Emergency / SOS & Assistance Router
"""

import logging
import uuid
from datetime import datetime, timezone, timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models.emergency import EmergencyAlert, EmergencyStatus
from models.driver_domain import Driver
from models.vehicle_domain import Vehicle
from models.trip_domain import Trip
from models.user import User, UserRole
from services.auth_service import get_current_user
from models.support_domain import (
    SupportTicket,
    SupportTicketMessage,
    RequesterType,
    TicketCategory,
    TicketPriority,
    TicketStatus,
    MessageType,
)
from schemas.support_domain import (
    SupportTicketResponse,
    SupportTicketMessageResponse,
    SupportTicketMessageCreate,
)
from routers.driver_mobile import get_current_driver

logger = logging.getLogger("fleetguard.emergency")

router = APIRouter(prefix="/api/v1/driver-app", tags=["Driver Emergency"])


class SosRequest(BaseModel):
    driver_id: Optional[int] = None
    company_id: Optional[int] = None
    vehicle_id: Optional[int] = None
    trip_id: Optional[int] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    message: Optional[str] = "EMERGENCY SOS: Driver triggered distress alert!"


class SosResponse(BaseModel):
    id: int
    driver_id: int
    company_id: int
    vehicle_id: Optional[int]
    trip_id: Optional[int]
    latitude: Optional[float]
    longitude: Optional[float]
    status: str
    message: Optional[str]
    ticket_id: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DriverAssistanceRequest(BaseModel):
    title: str
    description: str
    category: Optional[TicketCategory] = TicketCategory.TECHNICAL
    priority: Optional[TicketPriority] = TicketPriority.HIGH
    vehicle_id: Optional[int] = None
    trip_id: Optional[int] = None


@router.post("/sos", response_model=SosResponse, status_code=status.HTTP_201_CREATED)
async def trigger_sos(
    payload: SosRequest,
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
):
    """
    Trigger emergency SOS alert.
    1. Records EmergencyAlert for live telemetry and map tracking.
    2. Atomically opens an URGENT SupportTicket in Super Admin support queue.
    """
    if payload.vehicle_id is not None:
        vehicle = await db.get(Vehicle, payload.vehicle_id)
        if not vehicle or vehicle.company_id != driver.company_id:
            raise HTTPException(status_code=403, detail="Unauthorized vehicle reference")
    if payload.trip_id is not None:
        from models.trip_domain import Trip
        trip = await db.get(Trip, payload.trip_id)
        if not trip or trip.company_id != driver.company_id:
            raise HTTPException(status_code=403, detail="Unauthorized trip reference")

    sos = EmergencyAlert(
        driver_id=driver.id,
        company_id=driver.company_id,
        vehicle_id=payload.vehicle_id,
        trip_id=payload.trip_id,
        latitude=payload.latitude,
        longitude=payload.longitude,
        status=EmergencyStatus.ACTIVE,
        message=payload.message,
    )
    db.add(sos)
    await db.flush()

    ticket_code = f"SOS-{uuid.uuid4().hex[:8].upper()}"
    ticket = SupportTicket(
        ticket_id=ticket_code,
        title=f"🚨 EMERGENCY SOS - Driver {driver.name} (#{driver.id})",
        description=f"Emergency distress alert triggered by driver {driver.name} (Phone: {driver.phone_number}). "
                    f"Live GPS: ({payload.latitude}, {payload.longitude}). "
                    f"Message: {payload.message or 'Immediate assistance required.'}",
        category=TicketCategory.COMPLAINT,
        priority=TicketPriority.URGENT,
        status=TicketStatus.OPEN,
        requester_type=RequesterType.DRIVER,
        requester_id=driver.id,
        requester_name=driver.name,
        requester_phone=driver.phone_number,
        company_id=driver.company_id,
        driver_id=driver.id,
        vehicle_id=payload.vehicle_id,
        trip_id=payload.trip_id,
    )
    db.add(ticket)
    await db.flush()

    # Create initial message thread
    initial_msg = SupportTicketMessage(
        ticket_id=ticket.id,
        content=f"EMERGENCY SOS ALERT: Lat {payload.latitude}, Lng {payload.longitude}. Note: {payload.message}",
        message_type=MessageType.PUBLIC,
        sender_type=RequesterType.DRIVER,
        sender_id=driver.id,
        sender_name=driver.name,
    )
    db.add(initial_msg)
    from services.audit_service import record_driver_audit_event
    await record_driver_audit_event(
        db, driver=driver, action="SOS_TRIGGERED", category="AUTH_SECURITY",
        resource_type="EMERGENCY_SOS", resource_id=str(sos.id), resource_name=ticket_code,
        new_value={"vehicle_id": payload.vehicle_id, "trip_id": payload.trip_id},
    )

    await db.commit()
    await db.refresh(sos)

    # FG-SEC-047: Redact plaintext GPS coordinates from application logs to preserve privacy
    logger.critical(
        f"🚨 EMERGENCY SOS triggered by Driver #{driver.id} [Coordinates: REDACTED] [Ticket {ticket_code}]"
    )

    return SosResponse(
        id=sos.id,
        driver_id=sos.driver_id,
        company_id=sos.company_id,
        vehicle_id=sos.vehicle_id,
        trip_id=sos.trip_id,
        latitude=sos.latitude,
        longitude=sos.longitude,
        status=sos.status.value,
        message=sos.message,
        ticket_id=ticket_code,
        created_at=sos.created_at,
    )


@router.post("/assistance", response_model=SupportTicketResponse, status_code=status.HTTP_201_CREATED)
async def request_assistance(
    payload: DriverAssistanceRequest,
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
):
    """
    Driver submits an assistance or technical support request.
    Creates a SupportTicket visible in the Super Admin inbox with requester_type=DRIVER.
    """
    if payload.vehicle_id is not None:
        vehicle = await db.get(Vehicle, payload.vehicle_id)
        if not vehicle or vehicle.company_id != driver.company_id:
            raise HTTPException(status_code=403, detail="Unauthorized vehicle reference")
    if payload.trip_id is not None:
        from models.trip_domain import Trip
        trip = await db.get(Trip, payload.trip_id)
        if not trip or trip.company_id != driver.company_id:
            raise HTTPException(status_code=403, detail="Unauthorized trip reference")

    ticket_code = f"DRV-{uuid.uuid4().hex[:8].upper()}"
    ticket = SupportTicket(
        ticket_id=ticket_code,
        title=payload.title,
        description=payload.description,
        category=payload.category or TicketCategory.TECHNICAL,
        priority=payload.priority or TicketPriority.HIGH,
        status=TicketStatus.OPEN,
        requester_type=RequesterType.DRIVER,
        requester_id=driver.id,
        requester_name=driver.name,
        requester_phone=driver.phone_number,
        company_id=driver.company_id,
        driver_id=driver.id,
        vehicle_id=payload.vehicle_id,
        trip_id=payload.trip_id,
    )
    db.add(ticket)
    await db.flush()

    initial_msg = SupportTicketMessage(
        ticket_id=ticket.id,
        content=payload.description,
        message_type=MessageType.PUBLIC,
        sender_type=RequesterType.DRIVER,
        sender_id=driver.id,
        sender_name=driver.name,
    )
    db.add(initial_msg)
    from services.audit_service import record_driver_audit_event
    await record_driver_audit_event(
        db, driver=driver, action="DRIVER_ASSISTANCE_REQUESTED", category="AUTH_SECURITY",
        resource_type="SUPPORT_TICKET", resource_id=str(ticket.id), resource_name=ticket_code,
        new_value={"vehicle_id": payload.vehicle_id, "trip_id": payload.trip_id},
    )

    await db.commit()
    await db.refresh(ticket)
    return ticket


@router.get("/assistance", response_model=List[SupportTicketResponse])
async def list_driver_assistance(
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
):
    """List assistance tickets created by the authenticated driver."""
    result = await db.execute(
        select(SupportTicket)
        .where(
            SupportTicket.driver_id == driver.id,
            SupportTicket.company_id == driver.company_id
        )
        .order_by(desc(SupportTicket.created_at))
    )
    return result.scalars().all()


@router.get("/assistance/{ticket_id}/messages", response_model=List[SupportTicketMessageResponse])
async def list_driver_ticket_messages(
    ticket_id: str,
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
):
    """
    List messages for a driver assistance ticket.
    Strictly returns only PUBLIC messages; never exposes internal notes.
    """
    ticket_result = await db.execute(
        select(SupportTicket).where(
            SupportTicket.ticket_id == ticket_id,
            SupportTicket.driver_id == driver.id,
            SupportTicket.company_id == driver.company_id
        )
    )
    ticket = ticket_result.scalar_one_or_none()
    if not ticket:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assistance ticket not found")

    messages_query = (
        select(SupportTicketMessage)
        .where(
            SupportTicketMessage.ticket_id == ticket.id,
            SupportTicketMessage.message_type == MessageType.PUBLIC
        )
        .order_by(SupportTicketMessage.created_at.asc())
    )
    res = await db.execute(messages_query)
    return res.scalars().all()


@router.post("/assistance/{ticket_id}/messages", response_model=SupportTicketMessageResponse, status_code=status.HTTP_201_CREATED)
async def send_driver_ticket_message(
    ticket_id: str,
    payload: SupportTicketMessageCreate,
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
):
    """
    Driver posts a reply to an assistance ticket.
    Forces PUBLIC visibility, performs 10-second idempotency check,
    and transitions status back to IN_PROGRESS if awaiting action.
    """
    ticket_result = await db.execute(
        select(SupportTicket).where(
            SupportTicket.ticket_id == ticket_id,
            SupportTicket.driver_id == driver.id,
            SupportTicket.company_id == driver.company_id
        )
    )
    ticket = ticket_result.scalar_one_or_none()
    if not ticket:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assistance ticket not found")

    if ticket.status == TicketStatus.CLOSED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This assistance ticket has been closed. Please create a new request."
        )

    cleaned_content = payload.content.strip()
    if not cleaned_content:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Message content cannot be empty.")

    now_utc = datetime.now(timezone.utc)
    recent_threshold = now_utc - timedelta(seconds=10)

    # 10-second deduplication
    dup_q = (
        select(SupportTicketMessage)
        .where(
            SupportTicketMessage.ticket_id == ticket.id,
            SupportTicketMessage.content == cleaned_content,
            SupportTicketMessage.message_type == MessageType.PUBLIC,
            SupportTicketMessage.sender_type == RequesterType.DRIVER,
            SupportTicketMessage.sender_id == driver.id,
            SupportTicketMessage.created_at >= recent_threshold,
        )
        .order_by(SupportTicketMessage.id.desc())
    )
    dup_res = await db.execute(dup_q)
    existing = dup_res.scalar_one_or_none()
    if existing:
        return existing

    msg = SupportTicketMessage(
        ticket_id=ticket.id,
        content=cleaned_content,
        message_type=MessageType.PUBLIC,
        sender_type=RequesterType.DRIVER,
        sender_id=driver.id,
        sender_name=driver.name,
    )
    db.add(msg)

    if ticket.status in [TicketStatus.WAITING_FOR_USER, TicketStatus.RESOLVED]:
        ticket.status = TicketStatus.IN_PROGRESS
    ticket.updated_at = now_utc

    await db.commit()
    await db.refresh(msg)
    return msg


@router.get("/sos/active", response_model=List[SosResponse])
async def list_active_sos(
    company_id: Optional[int] = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    FG-SEC-005: List active emergency SOS alerts.
    Enforces authentication, role checks, and tenant isolation.
    """
    allowed_management_roles = [
        UserRole.COMPANY_ADMIN,
        UserRole.FLEET_MANAGER,
        UserRole.DISPATCHER,
        UserRole.ADMIN,
        UserRole.SUPER_ADMIN,
    ]

    if current_user.role == UserRole.DRIVER:
        # Drivers may only view their own active emergency alerts
        driver_res = await db.execute(
            select(Driver).where(Driver.user_id == current_user.id)
        )
        driver = driver_res.scalar_one_or_none()
        if not driver:
            driver_res = await db.execute(
                select(Driver).where(Driver.phone_number == current_user.mobile_number)
            )
            driver = driver_res.scalar_one_or_none()

        if not driver:
            return []

        query = select(EmergencyAlert).where(
            EmergencyAlert.driver_id == driver.id,
            EmergencyAlert.status == EmergencyStatus.ACTIVE,
        )
    elif current_user.role in allowed_management_roles:
        # Tenant isolation
        if current_user.role != UserRole.SUPER_ADMIN:
            if company_id is not None and company_id != current_user.company_id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Access denied to another company's emergency alerts."
                )
            target_company_id = current_user.company_id
        else:
            target_company_id = company_id

        query = select(EmergencyAlert).where(EmergencyAlert.status == EmergencyStatus.ACTIVE)
        if target_company_id is not None:
            query = query.where(EmergencyAlert.company_id == target_company_id)
    else:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions to view emergency alerts."
        )

    query = query.order_by(desc(EmergencyAlert.created_at))
    result = await db.execute(query)
    alerts = result.scalars().all()

    return [
        SosResponse(
            id=a.id,
            driver_id=a.driver_id,
            company_id=a.company_id,
            vehicle_id=a.vehicle_id,
            trip_id=a.trip_id,
            latitude=a.latitude,
            longitude=a.longitude,
            status=a.status.value,
            message=a.message,
            created_at=a.created_at,
        )
        for a in alerts
    ]


@router.post("/assistance/{ticket_id}/reopen", status_code=status.HTTP_200_OK)
async def reopen_assistance_ticket(
    ticket_id: int,
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
):
    """Allow driver to reopen a resolved/closed assistance ticket."""
    t = await db.get(SupportTicket, ticket_id)
    if (
        not t
        or t.company_id != driver.company_id
        or t.requester_type != RequesterType.DRIVER
        or t.requester_id != driver.id
    ):
        raise HTTPException(status_code=404, detail="Support ticket not found")
    t.status = TicketStatus.OPEN
    await db.commit()
    return {"id": t.id, "ticket_id": t.ticket_id, "status": t.status.value}


@router.post("/sos/{sos_id}/resolve", status_code=status.HTTP_200_OK)
async def resolve_driver_sos(
    sos_id: int,
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
):
    """Allow driver to mark their active SOS alert as resolved."""
    sos = await db.get(EmergencyAlert, sos_id)
    if not sos or sos.driver_id != driver.id or sos.company_id != driver.company_id:
        raise HTTPException(status_code=404, detail="SOS alert not found")
    sos.status = EmergencyStatus.RESOLVED
    sos.resolved_at = datetime.now(timezone.utc)
    db.add(sos)
    from services.audit_service import record_driver_audit_event
    await record_driver_audit_event(
        db, driver=driver, action="SOS_RESOLVED", category="FLEET_OPERATIONS",
        resource_type="EMERGENCY_SOS", resource_id=str(sos.id),
        new_value={"status": "RESOLVED"},
    )
    await db.commit()
    return {"status": "RESOLVED", "sos_id": sos.id}


@router.post("/sos/resolve-active", status_code=status.HTTP_200_OK)
async def resolve_all_active_driver_sos(
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
):
    """Mark any active SOS alerts for current driver as resolved."""
    res = await db.execute(
        select(EmergencyAlert).where(
            EmergencyAlert.driver_id == driver.id,
            EmergencyAlert.company_id == driver.company_id,
            EmergencyAlert.status == EmergencyStatus.ACTIVE,
        )
    )
    alerts = list(res.scalars().all())
    now = datetime.now(timezone.utc)
    for a in alerts:
        a.status = EmergencyStatus.RESOLVED
        a.resolved_at = now
        db.add(a)
    await db.commit()
    return {"status": "RESOLVED", "resolved_count": len(alerts)}


from models.maintenance_domain import BreakdownTicket, MaintenanceAuditLog
from models.vehicle_domain import Vehicle
from models.notification import NotificationCategory
from schemas.maintenance_domain import BreakdownTicketCreate, BreakdownTicketResponse
from services.realtime_sync import emit_realtime_notification


@router.get("/breakdowns", response_model=List[BreakdownTicketResponse])
async def list_driver_breakdowns(
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
):
    """List breakdown tickets reported by the authenticated driver."""
    rows = list(
        (
            await db.execute(
                select(BreakdownTicket)
                .where(
                    BreakdownTicket.driver_id == driver.id,
                    BreakdownTicket.company_id == driver.company_id,
                )
                .order_by(BreakdownTicket.id.desc())
                .limit(50)
            )
        )
        .scalars()
        .all()
    )
    out: List[BreakdownTicketResponse] = []
    for t in rows:
        veh = await db.get(Vehicle, t.vehicle_id) if t.vehicle_id else None
        out.append(
            BreakdownTicketResponse(
                id=t.id,
                business_id=t.business_id,
                company_id=t.company_id,
                vehicle_id=t.vehicle_id,
                vehicle_plate=veh.registration_number if veh else None,
                driver_id=t.driver_id,
                driver_name=driver.name,
                trip_id=t.trip_id,
                title=t.title,
                description=t.description,
                severity=t.severity,
                status=t.status,
                latitude=t.latitude,
                longitude=t.longitude,
                location_text=t.location_text,
                odometer=t.odometer,
                photo_urls=t.photo_urls or [],
                assigned_mechanic=t.assigned_mechanic,
                assigned_vendor_id=t.assigned_vendor_id,
                maintenance_record_id=t.maintenance_record_id,
                resolution_notes=t.resolution_notes,
                estimated_cost=t.estimated_cost,
                reported_at=t.reported_at,
                acknowledged_at=t.acknowledged_at,
                resolved_at=t.resolved_at,
                closed_at=t.closed_at,
            )
        )
    return out


@router.post("/breakdowns", response_model=BreakdownTicketResponse, status_code=status.HTTP_201_CREATED)
async def report_driver_breakdown(
    payload: BreakdownTicketCreate,
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
):
    """Driver reports a roadside breakdown; persists ticket & alerts fleet owner in real time."""
    vehicle_id = payload.vehicle_id
    if not vehicle_id:
        assigned_veh = (
            await db.execute(
                select(Vehicle).where(
                    Vehicle.company_id == driver.company_id,
                    Vehicle.assigned_driver_id == driver.id,
                )
            )
        ).scalar_one_or_none()
        if assigned_veh:
            vehicle_id = assigned_veh.id
    if not vehicle_id:
        raise HTTPException(status_code=400, detail="vehicle_id is required to report a breakdown.")

    veh = await db.get(Vehicle, vehicle_id)
    if not veh or veh.company_id != driver.company_id:
        raise HTTPException(status_code=404, detail="Vehicle not found")

    if payload.trip_id is not None:
        from models.trip_domain import Trip
        t_obj = await db.get(Trip, payload.trip_id)
        if not t_obj or t_obj.company_id != driver.company_id:
            raise HTTPException(status_code=404, detail="Trip not found in driver's company")

    ticket = BreakdownTicket(
        business_id=f"BRK-{uuid.uuid4().hex[:8].upper()}",
        company_id=driver.company_id,
        vehicle_id=veh.id,
        driver_id=driver.id,
        trip_id=payload.trip_id,
        title=payload.title.strip(),
        description=payload.description.strip(),
        severity=payload.severity.strip().upper(),
        status="REPORTED",
        latitude=payload.latitude,
        longitude=payload.longitude,
        location_text=payload.location_text,
        odometer=payload.odometer,
        photo_urls=payload.photo_urls or [],
    )
    db.add(ticket)
    await db.flush()

    db.add(
        MaintenanceAuditLog(
            company_id=driver.company_id,
            breakdown_ticket_id=ticket.id,
            actor=f"driver_{driver.id} ({driver.name})",
            action="DRIVER_BREAKDOWN_REPORTED",
            new_status="REPORTED",
            notes=ticket.title,
        )
    )

    await emit_realtime_notification(
        db,
        company_id=driver.company_id,
        category=NotificationCategory.ALERT,
        title=f"Driver Breakdown Alert: {veh.registration_number}",
        description=f"{driver.name}: {ticket.title} ({ticket.severity})",
        event_type="breakdown_reported",
        payload={"breakdown_id": ticket.id, "vehicle_id": veh.id, "driver_id": driver.id},
        target_driver_id=driver.id,
        reference_type="breakdown",
        reference_id=str(ticket.id),
        action_url="/dashboard/maintenance",
    )

    await db.commit()
    await db.refresh(ticket)
    return BreakdownTicketResponse(
        id=ticket.id,
        business_id=ticket.business_id,
        company_id=ticket.company_id,
        vehicle_id=ticket.vehicle_id,
        vehicle_plate=veh.registration_number,
        driver_id=ticket.driver_id,
        driver_name=driver.name,
        trip_id=ticket.trip_id,
        title=ticket.title,
        description=ticket.description,
        severity=ticket.severity,
        status=ticket.status,
        latitude=ticket.latitude,
        longitude=ticket.longitude,
        location_text=ticket.location_text,
        odometer=ticket.odometer,
        photo_urls=ticket.photo_urls or [],
        assigned_mechanic=ticket.assigned_mechanic,
        assigned_vendor_id=ticket.assigned_vendor_id,
        maintenance_record_id=ticket.maintenance_record_id,
        resolution_notes=ticket.resolution_notes,
        estimated_cost=ticket.estimated_cost,
        reported_at=ticket.reported_at,
        acknowledged_at=ticket.acknowledged_at,
        resolved_at=ticket.resolved_at,
        closed_at=ticket.closed_at,
    )

