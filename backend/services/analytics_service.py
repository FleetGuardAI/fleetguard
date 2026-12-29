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

import calendar
import math
import re
from bisect import bisect_left
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.asset_domain import Asset, ConnectionStatus
from models.document import Document, DocumentVerificationStatus
from models.driver_domain import Driver, DriverStatus, VerificationStatus
from models.expense_domain import Expense, ExpenseCategory, ExpenseStatus, PaymentStatus
from models.fuel_anomaly import FuelAnomaly
from models.fuel_domain import FuelTransaction, FuelTransactionType
from models.fuel_financial_impact import FuelFinancialImpact
from models.fuel_log import FuelLog
from models.location_tracking import AlertType, DriverLocation, LocationAlert, VehicleLocation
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


_INDIAN_STATES_AND_UTS = {
    "andhra pradesh", "arunachal pradesh", "assam", "bihar", "chhattisgarh", "goa",
    "gujarat", "haryana", "himachal pradesh", "jharkhand", "karnataka", "kerala",
    "madhya pradesh", "maharashtra", "manipur", "meghalaya", "mizoram", "nagaland",
    "odisha", "orissa", "punjab", "rajasthan", "sikkim", "tamil nadu", "telangana",
    "tripura", "uttar pradesh", "uttarakhand", "uttaranchal", "west bengal",
    "delhi", "new delhi", "chandigarh", "puducherry", "pondicherry",
    "jammu and kashmir", "jammu & kashmir", "ladakh", "andaman and nicobar islands",
    "dadra and nagar haveli", "daman and diu", "lakshadweep",
}
_STATE_CODES = {
    "ap", "ar", "as", "br", "cg", "ga", "gj", "hr", "hp", "jh", "ka", "kl",
    "mp", "mh", "mn", "ml", "mz", "nl", "od", "or", "pb", "rj", "sk", "tn",
    "ts", "tr", "up", "uk", "wb", "dl", "ch", "py", "jk", "la",
}
_ADMIN_SUBDIV_RE = re.compile(
    r"\b(tehsil|taluka|taluk|district|dist\.?|sub-?district|division|block|mandal)\b",
    re.IGNORECASE,
)
_PINCODE_RE = re.compile(r"\s*[-–,]?\s*\b\d{6}\b")


def _normalize_place_name(raw: Optional[str]) -> str:
    """Extract canonical city/town name from raw geocoded or manual address strings."""
    if not raw:
        return "Unknown"
    cleaned = str(raw).strip()
    if not cleaned:
        return "Unknown"

    parts = [p.strip() for p in cleaned.split(",") if p.strip()]
    if not parts:
        return "Unknown"

    # Strip pincodes from each segment
    norm_parts: list[str] = []
    for p in parts:
        stripped = _PINCODE_RE.sub("", p).strip(" -–,")
        if stripped:
            norm_parts.append(stripped)
    if not norm_parts:
        return cleaned

    # Drop trailing country names
    while len(norm_parts) > 1 and norm_parts[-1].lower() in ("india", "in", "bharat"):
        norm_parts.pop()

    # Drop trailing state/UT names or 2-letter state codes when a city precedes them
    while len(norm_parts) > 1:
        tail = norm_parts[-1].lower()
        if tail in _INDIAN_STATES_AND_UTS or tail in _STATE_CODES:
            norm_parts.pop()
        else:
            break

    # Drop administrative subdivision segments (e.g. "Jodhpur Tehsil") when an earlier city exists
    filtered = [p for idx, p in enumerate(norm_parts) if idx == 0 or not _ADMIN_SUBDIV_RE.search(p)]
    if filtered:
        norm_parts = filtered

    # For multi-part street/PO addresses like ["P.O", "Bidholi", "via", "Prem Nagar", "Dehradun"],
    # the city is the final remaining segment before state/country.
    city = norm_parts[-1].strip()
    return city or "Unknown"


def _normalize_route_corridor(origin: Optional[str], dest: Optional[str]) -> str:
    return f"{_normalize_place_name(origin)} -> {_normalize_place_name(dest)}"


def resolve_trend_grouping(grouping: Optional[str], win: dict[str, Any]) -> str:
    """Auto-select trend grouping from date window unless explicitly overridden."""
    g = (grouping or "").strip().lower()
    if g in ("day", "week", "month"):
        return g
    if win.get("start_dt") is None or win.get("end_dt") is None:
        return "month"
    span_days = max(1.0, (_as_utc(win["end_dt"]) - _as_utc(win["start_dt"])).total_seconds() / 86400.0)  # type: ignore[operator]
    if span_days <= 30.5:
        return "day"
    if span_days <= 90.5:
        return "week"
    return "month"


def _window_date_bounds(
    start_dt: Optional[datetime],
    end_dt: Optional[datetime],
    trips: list[Trip],
) -> tuple[date, date, int]:
    eff_end_dt = _as_utc(end_dt) or _utcnow()
    eff_end_date = eff_end_dt.date()
    if start_dt is not None:
        eff_start_dt = _as_utc(start_dt)  # type: ignore[assignment]
        eff_start_date = eff_start_dt.date()  # type: ignore[union-attr]
        # Keep exact span in days (min 1) so 30d = 30 days, 7d = 7 days, today = 1 day
        span_days = max(1, int(math.ceil((eff_end_dt - eff_start_dt).total_seconds() / 86400.0)))  # type: ignore[operator]
        if span_days == 1 and eff_start_date == eff_end_date:
            return eff_start_date, eff_end_date, 1
        return eff_start_date, eff_end_date, max(1, min((eff_end_date - eff_start_date).days + 1, span_days))
    ref_dates = [_as_utc(_trip_ref_dt(t)).date() for t in trips if _trip_ref_dt(t) is not None]  # type: ignore[union-attr]
    eff_start_date = min(ref_dates) if ref_dates else (eff_end_date - timedelta(days=29))
    return eff_start_date, eff_end_date, max(1, (eff_end_date - eff_start_date).days + 1)


def _bucket_bounds(bucket_key: str, grouping: str, win_start: date, win_end: date) -> tuple[date, date, int]:
    g = (grouping or "month").lower()
    if g == "day":
        d = datetime.strptime(bucket_key, "%Y-%m-%d").date()
        return d, d, 1
    if g == "week":
        year_s, week_s = bucket_key.split("-W")
        mon = date.fromisocalendar(int(year_s), int(week_s), 1)
        sun = mon + timedelta(days=6)
        cs = max(win_start, mon)
        ce = min(win_end, sun)
        return cs, ce, max(1, (ce - cs).days + 1)
    year_s, month_s = bucket_key.split("-")
    y, m = int(year_s), int(month_s)
    first_d = date(y, m, 1)
    last_d = date(y, m, calendar.monthrange(y, m)[1])
    cs = max(win_start, first_d)
    ce = min(win_end, last_d)
    return cs, ce, max(1, (ce - cs).days + 1)


def _collect_vehicle_active_dates(
    trips: list[Trip],
    win_start: date,
    win_end: date,
    end_dt: Optional[datetime],
) -> dict[int, set[date]]:
    """Map vehicle_id -> set of UTC dates within [win_start, win_end] with >= 1 non-cancelled trip."""
    active_dates: dict[int, set[date]] = defaultdict(set)
    for t in trips:
        if t.status == TripStatus.CANCELLED or not t.vehicle_id:
            continue
        t_start = _as_utc(t.actual_start_time or t.planned_start_time or _trip_ref_dt(t))
        if t_start is None:
            continue
        t_end = _as_utc(
            t.actual_end_time
            or (end_dt if t.status == TripStatus.IN_PROGRESS else None)
            or t.planned_end_time
            or t_start
        )
        d0 = max(win_start, t_start.date())
        d1 = min(win_end, max(t_start.date(), (t_end.date() if t_end else t_start.date())))
        if d1 < d0:
            # Trip timestamp fell on boundary; attribute its reference day if in window
            ref = _as_utc(_trip_ref_dt(t))
            if ref and win_start <= ref.date() <= win_end:
                active_dates[t.vehicle_id].add(ref.date())
            continue
        cur = d0
        # Cap loop at 3660 days defensively
        steps = 0
        while cur <= d1 and steps < 3660:
            active_dates[t.vehicle_id].add(cur)
            cur += timedelta(days=1)
            steps += 1
    return active_dates


