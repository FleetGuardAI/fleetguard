"""
FleetGuard — Enterprise Fleet Intelligence & Business Analytics Service

Strict Production Guarantees:
  - 100% real database aggregation scoped strictly to authenticated company_id.
  - Zero fabricated metrics: unavailable metrics explicitly return available=False and unavailable_reason.
  - Deduplication: approved/recorded Expenses are primary; unlinked Maintenance (expense_id IS NULL)
    and unlinked FuelTransaction (expense_id IS NULL) are added cleanly without double counting.
  - Cancelled trips are excluded from realized revenue, valid distance, and utilization.
  - Pending / Rejected / Cancelled expenses are excluded from recognized expenditure.
  - Only COMPLETED PaymentTransaction records count toward realized Cash Flow.
"""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.asset_domain import Asset, ConnectionStatus
from models.document import Document, DocumentVerificationStatus
from models.driver_domain import Driver, DriverStatus, VerificationStatus
from models.expense_domain import Expense, ExpenseStatus, PaymentStatus
from models.fuel_anomaly import FuelAnomaly
from models.fuel_domain import FuelTransaction, FuelTransactionType
from models.fuel_financial_impact import FuelFinancialImpact
from models.fuel_log import FuelLog
from models.location_tracking import AlertType, DriverLocation, LocationAlert
from models.maintenance_domain import (
    BreakdownTicket,
    MaintenanceRecord,
    MaintenanceSchedule,
    MaintenanceStatus,
    SparePart,
    SparePartMovement,
)
from models.payment_domain import (
    AdvanceStatus,
    DriverAdvance,
    PaymentLifecycleStatus,
    PaymentTransaction,
    PaymentTransactionType,
    PayoutRequest,
    ReconciliationStatus,
)
from models.route_domain import RouteDeviationEvent
from models.trip_domain import Trip, TripStatus
from models.vehicle_domain import Vehicle, VehicleStatus


# ---------------------------------------------------------------------------
# Helpers: Dates, Math & Safe Formatting
# ---------------------------------------------------------------------------
def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_iso_dt(raw: Optional[str], *, end_of_day: bool = False) -> Optional[datetime]:
    if not raw:
        return None
    s = raw.strip()
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        if end_of_day and len(s) <= 10:
            dt = dt + timedelta(days=1) - timedelta(microseconds=1)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def resolve_date_window(
    *,
    period: Optional[str] = "30d",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    compare_previous: bool = True,
) -> dict[str, Any]:
    now = _utcnow()
    p = (period or "30d").strip().lower()

    dt_start = _parse_iso_dt(start_date, end_of_day=False)
    dt_end = _parse_iso_dt(end_date, end_of_day=True)

    if dt_start is not None or dt_end is not None:
        if dt_end is None:
            dt_end = now
        if dt_start is None:
            dt_start = dt_end - timedelta(days=30)
        label = f"{dt_start.strftime('%Y-%m-%d')} to {dt_end.strftime('%Y-%m-%d')}"
        p_code = "custom"
    elif p == "today":
        dt_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        dt_end = now
        label = "Today"
        p_code = "today"
    elif p == "7d":
        dt_start = now - timedelta(days=7)
        dt_end = now
        label = "Last 7 Days"
        p_code = "7d"
    elif p == "90d":
        dt_start = now - timedelta(days=90)
        dt_end = now
        label = "Last 90 Days"
        p_code = "90d"
    elif p == "mtd":
        dt_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        dt_end = now
        label = "Month to Date"
        p_code = "mtd"
    elif p == "ytd":
        dt_start = now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
        dt_end = now
        label = "Year to Date"
        p_code = "ytd"
    elif p == "all":
        dt_start = None
        dt_end = now
        label = "All Time"
        p_code = "all"
    else:
        dt_start = now - timedelta(days=30)
        dt_end = now
        label = "Last 30 Days"
        p_code = "30d"

    prev_start: Optional[datetime] = None
    prev_end: Optional[datetime] = None
    if compare_previous and dt_start is not None and dt_end is not None:
        span = max(dt_end - dt_start, timedelta(days=1))
        prev_end = dt_start - timedelta(microseconds=1)
        prev_start = prev_end - span

    return {
        "period": p_code,
        "label": label,
        "start_dt": dt_start,
        "end_dt": dt_end,
        "prev_start_dt": prev_start,
        "prev_end_dt": prev_end,
    }


def _in_window(dt: Optional[datetime], start_dt: Optional[datetime], end_dt: Optional[datetime]) -> bool:
    u = _as_utc(dt)
    if u is None:
        return start_dt is None
    if start_dt is not None and u < start_dt:
        return False
    if end_dt is not None and u > end_dt:
        return False
    return True


def _trip_ref_dt(t: Trip) -> Optional[datetime]:
    return (
        t.actual_end_time
        or t.actual_start_time
        or t.planned_start_time
        or t.planned_end_time
        or t.recommendation_at
        or getattr(t, "created_at", None)
    )


def _trip_valid_distance(t: Trip) -> float:
    if t.status == TripStatus.CANCELLED:
        return 0.0
    for val in (t.actual_distance, t.route_distance_km, t.planned_distance):
        if val is not None and float(val) > 0:
            return float(val)
    return 0.0


def _expense_recognized(e: Expense) -> bool:
    return e.status in (ExpenseStatus.APPROVED, ExpenseStatus.RECORDED)


def _expense_amount(e: Expense) -> float:
    val = e.approved_amount if e.approved_amount is not None else e.amount
    return float(val or 0.0)


def _expense_group_key(cat_val: str) -> str:
    up = (cat_val or "OTHER").upper()
    if up == "FUEL":
        return "Fuel"
    if up in ("MAINTENANCE", "REPAIR", "TYRE"):
        return "Maintenance"
    if up in ("TOLL", "PARKING"):
        return "Toll & Parking"
    if up in ("FOOD_ALLOWANCE", "ALLOWANCE", "SALARY", "DRIVER_ADVANCE"):
        return "Driver & Allowance"
    if up in ("LOADING", "UNLOADING", "DETENTION"):
        return "Operational"
    if up in ("FINE", "PENALTY"):
        return "Fines & Penalties"
    return "Miscellaneous"


def _bucket_key(dt: Optional[datetime], grouping: str = "month") -> str:
    u = _as_utc(dt)
    if u is None:
        return "Unknown"
    g = (grouping or "month").lower()
    if g == "day":
        return u.strftime("%Y-%m-%d")
    if g == "week":
        iso = u.isocalendar()
        return f"{iso.year}-W{iso.week:02d}"
    return u.strftime("%Y-%m")


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1 - a)))


def _delta(curr: Optional[float], prev: Optional[float], *, available: bool = True) -> dict[str, Any]:
    if not available or curr is None:
        return {"delta_pct": None, "trend": "UNAVAILABLE"}
    if prev is None or prev == 0:
        return {"delta_pct": None, "trend": "FLAT" if curr == 0 else "UP"}
    pct = round(((curr - prev) / abs(prev)) * 100.0, 1)
    trend = "UP" if pct > 0.2 else ("DOWN" if pct < -0.2 else "FLAT")
    return {"delta_pct": pct, "trend": trend}


# ---------------------------------------------------------------------------
# Core Data Loader for Tenant Scope
# ---------------------------------------------------------------------------
async def _load_company_datasets(
    db: AsyncSession,
    company_id: int,
    *,
    vehicle_id: Optional[int] = None,
    driver_id: Optional[int] = None,
    trip_status: Optional[str] = None,
    customer_name: Optional[str] = None,
    route_key: Optional[str] = None,
) -> dict[str, Any]:
    vehicles = list(
        (await db.execute(select(Vehicle).where(Vehicle.company_id == company_id))).scalars().all()
    )
    drivers = list(
        (await db.execute(select(Driver).where(Driver.company_id == company_id))).scalars().all()
    )

    trip_q = select(Trip).where(Trip.company_id == company_id)
    if vehicle_id is not None:
        trip_q = trip_q.where(Trip.vehicle_id == vehicle_id)
    if driver_id is not None:
        trip_q = trip_q.where(Trip.driver_id == driver_id)
    if trip_status:
        try:
            trip_q = trip_q.where(Trip.status == TripStatus(trip_status.strip().upper()))
        except ValueError:
            pass
    if customer_name:
        trip_q = trip_q.where(Trip.customer_name.ilike(f"%{customer_name.strip()}%"))
    trips = list((await db.execute(trip_q)).scalars().all())
    if route_key:
        rk = route_key.strip().lower()
        trips = [t for t in trips if f"{t.origin_location} -> {t.destination_location}".lower() == rk]

    exp_q = select(Expense).where(Expense.company_id == company_id)
    if vehicle_id is not None:
        exp_q = exp_q.where(Expense.vehicle_id == vehicle_id)
    if driver_id is not None:
        exp_q = exp_q.where(Expense.driver_id == driver_id)
    expenses = list((await db.execute(exp_q)).scalars().all())

    pay_q = select(PaymentTransaction).where(PaymentTransaction.company_id == company_id)
    if vehicle_id is not None:
        pay_q = pay_q.where(PaymentTransaction.vehicle_id == vehicle_id)
    if driver_id is not None:
        pay_q = pay_q.where(PaymentTransaction.driver_id == driver_id)
    payments = list((await db.execute(pay_q)).scalars().all())

    payout_requests = list(
        (await db.execute(select(PayoutRequest).where(PayoutRequest.company_id == company_id))).scalars().all()
    )
    advances = list(
        (await db.execute(select(DriverAdvance).where(DriverAdvance.company_id == company_id))).scalars().all()
    )

    fuel_q = select(FuelTransaction).where(FuelTransaction.company_id == company_id)
    if vehicle_id is not None:
        fuel_q = fuel_q.where(FuelTransaction.vehicle_id == vehicle_id)
    if driver_id is not None:
        fuel_q = fuel_q.where(FuelTransaction.driver_id == driver_id)
    fuel_txs = list((await db.execute(fuel_q)).scalars().all())

    maint_q = select(MaintenanceRecord).where(MaintenanceRecord.company_id == company_id)
    if vehicle_id is not None:
        maint_q = maint_q.where(MaintenanceRecord.vehicle_id == vehicle_id)
    maintenance_records = list((await db.execute(maint_q)).scalars().all())

    breakdowns = list(
        (await db.execute(select(BreakdownTicket).where(BreakdownTicket.company_id == company_id))).scalars().all()
    )
    schedules = list(
        (await db.execute(select(MaintenanceSchedule).where(MaintenanceSchedule.company_id == company_id))).scalars().all()
    )
    spare_parts = list(
        (await db.execute(select(SparePart).where(SparePart.company_id == company_id))).scalars().all()
    )
    documents = list(
        (await db.execute(select(Document).where(Document.company_id == company_id))).scalars().all()
    )

    return {
        "vehicles": vehicles,
        "drivers": drivers,
        "trips": trips,
        "expenses": expenses,
        "payments": payments,
        "payout_requests": payout_requests,
        "advances": advances,
        "fuel_txs": fuel_txs,
        "maintenance_records": maintenance_records,
        "breakdowns": breakdowns,
        "schedules": schedules,
        "spare_parts": spare_parts,
        "documents": documents,
    }


