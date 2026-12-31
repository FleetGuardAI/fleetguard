"""
FleetGuard — Expense Domain API Router
Authoritative Enterprise Expense Management APIs with full lifecycle workflows:
- Driver & Manual Expense Creation with Category-specific Dynamic Fields
- AI OCR & Manual Receipt Verification Workflows
- Multi-Criteria Search, Filtering & Joined Entity Views
- Approval, Partial Approval, Rejection & Correction Guidance
- Decoupled Payment Execution (UNPAID -> PAYMENT_PENDING -> PAID)
- Operational Analytics & Category Breakdown
- Downstream Fuel Transaction Idempotent Reconciliation
"""

import uuid
import logging
from datetime import datetime, timezone
from typing import List, Optional, Dict, Any

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, Response, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, or_, desc

from database import get_db
from models.expense_domain import (
    Expense, ExpenseCategory, ExpenseStatus, PaymentStatus, VerificationStatus
)
from models.fuel_domain import FuelTransaction, FuelTransactionType, FuelState, FuelSource, FuelStateReliability
from models.operational_event import (
    CaptureMethod,
    EntityType,
    EventType,
    VerificationStatus as OESVerificationStatus,
)
from models.vehicle_domain import Vehicle
from models.driver_domain import Driver
from models.trip_domain import Trip
from models.user import User, UserRole
from models.notification import NotificationCategory
from services.realtime_sync import emit_realtime_notification
from repositories.operational_event_repository import OperationalEventRepository
from schemas.expense_domain import (
    ExpenseResponse,
    ExpenseCreateRequest,
    ExpenseUpdateRequest,
    ExpenseApproveRequest,
    ExpenseRejectRequest,
    ExpenseCorrectionRequest,
    ExpensePaymentRecordRequest,
    ExpenseAnalyticsResponse,
    ExpenseCategoryBreakdown,
    ExpenseAuditHistoryItem
)
from repositories.expense_repository import ExpenseRepository
from services.auth_service import get_current_user, require_any_permission, require_permission
from services.iam_service import get_user_permission_details


async def _require_expense_viewer_or_driver(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    if current_user.role in (UserRole.DRIVER, UserRole.SUPER_ADMIN):
        return current_user
    details = await get_user_permission_details(current_user, db)
    if "expenses.view" not in set(details["effective"]):
        raise HTTPException(status_code=403, detail="Permission denied. Missing required permission: expenses.view")
    return current_user
from services.file_upload_service import storage_service, read_bounded_file, MAX_OCR_FILE_SIZE_BYTES

logger = logging.getLogger("fleetguard.expense_domain")

router = APIRouter(prefix="/v1", tags=["Expense Domain"])

REVIEWER_ROLES = {UserRole.COMPANY_ADMIN, UserRole.SUPER_ADMIN, UserRole.FLEET_MANAGER, UserRole.ADMIN}


async def _get_driver_id_for_user(db: AsyncSession, current_user: User) -> Optional[int]:
    """Resolve the linked Driver.id inside the current user's company."""
    stmt = select(Driver.id).where(Driver.user_id == current_user.id)
    if current_user.company_id is not None:
        stmt = stmt.where(Driver.company_id == current_user.company_id)
    res = await db.execute(stmt)
    return res.scalar_one_or_none()


async def _enforce_driver_expense_scope(db: AsyncSession, current_user: User, expense: Expense) -> None:
    """Block horizontal IDOR: DRIVER users may only access/mutate their own claims."""
    if current_user.role != UserRole.DRIVER:
        return
    my_driver_id = await _get_driver_id_for_user(db, current_user)
    if not my_driver_id or expense.driver_id != my_driver_id:
        raise HTTPException(status_code=403, detail="Access denied for this expense claim")


def resolve_receipt_url(ref: Optional[str], expected_company_id: Optional[int] = None) -> Optional[str]:
    """Helper to transform an internal object storage path into a secure signed delivery URL."""
    if not ref:
        return None
    if ref.startswith("http://") or ref.startswith("https://"):
        return ref
    if ref.startswith("data:"):
        return None
    try:
        signed = storage_service.create_signed_url(
            ref, expires_in=86400, expected_company_id=expected_company_id
        )
        return signed or ref
    except Exception as e:
        logger.warning(f"Could not sign receipt reference {ref}: {e}")
        return ref


def build_expense_response(row: Any) -> ExpenseResponse:
    """Helper to unpack SQLAlchemy Row, tuple, or lone Expense."""
    if hasattr(row, "__getitem__") and not isinstance(row, (str, bytes, dict, Expense)):
        try:
            expense = row[0]
            vehicle_plate = row[1] if len(row) > 1 else None
            driver_name = row[2] if len(row) > 2 else None
        except (IndexError, TypeError, KeyError):
            expense = row
            vehicle_plate = None
            driver_name = None
    else:
        expense = row
        vehicle_plate = None
        driver_name = None

    if hasattr(row, "vehicle_plate") and vehicle_plate is None:
        vehicle_plate = getattr(row, "vehicle_plate", None)
    if hasattr(row, "driver_name") and driver_name is None:
        driver_name = getattr(row, "driver_name", None)

    cat_str = expense.category.value if hasattr(expense.category, "value") else str(expense.category)
    stat_str = expense.status.value if hasattr(expense.status, "value") else str(expense.status)
    pay_str = expense.payment_status.value if hasattr(expense.payment_status, "value") else str(expense.payment_status)
    ver_str = expense.verification_status.value if hasattr(expense.verification_status, "value") else str(expense.verification_status)

    return ExpenseResponse(
        id=expense.id,
        business_id=expense.business_id,
        category=cat_str,
        title=expense.title or expense.description or f"{cat_str.replace('_', ' ').title()} Claim #{expense.id}",
        amount=expense.amount,
        approved_amount=expense.approved_amount if expense.approved_amount is not None else (expense.amount if stat_str == "APPROVED" else None),
        currency=expense.currency or "INR",
        status=stat_str,
        payment_status=pay_str,
        verification_status=ver_str,
        expense_date=expense.expense_date,
        description=expense.description,
        receipt_reference=expense.receipt_reference or expense.receipt_url,
        receipt_url=resolve_receipt_url(expense.receipt_reference or expense.receipt_url),
        ocr_data=expense.ocr_data,
        vehicle_id=expense.vehicle_id,
        vehicle_plate=vehicle_plate,
        driver_id=expense.driver_id,
        driver_name=driver_name,
        trip_id=expense.trip_id,
        maintenance_id=expense.maintenance_id,
        company_id=expense.company_id,
        submitted_by=expense.submitted_by or expense.origin_id,
        origin_type=expense.origin_type or "driver_app",
        origin_id=expense.origin_id or "manual",
        reviewed_by=expense.reviewed_by,
        reviewed_at=expense.reviewed_at,
        rejection_reason=expense.rejection_reason,
        reviewer_notes=expense.reviewer_notes,
        payment_reference=expense.payment_reference,
        paid_at=expense.paid_at,
        paid_by=expense.paid_by,
        fuel_liters=expense.fuel_liters,
        fuel_type=expense.fuel_type,
        price_per_liter=expense.price_per_liter,
        fuel_station=expense.fuel_station,
        odometer=expense.odometer,
        expense_metadata=expense.expense_metadata,
        created_at=expense.created_at,
        updated_at=expense.updated_at
    )


# ─── 1. Query & Search Endpoints ────────────────────────────────────

@router.get("/expenses", response_model=List[ExpenseResponse])
@router.get("/expenses/search", response_model=List[ExpenseResponse])
async def list_expenses(
    response: Response,
    category: Optional[str] = Query(None, description="Filter by ExpenseCategory"),
    status: Optional[str] = Query(None, description="Filter by ExpenseStatus"),
    payment_status: Optional[str] = Query(None, description="Filter by PaymentStatus"),
    verification_status: Optional[str] = Query(None, description="Filter by VerificationStatus"),
    vehicle_id: Optional[int] = Query(None),
    driver_id: Optional[int] = Query(None),
    trip_id: Optional[int] = Query(None),
    search: Optional[str] = Query(None, description="Search plate, driver, title, description, station"),
    start_date: Optional[datetime] = Query(None),
    end_date: Optional[datetime] = Query(None),
    min_amount: Optional[float] = Query(None),
    max_amount: Optional[float] = Query(None),
    has_receipt: Optional[bool] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_expense_viewer_or_driver)
) -> List[ExpenseResponse]:
    """
    Search and list expense claims with server-side pagination, joined vehicle/driver identities,
    and granular multi-criteria filtering.
    """
    repo = ExpenseRepository(db)
    co_id = current_user.company_id if current_user.role != UserRole.SUPER_ADMIN else None
    
    # If the user is a driver, strictly scope to their own submissions only (fail closed if unlinked)
    target_driver_id = driver_id
    if current_user.role == UserRole.DRIVER:
        my_driver_id = await _get_driver_id_for_user(db, current_user)
        if not my_driver_id:
            raise HTTPException(status_code=403, detail="Authenticated user is not linked to a driver profile.")
        target_driver_id = my_driver_id

    rows, total_count = await repo.search_expenses_with_details(
        category=category,
        status=status,
        payment_status=payment_status,
        verification_status=verification_status,
        vehicle_id=vehicle_id,
        driver_id=target_driver_id,
        trip_id=trip_id,
        search=search,
        start_date=start_date,
        end_date=end_date,
        min_amount=min_amount,
        max_amount=max_amount,
        has_receipt=has_receipt,
        limit=limit,
        offset=offset,
        company_id=co_id
    )

    response.headers["X-Total-Count"] = str(total_count)
    return [build_expense_response(r) for r in rows]


