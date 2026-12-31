"""
FleetGuard — Maintenance, Preventive Schedules, Spare Parts Inventory & Breakdowns API Router

Strict route ordering: all static paths (/maintenance/analytics, /maintenance/inventory,
/maintenance/schedules, /maintenance/breakdowns, /maintenance/service-types, /maintenance/search,
/maintenance/evaluate-due) are declared BEFORE dynamic /{maintenance_id} routes to prevent FastAPI 422 errors.
"""

import csv
import io
import uuid
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import select, func, or_, and_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import noload, selectinload

from database import get_db
from models.document import Document
from models.driver_domain import Driver
from models.expense_domain import Expense, ExpenseStatus
from models.maintenance_domain import (
    BreakdownTicket,
    MaintenanceAuditLog,
    MaintenanceCategory,
    MaintenanceDocument,
    MaintenanceLabour,
    MaintenancePart,
    MaintenanceRecord,
    MaintenanceSchedule,
    MaintenanceStatus,
    SparePart,
    SparePartMovement,
    TaskStatus,
    TaskType,
    MaintenanceTask,
)
from models.notification import NotificationCategory
from models.payment_domain import Vendor
from models.trip_domain import Trip
from models.user import User, UserRole
from models.vehicle_domain import Vehicle
from models.driver_domain import Driver
from models.expense_domain import Expense, ExpenseCategory, ExpenseStatus
from datetime import datetime, timezone
import uuid
from schemas.maintenance_domain import (
    BreakdownTicketCreate,
    BreakdownTicketResponse,
    BreakdownTicketUpdate,
    MaintenanceCompleteRequest,
    MaintenanceCreateRequest,
    MaintenanceDocumentCreate,
    MaintenanceDocumentResponse,
    MaintenanceLabourCreate,
    MaintenanceLabourResponse,
    MaintenanceLabourUpdate,
    MaintenancePartCreate,
    MaintenancePartResponse,
    MaintenancePartUpdate,
    MaintenanceRecordResponse,
    MaintenanceScheduleCreate,
    MaintenanceScheduleResponse,
    MaintenanceScheduleUpdate,
    MaintenanceTaskCreate,
    MaintenanceTaskResponse,
    MaintenanceTaskUpdate,
    MaintenanceUpdateRequest,
    SERVICE_TYPES,
    SparePartCreate,
    SparePartMovementResponse,
    SparePartResponse,
    SparePartStockOperation,
    SparePartUpdate,
)
from services.auth_service import get_current_user, require_any_permission
from services.subscription_service import require_feature
from services.file_upload_service import storage_service
from services.maintenance_due_service import MaintenanceDueService
from services.maintenance_finance import ensure_maintenance_expense
from services.odometer_service import OdometerService
from services.realtime_sync import emit_realtime_notification

router = APIRouter(
    prefix="/v1",
    tags=["Maintenance Domain"],
    dependencies=[
        Depends(require_any_permission("maintenance.view", "spare_parts.view")),
        Depends(require_feature("maintenance_management")),
    ],
)


def _actor_label(user: User) -> str:
    return f"{user.full_name or user.mobile_number} (#{user.id})"


