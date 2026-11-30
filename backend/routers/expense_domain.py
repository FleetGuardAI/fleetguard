"""
FleetGuard — Expense Domain API Router
Provides REST APIs for the Expense Business Domain.
Includes proper approval/rejection workflow with authorization.
"""

import logging
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List, Optional

from database import get_db
from models.expense_domain import ExpenseCategory, ExpenseStatus, Expense
from models.fuel_domain import FuelTransaction, FuelTransactionType, FuelState, FuelSource, FuelStateReliability
from models.vehicle_domain import Vehicle
from sqlalchemy import select
from schemas.expense_domain import (
    ExpenseResponse, 
    ExpenseApproveRequest, 
    ExpenseRejectRequest,
    ExpenseCreateRequest,
    ExpenseUpdateRequest
)
from repositories.expense_repository import ExpenseRepository
from services.auth_service import get_current_user, requires_role
from models.user import User, UserRole

logger = logging.getLogger("fleetguard.expense_domain")

router = APIRouter(prefix="/v1", tags=["Expense Domain"])

# Roles allowed to approve/reject expenses
REVIEWER_ROLES = {UserRole.COMPANY_ADMIN, UserRole.SUPER_ADMIN, UserRole.FLEET_MANAGER, UserRole.ADMIN}


@router.get("/expenses/search", response_model=List[ExpenseResponse])
async def search_expenses(
    category: Optional[str] = Query(None, description="Filter by ExpenseCategory"),
    status: Optional[str] = Query(None, description="Filter by ExpenseStatus"),
    limit: int = 100,
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> List[ExpenseResponse]:
    """Search for expenses."""
    repo = ExpenseRepository(db)
    results = await repo.search_expenses(category=category, status=status, limit=limit, offset=offset, company_id=current_user.company_id)
    return [ExpenseResponse.model_validate(r) for r in results]


@router.get("/expenses", response_model=List[ExpenseResponse])
async def list_expenses(
    limit: int = 100,
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> List[ExpenseResponse]:
    """List all expenses."""
    repo = ExpenseRepository(db)
    results = await repo.search_expenses(limit=limit, offset=offset, company_id=current_user.company_id)
    return [ExpenseResponse.model_validate(r) for r in results]


@router.get("/expenses/{expense_id}", response_model=ExpenseResponse)
async def get_expense(
    expense_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> ExpenseResponse:
    """Get a specific expense by internal ID."""
    repo = ExpenseRepository(db)
    expense = await repo.get_expense_by_id(expense_id, company_id=current_user.company_id)
    if not expense:
        raise HTTPException(404, f"Expense {expense_id} not found")
    return ExpenseResponse.model_validate(expense)


@router.get("/vehicles/{vehicle_id}/expenses", response_model=List[ExpenseResponse])
async def get_vehicle_expenses(
    vehicle_id: int,
    limit: int = 100,
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> List[ExpenseResponse]:
    """Get all expenses linked to a specific vehicle."""
    repo = ExpenseRepository(db)
    results = await repo.get_expenses_by_vehicle(vehicle_id, limit, offset, company_id=current_user.company_id)
    return [ExpenseResponse.model_validate(r) for r in results]


@router.get("/drivers/{driver_id}/expenses", response_model=List[ExpenseResponse])
async def get_driver_expenses(
    driver_id: int,
    limit: int = 100,
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> List[ExpenseResponse]:
    """Get all expenses linked to a specific driver."""
    repo = ExpenseRepository(db)
    results = await repo.get_expenses_by_driver(driver_id, limit, offset, company_id=current_user.company_id)
    return [ExpenseResponse.model_validate(r) for r in results]


@router.get("/trips/{trip_id}/expenses", response_model=List[ExpenseResponse])
async def get_trip_expenses(
    trip_id: int,
    limit: int = 100,
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> List[ExpenseResponse]:
    """Get all expenses linked to a specific trip."""
    repo = ExpenseRepository(db)
    results = await repo.get_expenses_by_trip(trip_id, limit, offset, company_id=current_user.company_id)
    return [ExpenseResponse.model_validate(r) for r in results]


@router.get("/maintenance/{maintenance_id}/expenses", response_model=List[ExpenseResponse])
async def get_maintenance_expenses(
    maintenance_id: int,
    limit: int = 100,
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> List[ExpenseResponse]:
    """Get all expenses linked to a specific maintenance record."""
    repo = ExpenseRepository(db)
    results = await repo.get_expenses_by_maintenance(maintenance_id, limit, offset, company_id=current_user.company_id)
    return [ExpenseResponse.model_validate(r) for r in results]


@router.post("/expenses", response_model=ExpenseResponse, status_code=201)
async def create_expense(
    payload: ExpenseCreateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> ExpenseResponse:
    from models.vehicle_domain import Vehicle
    from models.driver_domain import Driver
    from models.trip_domain import Trip
    import uuid

    # FG-SEC-050: Strict validation against negative or zero expense amount
    if payload.amount <= 0:
        raise HTTPException(400, "Expense amount must be strictly greater than zero.")

    if payload.vehicle_id:
        vehicle = await db.get(Vehicle, payload.vehicle_id)
        if not vehicle or vehicle.company_id != current_user.company_id:
            raise HTTPException(400, "Invalid vehicle_id or unauthorized")
            
    if payload.driver_id:
        driver = await db.get(Driver, payload.driver_id)
        if not driver or driver.company_id != current_user.company_id:
            raise HTTPException(400, "Invalid driver_id or unauthorized")
            
    trip = None
    if payload.trip_id:
        trip = await db.get(Trip, payload.trip_id)
        if not trip or trip.company_id != current_user.company_id:
            raise HTTPException(400, "Invalid trip_id or unauthorized")

    resolved_vehicle_id = payload.vehicle_id or (trip.vehicle_id if trip else None)
    
    expense_date = payload.expense_date or datetime.now(timezone.utc)

    category_val = payload.category or "MISCELLANEOUS"
    try:
        cat_enum = ExpenseCategory(category_val)
    except ValueError:
        cat_enum = ExpenseCategory.MISCELLANEOUS

    expense = Expense(
        business_id=f"EXP-{str(uuid.uuid4())[:8].upper()}",
        company_id=current_user.company_id,
        category=cat_enum,
        amount=payload.amount,
        status=ExpenseStatus.PENDING,
        expense_date=expense_date,
        description=payload.description or "",
        vehicle_id=resolved_vehicle_id,
        driver_id=payload.driver_id,
        trip_id=payload.trip_id,
        fuel_liters=payload.fuel_liters,
        fuel_type=payload.fuel_type or "DIESEL",
        price_per_liter=payload.price_per_liter or (round(payload.amount / payload.fuel_liters, 2) if payload.fuel_liters else None),
        fuel_station=payload.fuel_station,
        odometer=payload.odometer,
        receipt_reference=payload.receipt_reference,
        origin_type="rest_api",
        origin_id="manual"
    )
    db.add(expense)
    await db.commit()
    await db.refresh(expense)
    return ExpenseResponse.model_validate(expense)


@router.patch("/expenses/{expense_id}", response_model=ExpenseResponse)
async def update_expense(
    expense_id: int,
    payload: ExpenseUpdateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> ExpenseResponse:
    """Update non-status expense fields. For approval/rejection, use the dedicated endpoints."""
    expense = await db.get(Expense, expense_id)
    if not expense or expense.company_id != current_user.company_id:
        raise HTTPException(404, f"Expense {expense_id} not found")

    # Financial Immutability
    if expense.status in [ExpenseStatus.APPROVED, ExpenseStatus.REJECTED]:
        raise HTTPException(
            400,
            f"Cannot modify an expense with status '{expense.status.value}'. Only PENDING or RECORDED expenses can be edited."
        )

    if payload.description is not None:
        expense.description = payload.description
    if payload.amount is not None:
        # FG-SEC-050: Strict validation against negative or zero updated amount
        if payload.amount <= 0:
            raise HTTPException(400, "Expense amount must be strictly greater than zero.")
        expense.amount = payload.amount
    if payload.category is not None:
        try:
            expense.category = ExpenseCategory(payload.category)
        except ValueError:
            pass

    await db.commit()
    await db.refresh(expense)
    return ExpenseResponse.model_validate(expense)


@router.post("/expenses/{expense_id}/approve", response_model=ExpenseResponse)
async def approve_expense(
    expense_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(requires_role(UserRole.COMPANY_ADMIN, UserRole.FLEET_MANAGER, UserRole.ADMIN))
) -> ExpenseResponse:
    """
    Approve a pending expense claim.
    Only COMPANY_ADMIN, SUPER_ADMIN, FLEET_MANAGER, or ADMIN roles can approve.
    If category is FUEL, automatically creates/updates an immutable FuelTransaction idempotently.
    """
    if current_user.role not in REVIEWER_ROLES:
        raise HTTPException(403, "You do not have permission to approve expenses")

    # Fetch expense with row-level lock
    stmt = select(Expense).where(
        Expense.id == expense_id,
        Expense.company_id == current_user.company_id
    ).with_for_update()
    res = await db.execute(stmt)
    expense = res.scalar_one_or_none()
    if not expense:
        raise HTTPException(404, f"Expense {expense_id} not found")

    # State validation — only PENDING expenses can be approved
    if expense.status != ExpenseStatus.PENDING:
        raise HTTPException(
            400,
            f"Cannot approve expense with status '{expense.status.value}'. Only PENDING expenses can be approved."
        )

    expense.status = ExpenseStatus.APPROVED
    expense.reviewed_by = str(current_user.id)
    expense.reviewed_at = datetime.now(timezone.utc)
    expense.rejection_reason = None

    # Automated Fuel Transaction Creation / Reconciliation for FUEL category
    if expense.category == ExpenseCategory.FUEL:
        amount_liters = expense.fuel_liters
        price_per_l = expense.price_per_liter
        
        if not amount_liters and price_per_l and price_per_l > 0:
            amount_liters = round(expense.amount / price_per_l, 2)
        elif not amount_liters:
            amount_liters = round(expense.amount / 95.0, 2)

        if not price_per_l and amount_liters and amount_liters > 0:
            price_per_l = round(expense.amount / amount_liters, 2)
        elif not price_per_l:
            price_per_l = 95.0

        vehicle = None
        if expense.vehicle_id:
            vehicle = await db.get(Vehicle, expense.vehicle_id)

        # Idempotent lookup for FuelTransaction linked to this expense_id
        ft_stmt = select(FuelTransaction).where(FuelTransaction.expense_id == expense.id).with_for_update()
        ft_res = await db.execute(ft_stmt)
        fuel_tx = ft_res.scalar_one_or_none()

        if fuel_tx:
            fuel_tx.amount_liters = amount_liters
            fuel_tx.price_per_liter = price_per_l
            fuel_tx.total_cost = expense.amount
            fuel_tx.fuel_type = expense.fuel_type or "DIESEL"
            fuel_tx.station = expense.fuel_station or expense.description
            fuel_tx.odometer = expense.odometer
            fuel_tx.receipt_url = expense.receipt_reference
            fuel_tx.description = expense.description or f"Approved fuel expense #{expense.id}"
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
                total_cost=expense.amount,
                odometer=expense.odometer,
                station=expense.fuel_station or expense.description,
                receipt_url=expense.receipt_reference,
                origin_type="DRIVER_EXPENSE",
                origin_id=str(expense.id),
                timestamp=expense.expense_date or datetime.now(timezone.utc),
                description=expense.description or f"Approved fuel expense #{expense.id}"
            )
            db.add(fuel_tx)

        # Update vehicle odometer if provided and greater than existing
        if vehicle and expense.odometer:
            if vehicle.current_odometer is None or expense.odometer > vehicle.current_odometer:
                vehicle.current_odometer = expense.odometer
                db.add(vehicle)

        # Update FuelState for real-time tank estimation
        if expense.vehicle_id:
            fs_stmt = select(FuelState).where(FuelState.vehicle_id == expense.vehicle_id).with_for_update()
            fs_res = await db.execute(fs_stmt)
            fuel_state = fs_res.scalar_one_or_none()
            tank_cap = (vehicle.tank_capacity or 400.0) if vehicle else 400.0
            
            if fuel_state:
                fuel_state.current_level = min(tank_cap, (fuel_state.current_level or 0.0) + amount_liters)
                fuel_state.last_updated_at = datetime.now(timezone.utc)
                db.add(fuel_state)
            else:
                fuel_state = FuelState(
                    vehicle_id=expense.vehicle_id,
                    current_level=min(tank_cap, amount_liters),
                    source=FuelSource.MANUAL,
                    reliability=FuelStateReliability.MEDIUM,
                    last_updated_at=datetime.now(timezone.utc)
                )
                db.add(fuel_state)

    await db.commit()
    await db.refresh(expense)

    logger.info(f"Expense {expense_id} approved by user {current_user.id}")
    return ExpenseResponse.model_validate(expense)


@router.post("/expenses/{expense_id}/reject", response_model=ExpenseResponse)
async def reject_expense(
    expense_id: int,
    payload: ExpenseRejectRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(requires_role(UserRole.COMPANY_ADMIN, UserRole.FLEET_MANAGER, UserRole.ADMIN))
) -> ExpenseResponse:
    """
    Reject a pending expense claim.
    Only COMPANY_ADMIN, SUPER_ADMIN, FLEET_MANAGER, or ADMIN roles can reject.
    A rejection reason is required.
    Removes any linked FuelTransaction to prevent orphaned fuel entries.
    """
    if current_user.role not in REVIEWER_ROLES:
        raise HTTPException(403, "You do not have permission to reject expenses")

    stmt = select(Expense).where(
        Expense.id == expense_id,
        Expense.company_id == current_user.company_id
    ).with_for_update()
    res = await db.execute(stmt)
    expense = res.scalar_one_or_none()
    if not expense:
        raise HTTPException(404, f"Expense {expense_id} not found")

    if expense.status != ExpenseStatus.PENDING:
        raise HTTPException(
            400,
            f"Cannot reject expense with status '{expense.status.value}'. Only PENDING expenses can be rejected."
        )

    expense.status = ExpenseStatus.REJECTED
    expense.reviewed_by = str(current_user.id)
    expense.reviewed_at = datetime.now(timezone.utc)
    expense.rejection_reason = payload.rejection_reason

    # Clean up any fuel transactions linked to this expense
    if expense.category == ExpenseCategory.FUEL:
        ft_stmt = select(FuelTransaction).where(FuelTransaction.expense_id == expense.id)
        ft_res = await db.execute(ft_stmt)
        linked_tx = ft_res.scalar_one_or_none()
        if linked_tx:
            await db.delete(linked_tx)

    await db.commit()
    await db.refresh(expense)

    logger.info(f"Expense {expense_id} rejected by user {current_user.id}: {payload.rejection_reason}")
    return ExpenseResponse.model_validate(expense)


@router.post("/expenses/{expense_id}/cancel", response_model=ExpenseResponse)
async def cancel_expense(
    expense_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(requires_role(UserRole.COMPANY_ADMIN, UserRole.FLEET_MANAGER, UserRole.ADMIN))
) -> ExpenseResponse:
    """
    Cancel an expense.
    Removes any associated fuel transaction ledger entry to maintain zero double-counting.
    """
    if current_user.role not in REVIEWER_ROLES:
        raise HTTPException(403, "You do not have permission to cancel expenses")

    stmt = select(Expense).where(
        Expense.id == expense_id,
        Expense.company_id == current_user.company_id
    ).with_for_update()
    res = await db.execute(stmt)
    expense = res.scalar_one_or_none()
    if not expense:
        raise HTTPException(404, f"Expense {expense_id} not found")

    if expense.status == ExpenseStatus.CANCELLED:
        raise HTTPException(400, "Expense is already cancelled")

    expense.status = ExpenseStatus.CANCELLED
    expense.reviewed_by = str(current_user.id)
    expense.reviewed_at = datetime.now(timezone.utc)

    # Clean up linked fuel transaction
    ft_stmt = select(FuelTransaction).where(FuelTransaction.expense_id == expense.id)
    ft_res = await db.execute(ft_stmt)
    linked_tx = ft_res.scalar_one_or_none()
    if linked_tx:
        await db.delete(linked_tx)

    await db.commit()
    await db.refresh(expense)

    logger.info(f"Expense {expense_id} cancelled by user {current_user.id}")
    return ExpenseResponse.model_validate(expense)