@router.get("/expenses/analytics", response_model=ExpenseAnalyticsResponse)
async def get_expense_analytics(
    start_date: Optional[datetime] = Query(None),
    end_date: Optional[datetime] = Query(None),
    status: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("expenses.view"))
) -> ExpenseAnalyticsResponse:
    """
    Get aggregated expense analytics with clear separation between claimed, pending,
    approved, rejected, and paid totals.
    """
    if current_user.role == UserRole.DRIVER:
        raise HTTPException(status_code=403, detail="Drivers are not authorized to view company-wide expense analytics.")
    repo = ExpenseRepository(db)
    co_id = current_user.company_id if current_user.role != UserRole.SUPER_ADMIN else None
    data = await repo.calculate_analytics(company_id=co_id, start_date=start_date, end_date=end_date, status=status)
    return ExpenseAnalyticsResponse(**data)


@router.get("/expenses/categories")
async def list_expense_categories():
    """
    List all supported canonical expense categories, display labels, and required dynamic fields.
    """
    return [
        {
            "code": "FUEL",
            "label": "Fuel Fills",
            "description": "Diesel, Petrol, CNG purchase logs",
            "icon": "Fuel",
            "fields": [
                {"name": "fuel_type", "type": "select", "options": ["DIESEL", "PETROL", "CNG"], "label": "Fuel Type", "required": True},
                {"name": "fuel_liters", "type": "number", "label": "Quantity (Litres)", "required": True},
                {"name": "price_per_liter", "type": "number", "label": "Price per Litre (₹)", "required": False},
                {"name": "fuel_station", "type": "text", "label": "Fuel Station / Pump Location", "required": True},
                {"name": "odometer", "type": "number", "label": "Odometer Reading (km)", "required": True},
                {"name": "is_full_tank", "type": "boolean", "label": "Full Tank Fill", "required": False}
            ]
        },
        {
            "code": "MAINTENANCE",
            "label": "Repairs & Maintenance",
            "description": "Scheduled maintenance, component fixes, and spare parts",
            "icon": "Wrench",
            "fields": [
                {"name": "workshop_name", "type": "text", "label": "Workshop / Service Center Name", "required": True},
                {"name": "repair_type", "type": "select", "options": ["ENGINE", "BRAKES", "ELECTRICAL", "BODY", "SUSPENSION", "GENERAL"], "label": "Repair Type", "required": True},
                {"name": "odometer", "type": "number", "label": "Odometer Reading (km)", "required": False},
                {"name": "parts_replaced", "type": "text", "label": "Parts Replaced / Details", "required": False}
            ]
        },
        {
            "code": "TOLL",
            "label": "Toll & FASTag",
            "description": "Highway toll plaza charges and manual FASTag cash overrides",
            "icon": "CreditCard",
            "fields": [
                {"name": "toll_plaza", "type": "text", "label": "Toll Plaza Name / Location", "required": True},
                {"name": "route_name", "type": "text", "label": "Route / Highway Number", "required": False},
                {"name": "transaction_ref", "type": "text", "label": "FASTag / Receipt Slip No.", "required": False}
            ]
        },
        {
            "code": "PARKING",
            "label": "Parking",
            "description": "Logistics park, warehouse, or transit parking fees",
            "icon": "SquareParking",
            "fields": [
                {"name": "parking_location", "type": "text", "label": "Parking Facility / Depot Name", "required": True},
                {"name": "duration_hours", "type": "number", "label": "Duration (Hours)", "required": False}
            ]
        },
        {
            "code": "FINE",
            "label": "Fines & Penalties",
            "description": "Traffic violations, RTO challans, and weighbridge penalties",
            "icon": "AlertOctagon",
            "fields": [
                {"name": "fine_type", "type": "select", "options": ["OVERLOADING", "SPEEDING", "DOCUMENTATION", "PARKING", "OTHER"], "label": "Violation Type", "required": True},
                {"name": "issuing_authority", "type": "text", "label": "Issuing Authority (e.g. State Police, RTO)", "required": True},
                {"name": "challan_number", "type": "text", "label": "Challan / Citation Number", "required": False}
            ]
        },
        {
            "code": "FOOD_ALLOWANCE",
            "label": "Food & Daily Allowance",
            "description": "Driver daily meal allowance, bhatta, and travel per diem",
            "icon": "Utensils",
            "fields": [
                {"name": "days_count", "type": "number", "label": "Number of Days", "required": False},
                {"name": "location", "type": "text", "label": "Location / Halt Point", "required": False}
            ]
        },
        {
            "code": "MISCELLANEOUS",
            "label": "Miscellaneous",
            "description": "Loading, unloading, helper charges, and petty operational cash",
            "icon": "Receipt",
            "fields": [
                {"name": "vendor_name", "type": "text", "label": "Vendor / Payee Name", "required": False},
                {"name": "purpose", "type": "text", "label": "Operational Purpose", "required": True}
            ]
        }
    ]


@router.get("/expenses/{expense_id}", response_model=ExpenseResponse)
async def get_expense_by_id(
    expense_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("expenses.view"))
) -> ExpenseResponse:
    """Get a single expense record with full details and verified entity relationships."""
    if current_user.role == UserRole.DRIVER:
        raise HTTPException(status_code=403, detail="Drivers are not authorized to view company-wide expense analytics.")
    repo = ExpenseRepository(db)
    co_id = current_user.company_id if current_user.role != UserRole.SUPER_ADMIN else None
    row = await repo.get_expense_with_details(expense_id, company_id=co_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"Expense #{expense_id} not found")
    expense_obj = row[0] if hasattr(row, "__getitem__") and not isinstance(row, Expense) else row
    await _enforce_driver_expense_scope(db, current_user, expense_obj)
    return build_expense_response(row)


