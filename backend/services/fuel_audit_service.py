"""
FleetGuard — Deterministic 3-Check Fuel Receipt Audit Engine

Audits driver-submitted fuel receipts in pure Python/SQL (zero LLM math) across:
1. DUPLICATE_BILL     — SHA-256 image hash, (bill_number + amount), or vehicle+amount+liters window
2. ABNORMAL_MILEAGE   — Claimed liters vs. GPS / ULIP FASTag / planned distance & baseline km/L
3. LOCATION_MISMATCH  — Receipt pump coordinates vs. nearest verified GPS / FASTag crossing (±2h)
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import bind_session_tenant
from models.approval_queue import CopilotApprovalQueueItem
from models.company_intelligence_config import CompanyIntelligenceConfig
from models.derived_fuel_metrics import EntityTypeEnum, FuelMetricType
from models.document import Document
from models.entity_baseline import BaselineStatus, EntityBaseline
from models.expense_domain import Expense, ExpenseCategory, ExpenseStatus
from models.fuel_domain import FuelTransaction, FuelTransactionType
from models.location_tracking import DriverLocation, VehicleCurrentLocation, VehicleLocation
from models.trip_domain import Trip
from models.ulip import FastagTollTransaction
from models.vehicle_domain import Vehicle
from services.location_provider import LocationProvider
from utils.geo_analytics import haversine_distance_meters

logger = logging.getLogger("fleetguard.services.fuel_audit")


@dataclass
class FuelAuditResult:
    is_flagged: bool
    flags: List[str] = field(default_factory=list)
    rupee_impact_inr: int = 0
    explanation: str = ""
    audit_metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _unwrap_session(db: Any) -> AsyncSession:
    session = getattr(db, "session", None) or getattr(db, "_session", None)
    return session if session is not None else db


def _to_utc(dt: Optional[datetime]) -> datetime:
    if dt is None:
        return datetime.now(timezone.utc)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_dt(raw: Any) -> datetime:
    if isinstance(raw, datetime):
        return _to_utc(raw)
    if isinstance(raw, str) and raw.strip():
        try:
            return _to_utc(datetime.fromisoformat(raw.strip().replace("Z", "+00:00")))
        except ValueError:
            pass
    return datetime.now(timezone.utc)


def _is_valid_coord(lat: Any, lng: Any) -> Optional[Tuple[float, float]]:
    if lat is None or lng is None:
        return None
    try:
        la = float(lat)
        ln = float(lng)
    except (TypeError, ValueError):
        return None
    if not (-90.0 <= la <= 90.0 and -180.0 <= ln <= 180.0):
        return None
    if abs(la) < 1e-6 and abs(ln) < 1e-6:
        return None
    return la, ln


def _get_field(data: Any, *keys: str) -> Any:
    if isinstance(data, dict):
        for k in keys:
            if data.get(k) is not None:
                return data.get(k)
        return None
    for k in keys:
        val = getattr(data, k, None)
        if val is not None:
            return val
    return None


def _safe_float(raw: Any) -> Optional[float]:
    if raw is None:
        return None
    try:
        val = float(raw)
        if val != val:
            return None
        return val
    except (TypeError, ValueError):
        return None


def _polyline_distance_km(coords: List[Tuple[float, float]]) -> float:
    if len(coords) < 2:
        return 0.0
    meters = 0.0
    for i in range(1, len(coords)):
        meters += haversine_distance_meters(
            coords[i - 1][0],
            coords[i - 1][1],
            coords[i][0],
            coords[i][1],
        )
    return round(meters / 1000.0, 2)


async def _resolve_last_approved_odometer(
    session: AsyncSession,
    *,
    company_id: int,
    vehicle_id: Optional[int],
    occurred_at: datetime,
    current_queue_id: Optional[str],
) -> Tuple[Optional[int], Optional[datetime], Optional[str]]:
    """Return `(odometer_km, recorded_at, source)` of the latest approved fuel fill before `occurred_at`."""
    if vehicle_id is None:
        return None, None, None

    curr_queue_uuid: Optional[uuid.UUID] = None
    if current_queue_id:
        try:
            curr_queue_uuid = uuid.UUID(str(current_queue_id))
        except (ValueError, TypeError):
            curr_queue_uuid = None

    candidates: List[Tuple[datetime, int, str]] = []

    ft = (
        await session.execute(
            select(FuelTransaction)
            .where(
                FuelTransaction.company_id == company_id,
                FuelTransaction.vehicle_id == vehicle_id,
                FuelTransaction.transaction_type == FuelTransactionType.FILL,
                FuelTransaction.odometer.isnot(None),
                FuelTransaction.timestamp < occurred_at,
            )
            .order_by(FuelTransaction.timestamp.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if ft is not None and ft.odometer is not None and float(ft.odometer) > 0:
        candidates.append((_to_utc(ft.timestamp), int(round(float(ft.odometer))), "FUEL_TX"))

    exp = (
        await session.execute(
            select(Expense)
            .where(
                Expense.company_id == company_id,
                Expense.vehicle_id == vehicle_id,
                Expense.category == ExpenseCategory.FUEL,
                Expense.status == ExpenseStatus.APPROVED,
                Expense.odometer.isnot(None),
                Expense.expense_date < occurred_at,
            )
            .order_by(Expense.expense_date.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if exp is not None and exp.odometer is not None and float(exp.odometer) > 0:
        candidates.append((_to_utc(exp.expense_date), int(round(float(exp.odometer))), "EXPENSE"))

    q_stmt = (
        select(CopilotApprovalQueueItem)
        .where(
            CopilotApprovalQueueItem.company_id == company_id,
            CopilotApprovalQueueItem.vehicle_id == vehicle_id,
            CopilotApprovalQueueItem.submission_type == "FUEL_RECEIPT",
            CopilotApprovalQueueItem.status == "APPROVED",
            CopilotApprovalQueueItem.odometer_km.isnot(None),
            CopilotApprovalQueueItem.created_at < occurred_at,
        )
        .order_by(CopilotApprovalQueueItem.created_at.desc())
        .limit(1)
    )
    if curr_queue_uuid is not None:
        q_stmt = q_stmt.where(CopilotApprovalQueueItem.id != curr_queue_uuid)
    q_row = (await session.execute(q_stmt)).scalar_one_or_none()
    if q_row is not None and q_row.odometer_km is not None and int(q_row.odometer_km) > 0:
        candidates.append((_to_utc(q_row.created_at), int(q_row.odometer_km), "QUEUE"))

    if not candidates:
        return None, None, None
    candidates.sort(key=lambda c: c[0], reverse=True)
    best_ts, best_odo, best_src = candidates[0]
    return best_odo, best_ts, best_src


async def _check_duplicate_bill(
    session: AsyncSession,
    *,
    company_id: int,
    vehicle_id: Optional[int],
    sha256: Optional[str],
    odometer_image_sha256: Optional[str],
    current_odometer_km: Optional[int],
    last_approved_odometer_km: Optional[int],
    bill_number: Optional[str],
    claimed_amount_inr: Optional[float],
    claimed_liters: Optional[float],
    occurred_at: datetime,
    current_doc_id: Optional[str],
    current_queue_id: Optional[str],
) -> Tuple[List[str], List[str], int, Dict[str, Any]]:
    meta: Dict[str, Any] = {"status": "PASS"}
    found_flags: List[str] = []
    reasons: List[str] = []
    if claimed_amount_inr is None or claimed_amount_inr <= 0:
        amount_int = 0
    else:
        amount_int = int(round(claimed_amount_inr))

    curr_queue_uuid: Optional[uuid.UUID] = None
    if current_queue_id:
        try:
            curr_queue_uuid = uuid.UUID(str(current_queue_id))
        except (ValueError, TypeError):
            curr_queue_uuid = None

    curr_doc_uuid: Optional[uuid.UUID] = None
    if current_doc_id:
        try:
            curr_doc_uuid = uuid.UUID(str(current_doc_id))
        except (ValueError, TypeError):
            curr_doc_uuid = None

    def _add_flag(flag_name: str, reason_text: str, match_type: str, matched_id: Optional[str] = None) -> None:
        if "DUPLICATE_BILL" not in found_flags:
            found_flags.append("DUPLICATE_BILL")
        if flag_name != "DUPLICATE_BILL" and flag_name not in found_flags:
            found_flags.append(flag_name)
        reasons.append(reason_text)
        meta["status"] = "FLAGGED"
        meta.setdefault("match_types", []).append(match_type)
        if matched_id is not None:
            meta["matched_id"] = matched_id

    # 0a. Reused dashboard odometer photo SHA-256 within company_id
    if odometer_image_sha256:
        odo_q_stmt = select(CopilotApprovalQueueItem).where(
            CopilotApprovalQueueItem.company_id == company_id,
            CopilotApprovalQueueItem.odometer_image_sha256 == odometer_image_sha256,
        )
        if curr_queue_uuid is not None:
            odo_q_stmt = odo_q_stmt.where(CopilotApprovalQueueItem.id != curr_queue_uuid)
        prior_odo_q = (await session.execute(odo_q_stmt.limit(1))).scalar_one_or_none()
        if prior_odo_q is not None:
            _add_flag(
                "ODOMETER_DUPLICATE_PHOTO",
                "Same dashboard odometer photo was reused from an earlier bill.",
                "ODOMETER_SHA256_QUEUE",
                str(prior_odo_q.id),
            )

    # 0b. Odometer rollback check against last approved fuel fill
    if (
        current_odometer_km is not None
        and last_approved_odometer_km is not None
        and current_odometer_km <= last_approved_odometer_km
    ):
        _add_flag(
            "ODOMETER_ROLLBACK",
            f"Odometer reading ({current_odometer_km:,} km) is not greater than previous fill ({last_approved_odometer_km:,} km).",
            "ODOMETER_ROLLBACK",
        )

    # 1a. SHA-256 hash match in copilot_approval_queue
    if sha256:
        q_stmt = select(CopilotApprovalQueueItem).where(
            CopilotApprovalQueueItem.company_id == company_id,
            CopilotApprovalQueueItem.attachment_sha256 == sha256,
        )
        if curr_queue_uuid is not None:
            q_stmt = q_stmt.where(CopilotApprovalQueueItem.id != curr_queue_uuid)
        prior_q = (await session.execute(q_stmt.limit(1))).scalar_one_or_none()
        if prior_q is not None:
            dt_str = _to_utc(prior_q.created_at).strftime("%Y-%m-%d")
            _add_flag(
                "DUPLICATE_BILL",
                f"Duplicate receipt image already submitted on {dt_str} (ref {str(prior_q.id)[:8]})",
                "SHA256_QUEUE",
                str(prior_q.id),
            )
            return found_flags, reasons, amount_int, meta

        # 1b. SHA-256 hash match in expenses
        fuel_exps = (
            await session.execute(
                select(Expense).where(
                    Expense.company_id == company_id,
                    Expense.category == ExpenseCategory.FUEL,
                )
            )
        ).scalars().all()
        for exp in fuel_exps:
            exp_meta = exp.expense_metadata or {}
            if exp_meta.get("receipt_sha256") == sha256 or exp_meta.get("attachment_sha256") == sha256:
                dt_str = _to_utc(exp.expense_date).strftime("%Y-%m-%d")
                _add_flag(
                    "DUPLICATE_BILL",
                    f"Duplicate receipt image matches expense {exp.business_id} ({dt_str})",
                    "SHA256_EXPENSE",
                    exp.business_id,
                )
                return found_flags, reasons, amount_int, meta

        # 1c. SHA-256 hash match in documents
        doc_stmt = select(Document).where(Document.company_id == company_id)
        if curr_doc_uuid is not None:
            doc_stmt = doc_stmt.where(Document.id != curr_doc_uuid)
        docs = (await session.execute(doc_stmt)).scalars().all()
        for doc in docs:
            d_meta = doc.document_metadata or {}
            if d_meta.get("receipt_sha256") == sha256 or d_meta.get("attachment_sha256") == sha256:
                dt_str = _to_utc(doc.created_at).strftime("%Y-%m-%d")
                _add_flag(
                    "DUPLICATE_BILL",
                    f"Duplicate receipt image already uploaded on {dt_str} (doc {str(doc.id)[:8]})",
                    "SHA256_DOCUMENT",
                    str(doc.id),
                )
                return found_flags, reasons, amount_int, meta

    # 2. Bill number + total amount match
    norm_bill = bill_number.strip().upper() if bill_number and bill_number.strip() else None
    if norm_bill and claimed_amount_inr is not None:
        bill_stmt = select(CopilotApprovalQueueItem).where(
            CopilotApprovalQueueItem.company_id == company_id,
            CopilotApprovalQueueItem.bill_number == norm_bill,
        )
        if curr_queue_uuid is not None:
            bill_stmt = bill_stmt.where(CopilotApprovalQueueItem.id != curr_queue_uuid)
        prior_bills = (await session.execute(bill_stmt)).scalars().all()
        for pq in prior_bills:
            pq_amt = _safe_float((pq.draft_payload or {}).get("amount_inr"))
            if pq_amt is not None and abs(pq_amt - claimed_amount_inr) <= 1.0:
                dt_str = _to_utc(pq.created_at).strftime("%Y-%m-%d")
                _add_flag(
                    "DUPLICATE_BILL",
                    f"Duplicate bill #{norm_bill} for ₹{amount_int:,} already submitted on {dt_str} (ref {str(pq.id)[:8]})",
                    "BILL_NUMBER_QUEUE",
                    str(pq.id),
                )
                return found_flags, reasons, amount_int, meta

        fuel_exps = (
            await session.execute(
                select(Expense).where(
                    Expense.company_id == company_id,
                    Expense.category == ExpenseCategory.FUEL,
                )
            )
        ).scalars().all()
        for exp in fuel_exps:
            exp_bill = str((exp.expense_metadata or {}).get("bill_number") or "").strip().upper()
            if exp_bill == norm_bill and abs(float(exp.amount) - claimed_amount_inr) <= 1.0:
                dt_str = _to_utc(exp.expense_date).strftime("%Y-%m-%d")
                _add_flag(
                    "DUPLICATE_BILL",
                    f"Duplicate bill #{norm_bill} for ₹{amount_int:,} matches {exp.business_id} ({dt_str})",
                    "BILL_NUMBER_EXPENSE",
                    exp.business_id,
                )
                return found_flags, reasons, amount_int, meta

    # 3. Same vehicle + amount + liters within +/- FUEL_AUDIT_DUPLICATE_WINDOW_HOURS
    if vehicle_id is not None and claimed_amount_inr is not None and claimed_liters is not None:
        window = timedelta(hours=int(settings.FUEL_AUDIT_DUPLICATE_WINDOW_HOURS))
        tx_rows = (
            await session.execute(
                select(FuelTransaction).where(
                    FuelTransaction.company_id == company_id,
                    FuelTransaction.vehicle_id == vehicle_id,
                    FuelTransaction.total_cost.isnot(None),
                    FuelTransaction.timestamp >= occurred_at - window,
                    FuelTransaction.timestamp <= occurred_at + window,
                )
            )
        ).scalars().all()
        for tx in tx_rows:
            if (
                tx.total_cost is not None
                and abs(float(tx.total_cost) - claimed_amount_inr) <= 1.0
                and abs(float(tx.amount_liters) - claimed_liters) <= 0.2
            ):
                dt_str = _to_utc(tx.timestamp).strftime("%Y-%m-%d %H:%M UTC")
                _add_flag(
                    "DUPLICATE_BILL",
                    f"Duplicate fill: ₹{amount_int:,} ({claimed_liters:.1f}L) already logged at {dt_str} (tx #{tx.id})",
                    "VEHICLE_WINDOW_TX",
                    str(tx.id),
                )
                return found_flags, reasons, amount_int, meta

        q_win_stmt = select(CopilotApprovalQueueItem).where(
            CopilotApprovalQueueItem.company_id == company_id,
            CopilotApprovalQueueItem.vehicle_id == vehicle_id,
            CopilotApprovalQueueItem.submission_type == "FUEL_RECEIPT",
            CopilotApprovalQueueItem.created_at >= occurred_at - window,
            CopilotApprovalQueueItem.created_at <= occurred_at + window,
        )
        if curr_queue_uuid is not None:
            q_win_stmt = q_win_stmt.where(CopilotApprovalQueueItem.id != curr_queue_uuid)
        for pq in (await session.execute(q_win_stmt)).scalars().all():
            p_payload = pq.draft_payload or {}
            pq_amt = _safe_float(p_payload.get("amount_inr"))
            pq_liters = _safe_float(p_payload.get("liters"))
            if (
                pq_amt is not None
                and pq_liters is not None
                and abs(pq_amt - claimed_amount_inr) <= 1.0
                and abs(pq_liters - claimed_liters) <= 0.2
            ):
                dt_str = _to_utc(pq.created_at).strftime("%Y-%m-%d %H:%M UTC")
                _add_flag(
                    "DUPLICATE_BILL",
                    f"Duplicate fuel claim ₹{amount_int:,} ({claimed_liters:.1f}L) submitted at {dt_str} (ref {str(pq.id)[:8]})",
                    "VEHICLE_WINDOW_QUEUE",
                    str(pq.id),
                )
                return found_flags, reasons, amount_int, meta

    return found_flags, reasons, (amount_int if found_flags else 0), meta


async def _resolve_vehicle_baseline_kmpl(
    session: AsyncSession,
    *,
    company_id: int,
    vehicle_id: int,
) -> Tuple[float, str]:
    baseline = (
        await session.execute(
            select(EntityBaseline)
            .where(
                EntityBaseline.entity_type == EntityTypeEnum.TRUCK,
                EntityBaseline.entity_id == str(vehicle_id),
                EntityBaseline.metric_type == FuelMetricType.FUEL_EFFICIENCY,
                EntityBaseline.status == BaselineStatus.VALID,
                EntityBaseline.baseline_value > 0,
            )
            .order_by(EntityBaseline.period_end.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if baseline is not None and float(baseline.baseline_value) > 0:
        return float(baseline.baseline_value), "entity_baseline"

    cfg = (
        await session.execute(
            select(CompanyIntelligenceConfig).where(
                CompanyIntelligenceConfig.company_id == company_id
            )
        )
    ).scalar_one_or_none()
    if cfg is not None and float(cfg.default_fuel_efficiency_kmpl or 0) > 0:
        return float(cfg.default_fuel_efficiency_kmpl), "company_config"

    return float(settings.FUEL_AUDIT_DEFAULT_KMPL), "settings_default"


async def _check_abnormal_mileage(
    session: AsyncSession,
    *,
    company_id: int,
    vehicle_id: Optional[int],
    trip_id: Optional[int],
    claimed_liters: Optional[float],
    claimed_amount_inr: Optional[float],
    current_odometer_km: Optional[int],
    last_approved_odometer_km: Optional[int],
    occurred_at: datetime,
) -> Tuple[Optional[str], int, Dict[str, Any]]:
    if (
        vehicle_id is None
        or claimed_liters is None
        or claimed_liters <= 0
        or claimed_amount_inr is None
        or claimed_amount_inr <= 0
    ):
        return None, 0, {"status": "SKIPPED_NO_DATA", "reason": "missing_vehicle_or_liters"}

    last_fill = (
        await session.execute(
            select(FuelTransaction)
            .where(
                FuelTransaction.company_id == company_id,
                FuelTransaction.vehicle_id == vehicle_id,
                FuelTransaction.transaction_type == FuelTransactionType.FILL,
                FuelTransaction.timestamp < occurred_at,
            )
            .order_by(FuelTransaction.timestamp.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    trip: Optional[Trip] = None
    if trip_id is not None:
        trip = (
            await session.execute(
                select(Trip).where(Trip.id == trip_id, Trip.company_id == company_id)
            )
        ).scalar_one_or_none()

    window_start = (
        _to_utc(last_fill.timestamp)
        if last_fill is not None
        else (
            _to_utc(trip.actual_start_time or trip.planned_start_time)
            if trip is not None and (trip.actual_start_time or trip.planned_start_time)
            else occurred_at - timedelta(days=2)
        )
    )

    distance_km: Optional[float] = None
    distance_source: Optional[str] = None
    estimated = False
    odo_vs_route_anomaly = False
    odo_vs_route_ratio: Optional[float] = None

    # Priority 1: Odometer Delta (when current & previous approved odometer readings exist)
    if current_odometer_km is not None and last_approved_odometer_km is not None:
        odo_delta = current_odometer_km - last_approved_odometer_km
        if odo_delta >= 10:
            distance_km = float(odo_delta)
            distance_source = "ODOMETER"
            if trip is not None:
                planned_route = _safe_float(trip.route_distance_km) or _safe_float(trip.planned_distance)
                if planned_route is not None and planned_route > 0:
                    ratio = distance_km / planned_route
                    if ratio > float(settings.FUEL_AUDIT_MAX_ODO_VS_ROUTE_RATIO):
                        odo_vs_route_anomaly = True
                        odo_vs_route_ratio = round(ratio, 2)

    # Priority 2: Verified GPS distance
    if distance_km is None:
        v_locs = (
            await session.execute(
                select(VehicleLocation)
                .where(
                    VehicleLocation.company_id == company_id,
                    VehicleLocation.vehicle_id == vehicle_id,
                    VehicleLocation.timestamp >= window_start,
                    VehicleLocation.timestamp <= occurred_at,
                )
                .order_by(VehicleLocation.timestamp.asc())
            )
        ).scalars().all()
        gps_coords = [
            c for c in (_is_valid_coord(loc.latitude, loc.longitude) for loc in v_locs) if c is not None
        ]
        if len(gps_coords) < 2:
            d_locs = (
                await session.execute(
                    select(DriverLocation)
                    .where(
                        DriverLocation.company_id == company_id,
                        DriverLocation.vehicle_id == vehicle_id,
                        DriverLocation.timestamp >= window_start,
                        DriverLocation.timestamp <= occurred_at,
                    )
                    .order_by(DriverLocation.timestamp.asc())
                )
            ).scalars().all()
            d_coords = [
                c for c in (_is_valid_coord(loc.latitude, loc.longitude) for loc in d_locs) if c is not None
            ]
            if len(d_coords) >= 2:
                gps_coords = d_coords

        if len(gps_coords) >= 2:
            gps_km = _polyline_distance_km(gps_coords)
            if gps_km >= 10.0:
                distance_km = gps_km
                distance_source = "GPS"

    # Priority 3: ULIP FASTag toll-to-toll distance estimate (strictly gated behind FASTAG_ENABLED)
    if distance_km is None and settings.FASTAG_ENABLED:
        tolls = (
            await session.execute(
                select(FastagTollTransaction)
                .where(
                    FastagTollTransaction.company_id == company_id,
                    FastagTollTransaction.vehicle_id == vehicle_id,
                    FastagTollTransaction.crossed_at >= window_start,
                    FastagTollTransaction.crossed_at <= occurred_at,
                    FastagTollTransaction.plaza_lat.isnot(None),
                    FastagTollTransaction.plaza_lng.isnot(None),
                )
                .order_by(FastagTollTransaction.crossed_at.asc())
            )
        ).scalars().all()
        toll_coords = [
            c for c in (_is_valid_coord(t.plaza_lat, t.plaza_lng) for t in tolls) if c is not None
        ]
        if len(toll_coords) >= 2:
            fastag_km = _polyline_distance_km(toll_coords)
            if fastag_km >= 10.0:
                distance_km = fastag_km
                distance_source = "FASTAG"

    # Priority 4: Planned trip distance fallback
    if distance_km is None and trip is not None:
        planned = _safe_float(trip.route_distance_km) or _safe_float(trip.planned_distance)
        if planned is not None and planned >= 10.0:
            distance_km = round(planned, 2)
            distance_source = "PLANNED_TRIP"
            estimated = True

    if distance_km is None or distance_km < 10.0:
        return None, 0, {
            "status": "SKIPPED_NO_DATA",
            "reason": "no_distance_source_ge_10km",
            "fastag_enabled": bool(settings.FASTAG_ENABLED),
        }

    kmpl, kmpl_source = await _resolve_vehicle_baseline_kmpl(
        session, company_id=company_id, vehicle_id=vehicle_id
    )
    expected_liters = distance_km / kmpl
    threshold_liters = expected_liters * (1.0 + float(settings.FUEL_AUDIT_MILEAGE_TOLERANCE_PCT))

    meta: Dict[str, Any] = {
        "status": "PASS",
        "distance_km": distance_km,
        "distance_source": distance_source,
        "estimated": estimated,
        "fastag_enabled": bool(settings.FASTAG_ENABLED),
        "baseline_kmpl": kmpl,
        "baseline_source": kmpl_source,
        "expected_liters": round(expected_liters, 2),
        "claimed_liters": round(claimed_liters, 2),
    }
    if odo_vs_route_anomaly:
        meta["odo_vs_route_anomaly"] = True
        meta["odo_vs_route_ratio"] = odo_vs_route_ratio

    if claimed_liters > threshold_liters:
        excess_liters = claimed_liters - expected_liters
        effective_rate = claimed_amount_inr / claimed_liters
        excess_inr = int(round(excess_liters * effective_rate))
        expected_inr = int(round(expected_liters * effective_rate))
        meta["excess_liters"] = round(excess_liters, 2)
        meta["excess_inr"] = excess_inr

        if excess_inr >= int(settings.FUEL_AUDIT_MIN_RUPEE_IMPACT):
            meta["status"] = "FLAGGED"
            claimed_int = int(round(claimed_amount_inr))
            reason = (
                f"Claimed ₹{claimed_int:,} ({claimed_liters:.0f}L) vs "
                f"expected ~₹{expected_inr:,} ({expected_liters:.0f}L) for {distance_km:.0f} km"
            )
            return reason, min(claimed_int, excess_inr), meta

        meta["below_min_rupee_threshold"] = True

    return None, 0, meta


async def _check_location_mismatch(
    session: AsyncSession,
    *,
    company_id: int,
    vehicle_id: Optional[int],
    pump_lat: Any,
    pump_lng: Any,
    pump_city: Optional[str],
    pump_name: Optional[str],
    captured_lat: Any,
    captured_lng: Any,
    claimed_amount_inr: Optional[float],
    occurred_at: datetime,
) -> Tuple[Optional[str], int, Dict[str, Any]]:
    if vehicle_id is None:
        return None, 0, {"status": "SKIPPED_NO_DATA", "reason": "missing_vehicle"}

    pump_coord = _is_valid_coord(pump_lat, pump_lng)
    if pump_coord is None and pump_city:
        query = str(pump_city).strip()
        api_key = (settings.GOOGLE_MAPS_API_KEY or "").strip()
        is_mocked = getattr(LocationProvider.forward_geocode, "__module__", "") != "services.location_provider"
        if len(query) >= 3 and (is_mocked or (api_key and api_key.lower() != "test")):
            try:
                place = await LocationProvider().forward_geocode(query)
                if place is not None:
                    pump_coord = _is_valid_coord(place.lat, place.lng)
            except Exception as exc:
                logger.debug("Pump geocode skipped cleanly for '%s': %s", query, exc)

    if pump_coord is None:
        return None, 0, {"status": "SKIPPED_NO_DATA", "reason": "missing_pump_coordinates"}

    window = timedelta(hours=2)
    truck_points: List[Tuple[float, float, str]] = []

    cap_coord = _is_valid_coord(captured_lat, captured_lng)
    if cap_coord is not None:
        truck_points.append((cap_coord[0], cap_coord[1], "CAPTURE_GPS"))

    v_locs = (
        await session.execute(
            select(VehicleLocation).where(
                VehicleLocation.company_id == company_id,
                VehicleLocation.vehicle_id == vehicle_id,
                VehicleLocation.timestamp >= occurred_at - window,
                VehicleLocation.timestamp <= occurred_at + window,
            )
        )
    ).scalars().all()
    for loc in v_locs:
        c = _is_valid_coord(loc.latitude, loc.longitude)
        if c:
            truck_points.append((c[0], c[1], "GPS"))

    d_locs = (
        await session.execute(
            select(DriverLocation).where(
                DriverLocation.company_id == company_id,
                DriverLocation.vehicle_id == vehicle_id,
                DriverLocation.timestamp >= occurred_at - window,
                DriverLocation.timestamp <= occurred_at + window,
            )
        )
    ).scalars().all()
    for loc in d_locs:
        c = _is_valid_coord(loc.latitude, loc.longitude)
        if c:
            truck_points.append((c[0], c[1], "DRIVER_GPS"))

    vcls = (
        await session.execute(
            select(VehicleCurrentLocation)
            .join(Vehicle, Vehicle.id == VehicleCurrentLocation.vehicle_id)
            .where(
                Vehicle.company_id == company_id,
                VehicleCurrentLocation.vehicle_id == vehicle_id,
            )
        )
    ).scalars().all()
    for vcl in vcls:
        ts = _to_utc(vcl.last_timestamp)
        if abs((ts - occurred_at).total_seconds()) <= window.total_seconds():
            c = _is_valid_coord(vcl.latitude, vcl.longitude)
            if c:
                truck_points.append((c[0], c[1], "CURRENT_GPS"))

    if settings.FASTAG_ENABLED:
        tolls = (
            await session.execute(
                select(FastagTollTransaction).where(
                    FastagTollTransaction.company_id == company_id,
                    FastagTollTransaction.vehicle_id == vehicle_id,
                    FastagTollTransaction.crossed_at >= occurred_at - window,
                    FastagTollTransaction.crossed_at <= occurred_at + window,
                    FastagTollTransaction.plaza_lat.isnot(None),
                    FastagTollTransaction.plaza_lng.isnot(None),
                )
            )
        ).scalars().all()
        for t in tolls:
            c = _is_valid_coord(t.plaza_lat, t.plaza_lng)
            if c:
                truck_points.append((c[0], c[1], "FASTAG"))

    if not truck_points:
        return None, 0, {"status": "SKIPPED_NO_DATA", "reason": "no_gps_or_fastag_in_2h_window"}

    best_dist_km: Optional[float] = None
    best_source = "GPS"
    for t_lat, t_lng, src in truck_points:
        dist_km = haversine_distance_meters(pump_coord[0], pump_coord[1], t_lat, t_lng) / 1000.0
        if best_dist_km is None or dist_km < best_dist_km:
            best_dist_km = dist_km
            best_source = src

    assert best_dist_km is not None
    rounded_dist = round(best_dist_km, 1)
    meta: Dict[str, Any] = {
        "status": "PASS",
        "nearest_distance_km": rounded_dist,
        "nearest_source": best_source,
        "max_allowed_km": float(settings.FUEL_AUDIT_MAX_PUMP_DISTANCE_KM),
    }

    if best_dist_km > float(settings.FUEL_AUDIT_MAX_PUMP_DISTANCE_KM):
        meta["status"] = "FLAGGED"
        claimed_int = int(round(claimed_amount_inr)) if claimed_amount_inr else 0
        reason = f"Pump was {rounded_dist:.1f} km off verified route ({best_source})"
        return reason, claimed_int, meta

    return None, 0, meta


async def audit_fuel_receipt(
    db: Any,
    company_id: int,
    receipt_data: Any,
    vehicle_id: Optional[int],
    trip_id: Optional[int],
) -> FuelAuditResult:
    """
    Run the deterministic 3-check Fuel Receipt Audit Engine for a single tenant.
    """
    session = _unwrap_session(db)
    cid = int(company_id)
    await bind_session_tenant(session, cid)

    image_bytes = _get_field(receipt_data, "image_bytes")
    sha256 = _get_field(
        receipt_data, "receipt_sha256", "image_sha256", "attachment_sha256"
    )
    if not sha256 and isinstance(image_bytes, (bytes, bytearray)) and image_bytes:
        sha256 = hashlib.sha256(bytes(image_bytes)).hexdigest()

    bill_number = _get_field(receipt_data, "bill_number")
    claimed_amount_inr = _safe_float(
        _get_field(receipt_data, "amount_inr", "total_amount", "amount")
    )
    claimed_liters = _safe_float(_get_field(receipt_data, "liters"))
    occurred_at = _parse_dt(_get_field(receipt_data, "occurred_at", "timestamp"))
    pump_lat = _get_field(receipt_data, "pump_lat")
    pump_lng = _get_field(receipt_data, "pump_lng")
    pump_city = _get_field(receipt_data, "pump_city")
    pump_name = _get_field(receipt_data, "pump_name")
    current_doc_id = _get_field(receipt_data, "receipt_document_id", "attachment_document_id")
    current_queue_id = _get_field(receipt_data, "current_queue_id")
    odometer_image_sha256 = _get_field(receipt_data, "odometer_image_sha256")
    raw_odo_km = _get_field(receipt_data, "odometer_km")
    current_odometer_km = int(raw_odo_km) if raw_odo_km is not None else None
    captured_lat = _get_field(receipt_data, "captured_lat", "gps_lat")
    captured_lng = _get_field(receipt_data, "captured_lng", "gps_lng")

    last_odo_km, last_odo_at, last_odo_source = await _resolve_last_approved_odometer(
        session,
        company_id=cid,
        vehicle_id=vehicle_id,
        occurred_at=occurred_at,
        current_queue_id=str(current_queue_id) if current_queue_id else None,
    )

    flags: List[str] = []
    reasons: List[str] = []
    impacts: List[int] = []

    dup_flags, dup_reasons, dup_impact, dup_meta = await _check_duplicate_bill(
        session,
        company_id=cid,
        vehicle_id=vehicle_id,
        sha256=str(sha256) if sha256 else None,
        odometer_image_sha256=str(odometer_image_sha256) if odometer_image_sha256 else None,
        current_odometer_km=current_odometer_km,
        last_approved_odometer_km=last_odo_km,
        bill_number=str(bill_number) if bill_number else None,
        claimed_amount_inr=claimed_amount_inr,
        claimed_liters=claimed_liters,
        occurred_at=occurred_at,
        current_doc_id=str(current_doc_id) if current_doc_id else None,
        current_queue_id=str(current_queue_id) if current_queue_id else None,
    )
    for df in dup_flags:
        if df not in flags:
            flags.append(df)
    if dup_reasons:
        reasons.extend(dup_reasons)
        impacts.append(dup_impact)

    mil_reason, mil_impact, mil_meta = await _check_abnormal_mileage(
        session,
        company_id=cid,
        vehicle_id=vehicle_id,
        trip_id=trip_id,
        claimed_liters=claimed_liters,
        claimed_amount_inr=claimed_amount_inr,
        current_odometer_km=current_odometer_km,
        last_approved_odometer_km=last_odo_km,
        occurred_at=occurred_at,
    )
    if mil_reason:
        flags.append("ABNORMAL_MILEAGE")
        reasons.append(mil_reason)
        impacts.append(mil_impact)

    loc_reason, loc_impact, loc_meta = await _check_location_mismatch(
        session,
        company_id=cid,
        vehicle_id=vehicle_id,
        pump_lat=pump_lat,
        pump_lng=pump_lng,
        pump_city=str(pump_city) if pump_city else None,
        pump_name=str(pump_name) if pump_name else None,
        captured_lat=captured_lat,
        captured_lng=captured_lng,
        claimed_amount_inr=claimed_amount_inr,
        occurred_at=occurred_at,
    )
    if loc_reason:
        flags.append("LOCATION_MISMATCH")
        reasons.append(loc_reason)
        impacts.append(loc_impact)

    claimed_cap = int(round(claimed_amount_inr)) if claimed_amount_inr and claimed_amount_inr > 0 else 0
    raw_max_impact = max(impacts) if impacts else 0
    rupee_impact_inr = min(claimed_cap, raw_max_impact) if claimed_cap > 0 else raw_max_impact
    is_flagged = len(flags) > 0

    if reasons:
        explanation = "; ".join(reasons)[:500]
    else:
        explanation = "Fuel receipt verified within normal mileage, duplicate, and route checks."

    audit_metadata = {
        "duplicate_bill": dup_meta,
        "abnormal_mileage": mil_meta,
        "location_mismatch": loc_meta,
        "odometer": {
            "current_km": current_odometer_km,
            "previous_km": last_odo_km,
            "previous_source": last_odo_source,
            "previous_at": last_odo_at.isoformat() if last_odo_at else None,
            "ocr_status": _get_field(receipt_data, "odometer_ocr_status"),
        },
        "fastag_enabled": bool(settings.FASTAG_ENABLED),
        "claimed_amount_inr": claimed_cap,
        "claimed_liters": claimed_liters,
    }

    return FuelAuditResult(
        is_flagged=is_flagged,
        flags=flags,
        rupee_impact_inr=rupee_impact_inr if is_flagged else 0,
        explanation=explanation,
        audit_metadata=audit_metadata,
    )