def _compute_period_slice(
    ds: dict[str, Any],
    start_dt: Optional[datetime],
    end_dt: Optional[datetime],
) -> dict[str, Any]:
    trips = [t for t in ds["trips"] if _in_window(_trip_ref_dt(t), start_dt, end_dt)]
    expenses = [e for e in ds["expenses"] if _in_window(e.expense_date or e.created_at, start_dt, end_dt)]
    payments = [p for p in ds["payments"] if _in_window(p.transaction_date or p.created_at, start_dt, end_dt)]
    payout_requests = [r for r in ds["payout_requests"] if _in_window(r.requested_at, start_dt, end_dt)]
    advances = [a for a in ds["advances"] if _in_window(a.disbursed_at or a.created_at, start_dt, end_dt)]
    fuel_txs = [f for f in ds["fuel_txs"] if _in_window(f.timestamp, start_dt, end_dt)]
    maint = [
        m
        for m in ds["maintenance_records"]
        if _in_window(m.completed_date or m.scheduled_date or m.created_at, start_dt, end_dt)
    ]

    completed_trips = [t for t in trips if t.status == TripStatus.COMPLETED]
    ongoing_trips = [
        t
        for t in trips
        if t.status in (TripStatus.CREATED, TripStatus.ASSIGNED, TripStatus.ACCEPTED, TripStatus.IN_PROGRESS, TripStatus.PAUSED, TripStatus.ON_HOLD, TripStatus.DELAYED)
    ]
    cancelled_trips = [t for t in trips if t.status == TripStatus.CANCELLED]

    recognized_revenue = sum(float(t.revenue or 0.0) for t in completed_trips)
    valid_distance_km = sum(_trip_valid_distance(t) for t in completed_trips)

    recognized_exps = [e for e in expenses if _expense_recognized(e)]
    pending_exps = [
        e
        for e in expenses
        if e.status in (ExpenseStatus.SUBMITTED, ExpenseStatus.PENDING, ExpenseStatus.PENDING_REVIEW, ExpenseStatus.UNDER_REVIEW)
    ]
    recognized_expense_total = sum(_expense_amount(e) for e in recognized_exps)

    # Deduplicated unlinked Maintenance + unlinked Fuel transactions
    unlinked_maint = [
        m
        for m in maint
        if m.expense_id is None and m.status == MaintenanceStatus.COMPLETED
    ]
    unlinked_maint_total = sum(float(m.cost or 0.0) for m in unlinked_maint)

    unlinked_fuel = [f for f in fuel_txs if f.expense_id is None and f.transaction_type == FuelTransactionType.FILL]
    unlinked_fuel_total = sum(float(f.total_cost or 0.0) for f in unlinked_fuel)

    total_expenditure = recognized_expense_total + unlinked_maint_total + unlinked_fuel_total
    net_profit = recognized_revenue - total_expenditure
    profit_margin_pct = (net_profit / recognized_revenue * 100.0) if recognized_revenue > 0 else None

    cost_per_km = (total_expenditure / valid_distance_km) if valid_distance_km > 0 else None
    rev_per_km = (recognized_revenue / valid_distance_km) if valid_distance_km > 0 else None

    # Fuel efficiency: total valid km / total liters (fuel tx fills OR expense/trip fuel_liters fallback without double count)
    linked_expense_ids = {f.expense_id for f in fuel_txs if f.expense_id is not None}
    liters_from_tx = sum(float(f.amount_liters or 0.0) for f in fuel_txs if f.transaction_type == FuelTransactionType.FILL)
    liters_from_unlinked_exp = sum(
        float(e.fuel_liters or 0.0)
        for e in recognized_exps
        if e.id not in linked_expense_ids and e.fuel_liters
    )
    total_fuel_liters = liters_from_tx + liters_from_unlinked_exp
    if total_fuel_liters == 0:
        total_fuel_liters = sum(float(t.actual_fuel_liters or 0.0) for t in completed_trips)
    fuel_efficiency_kmpl = (valid_distance_km / total_fuel_liters) if (valid_distance_km > 0 and total_fuel_liters > 0) else None

    # On-time delivery rate: completed trips that have planned_end_time & actual_end_time
    eligible_otd = [t for t in completed_trips if t.planned_end_time and t.actual_end_time]
    on_time_count = sum(
        1 for t in eligible_otd if _as_utc(t.actual_end_time) <= _as_utc(t.planned_end_time)  # type: ignore[operator]
    )
    otd_pct = (on_time_count / len(eligible_otd) * 100.0) if eligible_otd else None

    # Payments / Cash flow
    completed_payments = [p for p in payments if p.status == PaymentLifecycleStatus.COMPLETED]
    money_received = sum(
        float(p.net_amount or 0.0)
        for p in completed_payments
        if p.transaction_type == PaymentTransactionType.CUSTOMER_RECEIPT
    )
    payments_made = sum(
        float(p.net_amount or 0.0)
        for p in completed_payments
        if p.transaction_type != PaymentTransactionType.CUSTOMER_RECEIPT
    )
    pending_payout_amt = sum(float(r.amount or 0.0) for r in payout_requests if (r.status or "").upper() == "PENDING")
    pending_tx_amt = sum(
        float(p.net_amount or 0.0)
        for p in payments
        if p.status in (PaymentLifecycleStatus.CREATED, PaymentLifecycleStatus.PENDING_APPROVAL, PaymentLifecycleStatus.APPROVED, PaymentLifecycleStatus.PROCESSING)
    )
    outstanding_payments = pending_payout_amt + pending_tx_amt

    # Fleet utilization: active operating time over window OR fraction of fleet active on trips
    vehicles = ds["vehicles"]
    window_hours = (
        max(1.0, (end_dt - start_dt).total_seconds() / 3600.0)
        if (start_dt is not None and end_dt is not None)
        else (30.0 * 24.0)
    )
    active_or_maint_vehicles = [v for v in vehicles if v.status != VehicleStatus.INACTIVE]
    available_vehicle_hours = len(active_or_maint_vehicles) * window_hours
    trip_operating_hours = 0.0
    trips_with_hours = 0
    for t in trips:
        if t.status == TripStatus.CANCELLED:
            continue
        t_start = _as_utc(t.actual_start_time or t.planned_start_time)
        t_end = _as_utc(t.actual_end_time or (end_dt if t.status == TripStatus.IN_PROGRESS else None))
        if t_start and t_end and t_end > t_start:
            trip_operating_hours += (t_end - t_start).total_seconds() / 3600.0
            trips_with_hours += 1
    if available_vehicle_hours > 0 and trips_with_hours > 0:
        utilization_pct = min(100.0, round((trip_operating_hours / available_vehicle_hours) * 100.0, 1))
    elif vehicles and trips:
        used_vids = {t.vehicle_id for t in trips if t.vehicle_id and t.status != TripStatus.CANCELLED}
        utilization_pct = round((len(used_vids) / len(active_or_maint_vehicles)) * 100.0, 1) if active_or_maint_vehicles else None
    else:
        utilization_pct = None

    return {
        "trips": trips,
        "completed_trips": completed_trips,
        "ongoing_trips": ongoing_trips,
        "cancelled_trips": cancelled_trips,
        "expenses": expenses,
        "recognized_exps": recognized_exps,
        "pending_exps": pending_exps,
        "payments": payments,
        "completed_payments": completed_payments,
        "payout_requests": payout_requests,
        "advances": advances,
        "fuel_txs": fuel_txs,
        "maint": maint,
        "unlinked_maint": unlinked_maint,
        "unlinked_fuel": unlinked_fuel,
        "recognized_revenue": recognized_revenue,
        "total_expenditure": total_expenditure,
        "net_profit": net_profit,
        "profit_margin_pct": profit_margin_pct,
        "valid_distance_km": valid_distance_km,
        "cost_per_km": cost_per_km,
        "rev_per_km": rev_per_km,
        "total_fuel_liters": total_fuel_liters,
        "fuel_efficiency_kmpl": fuel_efficiency_kmpl,
        "otd_pct": otd_pct,
        "otd_sample_count": len(eligible_otd),
        "utilization_pct": utilization_pct,
        "money_received": money_received,
        "payments_made": payments_made,
        "outstanding_payments": outstanding_payments,
    }