# ─── 2. Mutation & Creation Endpoints ───────────────────────────────

@router.post("/expenses", response_model=ExpenseResponse, status_code=status.HTTP_201_CREATED)
async def create_expense_claim(
    payload: ExpenseCreateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> ExpenseResponse:
    """
    Authoritative expense claim submission.
    Usable by Owner (manual entry) and Driver (mobile app).
    """
    if not current_user.company_id:
        raise HTTPException(status_code=403, detail="User is not associated with a company")

    if payload.amount <= 0:
        raise HTTPException(status_code=400, detail="Expense amount must be strictly greater than zero.")

    # Idempotency deduplication for mobile/offline retries
    if payload.idempotency_key and payload.idempotency_key.strip():
        dup_stmt = select(Expense).where(
            Expense.company_id == current_user.company_id,
            Expense.idempotency_key == payload.idempotency_key.strip(),
        )
        existing_exp = (await db.execute(dup_stmt)).scalar_one_or_none()
        if existing_exp:
            repo = ExpenseRepository(db)
            row = await repo.get_expense_with_details(existing_exp.id, company_id=current_user.company_id)
            return build_expense_response(row)

    # Validate Vehicle belongs to tenant
    resolved_vehicle = None
    if payload.vehicle_id:
        resolved_vehicle = await db.get(Vehicle, payload.vehicle_id)
        if not resolved_vehicle or resolved_vehicle.company_id != current_user.company_id:
            raise HTTPException(status_code=400, detail="Selected vehicle does not belong to your company")

    # Validate Driver belongs to tenant
    resolved_driver = None
    if payload.driver_id:
        resolved_driver = await db.get(Driver, payload.driver_id)
        if not resolved_driver or resolved_driver.company_id != current_user.company_id:
            raise HTTPException(status_code=400, detail="Selected driver does not belong to your company")

    # If Submitter is a DRIVER, automatically lock driver_id to their profile
    submitted_by = f"user_{current_user.id}"
    origin_type = "owner_manual" if current_user.role in REVIEWER_ROLES else "driver_app"
    if current_user.role == UserRole.DRIVER:
        my_driver_id = await _get_driver_id_for_user(db, current_user)
        if not my_driver_id:
            raise HTTPException(status_code=403, detail="Driver profile is not linked to this account")
        my_driver = await db.get(Driver, my_driver_id)
        if not my_driver or my_driver.company_id != current_user.company_id:
            raise HTTPException(status_code=403, detail="Driver profile does not belong to your company")
        resolved_driver = my_driver
        submitted_by = f"driver_{my_driver.id}"
        origin_type = "driver_app"

    # Validate Trip if supplied
    if payload.trip_id:
        trip = await db.get(Trip, payload.trip_id)
        if not trip or trip.company_id != current_user.company_id:
            raise HTTPException(status_code=400, detail="Trip does not belong to your company")
        if not resolved_vehicle and trip.vehicle_id:
            resolved_vehicle = await db.get(Vehicle, trip.vehicle_id)

    # Normalize category
    category_enum = ExpenseCategory.normalize(payload.category)
    
    # Resolve receipt reference
    receipt_ref = payload.receipt_reference or payload.receipt_url

    # Compute liters and price if fuel
    fuel_liters = payload.fuel_liters or payload.fuel_quantity_liters
    price_per_l = payload.price_per_liter
    if not price_per_l and fuel_liters and fuel_liters > 0:
        price_per_l = round(payload.amount / fuel_liters, 2)

    # Determine verification status
    ver_status = VerificationStatus.UNVERIFIED
    if receipt_ref:
        ver_status = VerificationStatus.OCR_SUCCESS if payload.ocr_data else VerificationStatus.UNVERIFIED

    business_id = f"EXP-{uuid.uuid4().hex[:10].upper()}"
    occurred_at = payload.expense_date or datetime.now(timezone.utc)
    expense_status = ExpenseStatus.PENDING
    op_ver_status = (
        OESVerificationStatus.VERIFIED
        if expense_status == ExpenseStatus.APPROVED
        else OESVerificationStatus.PENDING
    )

    title = payload.title or payload.description or f"{category_enum.value.replace('_', ' ').title()} Expense"

    op_event = await OperationalEventRepository(db).record_in_transaction(
        company_id=current_user.company_id,
        event_type=EventType.EXPENSE_ADDED,
        entity_type=EntityType.EXPENSE,
        entity_id=business_id,
        occurred_at=occurred_at,
        capture_method=CaptureMethod.MANUAL_ENTRY,
        verification_status=op_ver_status,
        created_by=submitted_by,
        payload={
            "business_id": business_id,
            "category": category_enum.value,
            "amount": payload.amount,
            "currency": payload.currency or "INR",
            "vehicle_id": resolved_vehicle.id if resolved_vehicle else None,
            "driver_id": resolved_driver.id if resolved_driver else None,
            "trip_id": payload.trip_id,
            "maintenance_id": payload.maintenance_id,
        },
        notes=payload.description or title,
    )

    expense = Expense(
        business_id=business_id,
        company_id=current_user.company_id,
        category=category_enum,
        title=title,
        amount=payload.amount,
        approved_amount=None,
        currency=payload.currency or "INR",
        status=expense_status,
        payment_status=PaymentStatus.UNPAID,
        verification_status=ver_status,
        expense_date=occurred_at,
        description=payload.description or title,
        receipt_reference=receipt_ref,
        receipt_url=receipt_ref,
        ocr_data=payload.ocr_data,
        vehicle_id=resolved_vehicle.id if resolved_vehicle else None,
        driver_id=resolved_driver.id if resolved_driver else None,
        trip_id=payload.trip_id,
        maintenance_id=payload.maintenance_id,
        submitted_by=submitted_by,
        origin_type=origin_type,
        origin_id=f"user_{current_user.id}",
        operational_event_id=op_event.id,
        fuel_liters=fuel_liters,
        fuel_type=payload.fuel_type or "DIESEL",
        price_per_liter=price_per_l,
        fuel_station=payload.fuel_station,
        odometer=payload.odometer or payload.odometer_reading,
        expense_metadata=payload.expense_metadata or ({"is_full_tank": payload.is_full_tank} if payload.is_full_tank is not None else None),
        idempotency_key=payload.idempotency_key.strip() if payload.idempotency_key else None,
    )

    db.add(expense)
    await db.flush()

    staged_id = payload.receipt_staged_upload_id or payload.staged_upload_id
    if staged_id:
        from services.document_link_service import promote_staged_upload
        await promote_staged_upload(
            db,
            org_id=current_user.company_id,
            upload_id=staged_id,
            entity_type="EXPENSE",
            entity_id=expense.id,
            doc_type="RECEIPT",
            trip_id=expense.trip_id,
            uploaded_by=submitted_by,
        )

    submitter_label = current_user.full_name or current_user.mobile_number
    await emit_realtime_notification(
        db,
        company_id=current_user.company_id,
        category=NotificationCategory.FINANCE,
        title=f"New Expense Claim: ₹{expense.amount:,.2f} ({category_enum.value})",
        description=f"{submitter_label} submitted {title}",
        event_type="expense_submitted",
        payload={
            "expense_id": expense.id,
            "business_id": expense.business_id,
            "amount": expense.amount,
            "category": category_enum.value,
            "status": expense.status.value,
            "driver_id": expense.driver_id,
        },
        target_driver_id=expense.driver_id if current_user.role != UserRole.DRIVER else None,
        reference_type="expense",
        reference_id=str(expense.id),
        action_url="/dashboard/expenses",
    )

    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=current_user.company_id,
        actor_user=current_user,
        action="EXPENSE_CREATED",
        category="FINANCIAL",
        resource_type="EXPENSE",
        resource_id=str(expense.id),
        resource_name=expense.business_id,
        new_value={"amount": expense.amount, "category": category_enum.value, "status": expense.status.value},
    )

    await db.commit()
    await db.refresh(expense)

    logger.info(f"Created authoritative expense #{expense.id} ({expense.business_id}) for company {current_user.company_id}")

    # Reload with joined vehicle & driver for rich response
    repo = ExpenseRepository(db)
    row = await repo.get_expense_with_details(expense.id, company_id=current_user.company_id)
    return build_expense_response(row)