def _delta(
    curr: Optional[float],
    prev: Optional[float],
    *,
    available: bool = True,
    precision: int = 1,
) -> dict[str, Any]:
    if not available or curr is None:
        return {"delta_pct": None, "delta_abs": None, "display_mode": "none", "trend": "UNAVAILABLE"}
    if prev is None:
        return {"delta_pct": None, "delta_abs": None, "display_mode": "none", "trend": "FLAT" if curr == 0 else "UP"}
    diff = round(float(curr) - float(prev), precision)
    if prev == 0 or abs(float(prev)) < 5.0:
        trend = "UP" if diff > 0 else ("DOWN" if diff < 0 else "FLAT")
        return {"delta_pct": None, "delta_abs": diff, "display_mode": "absolute", "trend": trend}
    pct = round(((float(curr) - float(prev)) / abs(float(prev))) * 100.0, 1)
    trend = "UP" if pct > 0.2 else ("DOWN" if pct < -0.2 else "FLAT")
    return {"delta_pct": pct, "delta_abs": diff, "display_mode": "percent", "trend": trend}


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
        trips = [
            t
            for t in trips
            if f"{t.origin_location} -> {t.destination_location}".lower() == rk
            or _normalize_route_corridor(t.origin_location, t.destination_location).lower() == rk
        ]

    trip_ids_scoped = [t.id for t in trips]

    exp_q = select(Expense).where(Expense.company_id == company_id)
    if vehicle_id is not None:
        if trip_ids_scoped:
            exp_q = exp_q.where(or_(Expense.vehicle_id == vehicle_id, Expense.trip_id.in_(trip_ids_scoped)))
        else:
            exp_q = exp_q.where(Expense.vehicle_id == vehicle_id)
    if driver_id is not None:
        exp_q = exp_q.where(Expense.driver_id == driver_id)
    expenses = list((await db.execute(exp_q)).scalars().all())

    pay_q = select(PaymentTransaction).where(PaymentTransaction.company_id == company_id)
    if vehicle_id is not None:
        if trip_ids_scoped:
            pay_q = pay_q.where(or_(PaymentTransaction.vehicle_id == vehicle_id, PaymentTransaction.trip_id.in_(trip_ids_scoped)))
        else:
            pay_q = pay_q.where(PaymentTransaction.vehicle_id == vehicle_id)
    if driver_id is not None:
        pay_q = pay_q.where(PaymentTransaction.driver_id == driver_id)
    payments = list((await db.execute(pay_q)).scalars().all())

    pr_q = select(PayoutRequest).where(PayoutRequest.company_id == company_id)
    if vehicle_id is not None:
        pr_q = pr_q.where(PayoutRequest.vehicle_id == vehicle_id)
    if driver_id is not None:
        pr_q = pr_q.where(PayoutRequest.driver_id == driver_id)
    payout_requests = list((await db.execute(pr_q)).scalars().all())

    adv_q = select(DriverAdvance).where(DriverAdvance.company_id == company_id)
    if vehicle_id is not None:
        adv_q = adv_q.where(DriverAdvance.vehicle_id == vehicle_id)
    if driver_id is not None:
        adv_q = adv_q.where(DriverAdvance.driver_id == driver_id)
    advances = list((await db.execute(adv_q)).scalars().all())

    fuel_q = select(FuelTransaction).where(FuelTransaction.company_id == company_id)
    if vehicle_id is not None:
        if trip_ids_scoped:
            fuel_q = fuel_q.where(or_(FuelTransaction.vehicle_id == vehicle_id, FuelTransaction.trip_id.in_(trip_ids_scoped)))
        else:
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
    *,
    vehicle_id: Optional[int] = None,
) -> dict[str, Any]:
    trips = [t for t in ds["trips"] if _in_window(_trip_ref_dt(t), start_dt, end_dt)]
    expenses = [e for e in ds["expenses"] if _in_window(e.expense_date or e.created_at, start_dt, end_dt)]
    payments = [
        p
        for p in ds["payments"]
        if _in_window(p.executed_at or p.transaction_date or p.created_at, start_dt, end_dt)
    ]
    payout_requests = [r for r in ds["payout_requests"] if _in_window(r.requested_at, start_dt, end_dt)]
    advances = [a for a in ds["advances"] if _in_window(a.disbursed_at or a.created_at, start_dt, end_dt)]
    fuel_txs = [f for f in ds["fuel_txs"] if _in_window(f.timestamp, start_dt, end_dt)]
    maint = [
        m
        for m in ds["maintenance_records"]
        if _in_window(m.completed_date or m.scheduled_date or m.created_at, start_dt, end_dt)
    ]

    trip_vehicle_map: dict[int, int] = {t.id: t.vehicle_id for t in ds["trips"] if t.vehicle_id}
    rejected_expense_ids: set[int] = {
        e.id
        for e in ds["expenses"]
        if e.status in (ExpenseStatus.REJECTED, ExpenseStatus.CANCELLED, ExpenseStatus.REVERSED)
    }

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

    # Unallocated overhead: recognized expenditure with neither vehicle_id (direct or via trip) nor trip_id
    unallocated_overhead = 0.0
    for e in recognized_exps:
        eff_vid = e.vehicle_id or (trip_vehicle_map.get(e.trip_id) if e.trip_id else None)
        if eff_vid is None and e.trip_id is None:
            unallocated_overhead += _expense_amount(e)
    for m in unlinked_maint:
        eff_vid = m.vehicle_id or (trip_vehicle_map.get(m.trip_id) if m.trip_id else None)
        if eff_vid is None and m.trip_id is None:
            unallocated_overhead += float(m.cost or 0.0)
    for f in unlinked_fuel:
        eff_vid = f.vehicle_id or (trip_vehicle_map.get(f.trip_id) if f.trip_id else None)
        if eff_vid is None and f.trip_id is None:
            unallocated_overhead += float(f.total_cost or 0.0)

    total_expenditure = recognized_expense_total + unlinked_maint_total + unlinked_fuel_total
    net_profit = recognized_revenue - total_expenditure
    profit_margin_pct = (net_profit / recognized_revenue * 100.0) if recognized_revenue > 0 else None

    cost_per_km = (total_expenditure / valid_distance_km) if valid_distance_km > 0 else None
    rev_per_km = (recognized_revenue / valid_distance_km) if valid_distance_km > 0 else None

    # Fuel efficiency: total valid km / total liters (fuel tx fills OR expense/trip fuel_liters fallback without double count)
    linked_expense_ids = {f.expense_id for f in fuel_txs if f.expense_id is not None}
    liters_from_tx = sum(float(f.amount_liters or 0.0) for f in fuel_txs if f.transaction_type == FuelTransactionType.FILL)
    liters_from_unlinked_exp = 0.0
    for e in recognized_exps:
        if e.id in linked_expense_ids or e.category != ExpenseCategory.FUEL:
            continue
        if e.fuel_liters and float(e.fuel_liters) > 0:
            liters_from_unlinked_exp += float(e.fuel_liters)
        elif e.price_per_liter and float(e.price_per_liter) > 0:
            liters_from_unlinked_exp += _expense_amount(e) / float(e.price_per_liter)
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

    # Payments / Cash flow (never count transactions tied to rejected/cancelled/reversed expenses)
    completed_payments = [
        p
        for p in payments
        if p.status == PaymentLifecycleStatus.COMPLETED
        and (p.expense_id is None or p.expense_id not in rejected_expense_ids)
    ]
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
    pending_payout_exp_ids = {r.expense_id for r in payout_requests if (r.status or "").upper() == "PENDING" and r.expense_id}
    pending_tx_amt = sum(
        float(p.net_amount or 0.0)
        for p in payments
        if p.status in (PaymentLifecycleStatus.CREATED, PaymentLifecycleStatus.PENDING_APPROVAL, PaymentLifecycleStatus.APPROVED, PaymentLifecycleStatus.PROCESSING)
        and (p.expense_id is None or p.expense_id not in rejected_expense_ids)
    )
    pending_tx_exp_ids = {
        p.expense_id
        for p in payments
        if p.status in (PaymentLifecycleStatus.CREATED, PaymentLifecycleStatus.PENDING_APPROVAL, PaymentLifecycleStatus.APPROVED, PaymentLifecycleStatus.PROCESSING)
        and p.expense_id
    }
    outstanding_payments = pending_payout_amt + pending_tx_amt
    unpaid_approved_expenses = sum(
        _expense_amount(e)
        for e in ds["expenses"]
        if _expense_recognized(e)
        and e.payment_status not in (PaymentStatus.PAID, PaymentStatus.REVERSED)
        and e.id not in pending_payout_exp_ids
        and e.id not in pending_tx_exp_ids
    )
    outstanding_liabilities = outstanding_payments + unpaid_approved_expenses

    # Unified Fleet Utilization: active_vehicle_days / total_available_vehicle_days * 100
    vehicles_scoped = [v for v in ds["vehicles"] if vehicle_id is None or v.id == vehicle_id]
    active_or_maint_vehicles = [v for v in vehicles_scoped if v.status != VehicleStatus.INACTIVE]
    eligible_vids = {v.id for v in active_or_maint_vehicles}
    win_start_date, win_end_date, window_days = _window_date_bounds(start_dt, end_dt, trips)
    veh_active_dates = _collect_vehicle_active_dates(trips, win_start_date, win_end_date, end_dt)
    total_available_vehicle_days = len(eligible_vids) * window_days
    total_active_vehicle_days = sum(len(veh_active_dates.get(vid, set())) for vid in eligible_vids)
    if total_available_vehicle_days > 0:
        utilization_pct: Optional[float] = min(
            100.0, round((total_active_vehicle_days / total_available_vehicle_days) * 100.0, 1)
        )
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
        "linked_expense_ids": linked_expense_ids,
        "maint": maint,
        "unlinked_maint": unlinked_maint,
        "unlinked_fuel": unlinked_fuel,
        "trip_vehicle_map": trip_vehicle_map,
        "rejected_expense_ids": rejected_expense_ids,
        "recognized_revenue": recognized_revenue,
        "total_expenditure": total_expenditure,
        "unallocated_overhead": unallocated_overhead,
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
        "veh_active_dates": veh_active_dates,
        "eligible_vids": eligible_vids,
        "win_start_date": win_start_date,
        "win_end_date": win_end_date,
        "window_days": window_days,
        "money_received": money_received,
        "payments_made": payments_made,
        "outstanding_payments": outstanding_payments,
        "unpaid_approved_expenses": unpaid_approved_expenses,
        "outstanding_liabilities": outstanding_liabilities,
    }