async def _require_non_driver(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role == UserRole.DRIVER:
        raise HTTPException(status_code=403, detail="Drivers are not authorized to perform workshop/fleet maintenance mutations.")
    return current_user


_require_maintenance_write = require_any_permission(
    "maintenance.schedule",
    "maintenance.update",
    "maintenance.approve",
    "maintenance.close",
    "spare_parts.create",
    "spare_parts.update",
    "spare_parts.adjust",
)


def _compute_stock_status(part: SparePart) -> str:
    if (part.current_stock or 0.0) <= 0:
        return "OUT_OF_STOCK"
    if (part.current_stock or 0.0) <= (part.reorder_level or 0.0):
        return "LOW_STOCK"
    return "HEALTHY"


def _serialize_spare_part(part: SparePart) -> SparePartResponse:
    return SparePartResponse(
        id=part.id,
        company_id=part.company_id,
        sku=part.sku,
        name=part.name,
        category=part.category,
        unit=part.unit,
        current_stock=float(part.current_stock or 0.0),
        reorder_level=float(part.reorder_level or 0.0),
        min_stock=float(part.min_stock or 0.0),
        unit_cost=float(part.unit_cost or 0.0),
        stock_value=round(float(part.current_stock or 0.0) * float(part.unit_cost or 0.0), 2),
        stock_status=_compute_stock_status(part),
        supplier_name=part.supplier_name,
        vendor_id=part.vendor_id,
        warehouse_location=part.warehouse_location,
        compatible_models=part.compatible_models or [],
        notes=part.notes,
        is_active=part.is_active,
        created_at=part.created_at,
        updated_at=part.updated_at,
    )


async def _serialize_maintenance_record(
    db: AsyncSession,
    record: MaintenanceRecord,
    vehicle_map: Optional[Dict[int, Vehicle]] = None,
    driver_map: Optional[Dict[int, Driver]] = None,
    vendor_map: Optional[Dict[int, Vendor]] = None,
) -> MaintenanceRecordResponse:
    vehicle = vehicle_map.get(record.vehicle_id) if (vehicle_map is not None and record.vehicle_id) else (
        await db.get(Vehicle, record.vehicle_id) if record.vehicle_id else None
    )
    driver = driver_map.get(record.driver_id) if (driver_map is not None and record.driver_id) else (
        await db.get(Driver, record.driver_id) if record.driver_id else None
    )
    vendor = vendor_map.get(record.vendor_id) if (vendor_map is not None and record.vendor_id) else (
        await db.get(Vendor, record.vendor_id) if record.vendor_id else None
    )

    doc_items: List[MaintenanceDocumentResponse] = []
    for d_link in record.documents or []:
        doc = await db.get(Document, d_link.document_id)
        signed = None
        if doc and doc.storage_path:
            try:
                signed = await storage_service.create_signed_url_async(
                    doc.storage_path, expires_in=3600, expected_company_id=doc.company_id
                )
            except Exception:
                signed = doc.storage_path
        doc_items.append(
            MaintenanceDocumentResponse(
                id=d_link.id,
                document_id=d_link.document_id,
                document_name=doc.name or doc.original_filename if doc else None,
                mime_type=doc.mime_type if doc else None,
                signed_url=signed,
            )
        )

    return MaintenanceRecordResponse(
        id=record.id,
        business_id=record.business_id,
        status=record.status,
        category=record.category,
        service_type=record.service_type,
        priority=record.priority or "MEDIUM",
        company_id=record.company_id,
        vehicle_id=record.vehicle_id,
        vehicle_plate=vehicle.registration_number if vehicle else None,
        driver_id=record.driver_id,
        driver_name=driver.name if driver else None,
        trip_id=record.trip_id,
        expense_id=record.expense_id,
        vendor_id=record.vendor_id,
        vendor_name=vendor.display_name if vendor else None,
        breakdown_ticket_id=record.breakdown_ticket_id,
        invoice_number=record.invoice_number,
        description=record.description,
        notes=record.notes,
        odometer=record.odometer,
        cost=float(record.cost or 0.0),
        parts_cost=float(record.parts_cost or 0.0),
        labour_cost=float(record.labour_cost or 0.0),
        other_cost=float(record.other_cost or 0.0),
        workshop=record.workshop,
        service_provider=record.service_provider,
        scheduled_date=record.scheduled_date,
        started_date=record.started_date,
        completed_date=record.completed_date,
        downtime_hours=record.downtime_hours,
        next_service_due_km=record.next_service_due_km,
        next_service_due_date=record.next_service_due_date,
        tasks=[MaintenanceTaskResponse.model_validate(t) for t in (record.tasks or [])],
        parts=[MaintenancePartResponse.model_validate(p) for p in (record.parts or [])],
        labour=[MaintenanceLabourResponse.model_validate(l) for l in (record.labour or [])],
        documents=doc_items,
        origin_type=record.origin_type,
        origin_id=record.origin_id,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


async def _serialize_maintenance_records_batch(
    db: AsyncSession,
    records: List[MaintenanceRecord],
    company_id: int,
) -> List[MaintenanceRecordResponse]:
    """Batch-serialize maintenance records in O(1) DB queries + 1 batch signed-URL call."""
    if not records:
        return []

    veh_ids = list({r.vehicle_id for r in records if r.vehicle_id is not None})
    drv_ids = list({r.driver_id for r in records if r.driver_id is not None})
    vnd_ids = list({r.vendor_id for r in records if r.vendor_id is not None})
    doc_ids = list(
        {
            d_link.document_id
            for r in records
            for d_link in (r.documents or [])
            if d_link.document_id is not None
        }
    )

    veh_map: Dict[int, Vehicle] = {}
    if veh_ids:
        v_rows = (
            await db.execute(
                select(Vehicle)
                .options(noload("*"))
                .where(Vehicle.company_id == company_id, Vehicle.id.in_(veh_ids))
            )
        ).scalars().all()
        veh_map = {v.id: v for v in v_rows}

    drv_map: Dict[int, Driver] = {}
    if drv_ids:
        d_rows = (
            await db.execute(
                select(Driver)
                .options(noload("*"))
                .where(Driver.company_id == company_id, Driver.id.in_(drv_ids))
            )
        ).scalars().all()
        drv_map = {d.id: d for d in d_rows}

    vnd_map: Dict[int, Vendor] = {}
    if vnd_ids:
        vn_rows = (
            await db.execute(
                select(Vendor)
                .options(noload("*"))
                .where(Vendor.company_id == company_id, Vendor.id.in_(vnd_ids))
            )
        ).scalars().all()
        vnd_map = {vn.id: vn for vn in vn_rows}

    doc_map: Dict[Any, Document] = {}
    signed_by_path: Dict[str, Optional[str]] = {}
    if doc_ids:
        doc_rows = (
            await db.execute(
                select(Document)
                .options(noload("*"))
                .where(Document.company_id == company_id, Document.id.in_(doc_ids))
            )
        ).scalars().all()
        doc_map = {d.id: d for d in doc_rows}
        paths = list({d.storage_path for d in doc_rows if d.storage_path})
        if paths:
            signed_by_path = await storage_service.create_signed_urls_batch_async(
                paths, expires_in=3600, expected_company_id=company_id
            )

    responses: List[MaintenanceRecordResponse] = []
    for record in records:
        vehicle = veh_map.get(record.vehicle_id) if record.vehicle_id else None
        driver = drv_map.get(record.driver_id) if record.driver_id else None
        vendor = vnd_map.get(record.vendor_id) if record.vendor_id else None
        doc_items: List[MaintenanceDocumentResponse] = []
        for d_link in record.documents or []:
            doc = doc_map.get(d_link.document_id)
            signed = (
                (signed_by_path.get(doc.storage_path) or doc.storage_path)
                if (doc and doc.storage_path)
                else None
            )
            doc_items.append(
                MaintenanceDocumentResponse(
                    id=d_link.id,
                    document_id=d_link.document_id,
                    document_name=doc.name or doc.original_filename if doc else None,
                    mime_type=doc.mime_type if doc else None,
                    signed_url=signed,
                )
            )
        responses.append(
            MaintenanceRecordResponse(
                id=record.id,
                business_id=record.business_id,
                status=record.status,
                category=record.category,
                service_type=record.service_type,
                priority=record.priority or "MEDIUM",
                company_id=record.company_id,
                vehicle_id=record.vehicle_id,
                vehicle_plate=vehicle.registration_number if vehicle else None,
                driver_id=record.driver_id,
                driver_name=driver.name if driver else None,
                trip_id=record.trip_id,
                expense_id=record.expense_id,
                vendor_id=record.vendor_id,
                vendor_name=vendor.display_name if vendor else None,
                breakdown_ticket_id=record.breakdown_ticket_id,
                invoice_number=record.invoice_number,
                description=record.description,
                notes=record.notes,
                odometer=record.odometer,
                cost=float(record.cost or 0.0),
                parts_cost=float(record.parts_cost or 0.0),
                labour_cost=float(record.labour_cost or 0.0),
                other_cost=float(record.other_cost or 0.0),
                workshop=record.workshop,
                service_provider=record.service_provider,
                scheduled_date=record.scheduled_date,
                started_date=record.started_date,
                completed_date=record.completed_date,
                downtime_hours=record.downtime_hours,
                next_service_due_km=record.next_service_due_km,
                next_service_due_date=record.next_service_due_date,
                tasks=[MaintenanceTaskResponse.model_validate(t) for t in (record.tasks or [])],
                parts=[MaintenancePartResponse.model_validate(p) for p in (record.parts or [])],
                labour=[MaintenanceLabourResponse.model_validate(l) for l in (record.labour or [])],
                documents=doc_items,
                origin_type=record.origin_type,
                origin_id=record.origin_id,
                created_at=record.created_at,
                updated_at=record.updated_at,
            )
        )
    return responses


async def _get_locked_maintenance_record(
    db: AsyncSession, maintenance_id: int, company_id: int
) -> Optional[MaintenanceRecord]:
    stmt = (
        select(MaintenanceRecord)
        .where(MaintenanceRecord.id == maintenance_id, MaintenanceRecord.company_id == company_id)
        .options(
            selectinload(MaintenanceRecord.parts),
            selectinload(MaintenanceRecord.labour),
            selectinload(MaintenanceRecord.tasks),
            selectinload(MaintenanceRecord.documents),
        )
        .with_for_update()
    )
    return (await db.execute(stmt)).scalar_one_or_none()


async def _recalculate_maintenance_cost(db: AsyncSession, record: MaintenanceRecord) -> None:
    parts_total = round(sum(float(p.total_cost or 0.0) for p in (record.parts or [])), 2)
    labour_total = round(sum(float(l.total_cost or 0.0) for l in (record.labour or [])), 2)
    other_val = round(float(record.other_cost or 0.0), 2)
    record.parts_cost = parts_total
    record.labour_cost = labour_total
    if parts_total > 0 or labour_total > 0 or other_val > 0 or record.cost is None:
        record.cost = round(parts_total + labour_total + other_val, 2)
    await ensure_maintenance_expense(db, record)


async def _verify_mutability(db: AsyncSession, record: MaintenanceRecord) -> None:
    if record.status == MaintenanceStatus.COMPLETED and record.expense_id:
        expense = await db.get(Expense, record.expense_id)
        if expense and expense.status == ExpenseStatus.APPROVED:
            raise HTTPException(
                400,
                "Maintenance is finalized and its linked expense is already APPROVED. Parts and labour cannot be modified.",
            )


async def _deduct_spare_part_stock(
    db: AsyncSession,
    *,
    company_id: int,
    spare_part_id: int,
    quantity: float,
    movement_type: str,
    actor: str,
    reference_type: Optional[str] = None,
    reference_id: Optional[int] = None,
    vehicle_id: Optional[int] = None,
    notes: Optional[str] = None,
) -> SparePart:
    part = (
        await db.execute(
            select(SparePart)
            .where(SparePart.id == spare_part_id, SparePart.company_id == company_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if not part:
        raise HTTPException(404, f"Spare part #{spare_part_id} not found")

    prev_stock = float(part.current_stock or 0.0)
    new_stock = round(prev_stock - quantity, 3)
    if new_stock < 0:
        raise HTTPException(
            400,
            f"Insufficient stock for {part.name} ({part.sku}): available {prev_stock}, requested {quantity}.",
        )
    part.current_stock = new_stock
    db.add(part)

    mov = SparePartMovement(
        company_id=company_id,
        spare_part_id=part.id,
        movement_type=movement_type,
        quantity_delta=-abs(quantity),
        previous_stock=prev_stock,
        new_stock=new_stock,
        unit_cost=part.unit_cost,
        reference_type=reference_type,
        reference_id=reference_id,
        vehicle_id=vehicle_id,
        notes=notes,
        performed_by=actor,
    )
    db.add(mov)

    if new_stock <= (part.reorder_level or 0.0):
        await emit_realtime_notification(
            db,
            company_id=company_id,
            category=NotificationCategory.VEHICLE,
            title=f"Low Spare Part Stock: {part.name} ({part.sku})",
            description=(
                f"Stock for {part.name} dropped to {new_stock} {part.unit} "
                f"(reorder threshold: {part.reorder_level})."
            ),
            event_type="spare_part_low_stock",
            payload={"spare_part_id": part.id, "sku": part.sku, "current_stock": new_stock},
            reference_type="spare_part",
            reference_id=str(part.id),
            action_url="/dashboard/maintenance",
        )
    return part


async def _apply_completion_effects(
    db: AsyncSession,
    record: MaintenanceRecord,
    actor: str,
    deduct_inventory: bool = True,
) -> None:
    completed_dt = record.completed_date or datetime.now(timezone.utc)
    record.completed_date = completed_dt

    # 1. Update linked Vehicle odometer & preventive status
    if record.vehicle_id:
        vehicle = await db.get(Vehicle, record.vehicle_id)
        if vehicle:
            vehicle.last_service_date = completed_dt
            if record.odometer is not None:
                vehicle.last_service_odometer = record.odometer
                OdometerService.update_odometer_if_valid(vehicle, record.odometer, completed_dt)
            vehicle.maintenance_status = "NOT_DUE"
            db.add(vehicle)

            # Update active preventive MaintenanceSchedule records for this vehicle
            s_res = await db.execute(
                select(MaintenanceSchedule).where(
                    MaintenanceSchedule.vehicle_id == vehicle.id,
                    MaintenanceSchedule.company_id == record.company_id,
                    MaintenanceSchedule.is_active == True,
                )
            )
            for sched in s_res.scalars().all():
                if (
                    record.service_type == sched.service_type
                    or record.category == MaintenanceCategory.PREVENTIVE
                ):
                    sched.last_performed_date = completed_dt
                    if record.odometer is not None:
                        sched.last_performed_odometer = record.odometer
                    elif vehicle.current_odometer is not None:
                        sched.last_performed_odometer = vehicle.current_odometer
                    if sched.interval_km and sched.last_performed_odometer is not None:
                        sched.next_due_odometer = sched.last_performed_odometer + sched.interval_km
                    if sched.interval_days:
                        sched.next_due_date = completed_dt + timedelta(days=sched.interval_days)
                    db.add(sched)

    # 2. Atomic stock deduction for any linked spare parts not yet deducted
    if deduct_inventory:
        for p_item in record.parts or []:
            if p_item.spare_part_id and not p_item.stock_deducted:
                await _deduct_spare_part_stock(
                    db,
                    company_id=record.company_id,
                    spare_part_id=p_item.spare_part_id,
                    quantity=float(p_item.quantity),
                    movement_type="CONSUMPTION",
                    actor=actor,
                    reference_type="MAINTENANCE",
                    reference_id=record.id,
                    vehicle_id=record.vehicle_id,
                    notes=f"Auto-consumed on completion of {record.business_id}",
                )
                p_item.stock_deducted = True
                db.add(p_item)

    # 3. Synchronize authoritative expense
    await _recalculate_maintenance_cost(db, record)

    # 4. If linked to a breakdown ticket, mark breakdown resolved
    if record.breakdown_ticket_id:
        ticket = await db.get(BreakdownTicket, record.breakdown_ticket_id)
        if ticket and ticket.status not in ("RESOLVED", "CLOSED"):
            ticket.status = "RESOLVED"
            ticket.resolved_at = completed_dt
            ticket.resolution_notes = record.notes or record.description or "Maintenance completed"
            db.add(ticket)


# ===========================================================================
# STATIC ROUTES FIRST (Service Types, Analytics, Search, Schedules, Inventory, Breakdowns)
# ===========================================================================

@router.get("/maintenance/service-types")
async def get_service_types(current_user: User = Depends(get_current_user)):
    """Return industry-standard vehicle maintenance service types catalog."""
    return {"service_types": SERVICE_TYPES}


@router.get("/maintenance/analytics")
async def get_maintenance_analytics(
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
    vehicle_id: Optional[int] = None,
    category: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Comprehensive, real-DB Fleet Maintenance KPIs and chart datasets."""
    company_id = current_user.company_id
    base_filters = [MaintenanceRecord.company_id == company_id]
    if vehicle_id:
        base_filters.append(MaintenanceRecord.vehicle_id == vehicle_id)
    if category and category.strip().upper() != "ALL":
        try:
            base_filters.append(MaintenanceRecord.category == MaintenanceCategory(category.strip().upper()))
        except ValueError:
            pass

    if start_date is not None:
        start_date = (
            start_date.replace(tzinfo=timezone.utc)
            if start_date.tzinfo is None
            else start_date.astimezone(timezone.utc)
        )
    if end_date is not None:
        end_date = (
            end_date.replace(tzinfo=timezone.utc)
            if end_date.tzinfo is None
            else end_date.astimezone(timezone.utc)
        )

    completed_filters = list(base_filters) + [MaintenanceRecord.status == MaintenanceStatus.COMPLETED]
    if start_date:
        completed_filters.append(MaintenanceRecord.completed_date >= start_date)
    if end_date:
        completed_filters.append(MaintenanceRecord.completed_date <= end_date)

    completed_records = list(
        (await db.execute(select(MaintenanceRecord).where(*completed_filters))).scalars().all()
    )
    all_records_stmt = select(MaintenanceRecord).where(*base_filters)
    if start_date:
        all_records_stmt = all_records_stmt.where(
            or_(MaintenanceRecord.scheduled_date >= start_date, MaintenanceRecord.created_at >= start_date)
        )
    if end_date:
        all_records_stmt = all_records_stmt.where(
            or_(MaintenanceRecord.scheduled_date <= end_date, MaintenanceRecord.created_at <= end_date)
        )
    all_records = list((await db.execute(all_records_stmt)).scalars().all())

    total_spend = round(sum(float(r.cost or 0.0) for r in completed_records), 2)
    preventive_spend = round(
        sum(float(r.cost or 0.0) for r in completed_records if r.category == MaintenanceCategory.PREVENTIVE), 2
    )
    corrective_spend = round(total_spend - preventive_spend, 2)
    parts_spend = round(sum(float(r.parts_cost or 0.0) for r in completed_records), 2)
    labour_spend = round(sum(float(r.labour_cost or 0.0) for r in completed_records), 2)
    other_spend = round(sum(float(r.other_cost or 0.0) for r in completed_records), 2)

    completed_count = len(completed_records)
    scheduled_count = sum(
        1 for r in all_records if r.status in (MaintenanceStatus.SCHEDULED, MaintenanceStatus.CONFIRMED, MaintenanceStatus.CREATED, MaintenanceStatus.DRAFT)
    )
    in_progress_count = sum(
        1 for r in all_records if r.status in (MaintenanceStatus.IN_PROGRESS, MaintenanceStatus.STARTED, MaintenanceStatus.ON_HOLD)
    )
    downtime_vals = [float(r.downtime_hours) for r in completed_records if r.downtime_hours is not None]
    avg_downtime_hours = round(sum(downtime_vals) / len(downtime_vals), 1) if downtime_vals else 0.0
    avg_cost_per_service = round(total_spend / completed_count, 2) if completed_count > 0 else 0.0

    # Vehicle breakdown & Cost per KM
    vehicles = list((await db.execute(select(Vehicle).where(Vehicle.company_id == company_id))).scalars().all())
    veh_map = {v.id: v for v in vehicles}
    overdue_count = sum(1 for v in vehicles if v.maintenance_status == "OVERDUE")
    due_soon_count = sum(1 for v in vehicles if v.maintenance_status in ("DUE", "DUE_SOON"))

    # Sum trip distance per vehicle for real cost-per-km
    trip_dist_rows = (
        await db.execute(
            select(
                Trip.vehicle_id,
                func.sum(func.coalesce(Trip.actual_distance, Trip.planned_distance, 0.0)).label("total_km"),
            )
            .where(Trip.company_id == company_id, Trip.vehicle_id.isnot(None))
            .group_by(Trip.vehicle_id)
        )
    ).all()
    km_by_vehicle = {row.vehicle_id: float(row.total_km or 0.0) for row in trip_dist_rows}

    spend_by_vehicle: Dict[int, float] = {}
    count_by_vehicle: Dict[int, int] = {}
    for r in completed_records:
        if r.vehicle_id:
            spend_by_vehicle[r.vehicle_id] = round(spend_by_vehicle.get(r.vehicle_id, 0.0) + float(r.cost or 0.0), 2)
            count_by_vehicle[r.vehicle_id] = count_by_vehicle.get(r.vehicle_id, 0) + 1

    cost_per_km_by_vehicle: Dict[int, float] = {}
    vehicle_breakdown = []
    for vid, v_spend in spend_by_vehicle.items():
        veh = veh_map.get(vid)
        total_km = km_by_vehicle.get(vid, 0.0) or (float(veh.current_odometer or 0.0) if veh else 0.0)
        cpk = round(v_spend / total_km, 2) if total_km > 0 else 0.0
        cost_per_km_by_vehicle[vid] = cpk
        vehicle_breakdown.append({
            "vehicle_id": vid,
            "registration_number": veh.registration_number if veh else f"Vehicle #{vid}",
            "total_spend": v_spend,
            "services_count": count_by_vehicle.get(vid, 0),
            "cost_per_km": cpk,
        })
    vehicle_breakdown.sort(key=lambda x: x["total_spend"], reverse=True)

    # Monthly trend
    monthly_buckets: Dict[str, Dict[str, Any]] = {}
    for r in completed_records:
        dt = r.completed_date or r.created_at
        if not dt:
            continue
        m_key = dt.strftime("%Y-%m")
        if m_key not in monthly_buckets:
            monthly_buckets[m_key] = {
                "month": m_key,
                "total_spend": 0.0,
                "preventive_spend": 0.0,
                "corrective_spend": 0.0,
                "services_count": 0,
            }
        amt = float(r.cost or 0.0)
        monthly_buckets[m_key]["total_spend"] = round(monthly_buckets[m_key]["total_spend"] + amt, 2)
        if r.category == MaintenanceCategory.PREVENTIVE:
            monthly_buckets[m_key]["preventive_spend"] = round(monthly_buckets[m_key]["preventive_spend"] + amt, 2)
        else:
            monthly_buckets[m_key]["corrective_spend"] = round(monthly_buckets[m_key]["corrective_spend"] + amt, 2)
        monthly_buckets[m_key]["services_count"] += 1
    monthly_trend = [monthly_buckets[k] for k in sorted(monthly_buckets.keys())]

    # Category breakdown
    cat_totals: Dict[str, Dict[str, Any]] = {}
    for r in completed_records:
        c_key = r.category.value if hasattr(r.category, "value") else str(r.category)
        if c_key not in cat_totals:
            cat_totals[c_key] = {"category": c_key, "total_spend": 0.0, "count": 0}
        cat_totals[c_key]["total_spend"] = round(cat_totals[c_key]["total_spend"] + float(r.cost or 0.0), 2)
        cat_totals[c_key]["count"] += 1
    category_breakdown = []
    for item in cat_totals.values():
        pct = round((item["total_spend"] / total_spend) * 100, 1) if total_spend > 0 else 0.0
        category_breakdown.append({**item, "percentage": pct})

    # Inventory & Breakdown metrics
    parts_rows = list(
        (await db.execute(select(SparePart).where(SparePart.company_id == company_id, SparePart.is_active == True))).scalars().all()
    )
    low_stock_parts_count = sum(1 for p in parts_rows if float(p.current_stock or 0.0) <= float(p.reorder_level or 0.0))
    inventory_valuation = round(sum(float(p.current_stock or 0.0) * float(p.unit_cost or 0.0) for p in parts_rows), 2)

    open_breakdowns_count = await db.scalar(
        select(func.count(BreakdownTicket.id)).where(
            BreakdownTicket.company_id == company_id,
            BreakdownTicket.status.notin_(["RESOLVED", "CLOSED", "CANCELLED"]),
        )
    ) or 0

    return {
        "total_spend": total_spend,
        "preventive_spend": preventive_spend,
        "corrective_spend": corrective_spend,
        "parts_spend": parts_spend,
        "labour_spend": labour_spend,
        "other_spend": other_spend,
        "completed_count": completed_count,
        "scheduled_count": scheduled_count,
        "in_progress_count": in_progress_count,
        "overdue_count": overdue_count,
        "due_soon_count": due_soon_count,
        "total_events": len(all_records),
        "avg_cost_per_service": avg_cost_per_service,
        "avg_downtime_hours": avg_downtime_hours,
        "open_breakdowns_count": int(open_breakdowns_count),
        "low_stock_parts_count": low_stock_parts_count,
        "total_skus_count": len(parts_rows),
        "inventory_valuation": inventory_valuation,
        "spend_by_vehicle": spend_by_vehicle,
        "cost_per_km_by_vehicle": cost_per_km_by_vehicle,
        "vehicle_breakdown": vehicle_breakdown,
        "monthly_trend": monthly_trend,
        "category_breakdown": category_breakdown,
    }


@router.get("/maintenance/search", response_model=List[MaintenanceRecordResponse])
async def search_maintenance(
    status: Optional[MaintenanceStatus] = Query(None),
    vehicle_id: Optional[int] = Query(None),
    category: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> List[MaintenanceRecordResponse]:
    """Search company-scoped maintenance records."""
    return await list_maintenance(
        status=status,
        vehicle_id=vehicle_id,
        category=category,
        search=search,
        limit=limit,
        offset=offset,
        db=db,
        current_user=current_user,
    )


# ----------------- PREVENTIVE SCHEDULES & ENGINE -----------------

@router.get("/maintenance/schedules", response_model=List[MaintenanceScheduleResponse])
async def list_maintenance_schedules(
    vehicle_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    stmt = select(MaintenanceSchedule).where(MaintenanceSchedule.company_id == current_user.company_id)
    if vehicle_id:
        stmt = stmt.where(MaintenanceSchedule.vehicle_id == vehicle_id)
    stmt = stmt.order_by(MaintenanceSchedule.id.desc())
    schedules = list((await db.execute(stmt)).scalars().all())
    vehicles = {
        v.id: v
        for v in (await db.execute(select(Vehicle).where(Vehicle.company_id == current_user.company_id))).scalars().all()
    }
    resp = []
    for s in schedules:
        veh = vehicles.get(s.vehicle_id)
        due_status = MaintenanceDueService.evaluate_schedule_status(s, veh) if veh else "NOT_DUE"
        resp.append(
            MaintenanceScheduleResponse(
                id=s.id,
                company_id=s.company_id,
                vehicle_id=s.vehicle_id,
                vehicle_plate=veh.registration_number if veh else None,
                current_odometer=veh.current_odometer if veh else None,
                title=s.title,
                service_type=s.service_type,
                interval_km=s.interval_km,
                interval_days=s.interval_days,
                last_performed_odometer=s.last_performed_odometer,
                last_performed_date=s.last_performed_date,
                next_due_odometer=s.next_due_odometer,
                next_due_date=s.next_due_date,
                estimated_cost=s.estimated_cost,
                reminder_km_before=s.reminder_km_before,
                reminder_days_before=s.reminder_days_before,
                due_status=due_status,
                is_active=s.is_active,
            )
        )
    return resp


@router.post("/maintenance/schedules", response_model=MaintenanceScheduleResponse, status_code=201)
async def create_maintenance_schedule(
    payload: MaintenanceScheduleCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_non_driver),
):
    if not payload.interval_km and not payload.interval_days:
        raise HTTPException(400, "Provide at least interval_km or interval_days for preventive schedule.")
    veh = await db.get(Vehicle, payload.vehicle_id)
    if not veh or veh.company_id != current_user.company_id:
        raise HTTPException(404, "Vehicle not found")

    base_odo = payload.last_performed_odometer if payload.last_performed_odometer is not None else veh.current_odometer
    base_dt = payload.last_performed_date or veh.last_service_date or datetime.now(timezone.utc)
    if base_dt and base_dt.tzinfo is None:
        base_dt = base_dt.replace(tzinfo=timezone.utc)

    next_odo = (base_odo + payload.interval_km) if (payload.interval_km and base_odo is not None) else None
    next_dt = (base_dt + timedelta(days=payload.interval_days)) if (payload.interval_days and base_dt) else None

    sched = MaintenanceSchedule(
        company_id=current_user.company_id,
        vehicle_id=veh.id,
        title=payload.title,
        service_type=payload.service_type,
        interval_km=payload.interval_km,
        interval_days=payload.interval_days,
        last_performed_odometer=base_odo,
        last_performed_date=base_dt,
        next_due_odometer=next_odo,
        next_due_date=next_dt,
        estimated_cost=payload.estimated_cost,
        reminder_km_before=payload.reminder_km_before,
        reminder_days_before=payload.reminder_days_before,
        is_active=True,
    )
    db.add(sched)
    await db.commit()
    await db.refresh(sched)
    due_status = MaintenanceDueService.evaluate_schedule_status(sched, veh)
    return MaintenanceScheduleResponse(
        id=sched.id,
        company_id=sched.company_id,
        vehicle_id=sched.vehicle_id,
        vehicle_plate=veh.registration_number,
        current_odometer=veh.current_odometer,
        title=sched.title,
        service_type=sched.service_type,
        interval_km=sched.interval_km,
        interval_days=sched.interval_days,
        last_performed_odometer=sched.last_performed_odometer,
        last_performed_date=sched.last_performed_date,
        next_due_odometer=sched.next_due_odometer,
        next_due_date=sched.next_due_date,
        estimated_cost=sched.estimated_cost,
        reminder_km_before=sched.reminder_km_before,
        reminder_days_before=sched.reminder_days_before,
        due_status=due_status,
        is_active=sched.is_active,
    )


@router.patch("/maintenance/schedules/{schedule_id}", response_model=MaintenanceScheduleResponse)
async def update_maintenance_schedule(
    schedule_id: int,
    payload: MaintenanceScheduleUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_non_driver),
):
    sched = await db.get(MaintenanceSchedule, schedule_id)
    if not sched or sched.company_id != current_user.company_id:
        raise HTTPException(404, "Preventive schedule not found")
    for field in ("title", "service_type", "interval_km", "interval_days", "last_performed_odometer", "last_performed_date", "estimated_cost", "reminder_km_before", "reminder_days_before", "is_active"):
        val = getattr(payload, field)
        if val is not None:
            setattr(sched, field, val)
    if sched.interval_km and sched.last_performed_odometer is not None:
        sched.next_due_odometer = sched.last_performed_odometer + sched.interval_km
    if sched.interval_days and sched.last_performed_date is not None:
        base_dt = sched.last_performed_date
        if base_dt.tzinfo is None:
            base_dt = base_dt.replace(tzinfo=timezone.utc)
        sched.next_due_date = base_dt + timedelta(days=sched.interval_days)
    db.add(sched)
    await db.commit()
    await db.refresh(sched)
    veh = await db.get(Vehicle, sched.vehicle_id)
    return MaintenanceScheduleResponse(
        id=sched.id,
        company_id=sched.company_id,
        vehicle_id=sched.vehicle_id,
        vehicle_plate=veh.registration_number if veh else None,
        current_odometer=veh.current_odometer if veh else None,
        title=sched.title,
        service_type=sched.service_type,
        interval_km=sched.interval_km,
        interval_days=sched.interval_days,
        last_performed_odometer=sched.last_performed_odometer,
        last_performed_date=sched.last_performed_date,
        next_due_odometer=sched.next_due_odometer,
        next_due_date=sched.next_due_date,
        estimated_cost=sched.estimated_cost,
        reminder_km_before=sched.reminder_km_before,
        reminder_days_before=sched.reminder_days_before,
        due_status=MaintenanceDueService.evaluate_schedule_status(sched, veh) if veh else "NOT_DUE",
        is_active=sched.is_active,
    )


@router.delete("/maintenance/schedules/{schedule_id}", status_code=204)
async def delete_maintenance_schedule(
    schedule_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_non_driver),
):
    sched = await db.get(MaintenanceSchedule, schedule_id)
    if not sched or sched.company_id != current_user.company_id:
        raise HTTPException(404, "Preventive schedule not found")
    await db.delete(sched)
    await db.commit()


@router.post("/maintenance/evaluate-due")
async def evaluate_preventive_due_statuses(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_non_driver),
):
    """Run Preventive Maintenance evaluation sweep for all company vehicles."""
    svc = MaintenanceDueService(db)
    summary = await svc.sweep_maintenance_status(company_id=current_user.company_id)
    return {"status": "completed", **summary}


# ----------------- SPARE PARTS INVENTORY -----------------

@router.get("/maintenance/inventory", response_model=List[SparePartResponse])
async def list_spare_parts_inventory(
    category: Optional[str] = Query(None),
    low_stock_only: bool = Query(False),
    search: Optional[str] = Query(None),
    include_inactive: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    stmt = select(SparePart).where(SparePart.company_id == current_user.company_id)
    if not include_inactive:
        stmt = stmt.where(SparePart.is_active == True)
    if category and category.upper() != "ALL":
        stmt = stmt.where(SparePart.category == category.upper())
    if search:
        term = f"%{search.strip()}%"
        stmt = stmt.where(or_(SparePart.name.ilike(term), SparePart.sku.ilike(term), SparePart.supplier_name.ilike(term)))
    stmt = stmt.order_by(SparePart.name.asc())
    parts = list((await db.execute(stmt)).scalars().all())
    if low_stock_only:
        parts = [p for p in parts if float(p.current_stock or 0.0) <= float(p.reorder_level or 0.0)]
    return [_serialize_spare_part(p) for p in parts]


@router.get("/maintenance/inventory/export")
async def export_spare_parts_inventory_csv(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Export company spare parts inventory as CSV."""
    stmt = (
        select(SparePart)
        .where(SparePart.company_id == current_user.company_id, SparePart.is_active == True)
        .order_by(SparePart.name.asc())
    )
    parts = list((await db.execute(stmt)).scalars().all())
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["SKU", "Part Name", "Category", "Unit", "Current Stock", "Reorder Level", "Min Stock", "Unit Cost (INR)", "Stock Value (INR)", "Status", "Supplier", "Warehouse"])
    for p in parts:
        stock_val = round(float(p.current_stock or 0.0) * float(p.unit_cost or 0.0), 2)
        writer.writerow([
            p.sku, p.name, p.category, p.unit, p.current_stock, p.reorder_level,
            p.min_stock, p.unit_cost, stock_val, _compute_stock_status(p),
            p.supplier_name or "", p.warehouse_location or "",
        ])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=vahan_spare_parts_inventory.csv"},
    )


@router.get("/maintenance/inventory/movements", response_model=List[SparePartMovementResponse])
async def list_all_inventory_movements(
    spare_part_id: Optional[int] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    stmt = (
        select(SparePartMovement, SparePart.name, SparePart.sku)
        .join(SparePart, SparePartMovement.spare_part_id == SparePart.id)
        .where(SparePartMovement.company_id == current_user.company_id)
    )
    if spare_part_id:
        stmt = stmt.where(SparePartMovement.spare_part_id == spare_part_id)
    stmt = stmt.order_by(SparePartMovement.id.desc()).limit(limit)
    rows = (await db.execute(stmt)).all()
    return [
        SparePartMovementResponse(
            id=m.id,
            spare_part_id=m.spare_part_id,
            spare_part_name=p_name,
            sku=sku,
            movement_type=m.movement_type,
            quantity_delta=m.quantity_delta,
            previous_stock=m.previous_stock,
            new_stock=m.new_stock,
            unit_cost=m.unit_cost,
            reference_type=m.reference_type,
            reference_id=m.reference_id,
            vehicle_id=m.vehicle_id,
            notes=m.notes,
            performed_by=m.performed_by,
            created_at=m.created_at,
        )
        for m, p_name, sku in rows
    ]


@router.post("/maintenance/inventory", response_model=SparePartResponse, status_code=201)
async def create_spare_part(
    payload: SparePartCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_non_driver),
):
    sku_clean = payload.sku.strip().upper()
    existing = (
        await db.execute(
            select(SparePart).where(
                SparePart.company_id == current_user.company_id,
                SparePart.sku == sku_clean,
                SparePart.is_active == True,
            )
        )
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(400, f"An active SKU '{sku_clean}' already exists in inventory.")

    if payload.vendor_id:
        vendor = await db.get(Vendor, payload.vendor_id)
        if not vendor or vendor.company_id != current_user.company_id:
            raise HTTPException(400, "Invalid vendor for company")

    part = SparePart(
        company_id=current_user.company_id,
        sku=sku_clean,
        name=payload.name.strip(),
        category=payload.category.strip().upper(),
        unit=payload.unit.strip().upper(),
        current_stock=float(payload.current_stock),
        reorder_level=float(payload.reorder_level),
        min_stock=float(payload.min_stock),
        unit_cost=float(payload.unit_cost),
        supplier_name=payload.supplier_name,
        vendor_id=payload.vendor_id,
        warehouse_location=payload.warehouse_location,
        compatible_models=payload.compatible_models or [],
        notes=payload.notes,
        is_active=True,
    )
    db.add(part)
    await db.flush()

    if part.current_stock > 0:
        db.add(
            SparePartMovement(
                company_id=current_user.company_id,
                spare_part_id=part.id,
                movement_type="INITIAL_STOCK",
                quantity_delta=part.current_stock,
                previous_stock=0.0,
                new_stock=part.current_stock,
                unit_cost=part.unit_cost,
                reference_type="MANUAL",
                notes="Initial SKU opening balance",
                performed_by=_actor_label(current_user),
            )
        )

    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=current_user.company_id,
        actor_user=current_user,
        action="SPARE_PART_CREATED",
        category="MAINTENANCE_HARDWARE",
        resource_type="SPARE_PART",
        resource_id=str(part.id),
        resource_name=part.name,
        new_value={"sku": part.sku, "stock": part.current_stock},
    )
    await db.commit()
    await db.refresh(part)
    return _serialize_spare_part(part)


@router.patch("/maintenance/inventory/{part_id}", response_model=SparePartResponse)
async def update_spare_part(
    part_id: int,
    payload: SparePartUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_non_driver),
):
    part = await db.get(SparePart, part_id)
    if not part or part.company_id != current_user.company_id:
        raise HTTPException(404, "Spare part not found")
    for field in ("name", "category", "unit", "reorder_level", "min_stock", "unit_cost", "supplier_name", "vendor_id", "warehouse_location", "compatible_models", "notes", "is_active"):
        val = getattr(payload, field)
        if val is not None:
            if field in ("category", "unit") and isinstance(val, str):
                val = val.strip().upper()
            setattr(part, field, val)
    db.add(part)
    await db.commit()
    await db.refresh(part)
    return _serialize_spare_part(part)


@router.delete("/maintenance/inventory/{part_id}", status_code=204)
async def delete_spare_part(
    part_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_non_driver),
):
    part = await db.get(SparePart, part_id)
    if not part or part.company_id != current_user.company_id:
        raise HTTPException(404, "Spare part not found")
    part.is_active = False
    db.add(part)
    await db.commit()


@router.post("/maintenance/inventory/{part_id}/stock", response_model=SparePartResponse)
async def adjust_spare_part_stock(
    part_id: int,
    payload: SparePartStockOperation,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_non_driver),
):
    """Execute stock PURCHASE / RECEIVE / ISSUE / RETURN / ADJUSTMENT / TRANSFER with ledger audit."""
    op = payload.operation.strip().upper()
    add_ops = {"PURCHASE", "RECEIVE", "RETURN"}
    sub_ops = {"ISSUE", "TRANSFER"}
    if op not in add_ops and op not in sub_ops and op != "ADJUSTMENT":
        raise HTTPException(400, f"Invalid stock operation '{op}'.")

    is_deduct = op in sub_ops or (op == "ADJUSTMENT" and (payload.direction or "").upper() == "DEDUCT")

    part = (
        await db.execute(
            select(SparePart)
            .where(SparePart.id == part_id, SparePart.company_id == current_user.company_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if not part:
        raise HTTPException(404, "Spare part not found")

    if is_deduct:
        await _deduct_spare_part_stock(
            db,
            company_id=current_user.company_id,
            spare_part_id=part.id,
            quantity=float(payload.quantity),
            movement_type=op,
            actor=_actor_label(current_user),
            reference_type="MAINTENANCE" if payload.maintenance_record_id else "MANUAL",
            reference_id=payload.maintenance_record_id,
            vehicle_id=payload.vehicle_id,
            notes=payload.notes,
        )
    else:
        prev_stock = float(part.current_stock or 0.0)
        new_stock = round(prev_stock + float(payload.quantity), 3)
        part.current_stock = new_stock
        if payload.unit_cost is not None:
            part.unit_cost = float(payload.unit_cost)
        db.add(part)
        db.add(
            SparePartMovement(
                company_id=current_user.company_id,
                spare_part_id=part.id,
                movement_type=op,
                quantity_delta=abs(float(payload.quantity)),
                previous_stock=prev_stock,
                new_stock=new_stock,
                unit_cost=payload.unit_cost if payload.unit_cost is not None else part.unit_cost,
                reference_type="MAINTENANCE" if payload.maintenance_record_id else "MANUAL",
                reference_id=payload.maintenance_record_id,
                vehicle_id=payload.vehicle_id,
                notes=payload.notes,
                performed_by=_actor_label(current_user),
            )
        )

    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=current_user.company_id,
        actor_user=current_user,
        action="SPARE_PART_ADJUSTED",
        category="MAINTENANCE_HARDWARE",
        resource_type="SPARE_PART",
        resource_id=str(part.id),
        resource_name=part.name,
        previous_value={"stock": prev_stock},
        new_value={"stock": part.current_stock},
    )
    await db.commit()
    await db.refresh(part)
    return _serialize_spare_part(part)


@router.get("/maintenance/inventory/{part_id}/movements", response_model=List[SparePartMovementResponse])
async def list_spare_part_movements(
    part_id: int,
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await list_all_inventory_movements(
        spare_part_id=part_id, limit=limit, db=db, current_user=current_user
    )


# ----------------- BREAKDOWN TICKETS -----------------

async def _serialize_breakdown(db: AsyncSession, ticket: BreakdownTicket) -> BreakdownTicketResponse:
    veh = await db.get(Vehicle, ticket.vehicle_id) if ticket.vehicle_id else None
    drv = await db.get(Driver, ticket.driver_id) if ticket.driver_id else None
    return BreakdownTicketResponse(
        id=ticket.id,
        business_id=ticket.business_id,
        company_id=ticket.company_id,
        vehicle_id=ticket.vehicle_id,
        vehicle_plate=veh.registration_number if veh else None,
        driver_id=ticket.driver_id,
        driver_name=drv.name if drv else None,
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


@router.get("/maintenance/breakdowns", response_model=List[BreakdownTicketResponse])
async def list_breakdown_tickets(
    status: Optional[str] = Query(None),
    severity: Optional[str] = Query(None),
    vehicle_id: Optional[int] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    stmt = select(BreakdownTicket).where(BreakdownTicket.company_id == current_user.company_id)
    if status and status.upper() != "ALL":
        stmt = stmt.where(BreakdownTicket.status == status.upper())
    if severity and severity.upper() != "ALL":
        stmt = stmt.where(BreakdownTicket.severity == severity.upper())
    if vehicle_id:
        stmt = stmt.where(BreakdownTicket.vehicle_id == vehicle_id)
    if current_user.role == UserRole.DRIVER:
        drv = (await db.execute(select(Driver).where(Driver.user_id == current_user.id))).scalar_one_or_none()
        if drv:
            stmt = stmt.where(BreakdownTicket.driver_id == drv.id)
    stmt = stmt.order_by(BreakdownTicket.id.desc()).limit(limit)
    tickets = list((await db.execute(stmt)).scalars().all())
    return [await _serialize_breakdown(db, t) for t in tickets]


@router.post("/maintenance/breakdowns", response_model=BreakdownTicketResponse, status_code=201)
async def create_breakdown_ticket(
    payload: BreakdownTicketCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    company_id = current_user.company_id
    driver_id = payload.driver_id
    vehicle_id = payload.vehicle_id

    if current_user.role == UserRole.DRIVER:
        drv = (await db.execute(select(Driver).where(Driver.user_id == current_user.id))).scalar_one_or_none()
        if drv:
            driver_id = drv.id
            if not vehicle_id:
                assigned_veh = (
                    await db.execute(
                        select(Vehicle).where(Vehicle.company_id == company_id, Vehicle.assigned_driver_id == drv.id)
                    )
                ).scalar_one_or_none()
                if assigned_veh:
                    vehicle_id = assigned_veh.id

    if not vehicle_id:
        raise HTTPException(400, "vehicle_id is required to log a breakdown ticket.")

    veh = await db.get(Vehicle, vehicle_id)
    if not veh or veh.company_id != company_id:
        raise HTTPException(404, "Vehicle not found")

    ticket = BreakdownTicket(
        business_id=f"BRK-{uuid.uuid4().hex[:8].upper()}",
        company_id=company_id,
        vehicle_id=veh.id,
        driver_id=driver_id,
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
            company_id=company_id,
            breakdown_ticket_id=ticket.id,
            actor=_actor_label(current_user),
            action="BREAKDOWN_REPORTED",
            new_status="REPORTED",
            notes=ticket.title,
        )
    )

    await emit_realtime_notification(
        db,
        company_id=company_id,
        category=NotificationCategory.ALERT,
        title=f"Breakdown Reported: {veh.registration_number} [{ticket.severity}]",
        description=f"{ticket.title} — {ticket.location_text or 'Check live location'}",
        event_type="breakdown_reported",
        payload={"breakdown_id": ticket.id, "vehicle_id": veh.id, "severity": ticket.severity},
        target_driver_id=driver_id,
        reference_type="breakdown",
        reference_id=str(ticket.id),
        action_url="/dashboard/maintenance",
    )

    await db.commit()
    await db.refresh(ticket)
    return await _serialize_breakdown(db, ticket)


@router.patch("/maintenance/breakdowns/{ticket_id}", response_model=BreakdownTicketResponse)
async def update_breakdown_ticket(
    ticket_id: int,
    payload: BreakdownTicketUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_non_driver),
):
    ticket = await db.get(BreakdownTicket, ticket_id)
    if not ticket or ticket.company_id != current_user.company_id:
        raise HTTPException(404, "Breakdown ticket not found")

    prev_status = ticket.status
    now = datetime.now(timezone.utc)

    if payload.severity:
        ticket.severity = payload.severity.strip().upper()
    if payload.assigned_mechanic is not None:
        ticket.assigned_mechanic = payload.assigned_mechanic
    if payload.assigned_vendor_id is not None:
        ticket.assigned_vendor_id = payload.assigned_vendor_id
    if payload.resolution_notes is not None:
        ticket.resolution_notes = payload.resolution_notes
    if payload.estimated_cost is not None:
        ticket.estimated_cost = payload.estimated_cost

    if payload.status:
        new_st = payload.status.strip().upper()
        ticket.status = new_st
        if new_st == "ACKNOWLEDGED" and not ticket.acknowledged_at:
            ticket.acknowledged_at = now
        elif new_st == "RESOLVED" and not ticket.resolved_at:
            ticket.resolved_at = now
        elif new_st == "CLOSED" and not ticket.closed_at:
            ticket.closed_at = now

    if payload.create_maintenance_record and not ticket.maintenance_record_id:
        m_rec = MaintenanceRecord(
            business_id=f"MNT-{uuid.uuid4().hex[:6].upper()}",
            company_id=ticket.company_id,
            vehicle_id=ticket.vehicle_id,
            driver_id=ticket.driver_id,
            trip_id=ticket.trip_id,
            vendor_id=ticket.assigned_vendor_id,
            breakdown_ticket_id=ticket.id,
            category=MaintenanceCategory.EMERGENCY,
            service_type="EMERGENCY_BREAKDOWN",
            priority=ticket.severity,
            status=MaintenanceStatus.IN_PROGRESS,
            scheduled_date=now,
            started_date=now,
            service_provider=ticket.assigned_mechanic,
            description=f"Breakdown Recovery: {ticket.title} — {ticket.description}",
            odometer=ticket.odometer,
            other_cost=float(ticket.estimated_cost or 0.0),
            cost=float(ticket.estimated_cost or 0.0),
            created_by=_actor_label(current_user),
        )
        db.add(m_rec)
        await db.flush()
        ticket.maintenance_record_id = m_rec.id
        if ticket.status in ("REPORTED", "ACKNOWLEDGED", "ASSIGNED"):
            ticket.status = "IN_PROGRESS"

    db.add(ticket)
    db.add(
        MaintenanceAuditLog(
            company_id=ticket.company_id,
            breakdown_ticket_id=ticket.id,
            actor=_actor_label(current_user),
            action="BREAKDOWN_UPDATED",
            previous_status=prev_status,
            new_status=ticket.status,
            notes=payload.resolution_notes,
        )
    )

    if ticket.status != prev_status and ticket.driver_id:
        await emit_realtime_notification(
            db,
            company_id=ticket.company_id,
            category=NotificationCategory.ALERT,
            title=f"Breakdown Update ({ticket.business_id}): {ticket.status}",
            description=ticket.resolution_notes or f"Assigned: {ticket.assigned_mechanic or 'Workshop team'}",
            event_type="breakdown_status_changed",
            payload={"breakdown_id": ticket.id, "status": ticket.status},
            target_driver_id=ticket.driver_id,
            reference_type="breakdown",
            reference_id=str(ticket.id),
            action_url="/dashboard/maintenance",
        )

    await db.commit()
    await db.refresh(ticket)
    return await _serialize_breakdown(db, ticket)


# ===========================================================================
# CORE MAINTENANCE CRUD & WORKFLOWS
# ===========================================================================

@router.get("/maintenance", response_model=List[MaintenanceRecordResponse])
async def list_maintenance(
    status: Optional[MaintenanceStatus] = Query(None),
    vehicle_id: Optional[int] = Query(None),
    category: Optional[str] = Query(None),
    service_type: Optional[str] = Query(None),
    priority: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    start_date: Optional[datetime] = Query(None),
    end_date: Optional[datetime] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> List[MaintenanceRecordResponse]:
    """List company-scoped maintenance records with optional filters & vehicle/vendor joins."""
    company_id = current_user.company_id
    query = select(MaintenanceRecord).where(MaintenanceRecord.company_id == company_id)

    if status:
        query = query.where(MaintenanceRecord.status == status)
    if vehicle_id:
        query = query.where(MaintenanceRecord.vehicle_id == vehicle_id)
    if category and category.upper() != "ALL":
        query = query.where(MaintenanceRecord.category == MaintenanceCategory(category.upper()))
    if service_type and service_type.upper() != "ALL":
        query = query.where(MaintenanceRecord.service_type == service_type.upper())
    if priority and priority.upper() != "ALL":
        query = query.where(MaintenanceRecord.priority == priority.upper())
    if start_date:
        query = query.where(or_(MaintenanceRecord.scheduled_date >= start_date, MaintenanceRecord.completed_date >= start_date))
    if end_date:
        query = query.where(or_(MaintenanceRecord.scheduled_date <= end_date, MaintenanceRecord.completed_date <= end_date))
    if search:
        term = f"%{search.strip()}%"
        query = query.where(
            or_(
                MaintenanceRecord.business_id.ilike(term),
                MaintenanceRecord.description.ilike(term),
                MaintenanceRecord.workshop.ilike(term),
                MaintenanceRecord.invoice_number.ilike(term),
            )
        )

    query = (
        query.options(
            noload(MaintenanceRecord.vehicle),
            noload(MaintenanceRecord.company),
            noload(MaintenanceRecord.driver),
            noload(MaintenanceRecord.trip),
            noload(MaintenanceRecord.expense),
            selectinload(MaintenanceRecord.tasks),
            selectinload(MaintenanceRecord.parts),
            selectinload(MaintenanceRecord.labour),
            selectinload(MaintenanceRecord.documents),
        )
        .order_by(MaintenanceRecord.id.desc())
        .offset(offset)
        .limit(limit)
    )
    records = list((await db.execute(query)).scalars().all())
    return await _serialize_maintenance_records_batch(db, records, company_id)


@router.get("/vehicles/{vehicle_id}/maintenance", response_model=List[MaintenanceRecordResponse])
async def get_maintenance_by_vehicle(
    vehicle_id: int,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> List[MaintenanceRecordResponse]:
    """Get all maintenance records associated with a specific vehicle."""
    vehicle = await db.get(Vehicle, vehicle_id)
    if not vehicle or vehicle.company_id != current_user.company_id:
        raise HTTPException(404, f"Vehicle {vehicle_id} not found")

    result = await db.execute(
        select(MaintenanceRecord)
        .options(
            noload(MaintenanceRecord.vehicle),
            noload(MaintenanceRecord.company),
            noload(MaintenanceRecord.driver),
            noload(MaintenanceRecord.trip),
            noload(MaintenanceRecord.expense),
            selectinload(MaintenanceRecord.tasks),
            selectinload(MaintenanceRecord.parts),
            selectinload(MaintenanceRecord.labour),
            selectinload(MaintenanceRecord.documents),
        )
        .where(
            MaintenanceRecord.vehicle_id == vehicle_id,
            MaintenanceRecord.company_id == current_user.company_id,
        )
        .order_by(MaintenanceRecord.id.desc())
        .offset(offset)
        .limit(limit)
    )
    records = list(result.scalars().all())
    return await _serialize_maintenance_records_batch(db, records, current_user.company_id)


@router.get("/maintenance/{maintenance_id}", response_model=MaintenanceRecordResponse)
async def get_maintenance(
    maintenance_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MaintenanceRecordResponse:
    """Get a single maintenance record by ID. Verifies company ownership."""
    record = (
        await db.execute(
            select(MaintenanceRecord)
            .options(
                noload(MaintenanceRecord.vehicle),
                noload(MaintenanceRecord.company),
                noload(MaintenanceRecord.driver),
                noload(MaintenanceRecord.trip),
                noload(MaintenanceRecord.expense),
                selectinload(MaintenanceRecord.tasks),
                selectinload(MaintenanceRecord.parts),
                selectinload(MaintenanceRecord.labour),
                selectinload(MaintenanceRecord.documents),
            )
            .where(
                MaintenanceRecord.id == maintenance_id,
                MaintenanceRecord.company_id == current_user.company_id,
            )
        )
    ).scalar_one_or_none()
    if not record:
        raise HTTPException(404, f"Maintenance Record {maintenance_id} not found")
    serialized = await _serialize_maintenance_records_batch(db, [record], current_user.company_id)
    return serialized[0]


@router.post("/maintenance", response_model=MaintenanceRecordResponse, status_code=201)
async def create_maintenance(
    payload: MaintenanceCreateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_non_driver),
) -> MaintenanceRecordResponse:
    company_id = current_user.company_id
    # Verify vehicle, driver, and trip belong to caller company
    if payload.vehicle_id:
        vehicle = await db.get(Vehicle, payload.vehicle_id)
        if not vehicle or vehicle.company_id != company_id:
            raise HTTPException(403, "Unauthorized vehicle")
    if payload.driver_id:
        driver = await db.get(Driver, payload.driver_id)
        if not driver or driver.company_id != company_id:
            raise HTTPException(403, "Unauthorized driver")
    if payload.trip_id:
        trip = await db.get(Trip, payload.trip_id)
        if not trip or trip.company_id != company_id:
            raise HTTPException(403, "Unauthorized trip")

    if payload.driver_id:
        driver = await db.get(Driver, payload.driver_id)
        if not driver or driver.company_id != company_id:
            raise HTTPException(403, "Unauthorized driver")

    if payload.vendor_id:
        vendor = await db.get(Vendor, payload.vendor_id)
        if not vendor or vendor.company_id != company_id:
            raise HTTPException(403, "Unauthorized vendor")

    if payload.cost is not None and payload.cost < 0:
        raise HTTPException(400, "Maintenance cost cannot be negative.")
    if payload.other_cost is not None and payload.other_cost < 0:
        raise HTTPException(400, "Maintenance other_cost cannot be negative.")

    other_val = float(payload.other_cost or 0.0)
    total_cost = float(payload.cost) if payload.cost is not None else other_val

    record = MaintenanceRecord(
        business_id=f"MNT-{uuid.uuid4().hex[:6].upper()}",
        company_id=company_id,
        vehicle_id=payload.vehicle_id,
        driver_id=payload.driver_id,
        trip_id=payload.trip_id,
        vendor_id=payload.vendor_id,
        breakdown_ticket_id=payload.breakdown_ticket_id,
        category=payload.category,
        service_type=payload.service_type,
        priority=(payload.priority or "MEDIUM").upper(),
        status=payload.status,
        scheduled_date=payload.scheduled_date,
        started_date=payload.started_date,
        completed_date=payload.completed_date,
        downtime_hours=payload.downtime_hours,
        next_service_due_km=payload.next_service_due_km,
        next_service_due_date=payload.next_service_due_date,
        workshop=payload.workshop,
        service_provider=payload.service_provider,
        invoice_number=payload.invoice_number,
        description=payload.description,
        notes=payload.notes,
        odometer=payload.odometer,
        cost=total_cost,
        other_cost=other_val,
        created_by=_actor_label(current_user),
        origin_type="web_dashboard" if current_user.role != UserRole.DRIVER else "driver_app",
        origin_id=f"user_{current_user.id}",
    )
    db.add(record)
    await db.flush()

    for t_item in payload.tasks or []:
        db.add(
            MaintenanceTask(
                maintenance_record_id=record.id,
                task_type=t_item.task_type,
                description=t_item.description,
                status=t_item.status,
                notes=t_item.notes,
                performed_at=datetime.now(timezone.utc) if t_item.status == TaskStatus.COMPLETED else None,
            )
        )

    db.add(
        MaintenanceAuditLog(
            company_id=company_id,
            maintenance_record_id=record.id,
            actor=_actor_label(current_user),
            action="CREATED",
            new_status=record.status.value,
            notes=record.description,
        )
    )

    if record.status == MaintenanceStatus.COMPLETED:
        await _apply_completion_effects(db, record, _actor_label(current_user))
    else:
        await emit_realtime_notification(
            db,
            company_id=company_id,
            category=NotificationCategory.VEHICLE,
            title=f"Maintenance Scheduled: {record.business_id}",
            description=record.description or f"{record.service_type or record.category.value} scheduled.",
            event_type="maintenance_scheduled",
            payload={"maintenance_id": record.id, "vehicle_id": record.vehicle_id, "status": record.status.value},
            reference_type="maintenance",
            reference_id=str(record.id),
            action_url="/dashboard/maintenance",
        )

    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=company_id,
        actor_user=current_user,
        action="MAINTENANCE_CREATED",
        category="MAINTENANCE_HARDWARE",
        resource_type="MAINTENANCE",
        resource_id=str(record.id),
        resource_name=record.business_id,
        new_value={"vehicle_id": record.vehicle_id, "status": record.status.value, "cost": float(record.cost or 0.0)},
    )
    await db.commit()
    await db.refresh(record)
    return await _serialize_maintenance_record(db, record)


@router.patch("/maintenance/{maintenance_id}", response_model=MaintenanceRecordResponse)
async def update_maintenance(
    maintenance_id: int,
    payload: MaintenanceUpdateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_non_driver),
) -> MaintenanceRecordResponse:
    company_id = current_user.company_id
    record = await _get_locked_maintenance_record(db, maintenance_id, company_id)
    if not record:
        raise HTTPException(404, "Maintenance record not found")

    prev_status = record.status
    for field in (
        "driver_id", "trip_id", "vendor_id", "category", "service_type",
        "scheduled_date", "started_date", "completed_date", "downtime_hours",
        "next_service_due_km", "next_service_due_date", "odometer",
        "description", "notes", "workshop", "service_provider", "invoice_number",
    ):
        val = getattr(payload, field)
        if val is not None:
            setattr(record, field, val)

    if payload.priority is not None:
        record.priority = payload.priority.upper()
    if payload.status is not None:
        record.status = payload.status
        if payload.status in (MaintenanceStatus.IN_PROGRESS, MaintenanceStatus.STARTED) and not record.started_date:
            record.started_date = datetime.now(timezone.utc)
    if payload.other_cost is not None:
        if payload.other_cost < 0:
            raise HTTPException(400, "Maintenance other_cost cannot be negative.")
        record.other_cost = payload.other_cost
    if payload.cost is not None:
        if payload.cost < 0:
            raise HTTPException(400, "Maintenance cost cannot be negative.")
        record.cost = payload.cost
    if payload.trip_id is not None:
        trip = await db.get(Trip, payload.trip_id)
        if not trip or trip.company_id != company_id:
            raise HTTPException(403, "Unauthorized trip")
        record.trip_id = payload.trip_id
    if payload.driver_id is not None:
        driver = await db.get(Driver, payload.driver_id)
        if not driver or driver.company_id != company_id:
            raise HTTPException(403, "Unauthorized driver")
        record.driver_id = payload.driver_id

    record.updated_by = _actor_label(current_user)

    if record.status == MaintenanceStatus.COMPLETED:
        await _apply_completion_effects(db, record, _actor_label(current_user))
    elif payload.other_cost is not None or payload.cost is not None:
        await _recalculate_maintenance_cost(db, record)

    db.add(
        MaintenanceAuditLog(
            company_id=company_id,
            maintenance_record_id=record.id,
            actor=_actor_label(current_user),
            action="UPDATED",
            previous_status=prev_status.value,
            new_status=record.status.value,
            notes=payload.notes,
        )
    )

    await db.commit()
    await db.refresh(record)
    return await _serialize_maintenance_record(db, record)


@router.post("/maintenance/{maintenance_id}/complete", response_model=MaintenanceRecordResponse)
async def complete_maintenance_record(
    maintenance_id: int,
    payload: MaintenanceCompleteRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_non_driver),
) -> MaintenanceRecordResponse:
    """Dedicated workflow endpoint to finalize service, deduct inventory, update vehicle & sync expense."""
    company_id = current_user.company_id
    record = await _get_locked_maintenance_record(db, maintenance_id, company_id)
    if not record:
        raise HTTPException(404, "Maintenance record not found")
    if record.status == MaintenanceStatus.CANCELLED:
        raise HTTPException(400, "Cancelled maintenance records cannot be completed.")

    prev_status = record.status
    record.status = MaintenanceStatus.COMPLETED
    record.completed_date = payload.completed_date or datetime.now(timezone.utc)
    if payload.odometer is not None:
        record.odometer = payload.odometer
    if payload.downtime_hours is not None:
        record.downtime_hours = payload.downtime_hours
    if payload.next_service_due_km is not None:
        record.next_service_due_km = payload.next_service_due_km
    if payload.next_service_due_date is not None:
        record.next_service_due_date = payload.next_service_due_date
    if payload.invoice_number is not None:
        record.invoice_number = payload.invoice_number
    if payload.notes is not None:
        record.notes = payload.notes
    if payload.other_cost is not None:
        record.other_cost = payload.other_cost
    record.updated_by = _actor_label(current_user)

    for t in record.tasks or []:
        if t.status == TaskStatus.PENDING:
            t.status = TaskStatus.COMPLETED
            t.performed_at = record.completed_date
            db.add(t)

    await _apply_completion_effects(db, record, _actor_label(current_user), deduct_inventory=payload.deduct_inventory)

    db.add(
        MaintenanceAuditLog(
            company_id=company_id,
            maintenance_record_id=record.id,
            actor=_actor_label(current_user),
            action="COMPLETED",
            previous_status=prev_status.value,
            new_status=MaintenanceStatus.COMPLETED.value,
            notes=payload.notes or "Maintenance service completed",
        )
    )

    await emit_realtime_notification(
        db,
        company_id=company_id,
        category=NotificationCategory.VEHICLE,
        title=f"Maintenance Completed: {record.business_id}",
        description=f"Total cost: ₹{float(record.cost or 0.0):,.2f}. Expense claim synced for approval.",
        event_type="maintenance_completed",
        payload={"maintenance_id": record.id, "expense_id": record.expense_id, "cost": float(record.cost or 0.0)},
        reference_type="maintenance",
        reference_id=str(record.id),
        action_url="/dashboard/maintenance",
    )

    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=company_id,
        actor_user=current_user,
        action="MAINTENANCE_COMPLETED",
        category="MAINTENANCE_HARDWARE",
        resource_type="MAINTENANCE",
        resource_id=str(record.id),
        resource_name=record.business_id,
        previous_value={"status": prev_status.value},
        new_value={"status": MaintenanceStatus.COMPLETED.value, "cost": float(record.cost or 0.0)},
    )
    await db.commit()
    await db.refresh(record)
    return await _serialize_maintenance_record(db, record)


# ----------------- TASKS -----------------

@router.post("/maintenance/{id}/tasks", response_model=MaintenanceTaskResponse, status_code=201)
async def add_maintenance_task(
    id: int,
    payload: MaintenanceTaskCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_maintenance_write),
):
    record = await _get_locked_maintenance_record(db, id, current_user.company_id)
    if not record:
        raise HTTPException(404, "Maintenance record not found")
    task = MaintenanceTask(
        maintenance_record_id=id,
        task_type=payload.task_type,
        description=payload.description,
        status=payload.status,
        notes=payload.notes,
        performed_at=datetime.now(timezone.utc) if payload.status == TaskStatus.COMPLETED else None,
        origin_type="manual",
        origin_id=f"user_{current_user.id}",
    )
    db.add(task)
    await db.commit()
    await db.refresh(task)
    return task


@router.patch("/maintenance/{id}/tasks/{task_id}", response_model=MaintenanceTaskResponse)
async def update_maintenance_task(
    id: int,
    task_id: int,
    payload: MaintenanceTaskUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_maintenance_write),
):
    record = await _get_locked_maintenance_record(db, id, current_user.company_id)
    if not record:
        raise HTTPException(404, "Maintenance record not found")
    task = await db.get(MaintenanceTask, task_id)
    if not task or task.maintenance_record_id != id:
        raise HTTPException(404, "Task not found")
    if payload.task_type is not None:
        task.task_type = payload.task_type
    if payload.description is not None:
        task.description = payload.description
    if payload.status is not None:
        task.status = payload.status
        if payload.status == TaskStatus.COMPLETED and not task.performed_at:
            task.performed_at = payload.performed_at or datetime.now(timezone.utc)
    if payload.notes is not None:
        task.notes = payload.notes
    await db.commit()
    await db.refresh(task)
    return task


@router.delete("/maintenance/{id}/tasks/{task_id}", status_code=204)
async def delete_maintenance_task(
    id: int,
    task_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_maintenance_write),
):
    record = await _get_locked_maintenance_record(db, id, current_user.company_id)
    if not record:
        raise HTTPException(404, "Maintenance record not found")
    task = await db.get(MaintenanceTask, task_id)
    if not task or task.maintenance_record_id != id:
        raise HTTPException(404, "Task not found")
    await db.delete(task)
    await db.commit()