async def _fetch_scoped_expense(
    db: AsyncSession,
    expense_id: int,
    current_user: User,
    for_update: bool = False,
) -> Optional[Expense]:
    stmt = select(Expense).where(Expense.id == expense_id)
    if current_user.role != UserRole.SUPER_ADMIN:
        stmt = stmt.where(Expense.company_id == current_user.company_id)
    if for_update:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


async def _rollback_linked_fuel(db: AsyncSession, expense: Expense) -> None:
    """Safely rollback linked FuelTransaction and revert FuelState level."""
    ft_res = await db.execute(select(FuelTransaction).where(FuelTransaction.expense_id == expense.id))
    linked_tx = ft_res.scalar_one_or_none()
    if not linked_tx:
        return

    if linked_tx.vehicle_id and (linked_tx.amount_liters or 0.0) > 0:
        fs_res = await db.execute(
            select(FuelState).where(FuelState.vehicle_id == linked_tx.vehicle_id).with_for_update()
        )
        fuel_state = fs_res.scalar_one_or_none()
        if fuel_state:
            fuel_state.current_level = max(0.0, round((fuel_state.current_level or 0.0) - float(linked_tx.amount_liters or 0.0), 2))
            fuel_state.last_updated_at = datetime.now(timezone.utc)
            db.add(fuel_state)

    await db.delete(linked_tx)


@router.patch("/expenses/{expense_id}", response_model=ExpenseResponse)
async def update_expense_details(
    expense_id: int,
    payload: ExpenseUpdateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> ExpenseResponse:
    """Update non-status expense fields. Resubmitting UNDER_REVIEW resets status to PENDING."""
    expense = await _fetch_scoped_expense(db, expense_id, current_user, for_update=True)
    if not expense:
        raise HTTPException(status_code=404, detail=f"Expense #{expense_id} not found")
    await _enforce_driver_expense_scope(db, current_user, expense)

    if expense.status in [ExpenseStatus.APPROVED, ExpenseStatus.REJECTED, ExpenseStatus.CANCELLED] or expense.payment_status == PaymentStatus.PAID:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot edit an expense that is already '{expense.status.value}'."
        )

    if current_user.role == UserRole.DRIVER:
        d_res = await db.execute(select(Driver).where(Driver.user_id == current_user.id))
        drv = d_res.scalar_one_or_none()
        if not drv or expense.driver_id != drv.id:
            raise HTTPException(status_code=403, detail="Drivers can only update their own expense claims.")

    was_under_review = (expense.status == ExpenseStatus.UNDER_REVIEW)

    if payload.amount is not None:
        if payload.amount <= 0:
            raise HTTPException(status_code=400, detail="Expense amount must be strictly greater than zero.")
        expense.amount = payload.amount

    if payload.title is not None:
        expense.title = payload.title
    if payload.description is not None:
        expense.description = payload.description
    if payload.category is not None:
        expense.category = ExpenseCategory.normalize(payload.category)
    if payload.vehicle_id is not None:
        veh = await db.get(Vehicle, payload.vehicle_id)
        if not veh or (current_user.role != UserRole.SUPER_ADMIN and veh.company_id != expense.company_id):
            raise HTTPException(status_code=400, detail="Selected vehicle does not belong to your company")
        expense.vehicle_id = payload.vehicle_id
    if payload.driver_id is not None:
        if current_user.role == UserRole.DRIVER:
            my_driver_id = await _get_driver_id_for_user(db, current_user)
            if not my_driver_id or payload.driver_id != my_driver_id:
                raise HTTPException(status_code=403, detail="Drivers cannot reassign expenses to another driver")
        drv_target = await db.get(Driver, payload.driver_id)
        if not drv_target or (current_user.role != UserRole.SUPER_ADMIN and drv_target.company_id != expense.company_id):
            raise HTTPException(status_code=400, detail="Selected driver does not belong to your company")
        expense.driver_id = payload.driver_id
    if payload.trip_id is not None:
        from models.trip_domain import Trip
        trp = await db.get(Trip, payload.trip_id)
        if not trp or (current_user.role != UserRole.SUPER_ADMIN and trp.company_id != expense.company_id):
            raise HTTPException(status_code=400, detail="Trip does not belong to your company")
        expense.trip_id = payload.trip_id
    new_receipt = payload.receipt_reference or payload.receipt_url
    if new_receipt is not None and not str(new_receipt).startswith("data:"):
        expense.receipt_reference = new_receipt
    if payload.fuel_liters is not None:
        expense.fuel_liters = payload.fuel_liters
    if payload.fuel_type is not None:
        expense.fuel_type = payload.fuel_type
    if payload.price_per_liter is not None:
        expense.price_per_liter = payload.price_per_liter
    if payload.fuel_station is not None:
        expense.fuel_station = payload.fuel_station
    if payload.odometer is not None:
        expense.odometer = payload.odometer
    if payload.expense_metadata is not None:
        expense.expense_metadata = payload.expense_metadata

    if was_under_review:
        expense.status = ExpenseStatus.PENDING
        await emit_realtime_notification(
            db,
            company_id=expense.company_id or current_user.company_id,
            category=NotificationCategory.FINANCE,
            title=f"Expense Resubmitted ({expense.business_id})",
            description=f"Updated claim of ₹{expense.amount:,.2f} resubmitted for review.",
            event_type="expense_resubmitted",
            payload={"expense_id": expense.id, "status": expense.status.value},
            reference_type="expense",
            reference_id=str(expense.id),
            action_url="/dashboard/expenses",
        )

    await db.commit()
    await db.refresh(expense)

    repo = ExpenseRepository(db)
    co_filter = None if current_user.role == UserRole.SUPER_ADMIN else current_user.company_id
    row = await repo.get_expense_with_details(expense.id, company_id=co_filter)
    return build_expense_response(row)


# ─── 3. Review & Workflow Endpoints ─────────────────────────────────