# ---------------------------------------------------------------------------
# 1. Executive Overview (All 18 KPIs + Core Charts)
# ---------------------------------------------------------------------------
async def get_executive_overview(
    db: AsyncSession,
    company_id: int,
    *,
    period: Optional[str] = "30d",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    vehicle_id: Optional[int] = None,
    driver_id: Optional[int] = None,
    trip_status: Optional[str] = None,
    grouping: str = "month",
    compare_previous: bool = True,
) -> dict[str, Any]:
    win = resolve_date_window(
        period=period, start_date=start_date, end_date=end_date, compare_previous=compare_previous
    )
    ds = await _load_company_datasets(
        db, company_id, vehicle_id=vehicle_id, driver_id=driver_id, trip_status=trip_status
    )

    curr = _compute_period_slice(ds, win["start_dt"], win["end_dt"])
    prev = (
        _compute_period_slice(ds, win["prev_start_dt"], win["prev_end_dt"])
        if win["prev_start_dt"] is not None
        else None
    )

    vehicles = ds["vehicles"]
    if vehicle_id is not None:
        vehicles_scoped = [v for v in vehicles if v.id == vehicle_id]
    else:
        vehicles_scoped = vehicles

    total_fleet = len(vehicles_scoped)
    active_vehicles = sum(1 for v in vehicles_scoped if v.status == VehicleStatus.ACTIVE)
    maint_vehicles = sum(1 for v in vehicles_scoped if v.status == VehicleStatus.MAINTENANCE)

    def _kpi(
        code: str,
        label: str,
        value: Optional[float],
        prev_val: Optional[float],
        *,
        unit: str = "",
        fmt: str = "number",
        formula: str,
        drilldown: str,
        unavailable_reason: Optional[str] = None,
        precision: int = 1,
    ) -> dict[str, Any]:
        avail = value is not None
        rounded = round(float(value), precision) if avail else None
        prev_rounded = round(float(prev_val), precision) if (prev_val is not None and prev is not None) else None
        d_info = _delta(rounded, prev_rounded, available=avail)
        return {
            "code": code,
            "label": label,
            "value": rounded,
            "previous_value": prev_rounded,
            "delta_pct": d_info["delta_pct"],
            "trend": d_info["trend"],
            "unit": unit,
            "format": fmt,
            "available": avail,
            "unavailable_reason": None if avail else (unavailable_reason or "Insufficient recorded data in selected period"),
            "period_label": win["label"],
            "formula": formula,
            "drilldown_route": drilldown,
        }

    kpis = [
        _kpi("total_fleet_size", "Total Fleet Size", total_fleet, total_fleet if prev else None, fmt="integer", formula="Count of registered vehicles in company scope.", drilldown="/dashboard/vehicles"),
        _kpi("active_vehicles", "Active Vehicles", active_vehicles, active_vehicles if prev else None, fmt="integer", formula="Count of vehicles currently in ACTIVE operational status.", drilldown="/dashboard/vehicles?status=ACTIVE"),
        _kpi("vehicles_under_maintenance", "Under Maintenance", maint_vehicles, maint_vehicles if prev else None, fmt="integer", formula="Count of vehicles currently marked MAINTENANCE.", drilldown="/dashboard/maintenance"),
        _kpi("total_trips", "Total Trips", len(curr["trips"]), len(prev["trips"]) if prev else None, fmt="integer", formula="All dispatched trips within selected period.", drilldown="/dashboard/trips"),
        _kpi("completed_trips", "Completed Trips", len(curr["completed_trips"]), len(prev["completed_trips"]) if prev else None, fmt="integer", formula="Trips with status COMPLETED in selected period.", drilldown="/dashboard/trips?status=COMPLETED"),
        _kpi("ongoing_trips", "Ongoing Trips", len(curr["ongoing_trips"]), len(prev["ongoing_trips"]) if prev else None, fmt="integer", formula="Active trips (ASSIGNED, ACCEPTED, IN_PROGRESS, PAUSED, DELAYED).", drilldown="/dashboard/trips?status=IN_PROGRESS"),
        _kpi("cancelled_trips", "Cancelled Trips", len(curr["cancelled_trips"]), len(prev["cancelled_trips"]) if prev else None, fmt="integer", formula="Trips marked CANCELLED in selected period.", drilldown="/dashboard/trips?status=CANCELLED"),
        _kpi("total_revenue", "Total Revenue", curr["recognized_revenue"], prev["recognized_revenue"] if prev else None, unit="INR", fmt="currency", formula="Sum of Trip.revenue across COMPLETED trips (excluding cancelled).", drilldown="/dashboard/trips?status=COMPLETED", precision=2),
        _kpi("total_expenditure", "Total Expenditure", curr["total_expenditure"], prev["total_expenditure"] if prev else None, unit="INR", fmt="currency", formula="Sum of APPROVED/RECORDED Expenses (coalesce approved_amount, amount) + unlinked Maintenance & Fuel fills.", drilldown="/dashboard/expenses", precision=2),
        _kpi("net_operating_profit", "Net Operating Profit", curr["net_profit"], prev["net_profit"] if prev else None, unit="INR", fmt="currency", formula="Recognized Revenue minus Recognized Operating Expenses.", drilldown="/dashboard/payments", precision=2),
        _kpi("profit_margin", "Profit Margin", curr["profit_margin_pct"], prev["profit_margin_pct"] if prev else None, unit="%", fmt="percent", formula="(Net Operating Profit / Recognized Revenue) * 100.", drilldown="/dashboard/reports?tab=financial", unavailable_reason="No completed revenue recorded in period"),
        _kpi("avg_cost_per_km", "Avg Cost / Km", curr["cost_per_km"], prev["cost_per_km"] if prev else None, unit="INR/km", fmt="currency", formula="Eligible Operating Expenses / Valid Distance Travelled (km).", drilldown="/dashboard/reports?tab=financial", unavailable_reason="No valid completed trip distance recorded", precision=2),
        _kpi("avg_revenue_per_km", "Avg Revenue / Km", curr["rev_per_km"], prev["rev_per_km"] if prev else None, unit="INR/km", fmt="currency", formula="Recognized Revenue / Valid Distance Travelled (km).", drilldown="/dashboard/reports?tab=routes", unavailable_reason="No valid completed trip distance recorded", precision=2),
        _kpi("fleet_utilization", "Fleet Utilization", curr["utilization_pct"], prev["utilization_pct"] if prev else None, unit="%", fmt="percent", formula="(Active vehicle operating hours / Available fleet hours) * 100.", drilldown="/dashboard/reports?tab=fleet", unavailable_reason="No fleet or trip operating data in period"),
        _kpi("on_time_delivery_rate", "On-Time Delivery Rate", curr["otd_pct"], prev["otd_pct"] if prev else None, unit="%", fmt="percent", formula="(On-time completed deliveries / Eligible deliveries with planned & actual end timestamps) * 100.", drilldown="/dashboard/reports?tab=routes", unavailable_reason="No completed trips have both planned & actual end timestamps"),
        _kpi("fuel_efficiency", "Fuel Efficiency", curr["fuel_efficiency_kmpl"], prev["fuel_efficiency_kmpl"] if prev else None, unit="km/L", fmt="number", formula="Valid Distance Travelled (km) / Verified Fuel Consumed (L).", drilldown="/dashboard/fuel", unavailable_reason="Both valid distance and fuel liter records required", precision=2),
        _kpi("outstanding_payments", "Outstanding Payments", curr["outstanding_payments"], prev["outstanding_payments"] if prev else None, unit="INR", fmt="currency", formula="Sum of pending PayoutRequests and non-completed outbound PaymentTransactions.", drilldown="/dashboard/payments", precision=2),
        _kpi("pending_expense_approvals", "Pending Expense Approvals", len(curr["pending_exps"]), len(prev["pending_exps"]) if prev else None, fmt="integer", formula="Count of SUBMITTED / PENDING / UNDER_REVIEW expense claims awaiting review.", drilldown="/dashboard/expenses?status=PENDING"),
    ]

    # Build Trend Buckets (Revenue vs Expense, Profit & Loss, Trip Completion, Cash Flow)
    buckets: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "period": "",
            "revenue": 0.0,
            "expenditure": 0.0,
            "profit": 0.0,
            "completed_trips": 0,
            "cancelled_trips": 0,
            "total_trips": 0,
            "distance_km": 0.0,
            "fuel_liters": 0.0,
            "cash_in": 0.0,
            "cash_out": 0.0,
            "maintenance_cost": 0.0,
            "active_vehicle_ids": set(),
        }
    )

    for t in curr["trips"]:
        bk = _bucket_key(_trip_ref_dt(t), grouping)
        b = buckets[bk]
        b["period"] = bk
        b["total_trips"] += 1
        if t.status == TripStatus.COMPLETED:
            b["completed_trips"] += 1
            b["revenue"] += float(t.revenue or 0.0)
            b["distance_km"] += _trip_valid_distance(t)
        elif t.status == TripStatus.CANCELLED:
            b["cancelled_trips"] += 1
        if t.vehicle_id and t.status != TripStatus.CANCELLED:
            b["active_vehicle_ids"].add(t.vehicle_id)

    for e in curr["recognized_exps"]:
        bk = _bucket_key(e.expense_date or e.created_at, grouping)
        b = buckets[bk]
        b["period"] = bk
        amt = _expense_amount(e)
        b["expenditure"] += amt
        if e.category.value in ("MAINTENANCE", "REPAIR", "TYRE"):
            b["maintenance_cost"] += amt

    for m in curr["unlinked_maint"]:
        bk = _bucket_key(m.completed_date or m.scheduled_date or m.created_at, grouping)
        b = buckets[bk]
        b["period"] = bk
        c_val = float(m.cost or 0.0)
        b["expenditure"] += c_val
        b["maintenance_cost"] += c_val

    for f in curr["unlinked_fuel"]:
        bk = _bucket_key(f.timestamp, grouping)
        b = buckets[bk]
        b["period"] = bk
        b["expenditure"] += float(f.total_cost or 0.0)

    for f in curr["fuel_txs"]:
        if f.transaction_type == FuelTransactionType.FILL:
            bk = _bucket_key(f.timestamp, grouping)
            b = buckets[bk]
            b["period"] = bk
            b["fuel_liters"] += float(f.amount_liters or 0.0)

    for p in curr["completed_payments"]:
        bk = _bucket_key(p.executed_at or p.transaction_date or p.created_at, grouping)
        b = buckets[bk]
        b["period"] = bk
        if p.transaction_type == PaymentTransactionType.CUSTOMER_RECEIPT:
            b["cash_in"] += float(p.net_amount or 0.0)
        else:
            b["cash_out"] += float(p.net_amount or 0.0)

    denom_vehicles = max(1, len([v for v in vehicles_scoped if v.status != VehicleStatus.INACTIVE]))
    trend_series: list[dict[str, Any]] = []
    for bk in sorted(buckets.keys()):
        b = buckets[bk]
        rev = round(b["revenue"], 2)
        exp = round(b["expenditure"], 2)
        dist = round(b["distance_km"], 2)
        liters = round(b["fuel_liters"], 2)
        trend_series.append({
            "period": bk,
            "revenue": rev,
            "expenditure": exp,
            "profit": round(rev - exp, 2),
            "completed_trips": b["completed_trips"],
            "cancelled_trips": b["cancelled_trips"],
            "total_trips": b["total_trips"],
            "completion_rate": round((b["completed_trips"] / b["total_trips"]) * 100.0, 1) if b["total_trips"] else None,
            "distance_km": dist,
            "fuel_liters": liters,
            "fuel_mileage_kmpl": round(dist / liters, 2) if (dist > 0 and liters > 0) else None,
            "utilization_pct": round((len(b["active_vehicle_ids"]) / denom_vehicles) * 100.0, 1) if total_fleet > 0 else None,
            "maintenance_cost": round(b["maintenance_cost"], 2),
            "cash_in": round(b["cash_in"], 2),
            "cash_out": round(b["cash_out"], 2),
            "net_cashflow": round(b["cash_in"] - b["cash_out"], 2),
        })

    # Compliance snapshot for overview widget
    compliance_data = await get_compliance_analytics(db, company_id)

    return {
        "period": win["period"],
        "period_label": win["label"],
        "start_date": win["start_dt"].isoformat() if win["start_dt"] else None,
        "end_date": win["end_dt"].isoformat() if win["end_dt"] else None,
        "grouping": grouping,
        "filters_applied": {
            "vehicle_id": vehicle_id,
            "driver_id": driver_id,
            "trip_status": trip_status,
        },
        "filter_options": {
            "vehicles": [
                {"id": v.id, "registration_number": v.registration_number, "make": v.make, "model": v.model, "status": v.status.value}
                for v in ds["vehicles"]
            ],
            "drivers": [
                {"id": d.id, "name": d.name, "phone_number": d.phone_number, "status": d.status.value}
                for d in ds["drivers"]
            ],
            "customers": sorted({t.customer_name for t in ds["trips"] if t.customer_name}),
            "routes": sorted({f"{t.origin_location} -> {t.destination_location}" for t in ds["trips"] if t.origin_location and t.destination_location}),
        },
        "kpis": kpis,
        "trends": trend_series,
        "compliance_summary": compliance_data["summary"],
    }


