"""
FleetGuard — Owner Dashboard API Router
Aggregation endpoints for the Owner Mobile App Dashboard.
"""

from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, func, or_, desc
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models.vehicle_domain import Vehicle, VehicleStatus
from models.driver_domain import Driver, DriverStatus
from models.expense_domain import Expense, ExpenseStatus
from models.trip_domain import Trip, TripStatus
from models.user import User, UserRole
from services.auth_service import get_current_user, requires_role, require_permission
from services.file_upload_service import storage_service
from typing import List, Optional
from pydantic import BaseModel

_OWNER_DASHBOARD_ROLES = (
    UserRole.COMPANY_ADMIN,
    UserRole.FLEET_MANAGER,
    UserRole.DISPATCHER,
    UserRole.ACCOUNTANT,
    UserRole.ADMIN,
    UserRole.SUPER_ADMIN,
)


def _require_owner_dashboard_role(current_user: User = Depends(require_permission("dashboard.view"))) -> User:
    if current_user.role == UserRole.DRIVER or getattr(current_user, "user_type", None) == "DRIVER":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Drivers cannot access owner dashboard endpoints.",
        )
    return current_user

router = APIRouter(
    prefix="/api/v1/owner/dashboard",
    tags=["Owner Dashboard"],
    dependencies=[Depends(requires_role(*_OWNER_DASHBOARD_ROLES))],
)


class OwnerDashboardKPIs(BaseModel):
    total_active_trucks: int
    total_active_drivers: int
    active_trips: int
    monthly_expenses: float
    monthly_revenue: float
    attention_required: int


@router.get("/kpis", response_model=OwnerDashboardKPIs)
async def get_owner_dashboard_kpis(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(requires_role(*_OWNER_DASHBOARD_ROLES)),
) -> OwnerDashboardKPIs:
    """
    Fetch Owner App Dashboard KPIs:
    - Total Active Trucks
    - Total Active Drivers
    - Active Trips
    - Monthly Expenses
    - Attention Required (Pending Tickets)
    """
    now = datetime.now(timezone.utc)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    # Total Active Trucks
    active_vehicles_result = await db.execute(
        select(func.count(Vehicle.id)).where(
            Vehicle.status == VehicleStatus.ACTIVE,
            Vehicle.company_id == current_user.company_id
        )
    )
    active_trucks = active_vehicles_result.scalar() or 0

    # Total Active Drivers
    active_drivers_result = await db.execute(
        select(func.count(Driver.id)).where(
            Driver.status == DriverStatus.ACTIVE,
            Driver.company_id == current_user.company_id
        )
    )
    active_drivers = active_drivers_result.scalar() or 0

    # Active Trips
    active_trips_result = await db.execute(
        select(func.count(Trip.id)).where(
            Trip.status == TripStatus.IN_PROGRESS,
            Trip.company_id == current_user.company_id
        )
    )
    active_trips = active_trips_result.scalar() or 0

    # Monthly Expenses (via Driver)
    expenses_month_result = await db.execute(
        select(func.coalesce(func.sum(Expense.amount), 0.0))
        .where(
            Expense.status == ExpenseStatus.APPROVED,
            Expense.expense_date >= month_start,
            Expense.company_id == current_user.company_id
        )
    )
    monthly_expenses = float(expenses_month_result.scalar() or 0)

    # Monthly Revenue (from completed trips)
    revenue_month_result = await db.execute(
        select(func.coalesce(func.sum(Trip.revenue), 0.0))
        .where(
            Trip.status == TripStatus.COMPLETED,
            Trip.actual_end_time >= month_start,
            Trip.company_id == current_user.company_id
        )
    )
    monthly_revenue = float(revenue_month_result.scalar() or 0)

    from models.ticket import Ticket, TicketStatus
    # Attention Required (Pending Tickets)
    attention_result = await db.execute(
        select(func.count(Ticket.id))
        .join(Driver, Ticket.driver_id == Driver.id)
        .where(
            Ticket.status == TicketStatus.PENDING,
            Driver.company_id == current_user.company_id
        )
    )
    attention_required = attention_result.scalar() or 0

    return OwnerDashboardKPIs(
        total_active_trucks=active_trucks,
        total_active_drivers=active_drivers,
        active_trips=active_trips,
        monthly_expenses=monthly_expenses,
        monthly_revenue=monthly_revenue,
        attention_required=attention_required,
    )