@router.post("/expenses/{expense_id}/approve", response_model=ExpenseResponse)
async def approve_expense_claim(
    expense_id: int,
    payload: Optional[ExpenseApproveRequest] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("expenses.approve"))
) -> ExpenseResponse:
    """
    Approve an expense claim.
    - Authorized amount defaults to claimed amount or custom approved_amount
    - Sets status = APPROVED, payment_status = PAYMENT_PENDING (separated from execution)
    - If category is FUEL, reconciles an immutable FuelTransaction
    - Disallows users approving their own driver submissions (segregation of duties)
    """
    expense = await _fetch_scoped_expense(db, expense_id, current_user, for_update=True)
    if not expense:
        raise HTTPException(status_code=404, detail=f"Expense #{expense_id} not found")

    # Segregation of duties: Submitter cannot approve their own claim unless Super Admin
    if current_user.role != UserRole.SUPER_ADMIN and expense.submitted_by == f"user_{current_user.id}":
        raise HTTPException(status_code=403, detail="Segregation of Duties: You cannot approve an expense claim you submitted.")

    if expense.status == ExpenseStatus.APPROVED:
        repo = ExpenseRepository(db)
        co_filter = None if current_user.role == UserRole.SUPER_ADMIN else current_user.company_id
        row = await repo.get_expense_with_details(expense.id, company_id=co_filter)
        return build_expense_response(row)

    if expense.status not in [ExpenseStatus.PENDING, ExpenseStatus.PENDING_REVIEW, ExpenseStatus.SUBMITTED, ExpenseStatus.UNDER_REVIEW]:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot approve an expense with status '{expense.status.value}'. Must be in pending review state."
        )

    approved_amt = payload.approved_amount if (payload and payload.approved_amount) else expense.amount
    if approved_amt <= 0:
        raise HTTPException(status_code=400, detail="Approved amount must be strictly greater than zero.")

    expense.status = ExpenseStatus.APPROVED
    expense.approved_amount = approved_amt
    expense.payment_status = PaymentStatus.PAYMENT_PENDING
    expense.verification_status = VerificationStatus.MANUAL_VERIFIED if expense.verification_status != VerificationStatus.OCR_SUCCESS else VerificationStatus.OCR_SUCCESS
    expense.reviewed_by = str(current_user.id)
    expense.reviewed_at = datetime.now(timezone.utc)
    expense.rejection_reason = None
    if payload and payload.reviewer_notes:
        expense.reviewer_notes = payload.reviewer_notes

    event_company_id = expense.company_id or current_user.company_id
    op_repo = OperationalEventRepository(db)

    # Inherit vehicle_id from linked trip when missing on expense
    if not expense.vehicle_id and expense.trip_id:
        linked_trip = await db.get(Trip, expense.trip_id)
        if linked_trip and linked_trip.company_id == expense.company_id and linked_trip.vehicle_id:
            expense.vehicle_id = linked_trip.vehicle_id

    # Fuel Reconciliation
    if expense.category == ExpenseCategory.FUEL:
        amount_liters = expense.fuel_liters
        price_per_l = expense.price_per_liter
        
        if not amount_liters and price_per_l and price_per_l > 0:
            amount_liters = round(approved_amt / price_per_l, 2)
        elif not amount_liters:
            amount_liters = round(approved_amt / 95.0, 2)

        if not price_per_l and amount_liters and amount_liters > 0:
            price_per_l = round(approved_amt / amount_liters, 2)
        elif not price_per_l:
            price_per_l = 95.0

        vehicle = None
        if expense.vehicle_id:
            v = await db.get(Vehicle, expense.vehicle_id)
            if v and v.company_id == expense.company_id:
                vehicle = v

        # Emit FUEL_FILLED when vehicle_id is present (drives FuelTransaction/FuelState), else EXPENSE_APPROVED
        if expense.vehicle_id:
            op_event = await op_repo.record_in_transaction(
                company_id=event_company_id,
                event_type=EventType.FUEL_FILLED,
                entity_type=EntityType.VEHICLE,
                entity_id=str(expense.vehicle_id),
                occurred_at=expense.expense_date or expense.reviewed_at,
                capture_method=CaptureMethod.MANUAL_ENTRY,
                verification_status=OESVerificationStatus.VERIFIED,
                created_by=f"user_{current_user.id}",
                payload={
                    "expense_id": expense.id,
                    "business_id": expense.business_id,
                    "vehicle_id": expense.vehicle_id,
                    "driver_id": expense.driver_id,
                    "trip_id": expense.trip_id,
                    "liters": amount_liters,
                    "price_per_liter": price_per_l,
                    "total_cost": approved_amt,
                    "odometer_km": expense.odometer,
                },
                notes=expense.description,
            )
        else:
            op_event = await op_repo.record_in_transaction(
                company_id=event_company_id,
                event_type=EventType.EXPENSE_APPROVED,
                entity_type=EntityType.EXPENSE,
                entity_id=expense.business_id,
                occurred_at=expense.reviewed_at,
                capture_method=CaptureMethod.MANUAL_ENTRY,
                verification_status=OESVerificationStatus.VERIFIED,
                created_by=f"user_{current_user.id}",
                payload={
                    "expense_id": expense.id,
                    "business_id": expense.business_id,
                    "category": expense.category.value,
                    "approved_amount": approved_amt,
                    "driver_id": expense.driver_id,
                    "trip_id": expense.trip_id,
                },
                notes=expense.reviewer_notes or expense.description,
            )
        expense.operational_event_id = op_event.id

        # Idempotent lookup
        ft_stmt = select(FuelTransaction).where(FuelTransaction.expense_id == expense.id).with_for_update()
        ft_res = await db.execute(ft_stmt)
        fuel_tx = ft_res.scalar_one_or_none()

        if fuel_tx:
            fuel_tx.amount_liters = amount_liters
            fuel_tx.price_per_liter = price_per_l
            fuel_tx.total_cost = approved_amt
            fuel_tx.fuel_type = expense.fuel_type or "DIESEL"
            fuel_tx.station = expense.fuel_station or expense.description
            fuel_tx.odometer = expense.odometer
            fuel_tx.receipt_url = expense.receipt_reference
            fuel_tx.operational_event_id = op_event.id
        elif expense.vehicle_id:
            fuel_tx = FuelTransaction(
                company_id=expense.company_id,
                vehicle_id=expense.vehicle_id,
                driver_id=expense.driver_id,
                trip_id=expense.trip_id,
                expense_id=expense.id,
                transaction_type=FuelTransactionType.FILL,
                amount_liters=amount_liters,
                fuel_type=expense.fuel_type or "DIESEL",
                price_per_liter=price_per_l,
                total_cost=approved_amt,
                odometer=expense.odometer,
                station=expense.fuel_station or expense.description,
                receipt_url=expense.receipt_reference,
                origin_type="DRIVER_EXPENSE",
                origin_id=str(expense.id),
                operational_event_id=op_event.id,
                timestamp=expense.expense_date or datetime.now(timezone.utc),
                description=expense.description or f"Approved fuel expense #{expense.id}"
            )
            db.add(fuel_tx)

        # Update vehicle odometer
        if vehicle and expense.odometer:
            if vehicle.current_odometer is None or expense.odometer > vehicle.current_odometer:
                vehicle.current_odometer = expense.odometer
                db.add(vehicle)

        # Update FuelState
        if expense.vehicle_id:
            fs_stmt = select(FuelState).where(FuelState.vehicle_id == expense.vehicle_id).with_for_update()
            fs_res = await db.execute(fs_stmt)
            fuel_state = fs_res.scalar_one_or_none()
            tank_cap = (vehicle.tank_capacity or 400.0) if vehicle else 400.0
            
            if fuel_state:
                fuel_state.current_level = min(tank_cap, (fuel_state.current_level or 0.0) + amount_liters)
                fuel_state.last_operational_event_id = str(op_event.id)
                fuel_state.last_updated_at = datetime.now(timezone.utc)
                db.add(fuel_state)
            else:
                fuel_state = FuelState(
                    vehicle_id=expense.vehicle_id,
                    current_level=min(tank_cap, amount_liters),
                    source=FuelSource.MANUAL,
                    reliability=FuelStateReliability.MEDIUM,
                    last_operational_event_id=str(op_event.id),
                    last_updated_at=datetime.now(timezone.utc)
                )
                db.add(fuel_state)
    else:
        op_event = await op_repo.record_in_transaction(
            company_id=event_company_id,
            event_type=EventType.EXPENSE_APPROVED,
            entity_type=EntityType.EXPENSE,
            entity_id=expense.business_id,
            occurred_at=expense.reviewed_at,
            capture_method=CaptureMethod.MANUAL_ENTRY,
            verification_status=OESVerificationStatus.VERIFIED,
            created_by=f"user_{current_user.id}",
            payload={
                "expense_id": expense.id,
                "business_id": expense.business_id,
                "category": expense.category.value,
                "approved_amount": approved_amt,
                "vehicle_id": expense.vehicle_id,
                "driver_id": expense.driver_id,
                "trip_id": expense.trip_id,
            },
            notes=expense.reviewer_notes or expense.description,
        )
        expense.operational_event_id = op_event.id

    await emit_realtime_notification(
        db,
        company_id=expense.company_id or current_user.company_id,
        category=NotificationCategory.FINANCE,
        title=f"Expense Approved: ₹{approved_amt:,.2f} ({expense.business_id})",
        description=f"Your {expense.category.value} claim has been approved and queued for payout.",
        event_type="expense_approved",
        payload={
            "expense_id": expense.id,
            "business_id": expense.business_id,
            "status": expense.status.value,
            "approved_amount": approved_amt,
            "payment_status": expense.payment_status.value,
        },
        target_driver_id=expense.driver_id,
        reference_type="expense",
        reference_id=str(expense.id),
        action_url="/dashboard/expenses",
    )

    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=expense.company_id or current_user.company_id,
        actor_user=current_user,
        action="EXPENSE_APPROVED",
        category="FINANCIAL",
        resource_type="EXPENSE",
        resource_id=str(expense.id),
        resource_name=expense.business_id,
        new_value={"approved_amount": approved_amt, "status": expense.status.value},
    )

    await db.commit()
    await db.refresh(expense)

    logger.info(f"Expense claim #{expense.id} APPROVED by user {current_user.id} for amount ₹{approved_amt}")
    repo = ExpenseRepository(db)
    co_filter = None if current_user.role == UserRole.SUPER_ADMIN else current_user.company_id
    row = await repo.get_expense_with_details(expense.id, company_id=co_filter)
    return build_expense_response(row)