# ---------------------------------------------------------------------------
# 2. Financial Intelligence (Revenue, Expenses, Profitability, Cash Flow)
# ---------------------------------------------------------------------------
async def get_financial_analytics(
    db: AsyncSession,
    company_id: int,
    *,
    period: Optional[str] = "30d",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    vehicle_id: Optional[int] = None,
    driver_id: Optional[int] = None,
    customer_name: Optional[str] = None,
    grouping: str = "month",
    compare_previous: bool = True,
) -> dict[str, Any]:
    win = resolve_date_window(period=period, start_date=start_date, end_date=end_date, compare_previous=compare_previous)
    ds = await _load_company_datasets(db, company_id, vehicle_id=vehicle_id, driver_id=driver_id, customer_name=customer_name)
    curr = _compute_period_slice(ds, win["start_dt"], win["end_dt"])
    prev = _compute_period_slice(ds, win["prev_start_dt"], win["prev_end_dt"]) if win["prev_start_dt"] else None

    v_map = {v.id: v for v in ds["vehicles"]}
    d_map = {d.id: d for d in ds["drivers"]}

    # Expense map by trip / vehicle / category / status
    exp_by_cat: dict[str, float] = defaultdict(float)
    exp_by_raw_cat: dict[str, float] = defaultdict(float)
    exp_by_status: dict[str, dict[str, Any]] = defaultdict(lambda: {"count": 0, "amount": 0.0})
    trip_expense_sum: dict[int, float] = defaultdict(float)
    veh_expense_sum: dict[int, float] = defaultdict(float)
    exp_trend: dict[str, float] = defaultdict(float)

    for e in curr["expenses"]:
        st = e.status.value
        amt = _expense_amount(e)
        exp_by_status[st]["count"] += 1
        exp_by_status[st]["amount"] = round(exp_by_status[st]["amount"] + amt, 2)
        if _expense_recognized(e):
            grp = _expense_group_key(e.category.value)
            exp_by_cat[grp] += amt
            exp_by_raw_cat[e.category.value] += amt
            if e.trip_id:
                trip_expense_sum[e.trip_id] += amt
            if e.vehicle_id:
                veh_expense_sum[e.vehicle_id] += amt
            exp_trend[_bucket_key(e.expense_date or e.created_at, grouping)] += amt

    for m in curr["unlinked_maint"]:
        c_val = float(m.cost or 0.0)
        exp_by_cat["Maintenance"] += c_val
        exp_by_raw_cat["MAINTENANCE_UNLINKED"] += c_val
        if m.trip_id:
            trip_expense_sum[m.trip_id] += c_val
        if m.vehicle_id:
            veh_expense_sum[m.vehicle_id] += c_val
        exp_trend[_bucket_key(m.completed_date or m.scheduled_date or m.created_at, grouping)] += c_val

    for f in curr["unlinked_fuel"]:
        c_val = float(f.total_cost or 0.0)
        exp_by_cat["Fuel"] += c_val
        exp_by_raw_cat["FUEL_UNLINKED"] += c_val
        if f.trip_id:
            trip_expense_sum[f.trip_id] += c_val
        if f.vehicle_id:
            veh_expense_sum[f.vehicle_id] += c_val
        exp_trend[_bucket_key(f.timestamp, grouping)] += c_val

    # Revenue breakdowns (realized completed trips)
    rev_by_vehicle: dict[int, dict[str, Any]] = {}
    rev_by_driver: dict[int, dict[str, Any]] = {}
    rev_by_customer: dict[str, dict[str, Any]] = defaultdict(lambda: {"customer": "", "revenue": 0.0, "trips": 0})
    rev_by_route: dict[str, dict[str, Any]] = defaultdict(lambda: {"route": "", "revenue": 0.0, "expense": 0.0, "profit": 0.0, "trips": 0, "distance_km": 0.0})
    monthly_pnl: dict[str, dict[str, Any]] = defaultdict(lambda: {"period": "", "revenue": 0.0, "expenses": 0.0, "profit": 0.0})
    trip_profit_rows: list[dict[str, Any]] = []

    for t in curr["completed_trips"]:
        rev = float(t.revenue or 0.0)
        t_exp = trip_expense_sum.get(t.id, 0.0)
        t_prof = rev - t_exp
        dist = _trip_valid_distance(t)
        bk = _bucket_key(_trip_ref_dt(t), grouping)
        monthly_pnl[bk]["period"] = bk
        monthly_pnl[bk]["revenue"] += rev

        if t.vehicle_id:
            v = v_map.get(t.vehicle_id)
            if t.vehicle_id not in rev_by_vehicle:
                rev_by_vehicle[t.vehicle_id] = {
                    "vehicle_id": t.vehicle_id,
                    "registration_number": v.registration_number if v else f"Vehicle #{t.vehicle_id}",
                    "revenue": 0.0,
                    "expense": 0.0,
                    "profit": 0.0,
                    "trips": 0,
                    "distance_km": 0.0,
                }
            rev_by_vehicle[t.vehicle_id]["revenue"] += rev
            rev_by_vehicle[t.vehicle_id]["trips"] += 1
            rev_by_vehicle[t.vehicle_id]["distance_km"] += dist

        if t.driver_id:
            d = d_map.get(t.driver_id)
            if t.driver_id not in rev_by_driver:
                rev_by_driver[t.driver_id] = {
                    "driver_id": t.driver_id,
                    "driver_name": d.name if d else f"Driver #{t.driver_id}",
                    "revenue": 0.0,
                    "trips": 0,
                }
            rev_by_driver[t.driver_id]["revenue"] += rev
            rev_by_driver[t.driver_id]["trips"] += 1

        cust = t.customer_name or "Unassigned Customer"
        rev_by_customer[cust]["customer"] = cust
        rev_by_customer[cust]["revenue"] += rev
        rev_by_customer[cust]["trips"] += 1

        route_lbl = f"{t.origin_location or 'Origin'} -> {t.destination_location or 'Dest'}"
        rev_by_route[route_lbl]["route"] = route_lbl
        rev_by_route[route_lbl]["revenue"] += rev
        rev_by_route[route_lbl]["expense"] += t_exp
        rev_by_route[route_lbl]["profit"] += t_prof
        rev_by_route[route_lbl]["trips"] += 1
        rev_by_route[route_lbl]["distance_km"] += dist

        trip_profit_rows.append({
            "trip_id": t.id,
            "trip_code": t.trip_id,
            "route": route_lbl,
            "customer_name": t.customer_name,
            "vehicle": v_map[t.vehicle_id].registration_number if t.vehicle_id in v_map else None,
            "driver": d_map[t.driver_id].name if t.driver_id in d_map else None,
            "revenue": round(rev, 2),
            "expense": round(t_exp, 2),
            "profit": round(t_prof, 2),
            "margin_pct": round((t_prof / rev) * 100.0, 1) if rev > 0 else None,
            "distance_km": round(dist, 2),
        })

    # Populate vehicle-level expenses across ALL expenses (including non-trip vehicle maintenance/fuel)
    for vid, exp_val in veh_expense_sum.items():
        v = v_map.get(vid)
        if vid not in rev_by_vehicle:
            rev_by_vehicle[vid] = {
                "vehicle_id": vid,
                "registration_number": v.registration_number if v else f"Vehicle #{vid}",
                "revenue": 0.0,
                "expense": 0.0,
                "profit": 0.0,
                "trips": 0,
                "distance_km": 0.0,
            }
        rev_by_vehicle[vid]["expense"] += exp_val

    vehicle_pnl_list = []
    for item in rev_by_vehicle.values():
        item["revenue"] = round(item["revenue"], 2)
        item["expense"] = round(item["expense"], 2)
        item["profit"] = round(item["revenue"] - item["expense"], 2)
        item["distance_km"] = round(item["distance_km"], 2)
        item["margin_pct"] = round((item["profit"] / item["revenue"]) * 100.0, 1) if item["revenue"] > 0 else None
        vehicle_pnl_list.append(item)
    vehicle_pnl_list.sort(key=lambda x: x["profit"], reverse=True)

    for bk, e_val in exp_trend.items():
        monthly_pnl[bk]["period"] = bk
        monthly_pnl[bk]["expenses"] += e_val
    monthly_pnl_list = []
    for bk in sorted(monthly_pnl.keys()):
        row = monthly_pnl[bk]
        rev = round(row["revenue"], 2)
        exp = round(row["expenses"], 2)
        monthly_pnl_list.append({"period": bk, "revenue": rev, "expenses": exp, "profit": round(rev - exp, 2)})

    # Cashflow & Settlements
    method_breakdown: dict[str, float] = defaultdict(float)
    reconciliation_counts: dict[str, dict[str, Any]] = defaultdict(lambda: {"count": 0, "amount": 0.0})
    cashflow_trend: dict[str, dict[str, float]] = defaultdict(lambda: {"received": 0.0, "paid": 0.0})
    vendor_settlements = 0.0
    for p in curr["completed_payments"]:
        amt = float(p.net_amount or 0.0)
        method_breakdown[p.payment_method.value] += amt
        rec_k = p.reconciliation_status.value
        reconciliation_counts[rec_k]["count"] += 1
        reconciliation_counts[rec_k]["amount"] = round(reconciliation_counts[rec_k]["amount"] + amt, 2)
        bk = _bucket_key(p.executed_at or p.transaction_date or p.created_at, grouping)
        if p.transaction_type == PaymentTransactionType.CUSTOMER_RECEIPT:
            cashflow_trend[bk]["received"] += amt
        else:
            cashflow_trend[bk]["paid"] += amt
        if p.transaction_type == PaymentTransactionType.VENDOR_SETTLEMENT:
            vendor_settlements += amt

    advances_issued = sum(float(a.disbursed_amount or a.amount or 0.0) for a in curr["advances"])
    advances_outstanding = sum(
        float(a.remaining_balance or 0.0)
        for a in ds["advances"]
        if a.status in (AdvanceStatus.ISSUED, AdvanceStatus.PARTIALLY_SETTLED)
    )
    unpaid_approved_expenses = sum(
        _expense_amount(e)
        for e in ds["expenses"]
        if _expense_recognized(e) and e.payment_status in (PaymentStatus.UNPAID, PaymentStatus.PAYMENT_PENDING)
    )
    outstanding_receivables = max(0.0, round(curr["recognized_revenue"] - curr["money_received"], 2)) if curr["money_received"] > 0 else None

    loss_making_trips = sorted([t for t in trip_profit_rows if t["profit"] < 0], key=lambda x: x["profit"])
    rev_growth_pct = _delta(curr["recognized_revenue"], prev["recognized_revenue"] if prev else None)["delta_pct"]

    return {
        "period_label": win["label"],
        "revenue_analytics": {
            "total_revenue": round(curr["recognized_revenue"], 2),
            "previous_revenue": round(prev["recognized_revenue"], 2) if prev else None,
            "revenue_growth_pct": rev_growth_pct,
            "revenue_per_km": round(curr["rev_per_km"], 2) if curr["rev_per_km"] is not None else None,
            "outstanding_receivables": outstanding_receivables,
            "by_vehicle": sorted(vehicle_pnl_list, key=lambda x: x["revenue"], reverse=True),
            "by_driver": sorted(
                [{"driver_id": k, "driver_name": v["driver_name"], "revenue": round(v["revenue"], 2), "trips": v["trips"]} for k, v in rev_by_driver.items()],
                key=lambda x: x["revenue"],
                reverse=True,
            ),
            "by_customer": sorted(
                [{"customer": v["customer"], "revenue": round(v["revenue"], 2), "trips": v["trips"]} for v in rev_by_customer.values()],
                key=lambda x: x["revenue"],
                reverse=True,
            ),
            "by_route": sorted(
                [{"route": v["route"], "revenue": round(v["revenue"], 2), "trips": v["trips"]} for v in rev_by_route.values()],
                key=lambda x: x["revenue"],
                reverse=True,
            ),
            "by_month": [{"period": r["period"], "revenue": r["revenue"]} for r in monthly_pnl_list],
            "by_trip": sorted(trip_profit_rows, key=lambda x: x["revenue"], reverse=True)[:100],
        },
        "expense_analytics": {
            "total_expenditure": round(curr["total_expenditure"], 2),
            "expense_per_km": round(curr["cost_per_km"], 2) if curr["cost_per_km"] is not None else None,
            "by_group": [{"category": k, "amount": round(v, 2)} for k, v in sorted(exp_by_cat.items(), key=lambda kv: kv[1], reverse=True)],
            "by_category": [{"category": k, "amount": round(v, 2)} for k, v in sorted(exp_by_raw_cat.items(), key=lambda kv: kv[1], reverse=True)],
            "approval_status": [{"status": k, "count": v["count"], "amount": v["amount"]} for k, v in exp_by_status.items()],
            "trends": [{"period": k, "amount": round(exp_trend[k], 2)} for k in sorted(exp_trend.keys())],
        },
        "profitability_analytics": {
            "gross_revenue": round(curr["recognized_revenue"], 2),
            "total_operating_expenses": round(curr["total_expenditure"], 2),
            "net_operating_profit": round(curr["net_profit"], 2),
            "profit_margin_pct": round(curr["profit_margin_pct"], 1) if curr["profit_margin_pct"] is not None else None,
            "by_vehicle": vehicle_pnl_list,
            "by_route": sorted(
                [
                    {
                        "route": v["route"],
                        "revenue": round(v["revenue"], 2),
                        "expense": round(v["expense"], 2),
                        "profit": round(v["profit"], 2),
                        "trips": v["trips"],
                    }
                    for v in rev_by_route.values()
                ],
                key=lambda x: x["profit"],
                reverse=True,
            ),
            "by_trip": trip_profit_rows[:100],
            "loss_making_trips": loss_making_trips[:50],
            "monthly_profitability": monthly_pnl_list,
        },
        "cashflow_analytics": {
            "money_received": round(curr["money_received"], 2),
            "payments_made": round(curr["payments_made"], 2),
            "net_cashflow": round(curr["money_received"] - curr["payments_made"], 2),
            "driver_advances_issued": round(advances_issued, 2),
            "driver_advances_outstanding": round(advances_outstanding, 2),
            "vendor_settlements": round(vendor_settlements, 2),
            "pending_payments": round(curr["outstanding_payments"], 2),
            "outstanding_liabilities": round(curr["outstanding_payments"] + unpaid_approved_expenses, 2),
            "by_method": [{"method": k, "amount": round(v, 2)} for k, v in method_breakdown.items()],
            "reconciliation": [{"status": k, "count": v["count"], "amount": v["amount"]} for k, v in reconciliation_counts.items()],
            "trends": [
                {
                    "period": bk,
                    "received": round(cashflow_trend[bk]["received"], 2),
                    "paid": round(cashflow_trend[bk]["paid"], 2),
                }
                for bk in sorted(cashflow_trend.keys())
            ],
        },
    }