@router.get("/expense-analytics")
async def get_expense_analytics(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(requires_role(*_OWNER_DASHBOARD_ROLES)),
):
    """
    Get expense breakdown for the pie chart.
    """
    now = datetime.now(timezone.utc)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    # We need fuel, maintenance, and other
    result = await db.execute(
        select(Expense.category, func.sum(Expense.amount))
        .where(
            Expense.status == ExpenseStatus.APPROVED,
            Expense.expense_date >= month_start,
            Expense.company_id == current_user.company_id
        )
        .group_by(Expense.category)
    )
    rows = result.all()
    
    fuel_amount = 0.0
    maintenance_amount = 0.0
    other_amount = 0.0

    for cat, amt in rows:
        if cat.value == "FUEL":
            fuel_amount += float(amt)
        elif cat.value in ["MAINTENANCE", "REPAIR"]:
            maintenance_amount += float(amt)
        else:
            other_amount += float(amt)
            
    return {
        "total": fuel_amount + maintenance_amount + other_amount,
        "fuel": fuel_amount,
        "maintenance": maintenance_amount,
        "other": other_amount
    }

@router.get("/recent-activity")
async def get_recent_activity(
    limit: int = 5,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(requires_role(*_OWNER_DASHBOARD_ROLES)),
):
    """
    Get recent ticket/trip activity for the owner dashboard.
    """
    from models.ticket import Ticket
    company_id = current_user.company_id

    result = await db.execute(
        select(Ticket, Driver.name, Vehicle.registration_number)
        .join(Driver, Ticket.driver_id == Driver.id)
        .outerjoin(Vehicle, Ticket.vehicle_id == Vehicle.id)
        .where(Driver.company_id == company_id)
        .order_by(Ticket.created_at.desc())
        .limit(limit)
    )
    rows = result.all()

    return [
        {
            "id": ticket.id,
            "title": ticket.issue_type,
            "description": f"Driver {driver_name} reported an issue for {truck_plate or 'Unknown Vehicle'}",
            "type": "ticket",
            "status": ticket.status.value,
            "timestamp": ticket.created_at.isoformat() if ticket.created_at else None,
        }
        for ticket, driver_name, truck_plate in rows
    ]