@router.post("/expenses/{expense_id}/reject", response_model=ExpenseResponse)
async def reject_expense_claim(
    expense_id: int,
    payload: ExpenseRejectRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("expenses.reject"))
) -> ExpenseResponse:
    """
    Reject an expense claim.
    - Mandatory rejection reason stored
    - Purges any downstream fuel transaction and rolls back FuelState
    - Dispatches realtime notifications
    """
    expense = await _fetch_scoped_expense(db, expense_id, current_user, for_update=True)
    if not expense:
        raise HTTPException(status_code=404, detail=f"Expense #{expense_id} not found")

    if expense.status == ExpenseStatus.APPROVED:
        raise HTTPException(status_code=400, detail="Cannot reject an expense that has already been approved. Use cancellation.")

    expense.status = ExpenseStatus.REJECTED
    expense.verification_status = VerificationStatus.REJECTED
    expense.reviewed_by = str(current_user.id)
    expense.reviewed_at = datetime.now(timezone.utc)
    expense.rejection_reason = payload.rejection_reason.strip()

    await _rollback_linked_fuel(db, expense)

    await emit_realtime_notification(
        db,
        company_id=expense.company_id or current_user.company_id,
        category=NotificationCategory.FINANCE,
        title=f"Expense Rejected ({expense.business_id})",
        description=f"Claim of ₹{expense.amount:,.2f} was rejected. Reason: {expense.rejection_reason}",
        event_type="expense_rejected",
        payload={
            "expense_id": expense.id,
            "status": expense.status.value,
            "rejection_reason": expense.rejection_reason,
        },
        target_driver_id=expense.driver_id,
        reference_type="expense",
        reference_id=str(expense.id),
        action_url="/dashboard/expenses",
    )

    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=expense.company_id or current_user.company_id,
        actor_user=current_user,
        action="EXPENSE_REJECTED",
        category="FINANCIAL",
        resource_type="EXPENSE",
        resource_id=str(expense.id),
        resource_name=expense.business_id,
        new_value={"status": expense.status.value, "rejection_reason": expense.rejection_reason},
    )

    await db.commit()
    await db.refresh(expense)

    logger.info(f"Expense claim #{expense.id} REJECTED by user {current_user.id}: {payload.rejection_reason}")
    repo = ExpenseRepository(db)
    co_filter = None if current_user.role == UserRole.SUPER_ADMIN else current_user.company_id
    row = await repo.get_expense_with_details(expense.id, company_id=co_filter)
    return build_expense_response(row)


@router.post("/expenses/{expense_id}/request-correction", response_model=ExpenseResponse)
async def request_expense_correction(
    expense_id: int,
    payload: ExpenseCorrectionRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("expenses.reject"))
) -> ExpenseResponse:
    """Request driver/submitter to clarify details or re-upload blurry receipt."""
    expense = await _fetch_scoped_expense(db, expense_id, current_user, for_update=True)
    if not expense:
        raise HTTPException(status_code=404, detail=f"Expense #{expense_id} not found")

    if expense.status in (ExpenseStatus.APPROVED, ExpenseStatus.REJECTED, ExpenseStatus.CANCELLED) or expense.payment_status == PaymentStatus.PAID:
        raise HTTPException(status_code=400, detail=f"Cannot request correction for expense in status '{expense.status.value}'.")

    expense.status = ExpenseStatus.UNDER_REVIEW
    expense.reviewed_by = str(current_user.id)
    expense.reviewed_at = datetime.now(timezone.utc)
    expense.reviewer_notes = payload.correction_notes.strip()

    await emit_realtime_notification(
        db,
        company_id=expense.company_id or current_user.company_id,
        category=NotificationCategory.FINANCE,
        title=f"Correction Requested ({expense.business_id})",
        description=f"Reviewer note: {expense.reviewer_notes}",
        event_type="expense_correction_requested",
        payload={
            "expense_id": expense.id,
            "status": expense.status.value,
            "reviewer_notes": expense.reviewer_notes,
        },
        target_driver_id=expense.driver_id,
        reference_type="expense",
        reference_id=str(expense.id),
        action_url="/dashboard/expenses",
    )

    await db.commit()
    await db.refresh(expense)

    logger.info(f"Expense claim #{expense.id} correction requested by user {current_user.id}")
    repo = ExpenseRepository(db)
    co_filter = None if current_user.role == UserRole.SUPER_ADMIN else current_user.company_id
    row = await repo.get_expense_with_details(expense.id, company_id=co_filter)
    return build_expense_response(row)


@router.post("/expenses/{expense_id}/pay", response_model=ExpenseResponse)
async def record_expense_payment(
    expense_id: int,
    payload: ExpensePaymentRecordRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_permission("payments.create", "expenses.approve"))
) -> ExpenseResponse:
    """Record payment disbursement for an APPROVED expense claim."""
    expense = await _fetch_scoped_expense(db, expense_id, current_user, for_update=True)
    if not expense:
        raise HTTPException(status_code=404, detail=f"Expense #{expense_id} not found")

    if expense.status != ExpenseStatus.APPROVED:
        raise HTTPException(status_code=400, detail="Only APPROVED expense claims can have payments recorded.")

    expense.payment_status = PaymentStatus.PAID
    expense.payment_reference = payload.payment_reference.strip()
    expense.paid_at = payload.paid_at or datetime.now(timezone.utc)
    expense.paid_by = str(current_user.id)

    paid_val = expense.approved_amount or expense.amount
    await emit_realtime_notification(
        db,
        company_id=expense.company_id or current_user.company_id,
        category=NotificationCategory.FINANCE,
        title=f"Expense Paid: ₹{paid_val:,.2f} ({expense.business_id})",
        description=f"Payment settled with reference {expense.payment_reference}.",
        event_type="expense_paid",
        payload={
            "expense_id": expense.id,
            "payment_status": expense.payment_status.value,
            "payment_reference": expense.payment_reference,
        },
        target_driver_id=expense.driver_id,
        reference_type="expense",
        reference_id=str(expense.id),
        action_url="/dashboard/expenses",
    )

    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=expense.company_id or current_user.company_id,
        actor_user=current_user,
        action="EXPENSE_PAID",
        category="FINANCIAL",
        resource_type="EXPENSE",
        resource_id=str(expense.id),
        resource_name=expense.business_id,
        new_value={"paid_amount": paid_val, "payment_reference": expense.payment_reference},
    )

    await db.commit()
    await db.refresh(expense)

    logger.info(f"Expense #{expense.id} payment recorded: Ref={payload.payment_reference}")
    repo = ExpenseRepository(db)
    co_filter = None if current_user.role == UserRole.SUPER_ADMIN else current_user.company_id
    row = await repo.get_expense_with_details(expense.id, company_id=co_filter)
    return build_expense_response(row)