# ---------------------------------------------------------------------------
# 3. Fleet & Vehicle Performance Intelligence (with Single-Vehicle Drilldown)
# ---------------------------------------------------------------------------
async def get_fleet_vehicles_analytics(
    db: AsyncSession,
    company_id: int,
    *,
    period: Optional[str] = "30d",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    vehicle_id: Optional[int] = None,
) -> dict[str, Any]:
    win = resolve_date_window(period=period, start_date=start_date, end_date=end_date, compare_previous=False)
    ds = await _load_company_datasets(db, company_id, vehicle_id=vehicle_id)
    curr = _compute_period_slice(ds, win["start_dt"], win["end_dt"])

    # Load telemetry idle stats per vehicle when available
    loc_q = select(DriverLocation).where(DriverLocation.company_id == company_id)
    if vehicle_id is not None:
        loc_q = loc_q.where(DriverLocation.vehicle_id == vehicle_id)
    if win["start_dt"] is not None:
        loc_q = loc_q.where(DriverLocation.timestamp >= win["start_dt"])
    locs = list((await db.execute(loc_q.order_by(DriverLocation.vehicle_id.asc(), DriverLocation.timestamp.asc()))).scalars().all())

    locs_by_veh: dict[int, list[DriverLocation]] = defaultdict(list)
    for l in locs:
        if l.vehicle_id:
            locs_by_veh[l.vehicle_id].append(l)

    today_str = _utcnow().strftime("%Y-%m-%d")
    window_hours = (
        max(1.0, (win["end_dt"] - win["start_dt"]).total_seconds() / 3600.0)
        if (win["start_dt"] is not None and win["end_dt"] is not None)
        else (30.0 * 24.0)
    )

    vehicles_target = [v for v in ds["vehicles"] if vehicle_id is None or v.id == vehicle_id]
    rows: list[dict[str, Any]] = []
    for v in vehicles_target:
        v_trips = [t for t in curr["trips"] if t.vehicle_id == v.id and t.status != TripStatus.CANCELLED]
        v_comp = [t for t in v_trips if t.status == TripStatus.COMPLETED]
        dist = sum(_trip_valid_distance(t) for t in v_comp)
        rev = sum(float(t.revenue or 0.0) for t in v_comp)

        v_exps = [e for e in curr["recognized_exps"] if e.vehicle_id == v.id]
        v_maint = [m for m in curr["maint"] if m.vehicle_id == v.id]
        v_unlinked_maint = [m for m in curr["unlinked_maint"] if m.vehicle_id == v.id]
        v_unlinked_fuel = [f for f in curr["unlinked_fuel"] if f.vehicle_id == v.id]
        v_fuel_txs = [f for f in curr["fuel_txs"] if f.vehicle_id == v.id and f.transaction_type == FuelTransactionType.FILL]
        v_breakdowns = [b for b in ds["breakdowns"] if b.vehicle_id == v.id and _in_window(b.reported_at, win["start_dt"], win["end_dt"])]

        exp_total = sum(_expense_amount(e) for e in v_exps) + sum(float(m.cost or 0.0) for m in v_unlinked_maint) + sum(float(f.total_cost or 0.0) for f in v_unlinked_fuel)
        maint_cost = sum(float(m.cost or 0.0) for m in v_maint if m.status == MaintenanceStatus.COMPLETED)
        downtime_hours = sum(float(m.downtime_hours or 0.0) for m in v_maint)

        fuel_cost = sum(float(f.total_cost or 0.0) for f in v_fuel_txs) + sum(
            _expense_amount(e) for e in v_exps if e.category.value == "FUEL" and e.id not in {f.expense_id for f in v_fuel_txs if f.expense_id}
        )
        fuel_liters = sum(float(f.amount_liters or 0.0) for f in v_fuel_txs) or sum(float(t.actual_fuel_liters or 0.0) for t in v_comp)

        # Operating & idle hours
        op_hours = 0.0
        for t in v_trips:
            ts = _as_utc(t.actual_start_time or t.planned_start_time)
            te = _as_utc(t.actual_end_time or (win["end_dt"] if t.status == TripStatus.IN_PROGRESS else None))
            if ts and te and te > ts:
                op_hours += (te - ts).total_seconds() / 3600.0
        util_pct = min(100.0, round((op_hours / window_hours) * 100.0, 1)) if op_hours > 0 else (100.0 if v_trips else 0.0)

        v_locs = locs_by_veh.get(v.id, [])
        idle_hours: Optional[float] = None
        if len(v_locs) >= 2:
            idle_sec = 0.0
            for idx in range(1, len(v_locs)):
                dt_sec = (_as_utc(v_locs[idx].timestamp) - _as_utc(v_locs[idx - 1].timestamp)).total_seconds()  # type: ignore[operator]
                if 0 < dt_sec <= 3600 and (v_locs[idx].speed or 0.0) <= 0.5:
                    idle_sec += dt_sec
            idle_hours = round(idle_sec / 3600.0, 2)

        # Compliance check on vehicle dates + uploaded docs
        expiries = [v.insurance_expiry, v.puc_expiry, v.fitness_expiry, v.permit_expiry]
        expired_docs = sum(1 for d_str in expiries if d_str and str(d_str)[:10] < today_str)
        compliance_status = "EXPIRED" if expired_docs > 0 else ("ACTIVE" if all(expiries) else "INCOMPLETE")

        monthly_dist: dict[str, float] = defaultdict(float)
        for t in v_comp:
            monthly_dist[_bucket_key(_trip_ref_dt(t), "month")] += _trip_valid_distance(t)

        avail_pct = max(0.0, round(((window_hours - min(downtime_hours, window_hours)) / window_hours) * 100.0, 1))

        rows.append({
            "vehicle_id": v.id,
            "registration_number": v.registration_number,
            "make": v.make,
            "model": v.model,
            "status": v.status.value,
            "utilization_pct": util_pct,
            "availability_pct": avail_pct,
            "total_distance_km": round(dist, 2),
            "monthly_distance": [{"month": k, "distance_km": round(monthly_dist[k], 2)} for k in sorted(monthly_dist.keys())],
            "trips_count": len(v_trips),
            "completed_trips": len(v_comp),
            "idle_hours": idle_hours,
            "fuel_liters": round(fuel_liters, 2),
            "avg_mileage_kmpl": round(dist / fuel_liters, 2) if (dist > 0 and fuel_liters > 0) else None,
            "fuel_cost_per_km": round(fuel_cost / dist, 2) if (dist > 0 and fuel_cost > 0) else None,
            "maintenance_cost": round(maint_cost, 2),
            "maintenance_frequency": len(v_maint),
            "breakdown_frequency": len(v_breakdowns),
            "downtime_hours": round(downtime_hours, 2),
            "revenue": round(rev, 2),
            "total_expense": round(exp_total, 2),
            "profit": round(rev - exp_total, 2),
            "compliance_status": compliance_status,
            "expired_documents_count": expired_docs,
        })

    rows.sort(key=lambda r: r["profit"], reverse=True)
    return {
        "period_label": win["label"],
        "fleet_size": len(vehicles_target),
        "vehicles": rows,
    }