# ----------------- PARTS -----------------

@router.post("/maintenance/{id}/parts", response_model=MaintenancePartResponse, status_code=201)
async def add_maintenance_part(
    id: int,
    payload: MaintenancePartCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_maintenance_write),
):
    record = await _get_locked_maintenance_record(db, id, current_user.company_id)
    if not record:
        raise HTTPException(404, "Maintenance record not found")
    await _verify_mutability(db, record)

    part_name = payload.name
    part_num = payload.part_number
    unit_cost = payload.unit_cost
    stock_deducted = False

    if payload.spare_part_id:
        inv_part = await db.get(SparePart, payload.spare_part_id)
        if not inv_part or inv_part.company_id != current_user.company_id:
            raise HTTPException(404, "Selected inventory spare part not found")
        part_name = part_name or inv_part.name
        part_num = part_num or inv_part.sku
        if unit_cost is None:
            unit_cost = float(inv_part.unit_cost or 0.0)
        if payload.deduct_stock:
            await _deduct_spare_part_stock(
                db,
                company_id=current_user.company_id,
                spare_part_id=inv_part.id,
                quantity=float(payload.quantity),
                movement_type="ISSUE",
                actor=_actor_label(current_user),
                reference_type="MAINTENANCE",
                reference_id=record.id,
                vehicle_id=record.vehicle_id,
                notes=f"Issued to {record.business_id}",
            )
            stock_deducted = True

    if not part_name:
        raise HTTPException(400, "Part name or spare_part_id is required")
    unit_cost_val = float(unit_cost if unit_cost is not None else 0.0)
    if payload.quantity <= 0 or unit_cost_val < 0:
        raise HTTPException(400, "Quantity must be > 0 and unit_cost must be >= 0")

    part = MaintenancePart(
        maintenance_record_id=id,
        spare_part_id=payload.spare_part_id,
        stock_deducted=stock_deducted,
        name=part_name,
        part_number=part_num,
        quantity=payload.quantity,
        unit_cost=unit_cost_val,
        total_cost=round(payload.quantity * unit_cost_val, 2),
    )
    db.add(part)
    record.parts.append(part)

    await _recalculate_maintenance_cost(db, record)
    await db.commit()
    await db.refresh(part)
    return part