@router.post("/expenses/{expense_id}/cancel", response_model=ExpenseResponse)
async def cancel_expense_claim(
    expense_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_permission("expenses.update", "expenses.approve", "expenses.reject"))
) -> ExpenseResponse:
    """Cancel an expense claim and rollback linked fuel transaction + FuelState."""
    expense = await _fetch_scoped_expense(db, expense_id, current_user, for_update=True)
    if not expense:
        raise HTTPException(status_code=404, detail=f"Expense #{expense_id} not found")

    if expense.payment_status == PaymentStatus.PAID:
        raise HTTPException(status_code=400, detail="Cannot cancel an expense that has already been PAID.")

    expense.status = ExpenseStatus.CANCELLED
    expense.payment_status = PaymentStatus.REVERSED
    expense.reviewed_by = str(current_user.id)
    expense.reviewed_at = datetime.now(timezone.utc)

    await _rollback_linked_fuel(db, expense)

    await emit_realtime_notification(
        db,
        company_id=expense.company_id or current_user.company_id,
        category=NotificationCategory.FINANCE,
        title=f"Expense Cancelled ({expense.business_id})",
        description=f"Claim of ₹{expense.amount:,.2f} has been cancelled and reversed.",
        event_type="expense_cancelled",
        payload={"expense_id": expense.id, "status": expense.status.value},
        target_driver_id=expense.driver_id,
        reference_type="expense",
        reference_id=str(expense.id),
        action_url="/dashboard/expenses",
    )

    await db.commit()
    await db.refresh(expense)

    logger.info(f"Expense #{expense.id} cancelled by user {current_user.id}")
    repo = ExpenseRepository(db)
    co_filter = None if current_user.role == UserRole.SUPER_ADMIN else current_user.company_id
    row = await repo.get_expense_with_details(expense.id, company_id=co_filter)
    return build_expense_response(row)


@router.get("/expenses/{expense_id}/history", response_model=List[ExpenseAuditHistoryItem])
async def get_expense_history(
    expense_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> List[ExpenseAuditHistoryItem]:
    """Retrieve immutable lifecycle audit events for a specific expense claim."""
    expense = await _fetch_scoped_expense(db, expense_id, current_user)
    if not expense:
        raise HTTPException(status_code=404, detail=f"Expense #{expense_id} not found")
    await _enforce_driver_expense_scope(db, current_user, expense)

    events = [
        ExpenseAuditHistoryItem(
            id=1,
            actor=expense.submitted_by or "Submitter",
            action="EXPENSE_SUBMITTED",
            previous_status=None,
            new_status="PENDING",
            timestamp=expense.created_at,
            notes=f"Initial claim of ₹{expense.amount} under {expense.category.value}"
        )
    ]

    if expense.reviewed_at:
        events.append(
            ExpenseAuditHistoryItem(
                id=2,
                actor=f"User #{expense.reviewed_by}" if expense.reviewed_by else "Manager",
                action=f"EXPENSE_{expense.status.value}",
                previous_status="PENDING",
                new_status=expense.status.value,
                timestamp=expense.reviewed_at,
                notes=expense.rejection_reason or expense.reviewer_notes or "Review action completed"
            )
        )

    if expense.paid_at:
        events.append(
            ExpenseAuditHistoryItem(
                id=3,
                actor=f"User #{expense.paid_by}" if expense.paid_by else "Finance",
                action="PAYMENT_RECORDED",
                previous_status=PaymentStatus.PAYMENT_PENDING.value,
                new_status=PaymentStatus.PAID.value,
                timestamp=expense.paid_at,
                notes=f"Disbursement reference: {expense.payment_reference}"
            )
        )

    return events


# ─── 4. Receipt Storage & Preview Endpoints ─────────────────────────

@router.post("/expenses/receipt/upload")
async def upload_standalone_receipt(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user)
):
    """
    Secure upload endpoint for receipt images or PDFs.
    Returns storage path and temporary signed access URL.
    """
    if not current_user.company_id:
        raise HTTPException(status_code=403, detail="User is not associated with a company")

    object_path = await storage_service.upload_file(file, folder="receipts", company_id=current_user.company_id)
    signed_url = storage_service.create_signed_url(
        object_path, expires_in=86400, expected_company_id=current_user.company_id
    )

    return {
        "storage_path": object_path,
        "signed_url": signed_url or object_path,
        "filename": file.filename
    }