@router.patch("/expenses/{expense_id}/approve")
async def approve_expense(
    expense_id: int,
    payload: Optional[dict] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delegate owner app expense approval to authoritative expense_domain logic."""
    from fastapi import HTTPException
    from schemas.expense_domain import ExpenseApproveRequest
    from routers.expense_domain import approve_expense_claim

    REVIEWER_ROLES = {UserRole.COMPANY_ADMIN, UserRole.SUPER_ADMIN, UserRole.FLEET_MANAGER, UserRole.ADMIN}
    if current_user.role not in REVIEWER_ROLES:
        raise HTTPException(403, "You do not have permission to approve expenses")

    req = ExpenseApproveRequest(
        approved_amount=payload.get("approved_amount") if isinstance(payload, dict) else None,
        reviewer_notes=payload.get("reviewer_notes") if isinstance(payload, dict) else None,
    )
    res = await approve_expense_claim(expense_id=expense_id, payload=req, db=db, current_user=current_user)
    return {"message": "Expense approved", "status": res.status, "expense": res.model_dump()}


@router.patch("/expenses/{expense_id}/reject")
async def reject_expense(
    expense_id: int,
    payload: Optional[dict] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delegate owner app expense rejection to authoritative expense_domain logic."""
    from fastapi import HTTPException
    from schemas.expense_domain import ExpenseRejectRequest
    from routers.expense_domain import reject_expense_claim

    REVIEWER_ROLES = {UserRole.COMPANY_ADMIN, UserRole.SUPER_ADMIN, UserRole.FLEET_MANAGER, UserRole.ADMIN}
    if current_user.role not in REVIEWER_ROLES:
        raise HTTPException(403, "You do not have permission to reject expenses")

    reason = (
        payload.get("rejection_reason") or payload.get("reason")
        if isinstance(payload, dict)
        else None
    ) or "Rejected by owner via mobile app"
    req = ExpenseRejectRequest(rejection_reason=str(reason))
    res = await reject_expense_claim(expense_id=expense_id, payload=req, db=db, current_user=current_user)
    return {"message": "Expense rejected", "status": res.status, "expense": res.model_dump()}

@router.get("/trips/{trip_id}/pod")
async def get_owner_trip_pod(
    trip_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(requires_role(*_OWNER_DASHBOARD_ROLES)),
):
    from models.proof_of_delivery import ProofOfDelivery
    from fastapi import HTTPException
    
    trip = await db.get(Trip, trip_id)
    if not trip or trip.company_id != current_user.company_id:
        raise HTTPException(404, "Trip not found or unauthorized")
        
    result = await db.execute(
        select(ProofOfDelivery).where(
            ProofOfDelivery.trip_id == trip_id,
            ProofOfDelivery.company_id == current_user.company_id
        )
    )
    pod = result.scalar_one_or_none()
    
    if not pod:
        raise HTTPException(404, "POD not found")

    from services.file_upload_service import storage_service

    def resolve_url(val: Optional[str]) -> Optional[str]:
        if not val:
            return None
        if not val.startswith("http://") and not val.startswith("https://"):
            return storage_service.create_signed_url(val, expected_company_id=pod.company_id) or val
        return val

    return {
        "id": pod.id,
        "trip_id": pod.trip_id,
        "driver_id": pod.driver_id,
        "signature_url": resolve_url(pod.signature_url),
        "photos": [resolve_url(p) for p in (pod.photos or []) if p],
        "invoice_url": resolve_url(pod.invoice_url),
        "remarks": pod.remarks,
        "receiver_name": pod.receiver_name,
        "created_at": pod.created_at
    }

@router.get("/drivers/{driver_id}/documents")
async def get_owner_driver_documents(
    driver_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(requires_role(*_OWNER_DASHBOARD_ROLES)),
):
    from fastapi import HTTPException
    
    driver = await db.get(Driver, driver_id)
    if not driver or driver.company_id != current_user.company_id:
        raise HTTPException(404, "Driver not found or unauthorized")

    def _sign_doc(val: Optional[str]) -> Optional[str]:
        if not val:
            return None
        if val.startswith("http://") or val.startswith("https://"):
            return val
        return storage_service.create_signed_url(val, expected_company_id=driver.company_id) or val

    return {
        "license_front_url": _sign_doc(driver.license_front_url),
        "license_back_url": _sign_doc(driver.license_back_url),
        "aadhaar_front_url": _sign_doc(driver.aadhaar_front_url),
        "aadhaar_back_url": _sign_doc(driver.aadhaar_back_url),
        "selfie_url": _sign_doc(driver.selfie_url),
        "verification_status": driver.verification_status.value if driver.verification_status else None
    }

@router.get("/vehicle/{vehicle_id}/insights")
async def get_vehicle_insights(
    vehicle_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(requires_role(*_OWNER_DASHBOARD_ROLES)),
):
    from fastapi import HTTPException
    from services.vehicle_economics_service import VehicleEconomicsService
    from models.location_tracking import DriverLocation
    
    vehicle = await db.get(Vehicle, vehicle_id)
    if not vehicle or vehicle.company_id != current_user.company_id:
        raise HTTPException(404, "Vehicle not found or unauthorized")
        
    # Get active trip
    trip_result = await db.execute(
        select(Trip).where(
            Trip.vehicle_id == vehicle_id,
            Trip.company_id == current_user.company_id,
            Trip.status == TripStatus.IN_PROGRESS
        ).order_by(Trip.id.desc()).limit(1)
    )
    active_trip = trip_result.scalar_one_or_none()
    
    # Authoritative canonical economics
    econ_svc = VehicleEconomicsService(db)
    econ = await econ_svc.get_vehicle_economics(vehicle_id=vehicle_id, company_id=current_user.company_id)
    
    # Get last known location if available
    loc_stmt = (
        select(DriverLocation)
        .where(
            DriverLocation.company_id == current_user.company_id,
            DriverLocation.driver_id == vehicle.assigned_driver_id
        )
        .order_by(DriverLocation.timestamp.desc())
        .limit(1)
    ) if vehicle.assigned_driver_id else None
    
    last_loc = None
    if loc_stmt is not None:
        loc_res = await db.execute(loc_stmt)
        loc_row = loc_res.scalar_one_or_none()
        if loc_row:
            last_loc = {
                "latitude": loc_row.latitude,
                "longitude": loc_row.longitude,
                "timestamp": loc_row.timestamp.isoformat() if loc_row.timestamp else None
            }

    return {
        "vehicle_id": vehicle.id,
        "registration_number": vehicle.registration_number,
        "active_trip": {
            "id": active_trip.id,
            "origin": active_trip.origin_location,
            "destination": active_trip.destination_location,
            "status": active_trip.status.value,
        } if active_trip else None,
        "total_expenses": econ.total_operating_costs if econ else 0.0,
        "trip_linked_costs": econ.trip_linked_costs if econ else 0.0,
        "vehicle_only_costs": econ.vehicle_only_costs if econ else 0.0,
        "realized_revenue": econ.realized_revenue if econ else 0.0,
        "operating_profit": econ.operating_profit if econ else 0.0,
        "operating_margin_pct": econ.operating_margin_pct if econ else None,
        "completed_trips": econ.completed_trips_count if econ else 0,
        "utilization_percentage": econ.utilization_rate_pct if econ else None,
        "activity_score": econ.activity_score if econ else None,
        "maintenance_status": econ.maintenance_status if econ else (vehicle.maintenance_status or "NOT_DUE"),
        "last_known_location": last_loc,
        "cost_per_km": econ.cost_per_km if econ else None,
        "revenue_per_km": econ.revenue_per_km if econ else None,
        "fuel_efficiency_kmpl": econ.fuel_efficiency_kmpl if econ else None
    }

@router.get("/wallet-transactions")
async def get_owner_wallet_transactions(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(requires_role(*_OWNER_DASHBOARD_ROLES)),
):
    from models.driver_wallet import WalletTransaction
    from models.driver_domain import Driver
    
    result = await db.execute(
        select(WalletTransaction, Driver.name.label("driver_name"))
        .join(Driver, Driver.id == WalletTransaction.driver_id)
        .where(WalletTransaction.company_id == current_user.company_id)
        .order_by(WalletTransaction.created_at.desc())
        .limit(50)
    )
    
    transactions = []
    for tx, driver_name in result:
        transactions.append({
            "id": tx.id,
            "driver_name": driver_name,
            "transaction_type": tx.transaction_type.value if hasattr(tx.transaction_type, 'value') else tx.transaction_type,
            "amount": tx.amount,
            "status": tx.status.value if hasattr(tx.status, 'value') else tx.status,
            "description": tx.description,
            "created_at": tx.created_at,
        })
        
    return transactions


@router.get("/trips")
async def get_owner_fleet_trips(
    search: Optional[str] = None,
    status: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(requires_role(*_OWNER_DASHBOARD_ROLES)),
):
    """
    List fleet trips for Owner App with vehicle, driver, and route geometry.
    Enforces strict company tenant isolation.
    """
    from sqlalchemy.orm import selectinload
    stmt = (
        select(Trip)
        .options(selectinload(Trip.driver), selectinload(Trip.vehicle))
        .where(Trip.company_id == current_user.company_id)
    )

    if status and status.upper() != "ALL":
        try:
            status_enum = TripStatus(status.upper())
            stmt = stmt.where(Trip.status == status_enum)
        except ValueError:
            pass

    if search:
        search_term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                Trip.trip_id.ilike(search_term),
                Trip.origin_location.ilike(search_term),
                Trip.destination_location.ilike(search_term),
                Trip.customer_name.ilike(search_term),
            )
        )

    stmt = stmt.order_by(desc(Trip.id)).offset(offset).limit(limit)
    res = await db.execute(stmt)
    trips = res.scalars().all()

    output = []
    for t in trips:
        output.append({
            "id": t.id,
            "trip_id": t.trip_id,
            "status": t.status.value if t.status else "CREATED",
            "origin_location": t.origin_location,
            "destination_location": t.destination_location,
            "origin_lat": t.origin_lat,
            "origin_lng": t.origin_lng,
            "destination_lat": t.destination_lat,
            "destination_lng": t.destination_lng,
            "origin_address": t.origin_address,
            "destination_address": t.destination_address,
            "route_polyline": t.route_polyline,
            "route_distance_km": t.route_distance_km,
            "route_duration_hours": t.route_duration_hours,
            "route_toll_estimate": t.route_toll_estimate,
            "route_status": t.route_status or "APPROVED",
            "approved_route_version_id": t.approved_route_version_id,
            "planned_distance": t.planned_distance,
            "actual_distance": t.actual_distance,
            "planned_start_time": t.planned_start_time.isoformat() if t.planned_start_time else None,
            "actual_start_time": t.actual_start_time.isoformat() if t.actual_start_time else None,
            "planned_end_time": t.planned_end_time.isoformat() if t.planned_end_time else None,
            "actual_end_time": t.actual_end_time.isoformat() if t.actual_end_time else None,
            "revenue": t.revenue,
            "planned_cost": t.planned_cost,
            "planned_fuel_liters": t.planned_fuel_liters,
            "cargo_weight": t.cargo_weight,
            "driver_id": t.driver_id,
            "vehicle_id": t.vehicle_id,
            "driver": {
                "id": t.driver.id,
                "name": t.driver.name,
                "phone_number": t.driver.phone_number,
                "last_known_lat": t.driver.last_known_lat,
                "last_known_lng": t.driver.last_known_lng,
            } if t.driver else None,
            "vehicle": {
                "id": t.vehicle.id,
                "registration_number": t.vehicle.registration_number,
                "make": t.vehicle.make,
                "model": t.vehicle.model,
            } if t.vehicle else None,
        })

    return output