@router.patch("/maintenance/{id}/parts/{part_id}", response_model=MaintenancePartResponse)
async def update_maintenance_part(
    id: int,
    part_id: int,
    payload: MaintenancePartUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_maintenance_write),
):
    record = await _get_locked_maintenance_record(db, id, current_user.company_id)
    if not record:
        raise HTTPException(404, "Maintenance record not found")
    await _verify_mutability(db, record)

    part = await db.get(MaintenancePart, part_id)
    if not part or part.maintenance_record_id != id:
        raise HTTPException(404, "Part not found")

    if payload.name is not None:
        part.name = payload.name
    if payload.part_number is not None:
        part.part_number = payload.part_number
    if payload.quantity is not None:
        if payload.quantity <= 0:
            raise HTTPException(400, "Quantity must be > 0")
        if part.spare_part_id and part.stock_deducted and payload.quantity != part.quantity:
            diff = payload.quantity - part.quantity
            if diff > 0:
                await _deduct_spare_part_stock(
                    db,
                    company_id=current_user.company_id,
                    spare_part_id=part.spare_part_id,
                    quantity=float(diff),
                    movement_type="ISSUE",
                    actor=_actor_label(current_user),
                    reference_type="MAINTENANCE",
                    reference_id=record.id,
                    vehicle_id=record.vehicle_id,
                    notes=f"Quantity increased on {record.business_id}",
                )
            elif diff < 0:
                inv = await db.get(SparePart, part.spare_part_id)
                if inv:
                    prev = float(inv.current_stock or 0.0)
                    inv.current_stock = round(prev + abs(diff), 3)
                    db.add(inv)
                    db.add(
                        SparePartMovement(
                            company_id=current_user.company_id,
                            spare_part_id=inv.id,
                            movement_type="RETURN",
                            quantity_delta=abs(diff),
                            previous_stock=prev,
                            new_stock=inv.current_stock,
                            reference_type="MAINTENANCE",
                            reference_id=record.id,
                            notes=f"Returned excess quantity from {record.business_id}",
                            performed_by=_actor_label(current_user),
                        )
                    )
        part.quantity = payload.quantity
    if payload.unit_cost is not None:
        if payload.unit_cost < 0:
            raise HTTPException(400, "unit_cost must be >= 0")
        part.unit_cost = payload.unit_cost

    part.total_cost = round(part.quantity * part.unit_cost, 2)
    await _recalculate_maintenance_cost(db, record)
    await db.commit()
    await db.refresh(part)
    return part


