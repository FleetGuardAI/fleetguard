"""
FleetGuard — GPS Dropout, Prolonged Stagnant Halt & Dark Truck Detection Service

Evaluates active trips across four deterministic priority-ordered conditions:
  A. SILENT_WITH_TOLL : GPS silent >= threshold while a ULIP FASTag toll crossed
  B. LOCATION_JUMP    : FASTag toll crossing > 25 km from nearest GPS ping (±2h)
  C. STAGNANT_HALT    : Phone still pinging (<= 60m), truck moved <= 200 m over
                        4h day / 8h IST overnight (23:00–05:00 IST), no FASTag toll
  D. DARK_TRUCK       : No valid GPS ping & no FASTag toll for 5h day / 9h IST overnight
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from config import settings
from database import bind_session_tenant
from models.approval_queue import CopilotApprovalQueueItem
from models.geocode_cache import GeocodeCache
from models.location_tracking import DriverLocation, VehicleCurrentLocation, VehicleLocation
from models.operational_memory import FindingResolution
from models.trip_domain import Trip, TripStatus
from models.ulip import FastagTollTransaction
from models.vehicle_domain import Vehicle
from services.operational_memory_service import evaluate_resolution_state, fetch_resolutions_by_keys
from utils.geo_analytics import haversine_distance_meters

logger = logging.getLogger("fleetguard.services.gps_dropout")

IST_TZ = timezone(timedelta(hours=5, minutes=30))

TriggerReason = Literal[
    "SILENT_WITH_TOLL",
    "LOCATION_JUMP",
    "STAGNANT_HALT",
    "DARK_TRUCK",
    "SILENT_NO_PING",
]

_ACTIVE_TRIP_STATUSES = (
    TripStatus.IN_PROGRESS,
    TripStatus.DELAYED,
    TripStatus.PAUSED,
    TripStatus.ON_HOLD,
)


@dataclass(frozen=True)
class _GpsPing:
    ts: datetime
    lat: float
    lng: float
    source: str


@dataclass
class GpsDropoutEvaluation:
    is_flagged: bool
    trip_id: int
    trigger_reason: Optional[TriggerReason] = None
    card_id: Optional[str] = None
    card_type: str = "GPS_DROPOUT"
    title: str = ""
    explanation: str = ""
    status_pill: Literal["GPS Offline", "Stopped", "On Time"] = "On Time"
    driver_phone: Optional[str] = None
    audit_metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _unwrap_session(db: Any) -> AsyncSession:
    session = getattr(db, "session", None) or getattr(db, "_session", None)
    return session if session is not None else db


def _to_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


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


def _window_overlaps_ist_night(start_utc: datetime, end_utc: datetime) -> bool:
    """Return True if `[start_utc, end_utc]` overlaps any 23:00–05:00 IST interval."""
    start_ist = _to_utc(start_utc).astimezone(IST_TZ)  # type: ignore[union-attr]
    end_ist = _to_utc(end_utc).astimezone(IST_TZ)  # type: ignore[union-attr]
    if end_ist <= start_ist:
        return False

    cur_date = start_ist.date() - timedelta(days=1)
    end_date = end_ist.date()
    while cur_date <= end_date:
        night_start = datetime(
            cur_date.year, cur_date.month, cur_date.day, 23, 0, tzinfo=IST_TZ
        )
        night_end = night_start + timedelta(hours=6)  # 05:00 IST next day
        if max(start_ist, night_start) < min(end_ist, night_end):
            return True
        cur_date += timedelta(days=1)
    return False


def _format_duration(minutes: float) -> str:
    mins = max(1, int(round(minutes)))
    hours, rem = divmod(mins, 60)
    if hours > 0 and rem > 0:
        return f"{hours}h {rem}m"
    if hours > 0:
        return f"{hours}h"
    return f"{mins}m"


async def _resolve_area_label(
    session: AsyncSession,
    lat: float,
    lng: float,
) -> str:
    lat_grid = round(lat, 3)
    lng_grid = round(lng, 3)
    cached = (
        await session.execute(
            select(GeocodeCache).where(
                GeocodeCache.lat_grid == lat_grid,
                GeocodeCache.lng_grid == lng_grid,
            )
        )
    ).scalar_one_or_none()
    if cached is not None:
        if cached.city:
            return cached.city
        if cached.formatted_address:
            return cached.formatted_address[:80]
    return f"{lat:.4f}, {lng:.4f}"


async def _fetch_valid_trip_pings(
    session: AsyncSession,
    *,
    company_id: int,
    trip: Trip,
    since_utc: datetime,
    now_utc: datetime,
) -> List[_GpsPing]:
    pings: List[_GpsPing] = []
    upper = now_utc + timedelta(minutes=2)

    if trip.vehicle_id is not None:
        v_locs = (
            await session.execute(
                select(VehicleLocation)
                .where(
                    VehicleLocation.company_id == company_id,
                    VehicleLocation.vehicle_id == trip.vehicle_id,
                    VehicleLocation.timestamp >= since_utc,
                    VehicleLocation.timestamp <= upper,
                )
                .order_by(VehicleLocation.timestamp.asc())
            )
        ).scalars().all()
        for loc in v_locs:
            c = _is_valid_coord(loc.latitude, loc.longitude)
            ts = _to_utc(loc.timestamp)
            if c and ts:
                pings.append(_GpsPing(ts=ts, lat=c[0], lng=c[1], source="VEHICLE_GPS"))

        vcls = (
            await session.execute(
                select(VehicleCurrentLocation)
                .join(Vehicle, Vehicle.id == VehicleCurrentLocation.vehicle_id)
                .where(
                    Vehicle.company_id == company_id,
                    VehicleCurrentLocation.vehicle_id == trip.vehicle_id,
                )
            )
        ).scalars().all()
        for vcl in vcls:
            c = _is_valid_coord(vcl.latitude, vcl.longitude)
            ts = _to_utc(vcl.last_timestamp)
            if c and ts and since_utc <= ts <= upper:
                pings.append(_GpsPing(ts=ts, lat=c[0], lng=c[1], source="CURRENT_GPS"))

    if trip.driver_id is not None or trip.vehicle_id is not None:
        d_stmt = select(DriverLocation).where(
            DriverLocation.company_id == company_id,
            DriverLocation.timestamp >= since_utc,
            DriverLocation.timestamp <= upper,
        )
        if trip.vehicle_id is not None and trip.driver_id is not None:
            from sqlalchemy import or_

            d_stmt = d_stmt.where(
                or_(
                    DriverLocation.vehicle_id == trip.vehicle_id,
                    DriverLocation.driver_id == trip.driver_id,
                )
            )
        elif trip.driver_id is not None:
            d_stmt = d_stmt.where(DriverLocation.driver_id == trip.driver_id)
        else:
            d_stmt = d_stmt.where(DriverLocation.vehicle_id == trip.vehicle_id)

        d_locs = (
            await session.execute(d_stmt.order_by(DriverLocation.timestamp.asc()))
        ).scalars().all()
        for loc in d_locs:
            c = _is_valid_coord(loc.latitude, loc.longitude)
            ts = _to_utc(loc.timestamp)
            if c and ts:
                pings.append(_GpsPing(ts=ts, lat=c[0], lng=c[1], source="DRIVER_GPS"))

    pings.sort(key=lambda p: p.ts)
    # Deduplicate identical timestamp + coordinate entries
    deduped: List[_GpsPing] = []
    for p in pings:
        if (
            deduped
            and deduped[-1].ts == p.ts
            and abs(deduped[-1].lat - p.lat) < 1e-6
            and abs(deduped[-1].lng - p.lng) < 1e-6
        ):
            continue
        deduped.append(p)
    return deduped


async def _fetch_trip_tolls(
    session: AsyncSession,
    *,
    company_id: int,
    trip: Trip,
    since_utc: datetime,
    now_utc: datetime,
) -> List[FastagTollTransaction]:
    from sqlalchemy import or_

    upper = now_utc + timedelta(minutes=2)
    if trip.vehicle_id is not None:
        cond = or_(
            FastagTollTransaction.trip_id == trip.id,
            FastagTollTransaction.vehicle_id == trip.vehicle_id,
        )
    else:
        cond = FastagTollTransaction.trip_id == trip.id

    return list(
        (
            await session.execute(
                select(FastagTollTransaction)
                .where(
                    FastagTollTransaction.company_id == company_id,
                    cond,
                    FastagTollTransaction.crossed_at >= since_utc,
                    FastagTollTransaction.crossed_at <= upper,
                )
                .order_by(FastagTollTransaction.crossed_at.asc())
            )
        )
        .scalars()
        .all()
    )


async def _is_in_cooldown_or_queued(
    session: AsyncSession,
    *,
    company_id: int,
    trip_id: int,
    trigger_reason: TriggerReason,
    now_utc: datetime,
) -> bool:
    # 1. Deduplicate against existing PENDING queue item for this trip
    pending_rows = (
        await session.execute(
            select(CopilotApprovalQueueItem).where(
                CopilotApprovalQueueItem.company_id == company_id,
                CopilotApprovalQueueItem.trip_id == trip_id,
                CopilotApprovalQueueItem.status == "PENDING",
            )
        )
    ).scalars().all()
    for pq in pending_rows:
        payload = pq.draft_payload or {}
        if str(payload.get("card_type") or "").upper() == "GPS_DROPOUT":
            return True
        if str((pq.audit_metadata or {}).get("trigger_reason") or "").upper() == trigger_reason:
            return True

    # 2. Check FindingResolution 6-hour cooldown / suppression
    keys = [
        f"gps_dropout:{trip_id}:{trigger_reason}",
        f"gps_dropout:{trip_id}",
    ]
    res_map = await fetch_resolutions_by_keys(
        session=session, company_id=company_id, finding_keys=keys
    )
    for k in keys:
        res = res_map.get(k)
        if res is None:
            continue
        ev = evaluate_resolution_state(res, now=now_utc, wrap_for_llm=False)
        if ev["state"] == "suppressed":
            return True
        snooze_dt = _to_utc(res.snooze_until)
        if res.status == "ACKNOWLEDGED" and snooze_dt is not None and snooze_dt > now_utc:
            return True
    return False


async def evaluate_trip_gps_dropout(
    db: Any,
    company_id: int,
    trip_id: int,
    *,
    now: Optional[datetime] = None,
) -> GpsDropoutEvaluation:
    """
    Evaluate an active trip for Conditions A, B, C, and D in strict priority order.
    """
    session = _unwrap_session(db)
    cid = int(company_id)
    await bind_session_tenant(session, cid)
    ref_now = _to_utc(now) or datetime.now(timezone.utc)

    trip = (
        await session.execute(
            select(Trip)
            .options(selectinload(Trip.vehicle), selectinload(Trip.driver))
            .where(Trip.id == trip_id, Trip.company_id == cid)
        )
    ).scalar_one_or_none()

    if trip is None or trip.status not in _ACTIVE_TRIP_STATUSES:
        return GpsDropoutEvaluation(is_flagged=False, trip_id=trip_id)

    veh_reg = (
        trip.vehicle.registration_number
        if trip.vehicle and trip.vehicle.registration_number
        else f"Trip {trip.trip_id}"
    )
    drv_name = trip.driver.name if trip.driver and trip.driver.name else "Driver"
    drv_phone = trip.driver.phone_number if trip.driver else None

    trip_start = _to_utc(trip.actual_start_time or trip.planned_start_time)
    since_utc = min(
        trip_start or (ref_now - timedelta(hours=24)),
        ref_now - timedelta(hours=12),
    )

    pings = await _fetch_valid_trip_pings(
        session,
        company_id=cid,
        trip=trip,
        since_utc=since_utc,
        now_utc=ref_now,
    )
    tolls: List[FastagTollTransaction] = []
    if settings.FASTAG_ENABLED:
        tolls = await _fetch_trip_tolls(
            session,
            company_id=cid,
            trip=trip,
            since_utc=since_utc,
            now_utc=ref_now,
        )

    latest_ping = pings[-1] if pings else None
    silence_anchor = latest_ping.ts if latest_ping is not None else trip_start
    silence_minutes = (
        max(0.0, (ref_now - silence_anchor).total_seconds() / 60.0)
        if silence_anchor is not None
        else 0.0
    )

    if settings.FASTAG_ENABLED:
        # ------------------------------------------------------------------
        # Condition A (Highest Priority): SILENT_WITH_TOLL
        # ------------------------------------------------------------------
        if (
            silence_anchor is not None
            and silence_minutes >= float(settings.GPS_SILENT_WITH_TOLL_MINUTES)
        ):
            tolls_during_silence = [
                t
                for t in tolls
                if (_to_utc(t.crossed_at) or ref_now) >= silence_anchor
            ]
            if tolls_during_silence:
                latest_toll = tolls_during_silence[-1]
                reason: TriggerReason = "SILENT_WITH_TOLL"
                suppressed = await _is_in_cooldown_or_queued(
                    session,
                    company_id=cid,
                    trip_id=trip.id,
                    trigger_reason=reason,
                    now_utc=ref_now,
                )
                dur_str = _format_duration(silence_minutes)
                return GpsDropoutEvaluation(
                    is_flagged=not suppressed,
                    trip_id=trip.id,
                    trigger_reason=reason,
                    card_id=f"gps_dropout:{trip.id}:{reason}",
                    title=f"{veh_reg} • {drv_name} • Toll Without GPS",
                    explanation=(
                        f"FASTag toll at {latest_toll.plaza_name} detected while GPS has been "
                        f"silent for {dur_str}."
                    ),
                    status_pill="GPS Offline",
                    driver_phone=drv_phone,
                    audit_metadata={
                        "trigger_reason": reason,
                        "silence_minutes": round(silence_minutes, 1),
                        "plaza_name": latest_toll.plaza_name,
                        "suppressed_by_cooldown": suppressed,
                    },
                )

        # ------------------------------------------------------------------
        # Condition B (Second Priority): LOCATION_JUMP
        # ------------------------------------------------------------------
        jump_window = timedelta(hours=2)
        recent_cutoff = ref_now - timedelta(hours=4)
        for toll in reversed(tolls):
            toll_ts = _to_utc(toll.crossed_at)
            toll_coord = _is_valid_coord(toll.plaza_lat, toll.plaza_lng)
            if toll_ts is None or toll_coord is None or toll_ts < recent_cutoff:
                continue
            nearby_pings = [
                p
                for p in pings
                if abs((p.ts - toll_ts).total_seconds()) <= jump_window.total_seconds()
            ]
            if not nearby_pings:
                continue
            min_dist_km = min(
                haversine_distance_meters(toll_coord[0], toll_coord[1], p.lat, p.lng) / 1000.0
                for p in nearby_pings
            )
            if min_dist_km > float(settings.GPS_LOCATION_JUMP_KM):
                reason = "LOCATION_JUMP"
                suppressed = await _is_in_cooldown_or_queued(
                    session,
                    company_id=cid,
                    trip_id=trip.id,
                    trigger_reason=reason,
                    now_utc=ref_now,
                )
                return GpsDropoutEvaluation(
                    is_flagged=not suppressed,
                    trip_id=trip.id,
                    trigger_reason=reason,
                    card_id=f"gps_dropout:{trip.id}:{reason}",
                    title=f"{veh_reg} • {drv_name} • GPS Jump {min_dist_km:.0f} km",
                    explanation=(
                        f"FASTag toll at {toll.plaza_name} is {min_dist_km:.1f} km away from "
                        f"nearest GPS ping."
                    ),
                    status_pill="GPS Offline",
                    driver_phone=drv_phone,
                    audit_metadata={
                        "trigger_reason": reason,
                        "distance_km": round(min_dist_km, 1),
                        "plaza_name": toll.plaza_name,
                        "suppressed_by_cooldown": suppressed,
                    },
                )

    # ------------------------------------------------------------------
    # Condition C: STAGNANT_HALT (Phone pinging, truck stopped, no FASTag)
    # ------------------------------------------------------------------
    if latest_ping is not None and (ref_now - latest_ping.ts) <= timedelta(minutes=60):
        radius_m = float(settings.GPS_STAGNANT_RADIUS_METERS)
        # Walk backwards from latest_ping to find contiguous stationary cluster
        cluster_reversed: List[_GpsPing] = []
        for p in reversed(pings):
            dist_from_latest = haversine_distance_meters(
                latest_ping.lat, latest_ping.lng, p.lat, p.lng
            )
            if dist_from_latest <= radius_m:
                cluster_reversed.append(p)
            else:
                break

        if len(cluster_reversed) >= 2:
            cluster = list(reversed(cluster_reversed))
            first_ping = cluster[0]
            max_from_first_m = max(
                haversine_distance_meters(first_ping.lat, first_ping.lng, p.lat, p.lng)
                for p in cluster[1:]
            )
            halt_start = first_ping.ts
            halt_minutes = (ref_now - halt_start).total_seconds() / 60.0
            span_minutes = (cluster[-1].ts - halt_start).total_seconds() / 60.0
            overlaps_night = _window_overlaps_ist_night(halt_start, ref_now)
            threshold_min = float(
                settings.GPS_STAGNANT_NIGHT_MINUTES
                if overlaps_night
                else settings.GPS_STAGNANT_DAY_MINUTES
            )
            tolls_in_halt = [
                t for t in tolls if (_to_utc(t.crossed_at) or ref_now) >= halt_start
            ]

            if (
                max_from_first_m <= radius_m
                and halt_minutes >= threshold_min
                and span_minutes >= (threshold_min - 60.0)
                and not tolls_in_halt
            ):
                reason = "STAGNANT_HALT"
                suppressed = await _is_in_cooldown_or_queued(
                    session,
                    company_id=cid,
                    trip_id=trip.id,
                    trigger_reason=reason,
                    now_utc=ref_now,
                )
                dur_str = _format_duration(halt_minutes)
                area = await _resolve_area_label(session, latest_ping.lat, latest_ping.lng)
                return GpsDropoutEvaluation(
                    is_flagged=not suppressed,
                    trip_id=trip.id,
                    trigger_reason=reason,
                    card_id=f"gps_dropout:{trip.id}:{reason}",
                    title=f"{veh_reg} • {drv_name} • Truck Stopped {dur_str}",
                    explanation=(
                        f"Truck has not moved from {area} for {dur_str} "
                        f"with no toll crossings. Check for breakdown or delay."
                    ),
                    status_pill="Stopped",
                    driver_phone=drv_phone,
                    audit_metadata={
                        "trigger_reason": reason,
                        "halt_minutes": round(halt_minutes, 1),
                        "threshold_minutes": threshold_min,
                        "overlaps_ist_night": overlaps_night,
                        "max_radius_meters": round(max_from_first_m, 1),
                        "suppressed_by_cooldown": suppressed,
                    },
                )

    # ------------------------------------------------------------------
    # Zero-FASTag Phone Silence Check (SILENT_NO_PING) vs FASTag DARK_TRUCK
    # ------------------------------------------------------------------
    if silence_anchor is not None:
        overlaps_night = _window_overlaps_ist_night(silence_anchor, ref_now)
        if not settings.FASTAG_ENABLED:
            no_fastag_threshold = float(
                settings.GPS_DARK_TRUCK_NIGHT_MINUTES
                if overlaps_night
                else settings.GPS_NO_FASTAG_DAY_SILENCE_MINUTES
            )
            if silence_minutes >= no_fastag_threshold:
                reason = "SILENT_NO_PING"
                suppressed = await _is_in_cooldown_or_queued(
                    session,
                    company_id=cid,
                    trip_id=trip.id,
                    trigger_reason=reason,
                    now_utc=ref_now,
                )
                dur_str = _format_duration(silence_minutes)
                return GpsDropoutEvaluation(
                    is_flagged=not suppressed,
                    trip_id=trip.id,
                    trigger_reason=reason,
                    card_id=f"gps_dropout:{trip.id}:{reason}",
                    title=f"{veh_reg} • {drv_name} • GPS Offline {dur_str}",
                    explanation=(
                        f"Driver app has not sent a valid location ping for {dur_str}. "
                        f"Check if phone is off or out of network."
                    ),
                    status_pill="GPS Offline",
                    driver_phone=drv_phone,
                    audit_metadata={
                        "trigger_reason": reason,
                        "silence_minutes": round(silence_minutes, 1),
                        "threshold_minutes": no_fastag_threshold,
                        "overlaps_ist_night": overlaps_night,
                        "fastag_enabled": False,
                        "suppressed_by_cooldown": suppressed,
                    },
                )
        else:
            dark_threshold = float(
                settings.GPS_DARK_TRUCK_NIGHT_MINUTES
                if overlaps_night
                else settings.GPS_DARK_TRUCK_DAY_MINUTES
            )
            tolls_during_silence = [
                t
                for t in tolls
                if (_to_utc(t.crossed_at) or ref_now) >= silence_anchor
            ]
            if silence_minutes >= dark_threshold and not tolls_during_silence:
                reason = "DARK_TRUCK"
                suppressed = await _is_in_cooldown_or_queued(
                    session,
                    company_id=cid,
                    trip_id=trip.id,
                    trigger_reason=reason,
                    now_utc=ref_now,
                )
                dur_str = _format_duration(silence_minutes)
                return GpsDropoutEvaluation(
                    is_flagged=not suppressed,
                    trip_id=trip.id,
                    trigger_reason=reason,
                    card_id=f"gps_dropout:{trip.id}:{reason}",
                    title=f"{veh_reg} • {drv_name} • No Signal {dur_str}",
                    explanation=(
                        f"No GPS ping or FASTag toll detected for {dur_str}. "
                        f"Driver phone may be off, out of network, or off-highway."
                    ),
                    status_pill="GPS Offline",
                    driver_phone=drv_phone,
                    audit_metadata={
                        "trigger_reason": reason,
                        "silence_minutes": round(silence_minutes, 1),
                        "threshold_minutes": dark_threshold,
                        "overlaps_ist_night": overlaps_night,
                        "fastag_enabled": True,
                        "suppressed_by_cooldown": suppressed,
                    },
                )

    return GpsDropoutEvaluation(is_flagged=False, trip_id=trip.id)


async def evaluate_company_gps_dropouts(
    db: Any,
    company_id: int,
    *,
    trips: Optional[Sequence[Trip]] = None,
    now: Optional[datetime] = None,
) -> Dict[int, GpsDropoutEvaluation]:
    """Evaluate all active trips for `company_id` and return `{trip_id: evaluation}`."""
    session = _unwrap_session(db)
    cid = int(company_id)
    await bind_session_tenant(session, cid)

    if trips is None:
        trips = (
            await session.execute(
                select(Trip)
                .where(
                    Trip.company_id == cid,
                    Trip.status.in_(_ACTIVE_TRIP_STATUSES),
                )
                .order_by(Trip.id.desc())
            )
        ).scalars().all()

    results: Dict[int, GpsDropoutEvaluation] = {}
    for trip in trips:
        results[trip.id] = await evaluate_trip_gps_dropout(
            session, cid, trip.id, now=now
        )
    return results