# ---------------------------------------------------------------------------
# 4. Driver Performance Intelligence & Configurable Leaderboard
# ---------------------------------------------------------------------------
async def get_drivers_analytics(
    db: AsyncSession,
    company_id: int,
    *,
    period: Optional[str] = "30d",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    driver_id: Optional[int] = None,
    w_otd: float = 0.35,
    w_completion: float = 0.25,
    w_fuel: float = 0.20,
    w_safety: float = 0.20,
) -> dict[str, Any]:
    win = resolve_date_window(period=period, start_date=start_date, end_date=end_date, compare_previous=False)
    ds = await _load_company_datasets(db, company_id, driver_id=driver_id)
    curr = _compute_period_slice(ds, win["start_dt"], win["end_dt"])

    dev_q = select(RouteDeviationEvent).where(RouteDeviationEvent.company_id == company_id)
    alert_q = select(LocationAlert).where(LocationAlert.company_id == company_id)
    loc_q = select(DriverLocation).where(DriverLocation.company_id == company_id)
    if win["start_dt"] is not None:
        dev_q = dev_q.where(RouteDeviationEvent.detected_at >= win["start_dt"]) if hasattr(RouteDeviationEvent, "detected_at") else dev_q
        alert_q = alert_q.where(LocationAlert.created_at >= win["start_dt"])
        loc_q = loc_q.where(DriverLocation.timestamp >= win["start_dt"])

    deviations = list((await db.execute(dev_q)).scalars().all())
    loc_alerts = list((await db.execute(alert_q)).scalars().all())
    locs = list((await db.execute(loc_q)).scalars().all())
    has_any_telemetry = len(locs) > 0 or len(loc_alerts) > 0 or len(deviations) > 0

    today_date = _utcnow().date()
    drivers_target = [d for d in ds["drivers"] if driver_id is None or d.id == driver_id]

    raw_rows: list[dict[str, Any]] = []
    fleet_mileages = [
        _trip_valid_distance(t) / float(t.actual_fuel_liters)
        for t in curr["completed_trips"]
        if t.actual_fuel_liters and float(t.actual_fuel_liters) > 0 and _trip_valid_distance(t) > 0
    ]
    fleet_avg_mileage = (sum(fleet_mileages) / len(fleet_mileages)) if fleet_mileages else None

    for d in drivers_target:
        d_trips = [t for t in curr["trips"] if t.driver_id == d.id]
        d_comp = [t for t in d_trips if t.status == TripStatus.COMPLETED]
        d_canc = [t for t in d_trips if t.status == TripStatus.CANCELLED]
        dist = sum(_trip_valid_distance(t) for t in d_comp)

        durations = []
        for t in d_comp:
            if t.actual_start_time and t.actual_end_time:
                hrs = (_as_utc(t.actual_end_time) - _as_utc(t.actual_start_time)).total_seconds() / 3600.0  # type: ignore[operator]
                if hrs > 0:
                    durations.append(hrs)
        avg_dur_hrs = round(sum(durations) / len(durations), 2) if durations else None

        otd_elig = [t for t in d_comp if t.planned_end_time and t.actual_end_time]
        otd_ok = sum(1 for t in otd_elig if _as_utc(t.actual_end_time) <= _as_utc(t.planned_end_time))  # type: ignore[operator]
        otd_pct = round((otd_ok / len(otd_elig)) * 100.0, 1) if otd_elig else None

        d_fuel_txs = [f for f in curr["fuel_txs"] if f.driver_id == d.id and f.transaction_type == FuelTransactionType.FILL]
        fuel_liters = sum(float(f.amount_liters or 0.0) for f in d_fuel_txs) or sum(float(t.actual_fuel_liters or 0.0) for t in d_comp)
        eff_kmpl = round(dist / fuel_liters, 2) if (dist > 0 and fuel_liters > 0) else None

        d_exps = [e for e in curr["expenses"] if e.driver_id == d.id]
        d_exps_app = [e for e in d_exps if _expense_recognized(e)]
        exp_app_rate = round((len(d_exps_app) / len(d_exps)) * 100.0, 1) if d_exps else None

        d_devs = [rv for rv in deviations if rv.driver_id == d.id]
        d_alerts = [al for al in loc_alerts if al.driver_id == d.id]
        d_locs = [lc for lc in locs if lc.driver_id == d.id]
        # Overspeed threshold 22.2 m/s (80 km/h) ONLY if telemetry rows exist
        overspeed_events: Optional[int] = (
            sum(1 for lc in d_locs if (lc.speed or 0.0) > 22.22)
            + sum(1 for al in d_alerts if al.alert_type == AlertType.SPEEDING)
        ) if (d_locs or d_alerts) else None

        safety_incidents: Optional[int] = (
            len(d_alerts) + len(d_devs)
        ) if has_any_telemetry else None

        lic_ok = bool(d.license_valid_until and d.license_valid_until >= today_date)
        comp_status = "COMPLIANT" if (lic_ok and d.verification_status == VerificationStatus.APPROVED) else (
            "EXPIRED" if (d.license_valid_until and d.license_valid_until < today_date) else "PENDING"
        )

        completion_pct = round((len(d_comp) / (len(d_trips) - len(d_canc))) * 100.0, 1) if (len(d_trips) - len(d_canc)) > 0 else None

        # Deterministic score ONLY when real performance components exist (never fabricated!)
        score: Optional[float] = None
        score_components: dict[str, Optional[float]] = {
            "otd": otd_pct,
            "completion": completion_pct,
            "fuel": min(100.0, round((eff_kmpl / fleet_avg_mileage) * 85.0, 1)) if (eff_kmpl and fleet_avg_mileage) else None,
            "safety": max(0.0, round(100.0 - ((safety_incidents or 0) * 10.0) - ((overspeed_events or 0) * 2.0), 1)) if has_any_telemetry else None,
        }
        active_weights = []
        if score_components["otd"] is not None:
            active_weights.append((w_otd, score_components["otd"]))
        if score_components["completion"] is not None:
            active_weights.append((w_completion, score_components["completion"]))
        if score_components["fuel"] is not None:
            active_weights.append((w_fuel, score_components["fuel"]))
        if score_components["safety"] is not None:
            active_weights.append((w_safety, score_components["safety"]))
        w_sum = sum(w for w, _ in active_weights)
        if w_sum > 0 and len(d_trips) > 0:
            score = round(sum((w / w_sum) * val for w, val in active_weights), 1)

        raw_rows.append({
            "driver_id": d.id,
            "name": d.name,
            "phone_number": d.phone_number,
            "status": d.status.value,
            "duty_status": d.duty_status.value if d.duty_status else "OFF_DUTY",
            "total_trips": len(d_trips),
            "completed_trips": len(d_comp),
            "cancelled_trips": len(d_canc),
            "completion_rate_pct": completion_pct,
            "on_time_delivery_pct": otd_pct,
            "distance_km": round(dist, 2),
            "avg_trip_duration_hours": avg_dur_hrs,
            "fuel_liters": round(fuel_liters, 2),
            "fuel_efficiency_kmpl": eff_kmpl,
            "expense_submissions": len(d_exps),
            "expense_approval_rate_pct": exp_app_rate,
            "route_deviations": len(d_devs) if has_any_telemetry else None,
            "safety_incidents": safety_incidents,
            "overspeeding_events": overspeed_events,
            "telemetry_available": bool(d_locs or d_alerts or d_devs),
            "compliance_status": comp_status,
            "performance_score": score,
            "score_available": score is not None,
        })

    leaderboard = sorted(
        raw_rows,
        key=lambda r: (r["performance_score"] is not None, r["performance_score"] or -1.0, r["completed_trips"]),
        reverse=True,
    )
    return {
        "period_label": win["label"],
        "telemetry_available": has_any_telemetry,
        "scoring_weights": {"otd": w_otd, "completion": w_completion, "fuel": w_fuel, "safety": w_safety},
        "drivers": leaderboard,
    }


# ---------------------------------------------------------------------------
# 5. Fuel & Telematics Intelligence
# ---------------------------------------------------------------------------
async def get_fuel_telematics_analytics(
    db: AsyncSession,
    company_id: int,
    *,
    period: Optional[str] = "30d",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    vehicle_id: Optional[int] = None,
    grouping: str = "month",
) -> dict[str, Any]:
    win = resolve_date_window(period=period, start_date=start_date, end_date=end_date, compare_previous=False)
    ds = await _load_company_datasets(db, company_id, vehicle_id=vehicle_id)
    curr = _compute_period_slice(ds, win["start_dt"], win["end_dt"])

    v_map = {v.id: v for v in ds["vehicles"]}
    v_ids = list(v_map.keys())
    reg_nos = [v.registration_number for v in ds["vehicles"]]

    assets = list((await db.execute(select(Asset).where(Asset.company_id == company_id))).scalars().all())
    if vehicle_id is not None:
        assets = [a for a in assets if a.current_vehicle_id == vehicle_id]

    loc_q = select(DriverLocation).where(DriverLocation.company_id == company_id)
    if vehicle_id is not None:
        loc_q = loc_q.where(DriverLocation.vehicle_id == vehicle_id)
    if win["start_dt"] is not None:
        loc_q = loc_q.where(DriverLocation.timestamp >= win["start_dt"])
    locs = list((await db.execute(loc_q.order_by(DriverLocation.vehicle_id.asc(), DriverLocation.timestamp.asc()))).scalars().all())

    anomalies: list[FuelAnomaly] = []
    impacts: list[FuelFinancialImpact] = []
    if reg_nos or v_ids:
        entity_keys = list(set(reg_nos + [str(vid) for vid in v_ids]))
        anomalies = list(
            (await db.execute(select(FuelAnomaly).where(FuelAnomaly.entity_id.in_(entity_keys)))).scalars().all()
        )
        impacts = list(
            (await db.execute(select(FuelFinancialImpact).where(FuelFinancialImpact.entity_id.in_(entity_keys)))).scalars().all()
        )

    theft_logs = []
    if v_ids:
        fl_q = select(FuelLog).where(FuelLog.vehicle_id.in_(v_ids), FuelLog.is_theft_alert == True)
        if win["start_dt"] is not None:
            fl_q = fl_q.where(FuelLog.timestamp >= win["start_dt"])
        theft_logs = list((await db.execute(fl_q)).scalars().all())

    # Aggregate actual fuel purchases & trends
    fuel_trend: dict[str, dict[str, float]] = defaultdict(lambda: {"liters": 0.0, "cost": 0.0})
    total_purchased_liters = 0.0
    total_purchased_cost = 0.0
    total_variance_liters = 0.0
    discrepancy_count = 0

    for f in curr["fuel_txs"]:
        if f.transaction_type == FuelTransactionType.FILL:
            lt = float(f.amount_liters or 0.0)
            cs = float(f.total_cost or 0.0)
            total_purchased_liters += lt
            total_purchased_cost += cs
            bk = _bucket_key(f.timestamp, grouping)
            fuel_trend[bk]["liters"] += lt
            fuel_trend[bk]["cost"] += cs
            if f.variance_liters is not None and abs(float(f.variance_liters)) >= 5.0:
                discrepancy_count += 1
                total_variance_liters += abs(float(f.variance_liters))

    # Vehicle-wise fuel mileage + GPS vs Trip distance
    locs_by_veh: dict[int, list[DriverLocation]] = defaultdict(list)
    for l in locs:
        if l.vehicle_id:
            locs_by_veh[l.vehicle_id].append(l)

    vehicle_fuel_rows = []
    total_gps_km = 0.0
    total_moving_hours = 0.0
    total_idle_hours = 0.0

    for vid, v in v_map.items():
        if vehicle_id is not None and vid != vehicle_id:
            continue
        v_comp = [t for t in curr["completed_trips"] if t.vehicle_id == vid]
        trip_dist = sum(_trip_valid_distance(t) for t in v_comp)
        v_fills = [f for f in curr["fuel_txs"] if f.vehicle_id == vid and f.transaction_type == FuelTransactionType.FILL]
        liters = sum(float(f.amount_liters or 0.0) for f in v_fills)
        cost = sum(float(f.total_cost or 0.0) for f in v_fills)

        v_locs = locs_by_veh.get(vid, [])
        gps_km: Optional[float] = None
        if len(v_locs) >= 2:
            acc_km = 0.0
            idle_s = 0.0
            move_s = 0.0
            for idx in range(1, len(v_locs)):
                p1, p2 = v_locs[idx - 1], v_locs[idx]
                seg = _haversine_km(p1.latitude, p1.longitude, p2.latitude, p2.longitude)
                if seg < 100.0:  # ignore unrealistic teleport jump
                    acc_km += seg
                dt_s = (_as_utc(p2.timestamp) - _as_utc(p1.timestamp)).total_seconds()  # type: ignore[operator]
                if 0 < dt_s <= 3600:
                    if (p2.speed or 0.0) <= 0.5:
                        idle_s += dt_s
                    else:
                        move_s += dt_s
            gps_km = round(acc_km, 2)
            total_gps_km += acc_km
            total_idle_hours += idle_s / 3600.0
            total_moving_hours += move_s / 3600.0

        vehicle_fuel_rows.append({
            "vehicle_id": vid,
            "registration_number": v.registration_number,
            "purchased_liters": round(liters, 2),
            "fuel_cost": round(cost, 2),
            "trip_distance_km": round(trip_dist, 2),
            "gps_distance_km": gps_km,
            "gps_vs_trip_diff_km": round(gps_km - trip_dist, 2) if (gps_km is not None and trip_dist > 0) else None,
            "actual_mileage_kmpl": round(trip_dist / liters, 2) if (trip_dist > 0 and liters > 0) else None,
            "gps_derived_mileage_kmpl": round(gps_km / liters, 2) if (gps_km and liters > 0) else None,
        })

    connected_assets = sum(1 for a in assets if (a.connection_status or "").upper() == ConnectionStatus.CONNECTED.value)
    telemetry_coverage_pct = round((len(locs_by_veh) / len(v_map)) * 100.0, 1) if v_map else None

    return {
        "period_label": win["label"],
        "summary": {
            "total_purchased_liters": round(total_purchased_liters, 2),
            "total_fuel_cost": round(total_purchased_cost, 2),
            "avg_mileage_kmpl": round(curr["fuel_efficiency_kmpl"], 2) if curr["fuel_efficiency_kmpl"] is not None else None,
            "fuel_anomaly_count": len(anomalies) + len(theft_logs),
            "fuel_discrepancy_count": discrepancy_count,
            "total_variance_liters": round(total_variance_liters, 2),
            "estimated_financial_exposure": round(sum(float(i.estimated_financial_exposure or 0.0) for i in impacts), 2),
            "gps_available": len(locs) > 0,
            "gps_distance_km": round(total_gps_km, 2) if locs else None,
            "trip_distance_km": round(curr["valid_distance_km"], 2),
            "ignition_moving_hours": round(total_moving_hours, 2) if locs else None,
            "vehicle_idle_hours": round(total_idle_hours, 2) if locs else None,
            "gps_devices_total": len(assets),
            "gps_devices_connected": connected_assets,
            "telemetry_coverage_pct": telemetry_coverage_pct,
            "gps_data_quality": "HIGH" if (locs and telemetry_coverage_pct and telemetry_coverage_pct >= 70) else ("PARTIAL" if locs else "UNAVAILABLE"),
        },
        "trends": [
            {"period": k, "liters": round(fuel_trend[k]["liters"], 2), "cost": round(fuel_trend[k]["cost"], 2)}
            for k in sorted(fuel_trend.keys())
        ],
        "by_vehicle": vehicle_fuel_rows,
        "anomalies": [
            {
                "id": a.id,
                "entity_id": a.entity_id,
                "metric_type": a.metric_type,
                "deviation_percent": a.deviation_percent,
                "severity": a.severity.value if hasattr(a.severity, "value") else str(a.severity),
                "status": a.status.value if hasattr(a.status, "value") else str(a.status),
                "detected_at": a.detected_at.isoformat() if a.detected_at else None,
            }
            for a in anomalies[:50]
        ],
    }