@router.delete("/maintenance/{id}/parts/{part_id}", status_code=204)
async def delete_maintenance_part(
    id: int,
    part_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_maintenance_write),
):
    record = await _get_locked_maintenance_record(db, id, current_user.company_id)
    if not record:
        raise HTTPException(404, "Maintenance record not found")
    await _verify_mutability(db, record)

    part = await db.get(MaintenancePart, part_id)
    if not part or part.maintenance_record_id != id:
        raise HTTPException(404, "Part not found")

    if part.spare_part_id and part.stock_deducted:
        inv = await db.get(SparePart, part.spare_part_id)
        if inv:
            prev = float(inv.current_stock or 0.0)
            inv.current_stock = round(prev + float(part.quantity), 3)
            db.add(inv)
            db.add(
                SparePartMovement(
                    company_id=current_user.company_id,
                    spare_part_id=inv.id,
                    movement_type="RETURN",
                    quantity_delta=float(part.quantity),
                    previous_stock=prev,
                    new_stock=inv.current_stock,
                    reference_type="MAINTENANCE",
                    reference_id=record.id,
                    notes=f"Restored stock on removal from {record.business_id}",
                    performed_by=_actor_label(current_user),
                )
            )

    await db.delete(part)
    if part in record.parts:
        record.parts.remove(part)

    await _recalculate_maintenance_cost(db, record)
    await db.commit()