def _classify_gps_quality(has_gps: bool, distance_coverage_pct: Optional[float]) -> str:
    """Classify GPS telemetry coverage using distance_coverage_pct thresholds."""
    if not has_gps:
        return "NONE"
    if distance_coverage_pct is None:
        return "PARTIAL"
    if distance_coverage_pct >= 75.0:
        return "GOOD"
    if distance_coverage_pct >= 25.0:
        return "PARTIAL"
    return "POOR"


def _compute_trip_distance_breakdown(trips: list[Trip]) -> dict[str, float]:
    """Separate planned/route distance, recorded actual odometer distance, and legacy valid total."""
    planned_km = 0.0
    actual_odometer_km = 0.0
    valid_total_km = 0.0
    for t in trips:
        if t.status == TripStatus.CANCELLED:
            continue
        p_val: Optional[float] = None
        for cand in (t.route_distance_km, t.planned_distance):
            if cand is not None and float(cand) > 0:
                p_val = float(cand)
                break
        if p_val is not None:
            planned_km += p_val
        if t.actual_distance is not None and float(t.actual_distance) > 0:
            actual_odometer_km += float(t.actual_distance)
        valid_total_km += _trip_valid_distance(t)
    return {
        "planned_distance_km": round(planned_km, 2),
        "actual_odometer_km": round(actual_odometer_km, 2),
        "trip_distance_km": round(valid_total_km, 2),
    }