# ---------------------------------------------------------------------------
# 6. Route & Trip Intelligence (including Geographic Coordinates)
# ---------------------------------------------------------------------------
async def get_routes_trips_analytics(
    db: AsyncSession,
    company_id: int,
    *,
    period: Optional[str] = "30d",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    vehicle_id: Optional[int] = None,
    driver_id: Optional[int] = None,
) -> dict[str, Any]:
    win = resolve_date_window(period=period, start_date=start_date, end_date=end_date, compare_previous=False)
    ds = await _load_company_datasets(db, company_id, vehicle_id=vehicle_id, driver_id=driver_id)
    curr = _compute_period_slice(ds, win["start_dt"], win["end_dt"])

    deviations = list(
        (await db.execute(select(RouteDeviationEvent).where(RouteDeviationEvent.company_id == company_id))).scalars().all()
    )
    devs_by_trip: dict[int, int] = defaultdict(int)
    for rv in deviations:
        devs_by_trip[rv.trip_id] += 1

    trip_exp: dict[int, float] = defaultdict(float)
    for e in curr["recognized_exps"]:
        if e.trip_id:
            trip_exp[e.trip_id] += _expense_amount(e)
    for m in curr["unlinked_maint"]:
        if m.trip_id:
            trip_exp[m.trip_id] += float(m.cost or 0.0)
    for f in curr["unlinked_fuel"]:
        if f.trip_id:
            trip_exp[f.trip_id] += float(f.total_cost or 0.0)

    routes: dict[str, dict[str, Any]] = {}
    for t in curr["trips"]:
        orig = t.origin_location or "Unknown"
        dest = t.destination_location or "Unknown"
        key = f"{orig} -> {dest}"
        if key not in routes:
            routes[key] = {
                "route": key,
                "origin": orig,
                "destination": dest,
                "origin_lat": t.origin_lat,
                "origin_lng": t.origin_lng,
                "destination_lat": t.destination_lat,
                "destination_lng": t.destination_lng,
                "total_trips": 0,
                "completed_trips": 0,
                "cancelled_trips": 0,
                "delayed_trips": 0,
                "otd_ok": 0,
                "otd_eligible": 0,
                "distance_km": 0.0,
                "duration_hours": 0.0,
                "duration_count": 0,
                "fuel_liters": 0.0,
                "revenue": 0.0,
                "expense": 0.0,
                "deviations": 0,
            }
        r = routes[key]
        r["total_trips"] += 1
        r["deviations"] += devs_by_trip.get(t.id, 0)
        if t.status == TripStatus.DELAYED:
            r["delayed_trips"] += 1
        if t.status == TripStatus.CANCELLED:
            r["cancelled_trips"] += 1
        elif t.status == TripStatus.COMPLETED:
            r["completed_trips"] += 1
            r["distance_km"] += _trip_valid_distance(t)
            r["revenue"] += float(t.revenue or 0.0)
            r["expense"] += trip_exp.get(t.id, 0.0)
            r["fuel_liters"] += float(t.actual_fuel_liters or 0.0)
            if t.actual_start_time and t.actual_end_time:
                hrs = (_as_utc(t.actual_end_time) - _as_utc(t.actual_start_time)).total_seconds() / 3600.0  # type: ignore[operator]
                if hrs > 0:
                    r["duration_hours"] += hrs
                    r["duration_count"] += 1
            if t.planned_end_time and t.actual_end_time:
                r["otd_eligible"] += 1
                if _as_utc(t.actual_end_time) <= _as_utc(t.planned_end_time):  # type: ignore[operator]
                    r["otd_ok"] += 1
                elif _as_utc(t.actual_end_time) > _as_utc(t.planned_end_time):  # type: ignore[operator]
                    r["delayed_trips"] += 1

    # Idle time between consecutive trips per vehicle
    idle_gaps_hours: list[float] = []
    by_veh: dict[int, list[Trip]] = defaultdict(list)
    for t in curr["completed_trips"]:
        if t.vehicle_id and t.actual_start_time and t.actual_end_time:
            by_veh[t.vehicle_id].append(t)
    for vid_trips in by_veh.values():
        vid_trips.sort(key=lambda x: _as_utc(x.actual_start_time))  # type: ignore[arg-type, return-value]
        for idx in range(1, len(vid_trips)):
            gap = (_as_utc(vid_trips[idx].actual_start_time) - _as_utc(vid_trips[idx - 1].actual_end_time)).total_seconds() / 3600.0  # type: ignore[operator]
            if 0 <= gap <= 720:
                idle_gaps_hours.append(gap)

    route_list = []
    for r in routes.values():
        prof = r["revenue"] - r["expense"]
        route_list.append({
            "route": r["route"],
            "origin": r["origin"],
            "destination": r["destination"],
            "has_coordinates": bool(r["origin_lat"] and r["origin_lng"] and r["destination_lat"] and r["destination_lng"]),
            "origin_lat": r["origin_lat"],
            "origin_lng": r["origin_lng"],
            "destination_lat": r["destination_lat"],
            "destination_lng": r["destination_lng"],
            "total_trips": r["total_trips"],
            "completed_trips": r["completed_trips"],
            "cancelled_trips": r["cancelled_trips"],
            "delayed_trips": r["delayed_trips"],
            "completion_rate_pct": round((r["completed_trips"] / (r["total_trips"] - r["cancelled_trips"])) * 100.0, 1) if (r["total_trips"] - r["cancelled_trips"]) > 0 else None,
            "on_time_rate_pct": round((r["otd_ok"] / r["otd_eligible"]) * 100.0, 1) if r["otd_eligible"] > 0 else None,
            "avg_distance_km": round(r["distance_km"] / r["completed_trips"], 2) if r["completed_trips"] > 0 else 0.0,
            "avg_duration_hours": round(r["duration_hours"] / r["duration_count"], 2) if r["duration_count"] > 0 else None,
            "revenue": round(r["revenue"], 2),
            "expense": round(r["expense"], 2),
            "profit": round(prof, 2),
            "fuel_efficiency_kmpl": round(r["distance_km"] / r["fuel_liters"], 2) if (r["distance_km"] > 0 and r["fuel_liters"] > 0) else None,
            "deviations": r["deviations"],
        })

    most_frequent = sorted(route_list, key=lambda x: x["total_trips"], reverse=True)
    most_profitable = sorted(route_list, key=lambda x: x["profit"], reverse=True)
    least_profitable = sorted(route_list, key=lambda x: x["profit"])

    return {
        "period_label": win["label"],
        "summary": {
            "total_routes": len(route_list),
            "total_trips": len(curr["trips"]),
            "completed_trips": len(curr["completed_trips"]),
            "completion_rate_pct": round((len(curr["completed_trips"]) / (len(curr["trips"]) - len(curr["cancelled_trips"]))) * 100.0, 1) if (len(curr["trips"]) - len(curr["cancelled_trips"])) > 0 else None,
            "avg_trip_distance_km": round(curr["valid_distance_km"] / len(curr["completed_trips"]), 2) if curr["completed_trips"] else 0.0,
            "avg_idle_between_trips_hours": round(sum(idle_gaps_hours) / len(idle_gaps_hours), 2) if idle_gaps_hours else None,
            "route_deviations": sum(r["deviations"] for r in route_list),
            "delayed_deliveries": sum(r["delayed_trips"] for r in route_list),
            "on_time_delivery_pct": round(curr["otd_pct"], 1) if curr["otd_pct"] is not None else None,
        },
        "routes": most_frequent,
        "most_profitable_routes": most_profitable[:10],
        "least_profitable_routes": least_profitable[:10],
    }