@router.post("/expenses/receipt/ocr")
async def extract_owner_receipt_ocr(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Upload receipt to staging, run AI/OCR extraction, and return upload_id +
    preview_url + extracted fields for Owner Web Dashboard, Owner App, or Driver App.
    """
    if not current_user.company_id:
        raise HTTPException(status_code=403, detail="User is not associated with a company")

    content = await read_bounded_file(file, MAX_OCR_FILE_SIZE_BYTES)
    await file.seek(0)

    vendor: Optional[str] = None
    date_str: Optional[str] = None
    amount: Optional[float] = None
    category: Optional[str] = None
    gst_number: Optional[str] = None
    ocr_available = True

    try:
        from infrastructure.ocr.provider import get_ocr_provider
        provider = get_ocr_provider()
        ocr_result = await provider.extract_text(
            file_data=content,
            mime_type=file.content_type or "image/jpeg",
            document_type="receipt",
        )
        text = getattr(ocr_result, "text", "") or ""
        fields = getattr(ocr_result, "extracted_fields", None) or {}
        if text.strip().startswith("{") and text.strip().endswith("}"):
            import json
            try:
                parsed = json.loads(text.strip())
                if isinstance(parsed, dict):
                    vendor = parsed.get("vendor") or vendor
                    date_str = parsed.get("date") or date_str
                    if parsed.get("amount") is not None:
                        amount = float(parsed["amount"])
                    gst_number = parsed.get("gst_number") or gst_number
                    if parsed.get("category"):
                        category = str(parsed["category"]).upper()
            except Exception:
                pass
        if vendor is None and fields.get("MerchantName"):
            vendor = str(fields["MerchantName"])
        if date_str is None and fields.get("TransactionDate"):
            date_str = str(fields["TransactionDate"])
        if amount is None and fields.get("Total") is not None:
            raw_amt = str(fields["Total"]).replace("₹", "").replace("Rs.", "").replace("INR", "").replace(",", "").strip()
            try:
                amount = float(raw_amt)
            except ValueError:
                pass
        if gst_number is None and fields.get("MerchantTaxId"):
            gst_number = str(fields["MerchantTaxId"])
    except RuntimeError as re:
        logger.warning(f"Owner OCR provider unavailable ({re}); returning uploaded storage reference")
        ocr_available = False
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=f"Invalid receipt image: {ve}")
    except Exception as exc:
        logger.warning(f"Owner OCR extraction failed ({exc}); returning staged upload reference")
        ocr_available = False

    from services.document_link_service import stage_ocr_upload
    ocr_payload = {
        "vendor": vendor,
        "gst_number": gst_number,
        "date": date_str,
        "amount": amount,
        "category": category,
    }
    staged = await stage_ocr_upload(
        db,
        org_id=current_user.company_id,
        user_id=current_user.id,
        doc_category="RECEIPT",
        file_bytes=content,
        mime_type=file.content_type or "image/jpeg",
        ocr_payload=ocr_payload,
    )
    await db.commit()

    return {
        "upload_id": staged["upload_id"],
        "preview_url": staged["preview_url"],
        "vendor": vendor,
        "gst_number": gst_number,
        "date": date_str,
        "amount": amount,
        "category": category,
        "storage_path": staged["storage_path"],
        "receipt_reference": staged["storage_path"],
        "signed_url": staged["preview_url"],
        "receipt_url": staged["preview_url"],
        "filename": file.filename,
        "ocr_available": ocr_available,
    }


@router.post("/expenses/{expense_id}/receipt")
async def attach_expense_receipt(
    expense_id: int,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Attach or update a receipt file for an existing expense claim."""
    stmt = select(Expense).where(
        Expense.id == expense_id,
        Expense.company_id == current_user.company_id
    ).with_for_update()
    res = await db.execute(stmt)
    expense = res.scalar_one_or_none()
    if not expense:
        raise HTTPException(status_code=404, detail=f"Expense #{expense_id} not found")
    await _enforce_driver_expense_scope(db, current_user, expense)

    object_path = await storage_service.upload_file(file, folder="receipts", company_id=current_user.company_id)
    expense.receipt_reference = object_path
    if expense.verification_status == VerificationStatus.UNVERIFIED:
        expense.verification_status = VerificationStatus.MANUAL_VERIFIED

    await db.commit()
    await db.refresh(expense)

    signed_url = storage_service.create_signed_url(
        object_path, expires_in=86400, expected_company_id=expense.company_id
    )
    return {
        "expense_id": expense.id,
        "receipt_reference": object_path,
        "receipt_url": signed_url or object_path
    }


@router.get("/expenses/{expense_id}/receipt")
async def get_expense_receipt_url(
    expense_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Fetch temporary secure signed URL to preview or download the receipt."""
    stmt = select(Expense).where(
        Expense.id == expense_id,
        Expense.company_id == current_user.company_id
    )
    res = await db.execute(stmt)
    expense = res.scalar_one_or_none()
    if not expense:
        raise HTTPException(status_code=404, detail=f"Expense #{expense_id} not found")
    await _enforce_driver_expense_scope(db, current_user, expense)

    if not expense.receipt_reference:
        raise HTTPException(status_code=404, detail="No receipt document attached to this claim")

    signed_url = resolve_receipt_url(expense.receipt_reference, expected_company_id=expense.company_id)
    return {
        "expense_id": expense.id,
        "receipt_reference": expense.receipt_reference,
        "receipt_url": signed_url
    }


# ─── 5. Driver Scoped Endpoints ─────────────────────────────────────

@router.get("/expenses/driver/my-expenses", response_model=List[ExpenseResponse])
async def get_my_driver_expenses(
    response: Response,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    status: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> List[ExpenseResponse]:
    """Fetch driver's own submitted expense claims with current server-authoritative status."""
    if not current_user.company_id:
        raise HTTPException(status_code=403, detail="User is not associated with a company")

    d_stmt = select(Driver).where(Driver.user_id == current_user.id)
    d_res = await db.execute(d_stmt)
    driver = d_res.scalar_one_or_none()
    if not driver:
        # Fallback to driver_id matching or empty
        return []

    repo = ExpenseRepository(db)
    rows, total_count = await repo.search_expenses_with_details(
        driver_id=driver.id,
        company_id=current_user.company_id,
        status=status,
        limit=limit,
        offset=offset
    )
    response.headers["X-Total-Count"] = str(total_count)
    return [build_expense_response(r) for r in rows]


# ─── 6. Backward Compatibility Routes ───────────────────────────────

@router.get("/vehicles/{vehicle_id}/expenses", response_model=List[ExpenseResponse])
async def get_vehicle_expenses(
    vehicle_id: int,
    limit: int = 100,
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("expenses.view"))
) -> List[ExpenseResponse]:
    if current_user.role == UserRole.DRIVER:
        raise HTTPException(status_code=403, detail="Drivers are not authorized to view company-wide expense analytics.")
    repo = ExpenseRepository(db)
    co_id = current_user.company_id if current_user.role != UserRole.SUPER_ADMIN else None
    scoped_driver_id = None
    if current_user.role == UserRole.DRIVER:
        scoped_driver_id = await _get_driver_id_for_user(db, current_user)
        if not scoped_driver_id:
            return []
    rows, _ = await repo.search_expenses_with_details(
        vehicle_id=vehicle_id, driver_id=scoped_driver_id, limit=limit, offset=offset, company_id=co_id
    )
    return [build_expense_response(r) for r in rows]


@router.get("/drivers/{driver_id}/expenses", response_model=List[ExpenseResponse])
async def get_driver_expenses_by_id(
    driver_id: int,
    limit: int = 100,
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("expenses.view"))
) -> List[ExpenseResponse]:
    if current_user.role == UserRole.DRIVER:
        raise HTTPException(status_code=403, detail="Drivers are not authorized to view company-wide expense analytics.")
    repo = ExpenseRepository(db)
    co_id = current_user.company_id if current_user.role != UserRole.SUPER_ADMIN else None
    if current_user.role == UserRole.DRIVER:
        my_driver_id = await _get_driver_id_for_user(db, current_user)
        if not my_driver_id or driver_id != my_driver_id:
            raise HTTPException(status_code=403, detail="Drivers may only view their own expenses")
    rows, _ = await repo.search_expenses_with_details(driver_id=driver_id, limit=limit, offset=offset, company_id=co_id)
    return [build_expense_response(r) for r in rows]


@router.get("/trips/{trip_id}/expenses", response_model=List[ExpenseResponse])
async def get_trip_expenses(
    trip_id: int,
    limit: int = 100,
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("expenses.view"))
) -> List[ExpenseResponse]:
    if current_user.role == UserRole.DRIVER:
        raise HTTPException(status_code=403, detail="Drivers are not authorized to view company-wide expense analytics.")
    repo = ExpenseRepository(db)
    co_id = current_user.company_id if current_user.role != UserRole.SUPER_ADMIN else None
    scoped_driver_id = None
    if current_user.role == UserRole.DRIVER:
        scoped_driver_id = await _get_driver_id_for_user(db, current_user)
        if not scoped_driver_id:
            return []
    rows, _ = await repo.search_expenses_with_details(
        trip_id=trip_id, driver_id=scoped_driver_id, limit=limit, offset=offset, company_id=co_id
    )
    return [build_expense_response(r) for r in rows]


@router.get("/maintenance/{maintenance_id}/expenses", response_model=List[ExpenseResponse])
async def get_maintenance_expenses(
    maintenance_id: int,
    limit: int = 100,
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("expenses.view"))
) -> List[ExpenseResponse]:
    if current_user.role == UserRole.DRIVER:
        raise HTTPException(status_code=403, detail="Drivers are not authorized to view maintenance expenses")
    repo = ExpenseRepository(db)
    co_id = current_user.company_id if current_user.role != UserRole.SUPER_ADMIN else None
    rows, _ = await repo.search_expenses_with_details(limit=limit, offset=offset, company_id=co_id)
    return [build_expense_response(r) for r in rows if r[0].maintenance_id == maintenance_id]