# ----------------- LABOUR -----------------

@router.post("/maintenance/{id}/labour", response_model=MaintenanceLabourResponse, status_code=201)
async def add_maintenance_labour(
    id: int,
    payload: MaintenanceLabourCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_maintenance_write),
):
    record = await _get_locked_maintenance_record(db, id, current_user.company_id)
    if not record:
        raise HTTPException(404, "Maintenance record not found")
    await _verify_mutability(db, record)

    if payload.hours <= 0 or payload.hourly_rate < 0:
        raise HTTPException(400, "Hours must be > 0 and hourly_rate must be >= 0")

    labour = MaintenanceLabour(
        maintenance_record_id=id,
        description=payload.description,
        hours=payload.hours,
        hourly_rate=payload.hourly_rate,
        total_cost=round(payload.hours * payload.hourly_rate, 2),
    )
    db.add(labour)
    record.labour.append(labour)
    await _recalculate_maintenance_cost(db, record)
    await db.commit()
    await db.refresh(labour)
    return labour


@router.patch("/maintenance/{id}/labour/{labour_id}", response_model=MaintenanceLabourResponse)
async def update_maintenance_labour(
    id: int,
    labour_id: int,
    payload: MaintenanceLabourUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_maintenance_write),
):
    record = await _get_locked_maintenance_record(db, id, current_user.company_id)
    if not record:
        raise HTTPException(404, "Maintenance record not found")
    await _verify_mutability(db, record)

    labour = await db.get(MaintenanceLabour, labour_id)
    if not labour or labour.maintenance_record_id != id:
        raise HTTPException(404, "Labour not found")

    if payload.description is not None:
        labour.description = payload.description
    if payload.hours is not None:
        if payload.hours <= 0:
            raise HTTPException(400, "Hours must be > 0")
        labour.hours = payload.hours
    if payload.hourly_rate is not None:
        if payload.hourly_rate < 0:
            raise HTTPException(400, "hourly_rate must be >= 0")
        labour.hourly_rate = payload.hourly_rate

    labour.total_cost = round(labour.hours * labour.hourly_rate, 2)
    await _recalculate_maintenance_cost(db, record)
    await db.commit()
    await db.refresh(labour)
    return labour