# ---------------------------------------------------------------------------
# 7. Maintenance & Asset Analytics
# ---------------------------------------------------------------------------
async def get_maintenance_analytics(
    db: AsyncSession,
    company_id: int,
    *,
    period: Optional[str] = "30d",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    vehicle_id: Optional[int] = None,
    grouping: str = "month",
) -> dict[str, Any]:
    win = resolve_date_window(period=period, start_date=start_date, end_date=end_date, compare_previous=False)
    ds = await _load_company_datasets(db, company_id, vehicle_id=vehicle_id)
    curr = _compute_period_slice(ds, win["start_dt"], win["end_dt"])

    v_map = {v.id: v for v in ds["vehicles"]}
    today_dt = _utcnow()

    maint_records = curr["maint"]
    completed = [m for m in maint_records if m.status == MaintenanceStatus.COMPLETED]
    scheduled_jobs = [m for m in maint_records if (m.category.value in ("PREVENTIVE", "SCHEDULED", "ROUTINE_SERVICE") or not m.breakdown_ticket_id)]
    breakdown_jobs = [m for m in maint_records if m.breakdown_ticket_id is not None or m.category.value in ("CORRECTIVE", "BREAKDOWN", "EMERGENCY")]

    total_cost = sum(float(m.cost or 0.0) for m in completed)
    parts_spend = sum(float(m.parts_cost or 0.0) for m in completed)
    labour_spend = sum(float(m.labour_cost or 0.0) for m in completed)
    downtime_hours = sum(float(m.downtime_hours or 0.0) for m in maint_records)

    cost_by_vehicle: dict[int, dict[str, Any]] = {}
    vendor_spend: dict[str, float] = defaultdict(float)
    cost_trend: dict[str, dict[str, float]] = defaultdict(lambda: {"scheduled": 0.0, "breakdown": 0.0, "total": 0.0})

    for m in completed:
        c = float(m.cost or 0.0)
        is_bk = m.breakdown_ticket_id is not None or m.category.value in ("CORRECTIVE", "BREAKDOWN", "EMERGENCY")
        bk = _bucket_key(m.completed_date or m.scheduled_date or m.created_at, grouping)
        cost_trend[bk]["total"] += c
        if is_bk:
            cost_trend[bk]["breakdown"] += c
        else:
            cost_trend[bk]["scheduled"] += c

        if m.vehicle_id:
            v = v_map.get(m.vehicle_id)
            if m.vehicle_id not in cost_by_vehicle:
                cost_by_vehicle[m.vehicle_id] = {
                    "vehicle_id": m.vehicle_id,
                    "registration_number": v.registration_number if v else f"Vehicle #{m.vehicle_id}",
                    "total_cost": 0.0,
                    "jobs": 0,
                    "downtime_hours": 0.0,
                }
            cost_by_vehicle[m.vehicle_id]["total_cost"] += c
            cost_by_vehicle[m.vehicle_id]["jobs"] += 1
            cost_by_vehicle[m.vehicle_id]["downtime_hours"] += float(m.downtime_hours or 0.0)

        prov = m.service_provider or m.workshop or "Internal / Unspecified"
        vendor_spend[prov] += c

    upcoming_sched = []
    overdue_sched = []
    for s in ds["schedules"]:
        if not s.is_active:
            continue
        if vehicle_id is not None and s.vehicle_id != vehicle_id:
            continue
        if s.next_due_date:
            nd = _as_utc(s.next_due_date)
            if nd < today_dt:
                overdue_sched.append({"id": s.id, "vehicle_id": s.vehicle_id, "vehicle": v_map[s.vehicle_id].registration_number if s.vehicle_id in v_map else None, "title": s.title, "due_date": nd.isoformat()})
            elif nd <= today_dt + timedelta(days=30):
                upcoming_sched.append({"id": s.id, "vehicle_id": s.vehicle_id, "vehicle": v_map[s.vehicle_id].registration_number if s.vehicle_id in v_map else None, "title": s.title, "due_date": nd.isoformat()})

    low_stock_parts = [
        {
            "id": p.id,
            "sku": p.sku,
            "name": p.name,
            "current_stock": p.current_stock,
            "reorder_level": p.reorder_level,
        }
        for p in ds["spare_parts"]
        if p.is_active and p.current_stock <= p.reorder_level
    ]

    return {
        "period_label": win["label"],
        "summary": {
            "total_maintenance_cost": round(total_cost, 2),
            "parts_expenditure": round(parts_spend, 2),
            "labour_expenditure": round(labour_spend, 2),
            "scheduled_maintenance_count": len(scheduled_jobs),
            "unscheduled_breakdown_count": len(breakdown_jobs),
            "maintenance_frequency": len(maint_records),
            "avg_repair_cost": round(total_cost / len(completed), 2) if completed else None,
            "total_downtime_hours": round(downtime_hours, 2),
            "upcoming_maintenance_count": len(upcoming_sched),
            "overdue_maintenance_count": len(overdue_sched),
            "low_stock_parts_count": len(low_stock_parts),
        },
        "trends": [
            {
                "period": bk,
                "scheduled": round(cost_trend[bk]["scheduled"], 2),
                "breakdown": round(cost_trend[bk]["breakdown"], 2),
                "total": round(cost_trend[bk]["total"], 2),
            }
            for bk in sorted(cost_trend.keys())
        ],
        "by_vehicle": sorted(
            [
                {**item, "total_cost": round(item["total_cost"], 2), "downtime_hours": round(item["downtime_hours"], 2)}
                for item in cost_by_vehicle.values()
            ],
            key=lambda x: x["total_cost"],
            reverse=True,
        ),
        "by_vendor": [{"vendor": k, "amount": round(v, 2)} for k, v in sorted(vendor_spend.items(), key=lambda kv: kv[1], reverse=True)],
        "upcoming_schedules": upcoming_sched[:30],
        "overdue_schedules": overdue_sched[:30],
        "low_stock_parts": low_stock_parts[:30],
    }


# ---------------------------------------------------------------------------
# 8. Document & Compliance Analytics
# ---------------------------------------------------------------------------
async def get_compliance_analytics(
    db: AsyncSession,
    company_id: int,
    *,
    vehicle_id: Optional[int] = None,
    driver_id: Optional[int] = None,
) -> dict[str, Any]:
    vehicles = list((await db.execute(select(Vehicle).where(Vehicle.company_id == company_id))).scalars().all())
    drivers = list((await db.execute(select(Driver).where(Driver.company_id == company_id))).scalars().all())
    docs = list((await db.execute(select(Document).where(Document.company_id == company_id))).scalars().all())

    if vehicle_id is not None:
        vehicles = [v for v in vehicles if v.id == vehicle_id]
        docs = [d for d in docs if (d.target_type or "").upper() == "VEHICLE" and str(d.target_id) == str(vehicle_id)]
    if driver_id is not None:
        drivers = [d for d in drivers if d.id == driver_id]
        docs = [d for d in docs if (d.target_type or "").upper() == "DRIVER" and str(d.target_id) == str(driver_id)]

    today = _utcnow().date()
    in_7 = today + timedelta(days=7)
    in_30 = today + timedelta(days=30)

    valid_cnt = 0
    expired_cnt = 0
    exp7_cnt = 0
    exp30_cnt = 0
    pending_verif_cnt = 0
    missing_cnt = 0
    renewal_trend: dict[str, int] = defaultdict(int)

    for doc in docs:
        if doc.verification_status == DocumentVerificationStatus.PENDING:
            pending_verif_cnt += 1
        if doc.created_at:
            renewal_trend[_bucket_key(doc.created_at, "month")] += 1
        if doc.is_non_expiring or not doc.expiry_date:
            if doc.verification_status != DocumentVerificationStatus.REJECTED:
                valid_cnt += 1
            continue
        try:
            exp_d = datetime.strptime(str(doc.expiry_date)[:10], "%Y-%m-%d").date()
            if exp_d < today:
                expired_cnt += 1
            else:
                valid_cnt += 1
                if exp_d <= in_7:
                    exp7_cnt += 1
                if exp_d <= in_30:
                    exp30_cnt += 1
        except ValueError:
            valid_cnt += 1

    # Vehicle & Driver compliance rollups
    veh_compliant = 0
    vehicle_rows = []
    for v in vehicles:
        fields = [
            ("insurance", v.insurance_expiry),
            ("puc", v.puc_expiry),
            ("fitness", v.fitness_expiry),
            ("permit", v.permit_expiry),
        ]
        v_missing = sum(1 for _, val in fields if not val)
        v_expired = 0
        for _, val in fields:
            if val:
                try:
                    if datetime.strptime(str(val)[:10], "%Y-%m-%d").date() < today:
                        v_expired += 1
                except ValueError:
                    pass
        missing_cnt += v_missing
        is_ok = v_missing == 0 and v_expired == 0
        if is_ok:
            veh_compliant += 1
        vehicle_rows.append({
            "vehicle_id": v.id,
            "registration_number": v.registration_number,
            "expired_count": v_expired,
            "missing_count": v_missing,
            "status": "COMPLIANT" if is_ok else ("EXPIRED" if v_expired > 0 else "INCOMPLETE"),
        })

    drv_compliant = 0
    driver_rows = []
    for d in drivers:
        d_missing = 0 if d.license_valid_until else 1
        d_expired = 1 if (d.license_valid_until and d.license_valid_until < today) else 0
        missing_cnt += d_missing
        is_ok = d_missing == 0 and d_expired == 0 and d.verification_status == VerificationStatus.APPROVED
        if is_ok:
            drv_compliant += 1
        driver_rows.append({
            "driver_id": d.id,
            "name": d.name,
            "verification_status": d.verification_status.value if d.verification_status else "PENDING",
            "license_valid_until": d.license_valid_until.isoformat() if d.license_valid_until else None,
            "status": "COMPLIANT" if is_ok else ("EXPIRED" if d_expired else "PENDING"),
        })

    return {
        "summary": {
            "total_documents": len(docs),
            "valid_documents": valid_cnt,
            "expired_documents": expired_cnt,
            "expiring_in_7_days": exp7_cnt,
            "expiring_in_30_days": exp30_cnt,
            "missing_documents": missing_cnt,
            "pending_verification": pending_verif_cnt,
            "vehicle_compliance_pct": round((veh_compliant / len(vehicles)) * 100.0, 1) if vehicles else None,
            "driver_compliance_pct": round((drv_compliant / len(drivers)) * 100.0, 1) if drivers else None,
        },
        "renewal_trends": [{"period": k, "uploads": renewal_trend[k]} for k in sorted(renewal_trend.keys())],
        "vehicle_compliance": vehicle_rows,
        "driver_compliance": driver_rows,
    }