async def _load_reconciled_gps_metrics(
    db: AsyncSession,
    company_id: int,
    ds: dict[str, Any],
    start_dt: Optional[datetime],
    end_dt: Optional[datetime],
    vehicle_id: Optional[int] = None,
    driver_id: Optional[int] = None,
) -> dict[str, Any]:
    """
    Reconcile GPS telemetry across VehicleLocation (hardware/canonical) and DriverLocation (phone)
    strictly within [start_dt, end_dt].

    - Recovers missing DriverLocation.vehicle_id via trip_id -> Trip.vehicle_id or driver_id -> Vehicle.assigned_driver_id.
    - Deduplicates DriverLocation points already mirrored via VehicleLocation.original_driver_location_id
      or falling within 15 seconds of a VehicleLocation point on the same vehicle so overlapping streams
      never double-count distance while preserving dense single-stream hardware pings.
    - Tracks >100 km jumps explicitly as signal_gap_km / signal_gap_count instead of silently dropping them.
    """
    trip_vehicle_map: dict[int, int] = {
        t.id: t.vehicle_id for t in ds["trips"] if t.vehicle_id is not None
    }
    driver_vehicle_map: dict[int, int] = {
        v.assigned_driver_id: v.id for v in ds["vehicles"] if v.assigned_driver_id is not None
    }

    vlog_q = select(
        VehicleLocation.vehicle_id,
        VehicleLocation.latitude,
        VehicleLocation.longitude,
        VehicleLocation.speed,
        VehicleLocation.timestamp,
        VehicleLocation.source,
        VehicleLocation.original_driver_location_id,
        VehicleLocation.driver_id,
    ).where(VehicleLocation.company_id == company_id)
    if vehicle_id is not None:
        vlog_q = vlog_q.where(VehicleLocation.vehicle_id == vehicle_id)
    if start_dt is not None:
        vlog_q = vlog_q.where(VehicleLocation.timestamp >= start_dt)
    if end_dt is not None:
        vlog_q = vlog_q.where(VehicleLocation.timestamp <= end_dt)
    vlog_rows = (await db.execute(vlog_q.order_by(VehicleLocation.vehicle_id.asc(), VehicleLocation.timestamp.asc()))).all()

    dloc_q = select(
        DriverLocation.id,
        DriverLocation.vehicle_id,
        DriverLocation.trip_id,
        DriverLocation.driver_id,
        DriverLocation.latitude,
        DriverLocation.longitude,
        DriverLocation.speed,
        DriverLocation.timestamp,
    ).where(DriverLocation.company_id == company_id)
    if driver_id is not None:
        dloc_q = dloc_q.where(DriverLocation.driver_id == driver_id)
    if start_dt is not None:
        dloc_q = dloc_q.where(DriverLocation.timestamp >= start_dt)
    if end_dt is not None:
        dloc_q = dloc_q.where(DriverLocation.timestamp <= end_dt)
    dloc_rows = (await db.execute(dloc_q.order_by(DriverLocation.timestamp.asc()))).all()

    # Track VehicleLocation points per vehicle and dedupe identical timestamps (HARDWARE_GPS wins)
    vlogs_by_veh: dict[int, list[tuple[datetime, int, float, float, Optional[float]]]] = defaultdict(list)
    orig_driver_loc_ids: set[int] = set()
    assigned_vid_for_filter = driver_vehicle_map.get(driver_id) if driver_id is not None else None

    for vid, lat, lng, spd, ts, src, orig_dl_id, vl_drv_id in vlog_rows:
        if orig_dl_id is not None:
            orig_driver_loc_ids.add(orig_dl_id)
        if driver_id is not None and vl_drv_id != driver_id and vid != assigned_vid_for_filter:
            continue
        if lat is None or lng is None or (abs(float(lat)) < 1e-6 and abs(float(lng)) < 1e-6):
            continue
        ts_u = _as_utc(ts)
        if ts_u is None or not _in_window(ts_u, start_dt, end_dt):
            continue
        src_val = src.value if hasattr(src, "value") else str(src or "")
        prio = 0 if "HARDWARE" in src_val.upper() else 1
        vlogs_by_veh[vid].append((ts_u, prio, float(lat), float(lng), float(spd) if spd is not None else None))

    merged_by_veh: dict[int, list[tuple[datetime, int, float, float, Optional[float]]]] = defaultdict(list)
    vlog_epochs_by_veh: dict[int, list[float]] = {}
    for vid, pts in vlogs_by_veh.items():
        pts.sort(key=lambda p: (p[0], p[1]))
        deduped: list[tuple[datetime, int, float, float, Optional[float]]] = []
        for pt in pts:
            if deduped and deduped[-1][0] == pt[0]:
                continue
            deduped.append(pt)
        merged_by_veh[vid].extend(deduped)
        vlog_epochs_by_veh[vid] = [p[0].timestamp() for p in deduped]

    # Recover DriverLocation.vehicle_id and merge non-overlapping phone points
    dlocs_by_veh: dict[int, list[tuple[datetime, int, float, float, Optional[float]]]] = defaultdict(list)
    for dl_id, dl_vid, dl_trip_id, dl_drv_id, lat, lng, spd, ts in dloc_rows:
        if dl_id in orig_driver_loc_ids:
            continue
        eff_vid = (
            dl_vid
            or (trip_vehicle_map.get(dl_trip_id) if dl_trip_id else None)
            or (driver_vehicle_map.get(dl_drv_id) if dl_drv_id else None)
        )
        if not eff_vid:
            continue
        if vehicle_id is not None and eff_vid != vehicle_id:
            continue
        if lat is None or lng is None or (abs(float(lat)) < 1e-6 and abs(float(lng)) < 1e-6):
            continue
        ts_u = _as_utc(ts)
        if ts_u is None or not _in_window(ts_u, start_dt, end_dt):
            continue
        t_ep = ts_u.timestamp()
        v_eps = vlog_epochs_by_veh.get(eff_vid)
        if v_eps:
            pos = bisect_left(v_eps, t_ep)
            if (pos < len(v_eps) and abs(v_eps[pos] - t_ep) <= 15.0) or (
                pos > 0 and abs(t_ep - v_eps[pos - 1]) <= 15.0
            ):
                continue
        dlocs_by_veh[eff_vid].append((ts_u, 2, float(lat), float(lng), float(spd) if spd is not None else None))

    for vid, pts in dlocs_by_veh.items():
        pts.sort(key=lambda p: p[0])
        deduped_dl: list[tuple[datetime, int, float, float, Optional[float]]] = []
        for pt in pts:
            if deduped_dl and deduped_dl[-1][0] == pt[0]:
                continue
            deduped_dl.append(pt)
        merged_by_veh[vid].extend(deduped_dl)

    by_vehicle: dict[int, dict[str, Any]] = {}
    total_gps_km = 0.0
    total_gap_km = 0.0
    total_gap_count = 0
    total_idle_hours = 0.0
    total_moving_hours = 0.0
    total_points = 0

    for vid, pts in merged_by_veh.items():
        pts.sort(key=lambda p: (p[0], p[1]))
        total_points += len(pts)
        acc_km = 0.0
        gap_km = 0.0
        gap_count = 0
        idle_s = 0.0
        move_s = 0.0
        for idx in range(1, len(pts)):
            ts1, _, lat1, lng1, _ = pts[idx - 1]
            ts2, _, lat2, lng2, spd2 = pts[idx]
            seg = _haversine_km(lat1, lng1, lat2, lng2)
            if seg < 100.0:
                acc_km += seg
            else:
                gap_km += seg
                gap_count += 1
            dt_s = (ts2 - ts1).total_seconds()
            if 0 < dt_s <= 3600:
                if (spd2 if spd2 is not None else 0.0) <= 0.5:
                    idle_s += dt_s
                else:
                    move_s += dt_s
        idle_h = round(idle_s / 3600.0, 2)
        move_h = round(move_s / 3600.0, 2)
        by_vehicle[vid] = {
            "point_count": len(pts),
            "gps_km": acc_km,
            "signal_gap_km": round(gap_km, 2),
            "signal_gap_count": gap_count,
            "idle_hours": idle_h,
            "moving_hours": move_h,
        }
        total_gps_km += acc_km
        total_gap_km += gap_km
        total_gap_count += gap_count
        total_idle_hours += idle_h
        total_moving_hours += move_h

    return {
        "has_gps": total_points > 0,
        "total_points": total_points,
        "active_vehicle_ids": set(by_vehicle.keys()),
        "total_gps_km": round(total_gps_km, 2) if total_points > 0 else None,
        "signal_gap_km": round(total_gap_km, 2),
        "signal_gap_count": total_gap_count,
        "total_idle_hours": round(total_idle_hours, 2) if total_points > 0 else None,
        "total_moving_hours": round(total_moving_hours, 2) if total_points > 0 else None,
        "by_vehicle": by_vehicle,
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
    grouping: Optional[str] = None,
    compare_previous: bool = True,
) -> dict[str, Any]:
    win = resolve_date_window(
        period=period, start_date=start_date, end_date=end_date, compare_previous=compare_previous
    )
    resolved_grouping = resolve_trend_grouping(grouping, win)
    ds = await _load_company_datasets(
        db, company_id, vehicle_id=vehicle_id, driver_id=driver_id, trip_status=trip_status
    )

    curr = _compute_period_slice(ds, win["start_dt"], win["end_dt"], vehicle_id=vehicle_id)
    prev = (
        _compute_period_slice(ds, win["prev_start_dt"], win["prev_end_dt"], vehicle_id=vehicle_id)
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
    utilization_def = (
        "Active vehicle-days (calendar days with at least one non-cancelled trip) "
        "divided by total available vehicle-days (non-inactive fleet * period days) * 100."
    )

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
        d_info = _delta(rounded, prev_rounded, available=avail, precision=precision)
        return {
            "code": code,
            "label": label,
            "value": rounded,
            "previous_value": prev_rounded,
            "delta_pct": d_info["delta_pct"],
            "delta_abs": d_info["delta_abs"],
            "display_mode": d_info["display_mode"],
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
        _kpi("fleet_utilization", "Fleet Utilization", curr["utilization_pct"], prev["utilization_pct"] if prev else None, unit="%", fmt="percent", formula=utilization_def, drilldown="/dashboard/reports?tab=fleet", unavailable_reason="No active fleet vehicles registered in scope"),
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
        }
    )

    for t in curr["trips"]:
        bk = _bucket_key(_trip_ref_dt(t), resolved_grouping)
        b = buckets[bk]
        b["period"] = bk
        b["total_trips"] += 1
        if t.status == TripStatus.COMPLETED:
            b["completed_trips"] += 1
            b["revenue"] += float(t.revenue or 0.0)
            b["distance_km"] += _trip_valid_distance(t)
        elif t.status == TripStatus.CANCELLED:
            b["cancelled_trips"] += 1

    for e in curr["recognized_exps"]:
        bk = _bucket_key(e.expense_date or e.created_at, resolved_grouping)
        b = buckets[bk]
        b["period"] = bk
        amt = _expense_amount(e)
        b["expenditure"] += amt
        if e.category.value in ("MAINTENANCE", "REPAIR", "TYRE"):
            b["maintenance_cost"] += amt
        if e.category == ExpenseCategory.FUEL and e.id not in curr["linked_expense_ids"]:
            if e.fuel_liters and float(e.fuel_liters) > 0:
                b["fuel_liters"] += float(e.fuel_liters)
            elif e.price_per_liter and float(e.price_per_liter) > 0:
                b["fuel_liters"] += amt / float(e.price_per_liter)

    for m in curr["unlinked_maint"]:
        bk = _bucket_key(m.completed_date or m.scheduled_date or m.created_at, resolved_grouping)
        b = buckets[bk]
        b["period"] = bk
        c_val = float(m.cost or 0.0)
        b["expenditure"] += c_val
        b["maintenance_cost"] += c_val

    for f in curr["unlinked_fuel"]:
        bk = _bucket_key(f.timestamp, resolved_grouping)
        b = buckets[bk]
        b["period"] = bk
        b["expenditure"] += float(f.total_cost or 0.0)

    for f in curr["fuel_txs"]:
        if f.transaction_type == FuelTransactionType.FILL:
            bk = _bucket_key(f.timestamp, resolved_grouping)
            b = buckets[bk]
            b["period"] = bk
            b["fuel_liters"] += float(f.amount_liters or 0.0)

    for p in curr["completed_payments"]:
        bk = _bucket_key(p.executed_at or p.transaction_date or p.created_at, resolved_grouping)
        b = buckets[bk]
        b["period"] = bk
        if p.transaction_type == PaymentTransactionType.CUSTOMER_RECEIPT:
            b["cash_in"] += float(p.net_amount or 0.0)
        else:
            b["cash_out"] += float(p.net_amount or 0.0)

    eligible_vids = curr["eligible_vids"]
    veh_active_dates = curr["veh_active_dates"]
    win_start_d = curr["win_start_date"]
    win_end_d = curr["win_end_date"]

    # Ensure buckets exist for active vehicle dates too if trips span buckets
    for vid, d_set in veh_active_dates.items():
        if vid not in eligible_vids:
            continue
        for active_d in d_set:
            bk = _bucket_key(datetime(active_d.year, active_d.month, active_d.day, tzinfo=timezone.utc), resolved_grouping)
            if bk not in buckets:
                buckets[bk]["period"] = bk

    trend_series: list[dict[str, Any]] = []
    for bk in sorted(buckets.keys()):
        b = buckets[bk]
        rev = round(b["revenue"], 2)
        exp = round(b["expenditure"], 2)
        dist = round(b["distance_km"], 2)
        liters = round(b["fuel_liters"], 2)
        util_val: Optional[float] = None
        if eligible_vids and bk != "Unknown":
            try:
                bs, be, b_days = _bucket_bounds(bk, resolved_grouping, win_start_d, win_end_d)
                avail_vd = len(eligible_vids) * b_days
                active_vd = sum(
                    sum(1 for d in veh_active_dates.get(vid, set()) if bs <= d <= be)
                    for vid in eligible_vids
                )
                util_val = min(100.0, round((active_vd / avail_vd) * 100.0, 1)) if avail_vd > 0 else None
            except Exception:
                util_val = None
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
            "utilization_pct": util_val,
            "maintenance_cost": round(b["maintenance_cost"], 2),
            "cash_in": round(b["cash_in"], 2),
            "cash_out": round(b["cash_out"], 2),
            "net_cashflow": round(b["cash_in"] - b["cash_out"], 2),
        })

    # Compliance snapshot + reconciled telemetry diagnostics for overview
    compliance_data = await get_compliance_analytics(db, company_id, vehicle_id=vehicle_id, driver_id=driver_id)

    gps_metrics = await _load_reconciled_gps_metrics(
        db, company_id, ds, win["start_dt"], win["end_dt"], vehicle_id=vehicle_id, driver_id=driver_id
    )
    dist_bd = _compute_trip_distance_breakdown(curr["completed_trips"])

    comp_dist_by_vid: dict[int, float] = defaultdict(float)
    for t in curr["completed_trips"]:
        if t.vehicle_id:
            comp_dist_by_vid[t.vehicle_id] += _trip_valid_distance(t)
    idle_vehicles = [
        v.registration_number
        for v in vehicles_scoped
        if v.status != VehicleStatus.INACTIVE and comp_dist_by_vid.get(v.id, 0.0) == 0.0 and len(veh_active_dates.get(v.id, set())) == 0
    ]
    unreconciled_payments = [
        p
        for p in curr["completed_payments"]
        if p.reconciliation_status in (ReconciliationStatus.UNRECONCILED, ReconciliationStatus.DISCREPANCY)
    ]
    gps_vids = gps_metrics["active_vehicle_ids"]
    telemetry_cov_pct = round((len(gps_vids) / len(vehicles_scoped)) * 100.0, 1) if vehicles_scoped else None
    trip_dist_total = dist_bd["trip_distance_km"]
    planned_dist_total = dist_bd["planned_distance_km"]
    actual_odometer_total = dist_bd["actual_odometer_km"]
    gps_dist_rounded = gps_metrics["total_gps_km"]
    cov_denom = planned_dist_total if planned_dist_total > 0 else actual_odometer_total
    distance_cov_pct = (
        round(min(100.0, (gps_dist_rounded / cov_denom) * 100.0), 1)
        if (gps_dist_rounded is not None and cov_denom > 0)
        else (0.0 if cov_denom > 0 else None)
    )
    gps_quality = _classify_gps_quality(gps_metrics["has_gps"], distance_cov_pct)
    gps_gap_pct = (
        round(abs(trip_dist_total - gps_dist_rounded) / trip_dist_total * 100.0, 1)
        if (gps_dist_rounded is not None and trip_dist_total > 0)
        else None
    )

    return {
        "period": win["period"],
        "period_label": win["label"],
        "start_date": win["start_dt"].isoformat() if win["start_dt"] else None,
        "end_date": win["end_dt"].isoformat() if win["end_dt"] else None,
        "grouping": resolved_grouping,
        "utilization_definition": utilization_def,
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
            "routes": sorted({
                _normalize_route_corridor(t.origin_location, t.destination_location)
                for t in ds["trips"]
                if t.origin_location and t.destination_location
            }),
        },
        "kpis": kpis,
        "trends": trend_series,
        "cashflow_summary": {
            "money_received": round(curr["money_received"], 2),
            "payments_made": round(curr["payments_made"], 2),
            "net_cashflow": round(curr["money_received"] - curr["payments_made"], 2),
            "outstanding_liabilities": round(curr["outstanding_liabilities"], 2),
        },
        "diagnostics": {
            "idle_vehicles_count": len(idle_vehicles),
            "idle_vehicle_regs": idle_vehicles[:10],
            "cancelled_trips_count": len(curr["cancelled_trips"]),
            "expired_documents_count": compliance_data["summary"]["expired_documents"],
            "missing_documents_count": compliance_data["summary"]["missing_documents"],
            "unreconciled_payments_count": len(unreconciled_payments),
            "unreconciled_payments_amount": round(sum(float(p.net_amount or 0.0) for p in unreconciled_payments), 2),
            "pending_approvals_count": len(curr["pending_exps"]),
            "unallocated_overhead": round(curr["unallocated_overhead"], 2),
            "telemetry_coverage_pct": telemetry_cov_pct,
            "distance_coverage_pct": distance_cov_pct,
            "gps_data_quality": gps_quality,
            "gps_distance_km": gps_dist_rounded,
            "gps_tracked_distance_km": gps_dist_rounded,
            "trip_distance_km": trip_dist_total,
            "planned_distance_km": planned_dist_total,
            "actual_odometer_km": actual_odometer_total,
            "signal_gap_km": gps_metrics["signal_gap_km"],
            "signal_gap_count": gps_metrics["signal_gap_count"],
            "gps_vs_trip_gap_pct": gps_gap_pct,
        },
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
    grouping: Optional[str] = None,
    compare_previous: bool = True,
) -> dict[str, Any]:
    win = resolve_date_window(period=period, start_date=start_date, end_date=end_date, compare_previous=compare_previous)
    resolved_grouping = resolve_trend_grouping(grouping, win)
    ds = await _load_company_datasets(db, company_id, vehicle_id=vehicle_id, driver_id=driver_id, customer_name=customer_name)
    curr = _compute_period_slice(ds, win["start_dt"], win["end_dt"], vehicle_id=vehicle_id)
    prev = _compute_period_slice(ds, win["prev_start_dt"], win["prev_end_dt"], vehicle_id=vehicle_id) if win["prev_start_dt"] else None

    v_map = {v.id: v for v in ds["vehicles"]}
    d_map = {d.id: d for d in ds["drivers"]}
    trip_vehicle_map = curr["trip_vehicle_map"]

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
            eff_vid = e.vehicle_id or (trip_vehicle_map.get(e.trip_id) if e.trip_id else None)
            if eff_vid:
                veh_expense_sum[eff_vid] += amt
            exp_trend[_bucket_key(e.expense_date or e.created_at, resolved_grouping)] += amt

    for m in curr["unlinked_maint"]:
        c_val = float(m.cost or 0.0)
        exp_by_cat["Maintenance"] += c_val
        exp_by_raw_cat["MAINTENANCE_UNLINKED"] += c_val
        if m.trip_id:
            trip_expense_sum[m.trip_id] += c_val
        eff_vid = m.vehicle_id or (trip_vehicle_map.get(m.trip_id) if m.trip_id else None)
        if eff_vid:
            veh_expense_sum[eff_vid] += c_val
        exp_trend[_bucket_key(m.completed_date or m.scheduled_date or m.created_at, resolved_grouping)] += c_val

    for f in curr["unlinked_fuel"]:
        c_val = float(f.total_cost or 0.0)
        exp_by_cat["Fuel"] += c_val
        exp_by_raw_cat["FUEL_UNLINKED"] += c_val
        if f.trip_id:
            trip_expense_sum[f.trip_id] += c_val
        eff_vid = f.vehicle_id or (trip_vehicle_map.get(f.trip_id) if f.trip_id else None)
        if eff_vid:
            veh_expense_sum[eff_vid] += c_val
        exp_trend[_bucket_key(f.timestamp, resolved_grouping)] += c_val

    # Revenue breakdowns (realized completed trips)
    rev_by_vehicle: dict[int, dict[str, Any]] = {}
    rev_by_driver: dict[int, dict[str, Any]] = {}
    rev_by_customer: dict[str, dict[str, Any]] = defaultdict(lambda: {"customer": "", "revenue": 0.0, "trips": 0})
    rev_by_route: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"route": "", "raw_routes": set(), "revenue": 0.0, "expense": 0.0, "profit": 0.0, "trips": 0, "distance_km": 0.0}
    )
    monthly_pnl: dict[str, dict[str, Any]] = defaultdict(lambda: {"period": "", "revenue": 0.0, "expenses": 0.0, "profit": 0.0})
    trip_profit_rows: list[dict[str, Any]] = []

    for t in curr["completed_trips"]:
        rev = float(t.revenue or 0.0)
        t_exp = trip_expense_sum.get(t.id, 0.0)
        t_prof = rev - t_exp
        dist = _trip_valid_distance(t)
        bk = _bucket_key(_trip_ref_dt(t), resolved_grouping)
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

        raw_route = f"{t.origin_location or 'Origin'} -> {t.destination_location or 'Dest'}"
        route_lbl = _normalize_route_corridor(t.origin_location, t.destination_location)
        rev_by_route[route_lbl]["route"] = route_lbl
        rev_by_route[route_lbl]["raw_routes"].add(raw_route)
        rev_by_route[route_lbl]["revenue"] += rev
        rev_by_route[route_lbl]["expense"] += t_exp
        rev_by_route[route_lbl]["profit"] += t_prof
        rev_by_route[route_lbl]["trips"] += 1
        rev_by_route[route_lbl]["distance_km"] += dist

        trip_profit_rows.append({
            "trip_id": t.id,
            "trip_code": t.trip_id,
            "route": route_lbl,
            "raw_route": raw_route,
            "customer_name": t.customer_name,
            "vehicle": v_map[t.vehicle_id].registration_number if t.vehicle_id in v_map else None,
            "driver": d_map[t.driver_id].name if t.driver_id in d_map else None,
            "revenue": round(rev, 2),
            "expense": round(t_exp, 2),
            "profit": round(t_prof, 2),
            "margin_pct": round((t_prof / rev) * 100.0, 1) if rev > 0 else None,
            "distance_km": round(dist, 2),
        })

    # Include trip-linked expenses on non-completed (ongoing) trips into route expenses so they are not silently dropped
    completed_trip_ids = {t.id for t in curr["completed_trips"]}
    for t in curr["ongoing_trips"]:
        if t.id in trip_expense_sum and t.id not in completed_trip_ids:
            t_exp = trip_expense_sum[t.id]
            raw_route = f"{t.origin_location or 'Origin'} -> {t.destination_location or 'Dest'}"
            route_lbl = _normalize_route_corridor(t.origin_location, t.destination_location)
            rev_by_route[route_lbl]["route"] = route_lbl
            rev_by_route[route_lbl]["raw_routes"].add(raw_route)
            rev_by_route[route_lbl]["expense"] += t_exp
            rev_by_route[route_lbl]["profit"] -= t_exp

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

    # Cashflow & Settlements (completed_payments already excludes rejected/cancelled/reversed expenses)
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
        bk = _bucket_key(p.executed_at or p.transaction_date or p.created_at, resolved_grouping)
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
        if a.status in (AdvanceStatus.DISBURSED, AdvanceStatus.ISSUED, AdvanceStatus.PARTIALLY_SETTLED)
        if hasattr(AdvanceStatus, "ISSUED")
    ) if hasattr(AdvanceStatus, "ISSUED") else sum(
        float(a.remaining_balance or 0.0)
        for a in ds["advances"]
        if a.status in (AdvanceStatus.DISBURSED, AdvanceStatus.PARTIALLY_SETTLED)
    )
    outstanding_receivables = max(0.0, round(curr["recognized_revenue"] - curr["money_received"], 2)) if curr["money_received"] > 0 else None

    loss_making_trips = sorted([t for t in trip_profit_rows if t["profit"] < 0], key=lambda x: x["profit"])
    rev_delta = _delta(curr["recognized_revenue"], prev["recognized_revenue"] if prev else None, precision=2)
    rev_growth_pct = rev_delta["delta_pct"]

    vehicle_allocated_exp = round(sum(item["expense"] for item in vehicle_pnl_list), 2)
    route_allocated_exp = round(sum(v["expense"] for v in rev_by_route.values()), 2)
    unallocated_overhead = round(curr["unallocated_overhead"], 2)
    unallocated_route_exp = round(max(0.0, curr["total_expenditure"] - route_allocated_exp), 2)

    return {
        "period_label": win["label"],
        "grouping": resolved_grouping,
        "revenue_analytics": {
            "total_revenue": round(curr["recognized_revenue"], 2),
            "previous_revenue": round(prev["recognized_revenue"], 2) if prev else None,
            "revenue_growth_pct": rev_growth_pct,
            "revenue_delta": rev_delta,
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
                [{"route": v["route"], "raw_routes": sorted(v["raw_routes"]), "revenue": round(v["revenue"], 2), "trips": v["trips"]} for v in rev_by_route.values()],
                key=lambda x: x["revenue"],
                reverse=True,
            ),
            "by_month": [{"period": r["period"], "revenue": r["revenue"]} for r in monthly_pnl_list],
            "by_trip": sorted(trip_profit_rows, key=lambda x: x["revenue"], reverse=True)[:100],
        },
        "expense_analytics": {
            "total_expenditure": round(curr["total_expenditure"], 2),
            "vehicle_allocated_expenses": vehicle_allocated_exp,
            "route_allocated_expenses": route_allocated_exp,
            "unallocated_overhead": unallocated_overhead,
            "unallocated_route_expenses": unallocated_route_exp,
            "expense_per_km": round(curr["cost_per_km"], 2) if curr["cost_per_km"] is not None else None,
            "by_group": [{"category": k, "amount": round(v, 2)} for k, v in sorted(exp_by_cat.items(), key=lambda kv: kv[1], reverse=True)],
            "by_category": [{"category": k, "amount": round(v, 2)} for k, v in sorted(exp_by_raw_cat.items(), key=lambda kv: kv[1], reverse=True)],
            "approval_status": [{"status": k, "count": v["count"], "amount": v["amount"]} for k, v in exp_by_status.items()],
            "trends": [{"period": k, "amount": round(exp_trend[k], 2)} for k in sorted(exp_trend.keys())],
        },
        "profitability_analytics": {
            "gross_revenue": round(curr["recognized_revenue"], 2),
            "total_operating_expenses": round(curr["total_expenditure"], 2),
            "unallocated_overhead": unallocated_overhead,
            "unallocated_route_expenses": unallocated_route_exp,
            "net_operating_profit": round(curr["net_profit"], 2),
            "profit_margin_pct": round(curr["profit_margin_pct"], 1) if curr["profit_margin_pct"] is not None else None,
            "by_vehicle": vehicle_pnl_list,
            "by_route": sorted(
                [
                    {
                        "route": v["route"],
                        "raw_routes": sorted(v["raw_routes"]),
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
            "unpaid_approved_expenses": round(curr["unpaid_approved_expenses"], 2),
            "outstanding_liabilities": round(curr["outstanding_liabilities"], 2),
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
    curr = _compute_period_slice(ds, win["start_dt"], win["end_dt"], vehicle_id=vehicle_id)
    trip_vehicle_map = curr["trip_vehicle_map"]

    # Load reconciled telemetry idle stats per vehicle when available
    gps_metrics = await _load_reconciled_gps_metrics(
        db, company_id, ds, win["start_dt"], win["end_dt"], vehicle_id=vehicle_id
    )

    today_str = _utcnow().strftime("%Y-%m-%d")
    window_hours = (
        max(1.0, (win["end_dt"] - win["start_dt"]).total_seconds() / 3600.0)
        if (win["start_dt"] is not None and win["end_dt"] is not None)
        else (30.0 * 24.0)
    )
    window_days = curr["window_days"]
    veh_active_dates = curr["veh_active_dates"]
    utilization_def = (
        "Active vehicle-days (calendar days with at least one non-cancelled trip) "
        "divided by total available vehicle-days in period * 100."
    )

    def _eff_vid(rec: Any) -> Optional[int]:
        return rec.vehicle_id or (trip_vehicle_map.get(rec.trip_id) if getattr(rec, "trip_id", None) else None)

    vehicles_target = [v for v in ds["vehicles"] if vehicle_id is None or v.id == vehicle_id]
    rows: list[dict[str, Any]] = []
    for v in vehicles_target:
        v_trips = [t for t in curr["trips"] if t.vehicle_id == v.id and t.status != TripStatus.CANCELLED]
        v_comp = [t for t in v_trips if t.status == TripStatus.COMPLETED]
        dist = sum(_trip_valid_distance(t) for t in v_comp)
        rev = sum(float(t.revenue or 0.0) for t in v_comp)

        v_exps = [e for e in curr["recognized_exps"] if _eff_vid(e) == v.id]
        v_maint = [m for m in curr["maint"] if _eff_vid(m) == v.id]
        v_unlinked_maint = [m for m in curr["unlinked_maint"] if _eff_vid(m) == v.id]
        v_unlinked_fuel = [f for f in curr["unlinked_fuel"] if _eff_vid(f) == v.id]
        v_fuel_txs = [f for f in curr["fuel_txs"] if _eff_vid(f) == v.id and f.transaction_type == FuelTransactionType.FILL]
        v_breakdowns = [b for b in ds["breakdowns"] if b.vehicle_id == v.id and _in_window(b.reported_at, win["start_dt"], win["end_dt"])]

        exp_total = sum(_expense_amount(e) for e in v_exps) + sum(float(m.cost or 0.0) for m in v_unlinked_maint) + sum(float(f.total_cost or 0.0) for f in v_unlinked_fuel)
        maint_cost = sum(float(m.cost or 0.0) for m in v_maint if m.status == MaintenanceStatus.COMPLETED)
        downtime_hours = sum(float(m.downtime_hours or 0.0) for m in v_maint)

        v_linked_exp_ids = {f.expense_id for f in v_fuel_txs if f.expense_id}
        fuel_cost = sum(float(f.total_cost or 0.0) for f in v_fuel_txs) + sum(
            _expense_amount(e) for e in v_exps if e.category == ExpenseCategory.FUEL and e.id not in v_linked_exp_ids
        )
        v_unlinked_fuel_liters = 0.0
        for e in v_exps:
            if e.category == ExpenseCategory.FUEL and e.id not in v_linked_exp_ids:
                if e.fuel_liters and float(e.fuel_liters) > 0:
                    v_unlinked_fuel_liters += float(e.fuel_liters)
                elif e.price_per_liter and float(e.price_per_liter) > 0:
                    v_unlinked_fuel_liters += _expense_amount(e) / float(e.price_per_liter)
        fuel_liters = (sum(float(f.amount_liters or 0.0) for f in v_fuel_txs) + v_unlinked_fuel_liters) or sum(
            float(t.actual_fuel_liters or 0.0) for t in v_comp
        )

        # Unified utilization: active_vehicle_days / window_days * 100
        active_days = len(veh_active_dates.get(v.id, set()))
        util_pct = min(100.0, round((active_days / window_days) * 100.0, 1)) if window_days > 0 else 0.0

        v_gps = gps_metrics["by_vehicle"].get(v.id)
        idle_hours: Optional[float] = v_gps["idle_hours"] if (v_gps and v_gps["point_count"] >= 2) else None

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
            "active_days": active_days,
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
        "utilization_definition": utilization_def,
        "total_allocated_expense": round(sum(r["total_expense"] for r in rows), 2),
        "unallocated_overhead": round(curr["unallocated_overhead"], 2),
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
    if win["end_dt"] is not None:
        loc_q = loc_q.where(DriverLocation.timestamp <= win["end_dt"])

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
        driver_has_telemetry = bool(d_locs or d_alerts or d_devs)
        # Overspeed threshold 22.2 m/s (80 km/h) ONLY if telemetry rows exist for this driver
        overspeed_events: Optional[int] = (
            sum(1 for lc in d_locs if (lc.speed or 0.0) > 22.22)
            + sum(1 for al in d_alerts if al.alert_type == AlertType.SPEEDING)
        ) if (d_locs or d_alerts) else None

        safety_incidents: Optional[int] = (
            len(d_alerts) + len(d_devs)
        ) if driver_has_telemetry else None

        lic_ok = bool(d.license_valid_until and d.license_valid_until >= today_date)
        comp_status = "COMPLIANT" if (lic_ok and d.verification_status == VerificationStatus.APPROVED) else (
            "EXPIRED" if (d.license_valid_until and d.license_valid_until < today_date) else "PENDING"
        )

        completion_pct = round((len(d_comp) / (len(d_trips) - len(d_canc))) * 100.0, 1) if (len(d_trips) - len(d_canc)) > 0 else None

        # Minimum activity threshold: at least 1 completed trip in selected window.
        # Never default null/unavailable metrics (including missing driver telemetry) to 100.
        min_completed_trips = 1
        meets_threshold = len(d_comp) >= min_completed_trips

        score: Optional[float] = None
        score_components: dict[str, Optional[float]] = {
            "otd": otd_pct,
            "completion": completion_pct,
            "fuel": min(100.0, round((eff_kmpl / fleet_avg_mileage) * 85.0, 1)) if (eff_kmpl and fleet_avg_mileage) else None,
            "safety": max(0.0, round(100.0 - ((safety_incidents or 0) * 10.0) - ((overspeed_events or 0) * 2.0), 1)) if driver_has_telemetry else None,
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
        if meets_threshold and w_sum > 0:
            score = round(sum((w / w_sum) * val for w, val in active_weights), 1)
        is_ranked = score is not None

        raw_rows.append({
            "driver_id": d.id,
            "name": d.name,
            "phone_number": d.phone_number,
            "driver_status": d.status.value,
            "status": "ranked" if is_ranked else "unranked",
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
            "route_deviations": len(d_devs) if driver_has_telemetry else None,
            "safety_incidents": safety_incidents,
            "overspeeding_events": overspeed_events,
            "telemetry_available": driver_has_telemetry,
            "compliance_status": comp_status,
            "score": score,
            "performance_score": score,
            "score_available": is_ranked,
        })

    leaderboard = sorted(
        raw_rows,
        key=lambda r: (r["performance_score"] is not None, r["performance_score"] or -1.0, r["completed_trips"]),
        reverse=True,
    )
    return {
        "period_label": win["label"],
        "min_completed_trips": 1,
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
    grouping: Optional[str] = None,
) -> dict[str, Any]:
    win = resolve_date_window(period=period, start_date=start_date, end_date=end_date, compare_previous=False)
    resolved_grouping = resolve_trend_grouping(grouping, win)
    ds = await _load_company_datasets(db, company_id, vehicle_id=vehicle_id)
    curr = _compute_period_slice(ds, win["start_dt"], win["end_dt"], vehicle_id=vehicle_id)
    trip_vehicle_map = curr["trip_vehicle_map"]

    v_map = {v.id: v for v in ds["vehicles"]}
    v_ids = list(v_map.keys())
    reg_nos = [v.registration_number for v in ds["vehicles"]]

    assets = list((await db.execute(select(Asset).where(Asset.company_id == company_id))).scalars().all())
    if vehicle_id is not None:
        assets = [a for a in assets if a.current_vehicle_id == vehicle_id]

    gps_metrics = await _load_reconciled_gps_metrics(
        db, company_id, ds, win["start_dt"], win["end_dt"], vehicle_id=vehicle_id
    )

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

    # Aggregate actual fuel purchases & trends (FuelTransaction fills + unlinked approved FUEL expenses)
    fuel_trend: dict[str, dict[str, float]] = defaultdict(lambda: {"liters": 0.0, "cost": 0.0})
    total_purchased_liters = 0.0
    total_purchased_cost = 0.0
    unallocated_fuel_cost = 0.0
    unallocated_fuel_liters = 0.0
    total_variance_liters = 0.0
    discrepancy_count = 0

    linked_exp_ids = curr["linked_expense_ids"]
    veh_fuel_liters: dict[int, float] = defaultdict(float)
    veh_fuel_cost: dict[int, float] = defaultdict(float)

    for f in curr["fuel_txs"]:
        if f.transaction_type == FuelTransactionType.FILL:
            lt = float(f.amount_liters or 0.0)
            cs = float(f.total_cost or 0.0)
            total_purchased_liters += lt
            total_purchased_cost += cs
            bk = _bucket_key(f.timestamp, resolved_grouping)
            fuel_trend[bk]["liters"] += lt
            fuel_trend[bk]["cost"] += cs
            eff_vid = f.vehicle_id or (trip_vehicle_map.get(f.trip_id) if f.trip_id else None)
            if eff_vid:
                veh_fuel_liters[eff_vid] += lt
                veh_fuel_cost[eff_vid] += cs
            else:
                unallocated_fuel_cost += cs
                unallocated_fuel_liters += lt
            if f.variance_liters is not None and abs(float(f.variance_liters)) >= 5.0:
                discrepancy_count += 1
                total_variance_liters += abs(float(f.variance_liters))

    for e in curr["recognized_exps"]:
        if e.category != ExpenseCategory.FUEL or e.id in linked_exp_ids:
            continue
        cs = _expense_amount(e)
        lt = float(e.fuel_liters or 0.0)
        if lt == 0.0 and e.price_per_liter and float(e.price_per_liter) > 0:
            lt = cs / float(e.price_per_liter)
        total_purchased_liters += lt
        total_purchased_cost += cs
        bk = _bucket_key(e.expense_date or e.created_at, resolved_grouping)
        fuel_trend[bk]["liters"] += lt
        fuel_trend[bk]["cost"] += cs
        eff_vid = e.vehicle_id or (trip_vehicle_map.get(e.trip_id) if e.trip_id else None)
        if eff_vid:
            veh_fuel_liters[eff_vid] += lt
            veh_fuel_cost[eff_vid] += cs
        else:
            unallocated_fuel_cost += cs
            unallocated_fuel_liters += lt

    # Vehicle-wise fuel mileage + reconciled GPS vs Trip distance breakdown
    gps_by_veh = gps_metrics["by_vehicle"]
    vehicle_fuel_rows = []
    for vid, v in v_map.items():
        if vehicle_id is not None and vid != vehicle_id:
            continue
        v_comp = [t for t in curr["completed_trips"] if t.vehicle_id == vid]
        v_dist_bd = _compute_trip_distance_breakdown(v_comp)
        trip_dist = v_dist_bd["trip_distance_km"]
        v_planned_dist = v_dist_bd["planned_distance_km"]
        v_actual_odom = v_dist_bd["actual_odometer_km"]
        liters = veh_fuel_liters.get(vid, 0.0)
        cost = veh_fuel_cost.get(vid, 0.0)

        v_gps = gps_by_veh.get(vid)
        v_has_gps = bool(v_gps and v_gps["point_count"] > 0)
        gps_km: Optional[float] = round(v_gps["gps_km"], 2) if (v_gps and v_gps["point_count"] >= 2) else (0.0 if v_has_gps else None)
        v_cov_denom = v_planned_dist if v_planned_dist > 0 else v_actual_odom
        v_dist_cov_pct = (
            round(min(100.0, (gps_km / v_cov_denom) * 100.0), 1)
            if (gps_km is not None and v_cov_denom > 0)
            else (0.0 if v_cov_denom > 0 else None)
        )
        v_gps_quality = _classify_gps_quality(v_has_gps, v_dist_cov_pct)

        vehicle_fuel_rows.append({
            "vehicle_id": vid,
            "registration_number": v.registration_number,
            "purchased_liters": round(liters, 2),
            "fuel_cost": round(cost, 2),
            "trip_distance_km": trip_dist,
            "planned_distance_km": v_planned_dist,
            "actual_odometer_km": v_actual_odom,
            "gps_distance_km": gps_km,
            "gps_tracked_distance_km": gps_km,
            "distance_coverage_pct": v_dist_cov_pct,
            "gps_data_quality": v_gps_quality,
            "signal_gap_km": v_gps["signal_gap_km"] if v_gps else 0.0,
            "signal_gap_count": v_gps["signal_gap_count"] if v_gps else 0,
            "gps_vs_trip_diff_km": round(gps_km - trip_dist, 2) if (gps_km is not None and trip_dist > 0) else None,
            "actual_mileage_kmpl": round(trip_dist / liters, 2) if (trip_dist > 0 and liters > 0) else None,
            "gps_derived_mileage_kmpl": round(gps_km / liters, 2) if (gps_km and liters > 0) else None,
        })

    connected_assets = sum(1 for a in assets if (a.connection_status or "").upper() == ConnectionStatus.CONNECTED.value)
    scoped_vehicle_count = 1 if (vehicle_id is not None and vehicle_id in v_map) else len(v_map)
    telemetry_coverage_pct = (
        round((len(gps_metrics["active_vehicle_ids"]) / scoped_vehicle_count) * 100.0, 1)
        if scoped_vehicle_count > 0
        else None
    )
    summary_dist_bd = _compute_trip_distance_breakdown(curr["completed_trips"])
    summary_gps_km = gps_metrics["total_gps_km"]
    summary_cov_denom = (
        summary_dist_bd["planned_distance_km"]
        if summary_dist_bd["planned_distance_km"] > 0
        else summary_dist_bd["actual_odometer_km"]
    )
    distance_coverage_pct = (
        round(min(100.0, (summary_gps_km / summary_cov_denom) * 100.0), 1)
        if (summary_gps_km is not None and summary_cov_denom > 0)
        else (0.0 if summary_cov_denom > 0 else None)
    )
    gps_data_quality = _classify_gps_quality(gps_metrics["has_gps"], distance_coverage_pct)

    return {
        "period_label": win["label"],
        "grouping": resolved_grouping,
        "summary": {
            "total_purchased_liters": round(total_purchased_liters, 2),
            "total_fuel_cost": round(total_purchased_cost, 2),
            "unallocated_fuel_cost": round(unallocated_fuel_cost, 2),
            "unallocated_fuel_liters": round(unallocated_fuel_liters, 2),
            "unallocated_overhead": round(curr["unallocated_overhead"], 2),
            "avg_mileage_kmpl": round(curr["fuel_efficiency_kmpl"], 2) if curr["fuel_efficiency_kmpl"] is not None else None,
            "fuel_anomaly_count": len(anomalies) + len(theft_logs),
            "fuel_discrepancy_count": discrepancy_count,
            "total_variance_liters": round(total_variance_liters, 2),
            "estimated_financial_exposure": round(sum(float(i.estimated_financial_exposure or 0.0) for i in impacts), 2),
            "gps_available": gps_metrics["has_gps"],
            "gps_distance_km": summary_gps_km,
            "gps_tracked_distance_km": summary_gps_km,
            "trip_distance_km": summary_dist_bd["trip_distance_km"],
            "planned_distance_km": summary_dist_bd["planned_distance_km"],
            "actual_odometer_km": summary_dist_bd["actual_odometer_km"],
            "signal_gap_km": gps_metrics["signal_gap_km"],
            "signal_gap_count": gps_metrics["signal_gap_count"],
            "ignition_moving_hours": gps_metrics["total_moving_hours"],
            "vehicle_idle_hours": gps_metrics["total_idle_hours"],
            "gps_devices_total": len(assets),
            "gps_devices_connected": connected_assets,
            "telemetry_coverage_pct": telemetry_coverage_pct,
            "distance_coverage_pct": distance_coverage_pct,
            "gps_data_quality": gps_data_quality,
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
    curr = _compute_period_slice(ds, win["start_dt"], win["end_dt"], vehicle_id=vehicle_id)

    deviations = list(
        (await db.execute(select(RouteDeviationEvent).where(RouteDeviationEvent.company_id == company_id))).scalars().all()
    )
    devs_by_trip: dict[int, int] = defaultdict(int)
    for rv in deviations:
        devs_by_trip[rv.trip_id] += 1

    trip_exp: dict[int, float] = defaultdict(float)
    non_trip_veh_exp = 0.0
    for e in curr["recognized_exps"]:
        amt = _expense_amount(e)
        if e.trip_id:
            trip_exp[e.trip_id] += amt
        elif e.vehicle_id:
            non_trip_veh_exp += amt
    for m in curr["unlinked_maint"]:
        c_val = float(m.cost or 0.0)
        if m.trip_id:
            trip_exp[m.trip_id] += c_val
        elif m.vehicle_id:
            non_trip_veh_exp += c_val
    for f in curr["unlinked_fuel"]:
        c_val = float(f.total_cost or 0.0)
        if f.trip_id:
            trip_exp[f.trip_id] += c_val
        elif f.vehicle_id:
            non_trip_veh_exp += c_val

    routes: dict[str, dict[str, Any]] = {}
    for t in curr["trips"]:
        raw_orig = t.origin_location or "Unknown"
        raw_dest = t.destination_location or "Unknown"
        orig_city = _normalize_place_name(raw_orig)
        dest_city = _normalize_place_name(raw_dest)
        key = f"{orig_city} -> {dest_city}"
        raw_route = f"{raw_orig} -> {raw_dest}"
        if key not in routes:
            routes[key] = {
                "route": key,
                "origin": orig_city,
                "destination": dest_city,
                "raw_origins": set(),
                "raw_destinations": set(),
                "raw_routes": set(),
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
        r["raw_origins"].add(raw_orig)
        r["raw_destinations"].add(raw_dest)
        r["raw_routes"].add(raw_route)
        if not r["origin_lat"] and t.origin_lat:
            r["origin_lat"] = t.origin_lat
            r["origin_lng"] = t.origin_lng
        if not r["destination_lat"] and t.destination_lat:
            r["destination_lat"] = t.destination_lat
            r["destination_lng"] = t.destination_lng

        r["total_trips"] += 1
        r["deviations"] += devs_by_trip.get(t.id, 0)
        if t.status == TripStatus.DELAYED:
            r["delayed_trips"] += 1
        if t.status == TripStatus.CANCELLED:
            r["cancelled_trips"] += 1
        else:
            r["expense"] += trip_exp.get(t.id, 0.0)
            if t.status == TripStatus.COMPLETED:
                r["completed_trips"] += 1
                r["distance_km"] += _trip_valid_distance(t)
                r["revenue"] += float(t.revenue or 0.0)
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
            "raw_origins": sorted(r["raw_origins"]),
            "raw_destinations": sorted(r["raw_destinations"]),
            "raw_routes": sorted(r["raw_routes"]),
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
            "unallocated_overhead": round(curr["unallocated_overhead"], 2),
            "non_trip_vehicle_expenses": round(non_trip_veh_exp, 2),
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
    grouping: Optional[str] = None,
) -> dict[str, Any]:
    win = resolve_date_window(period=period, start_date=start_date, end_date=end_date, compare_previous=False)
    resolved_grouping = resolve_trend_grouping(grouping, win)
    ds = await _load_company_datasets(db, company_id, vehicle_id=vehicle_id)
    curr = _compute_period_slice(ds, win["start_dt"], win["end_dt"], vehicle_id=vehicle_id)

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
        bk = _bucket_key(m.completed_date or m.scheduled_date or m.created_at, resolved_grouping)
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
        "grouping": resolved_grouping,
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
    vehicle_missing_docs = 0
    vehicle_rows = []
    for v in vehicles:
        fields = [
            ("insurance", v.insurance_expiry),
            ("puc", v.puc_expiry),
            ("fitness", v.fitness_expiry),
            ("permit", v.permit_expiry),
        ]
        v_missing_names = [name.upper() for name, val in fields if not val]
        v_missing = len(v_missing_names)
        v_expired_names = []
        for name, val in fields:
            if val:
                try:
                    if datetime.strptime(str(val)[:10], "%Y-%m-%d").date() < today:
                        v_expired_names.append(name.upper())
                except ValueError:
                    pass
        v_expired = len(v_expired_names)
        missing_cnt += v_missing
        vehicle_missing_docs += v_missing
        is_ok = v_missing == 0 and v_expired == 0
        if is_ok:
            veh_compliant += 1
        status_reason = (
            "All mandatory docs valid"
            if is_ok
            else (
                f"Expired: {', '.join(v_expired_names)}"
                if v_expired > 0
                else f"Missing: {', '.join(v_missing_names)}"
            )
        )
        vehicle_rows.append({
            "vehicle_id": v.id,
            "registration_number": v.registration_number,
            "expired_count": v_expired,
            "missing_count": v_missing,
            "missing_fields": v_missing_names,
            "expired_fields": v_expired_names,
            "status_reason": status_reason,
            "status": "COMPLIANT" if is_ok else ("EXPIRED" if v_expired > 0 else "INCOMPLETE"),
        })

    drv_compliant = 0
    driver_missing_docs = 0
    driver_rows = []
    for d in drivers:
        d_missing = 0 if d.license_valid_until else 1
        d_expired = 1 if (d.license_valid_until and d.license_valid_until < today) else 0
        missing_cnt += d_missing
        driver_missing_docs += d_missing
        kyc_ok = d.verification_status == VerificationStatus.APPROVED
        is_ok = d_missing == 0 and d_expired == 0 and kyc_ok
        if is_ok:
            drv_compliant += 1
        if is_ok:
            drv_status = "COMPLIANT"
            drv_reason = "KYC approved & license valid"
        elif d_expired:
            drv_status = "EXPIRED"
            drv_reason = "License expired"
        elif d_missing > 0:
            drv_status = "INCOMPLETE"
            drv_reason = "License expiry missing"
        else:
            drv_status = "PENDING"
            drv_reason = "KYC verification pending"
        driver_rows.append({
            "driver_id": d.id,
            "name": d.name,
            "verification_status": d.verification_status.value if d.verification_status else "PENDING",
            "license_valid_until": d.license_valid_until.isoformat() if d.license_valid_until else None,
            "missing_count": d_missing,
            "expired_count": d_expired,
            "status_reason": drv_reason,
            "status": drv_status,
        })

    return {
        "summary": {
            "total_documents": len(docs),
            "valid_documents": valid_cnt,
            "expired_documents": expired_cnt,
            "expiring_in_7_days": exp7_cnt,
            "expiring_in_30_days": exp30_cnt,
            "missing_documents": missing_cnt,
            "vehicle_missing_documents": vehicle_missing_docs,
            "driver_missing_documents": driver_missing_docs,
            "pending_verification": pending_verif_cnt,
            "vehicle_compliance_pct": round((veh_compliant / len(vehicles)) * 100.0, 1) if vehicles else None,
            "driver_compliance_pct": round((drv_compliant / len(drivers)) * 100.0, 1) if drivers else None,
            "compliant_vehicles_count": veh_compliant,
            "total_vehicles_count": len(vehicles),
            "compliant_drivers_count": drv_compliant,
            "total_drivers_count": len(drivers),
        },
        "renewal_trends": [{"period": k, "uploads": renewal_trend[k]} for k in sorted(renewal_trend.keys())],
        "vehicle_compliance": vehicle_rows,
        "driver_compliance": driver_rows,
    }