@router.delete("/maintenance/{id}/labour/{labour_id}", status_code=204)
async def delete_maintenance_labour(
    id: int,
    labour_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_maintenance_write),
):
    record = await _get_locked_maintenance_record(db, id, current_user.company_id)
    if not record:
        raise HTTPException(404, "Maintenance record not found")
    await _verify_mutability(db, record)

    labour = await db.get(MaintenanceLabour, labour_id)
    if not labour or labour.maintenance_record_id != id:
        raise HTTPException(404, "Labour not found")

    await db.delete(labour)
    if labour in record.labour:
        record.labour.remove(labour)

    await _recalculate_maintenance_cost(db, record)
    await db.commit()


# ----------------- DOCUMENTS -----------------

@router.post("/maintenance/{id}/documents", response_model=MaintenanceDocumentResponse, status_code=201)
async def add_maintenance_document(
    id: int,
    payload: MaintenanceDocumentCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_maintenance_write),
):
    record = await db.get(MaintenanceRecord, id)
    if not record or record.company_id != current_user.company_id:
        raise HTTPException(404, "Maintenance record not found")

    doc = await db.get(Document, payload.document_id)
    if not doc or doc.company_id != current_user.company_id:
        raise HTTPException(403, "Document access denied")

    maint_doc = MaintenanceDocument(maintenance_record_id=id, document_id=payload.document_id)
    db.add(maint_doc)
    try:
        await db.commit()
        await db.refresh(maint_doc)
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Document is already linked to this maintenance record")

    signed = None
    if doc.storage_path:
        try:
            signed = await storage_service.create_signed_url_async(
                doc.storage_path, expires_in=3600, expected_company_id=doc.company_id
            )
        except Exception:
            signed = doc.storage_path
    return MaintenanceDocumentResponse(
        id=maint_doc.id,
        document_id=maint_doc.document_id,
        document_name=doc.name or doc.original_filename,
        mime_type=doc.mime_type,
        signed_url=signed,
    )


@router.get("/maintenance/{id}/documents", response_model=list[MaintenanceDocumentResponse])
async def get_maintenance_documents(
    id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    record = await db.get(MaintenanceRecord, id)
    if not record or record.company_id != current_user.company_id:
        raise HTTPException(404, "Maintenance record not found")

    docs = list(
        (await db.execute(select(MaintenanceDocument).where(MaintenanceDocument.maintenance_record_id == id)))
        .scalars()
        .all()
    )
    items: List[MaintenanceDocumentResponse] = []
    for d in docs:
        doc = await db.get(Document, d.document_id)
        signed = None
        if doc and doc.storage_path:
            try:
                signed = await storage_service.create_signed_url_async(
                    doc.storage_path, expires_in=3600, expected_company_id=doc.company_id
                )
            except Exception:
                signed = doc.storage_path
        items.append(
            MaintenanceDocumentResponse(
                id=d.id,
                document_id=d.document_id,
                document_name=(doc.name or doc.original_filename) if doc else None,
                mime_type=doc.mime_type if doc else None,
                signed_url=signed,
            )
        )
    return items


@router.delete("/maintenance/{id}/documents/{document_id}", status_code=204)
async def delete_maintenance_document(
    id: int,
    document_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_maintenance_write),
):
    record = await db.get(MaintenanceRecord, id)
    if not record or record.company_id != current_user.company_id:
        raise HTTPException(404, "Maintenance record not found")

    try:
        doc_uuid = uuid.UUID(document_id)
    except ValueError:
        raise HTTPException(400, "Invalid document_id")
    maint_doc = (
        await db.execute(
            select(MaintenanceDocument).where(
                MaintenanceDocument.maintenance_record_id == id,
                MaintenanceDocument.document_id == doc_uuid,
            )
        )
    ).scalars().first()
    if not maint_doc:
        raise HTTPException(404, "Document linkage not found")

    await db.delete(maint_doc)
    await db.commit()
