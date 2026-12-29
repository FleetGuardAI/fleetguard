"""
FleetGuard — Deterministic Watchtower Exception Alert Engine

Evaluates telemetry, fuel state, trip geofence/detention, and driver incident
triggers purely in Python/SQL (zero LLM polling, zero autonomous DB mutations).
Enforces Operational Memory suppression (FindingResolution), atomic 4-hour
per-company Redis cooldowns, and PII-free WebSocket/push delivery.
"""

from __future__ import annotations

import inspect
import logging
import re
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Iterable, List, Literal, Optional, Sequence
from urllib.parse import quote_plus

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.approval_queue import CopilotApprovalQueueItem
from models.fuel_domain import FuelState, FuelTransaction, FuelTransactionType
from models.fuel_log import FuelLog
from models.location_tracking import VehicleCurrentLocation, VehicleLocation
from models.operational_event import EntityType, EventType, OperationalEvent
from models.operational_memory import FindingResolution
from models.trip_domain import Trip, TripStatus
from models.ulip import FastagTollTransaction, ULIPVerificationRecord
from models.vehicle_domain import Vehicle, VehicleStatus
from routers.ws_driver import emit_ws_room_event
from services.cache_service import cache_service
from utils.geo_analytics import haversine_distance_meters

logger = logging.getLogger("fleetguard.services.watchtower")

WATCHTOWER_COOLDOWN_SECONDS = 4 * 3600  # 4 hours
STATIONARY_FUEL_DROP_MIN_LITERS = 20.0
STATIONARY_DURATION_MIN_MINUTES = 15.0
STATIONARY_MAX_SPEED_KMH = 0.5
UNLOADING_DETENTION_HOURS = 6.0
UNLOADING_GEOFENCE_RADIUS_METERS = 2000.0
SILENT_GPS_HOURS = 24.0

_UUID_PATTERN = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
_PHONE_PATTERN = re.compile(r"(?:\+?\d[\d\s\-]{8,}\d)")

# Process-local fallback used ONLY when no Redis client is configured/injected.
_INMEM_COOLDOWN_LOCK_EXPIRIES: Dict[str, float] = {}

WatchtowerRule = Literal[
    "STATIONARY_FUEL_DROP",
    "DRIVER_INCIDENT",
    "UNLOADING_DETENTION",
    "SILENT_GPS",
    "GHOST_TOLL_DETECTED",
    "EXPIRED_COMPLIANCE_ON_ACTIVE_TRIP",
]
ALL_WATCHTOWER_RULES: tuple[WatchtowerRule, ...] = (
    "STATIONARY_FUEL_DROP",
    "DRIVER_INCIDENT",
    "UNLOADING_DETENTION",
    "SILENT_GPS",
    "GHOST_TOLL_DETECTED",
    "EXPIRED_COMPLIANCE_ON_ACTIVE_TRIP",
)


class WatchtowerAlert(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule: WatchtowerRule
    severity: Literal["critical", "high", "medium"]
    vehicle_id: Optional[int] = None
    vehicle_reg: Optional[str] = None
    finding_key: str = Field(..., min_length=1, max_length=160)
    title: str = Field(..., min_length=1, max_length=160)
    body: str = Field(..., min_length=1, max_length=400)
    deep_link: str = Field(..., min_length=1, max_length=255)
    citation_event_id: Optional[str] = None


def _unwrap_session(db_or_uow: Any) -> AsyncSession:
    session = getattr(db_or_uow, "session", None) or getattr(db_or_uow, "_session", None)
    return session if session is not None else db_or_uow


def _to_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _safe_uuid_str(val: Any) -> Optional[str]:
    if not val:
        return None
    try:
        return str(uuid.UUID(str(val).strip()))
    except (ValueError, TypeError):
        return None


def _scrub_pii_and_uuids(text: str) -> str:
    cleaned = _UUID_PATTERN.sub("[redacted]", text or "")
    cleaned = _PHONE_PATTERN.sub("[redacted]", cleaned)
    return " ".join(cleaned.split())


class WatchtowerService:
    """
    Deterministic anomaly & exception Watchtower for FleetGuard.
    Read-only with respect to domain tables (`trips`, `fuel_transactions`, `vehicles`).
    """

    def __init__(
        self,
        db: Any,
        company_id: int,
        redis_client: Any = None,
        ws_broadcaster: Any = None,
        push_notifier: Any = None,
    ):
        self.session: AsyncSession = _unwrap_session(db)
        self.company_id: int = int(company_id)
        self.redis_client = (
            redis_client
            if redis_client is not None
            else getattr(cache_service, "redis_client", None)
        )
        self.ws_broadcaster = (
            ws_broadcaster if ws_broadcaster is not None else emit_ws_room_event
        )
        self.push_notifier = push_notifier

    async def evaluate_all(
        self,
        *,
        rules: Optional[Sequence[WatchtowerRule]] = None,
        vehicle_id: Optional[int] = None,
        now: Optional[datetime] = None,
    ) -> List[WatchtowerAlert]:
        """Evaluate the requested deterministic rules without dispatching or setting cooldowns."""
        ref_now = _to_utc(now) or datetime.now(timezone.utc)
        active_rules = tuple(rules) if rules is not None else ALL_WATCHTOWER_RULES
        alerts: List[WatchtowerAlert] = []

        if "STATIONARY_FUEL_DROP" in active_rules:
            alerts.extend(
                await self._eval_stationary_fuel_drop(now=ref_now, vehicle_id=vehicle_id)
            )
        if "DRIVER_INCIDENT" in active_rules:
            alerts.extend(
                await self._eval_driver_incident(vehicle_id=vehicle_id)
            )
        if "UNLOADING_DETENTION" in active_rules:
            alerts.extend(
                await self._eval_unloading_detention(now=ref_now, vehicle_id=vehicle_id)
            )
        if "SILENT_GPS" in active_rules:
            alerts.extend(
                await self._eval_silent_gps(now=ref_now, vehicle_id=vehicle_id)
            )
        if "GHOST_TOLL_DETECTED" in active_rules:
            alerts.extend(
                await self._eval_ghost_toll_detected(now=ref_now, vehicle_id=vehicle_id)
            )
        if "EXPIRED_COMPLIANCE_ON_ACTIVE_TRIP" in active_rules:
            alerts.extend(
                await self._eval_expired_compliance_on_active_trip(vehicle_id=vehicle_id)
            )
        return alerts

    async def evaluate_and_dispatch(
        self,
        *,
        rules: Optional[Sequence[WatchtowerRule]] = None,
        vehicle_id: Optional[int] = None,
        now: Optional[datetime] = None,
    ) -> List[WatchtowerAlert]:
        """
        Evaluate rules, filter against Operational Memory (`FindingResolution`) and
        atomic 4h Redis cooldowns, then broadcast WebSocket + push notifications.
        """
        ref_now = _to_utc(now) or datetime.now(timezone.utc)
        candidates = await self.evaluate_all(
            rules=rules,
            vehicle_id=vehicle_id,
            now=ref_now,
        )
        if not candidates:
            return []

        suppressed_keys = await self._fetch_suppressed_finding_keys(
            [a.finding_key for a in candidates],
            now=ref_now,
        )

        dispatched: List[WatchtowerAlert] = []
        for alert in candidates:
            if alert.finding_key in suppressed_keys:
                continue

            if not await self._acquire_cooldown(alert):
                continue

            await self._dispatch_alert(alert)
            dispatched.append(alert)

        return dispatched

    # ------------------------------------------------------------------
    # Rule 1: STATIONARY_FUEL_DROP
    # ------------------------------------------------------------------

    async def _eval_stationary_fuel_drop(
        self,
        *,
        now: datetime,
        vehicle_id: Optional[int] = None,
    ) -> List[WatchtowerAlert]:
        veh_stmt = select(Vehicle).where(
            Vehicle.company_id == self.company_id,
            Vehicle.status == VehicleStatus.ACTIVE,
        )
        if vehicle_id is not None:
            veh_stmt = veh_stmt.where(Vehicle.id == int(vehicle_id))
        vehicles = (await self.session.execute(veh_stmt)).scalars().all()
        if not vehicles:
            return []

        veh_by_id = {v.id: v for v in vehicles}
        veh_ids = list(veh_by_id.keys())
        lookback_start = now - timedelta(hours=4)

        states = (
            await self.session.execute(
                select(FuelState).where(FuelState.vehicle_id.in_(veh_ids))
            )
        ).scalars().all()
        state_by_vid = {s.vehicle_id: s for s in states}

        logs = (
            await self.session.execute(
                select(FuelLog)
                .where(
                    FuelLog.vehicle_id.in_(veh_ids),
                    FuelLog.timestamp >= lookback_start,
                )
                .order_by(FuelLog.vehicle_id.asc(), FuelLog.timestamp.asc())
            )
        ).scalars().all()
        logs_by_vid: Dict[int, List[FuelLog]] = {}
        for lg in logs:
            logs_by_vid.setdefault(lg.vehicle_id, []).append(lg)

        vcls = (
            await self.session.execute(
                select(VehicleCurrentLocation)
                .where(VehicleCurrentLocation.vehicle_id.in_(veh_ids))
                .order_by(VehicleCurrentLocation.last_timestamp.desc())
            )
        ).scalars().all()
        latest_vcl_by_vid: Dict[int, VehicleCurrentLocation] = {}
        for vcl in vcls:
            if vcl.vehicle_id not in latest_vcl_by_vid:
                latest_vcl_by_vid[vcl.vehicle_id] = vcl

        # Ignore vehicles with recent legitimate fuel fills in the same window
        recent_fill_vids = set(
            (
                await self.session.execute(
                    select(FuelTransaction.vehicle_id).where(
                        FuelTransaction.company_id == self.company_id,
                        FuelTransaction.vehicle_id.in_(veh_ids),
                        FuelTransaction.transaction_type == FuelTransactionType.FILL,
                        FuelTransaction.timestamp >= lookback_start,
                    )
                )
            )
            .scalars()
            .all()
        )

        alerts: List[WatchtowerAlert] = []
        for vid, veh in veh_by_id.items():
            if vid in recent_fill_vids:
                continue

            v_logs = logs_by_vid.get(vid, [])
            f_state = state_by_vid.get(vid)
            vcl = latest_vcl_by_vid.get(vid)

            # Build ordered chronological observations: (ts, fuel_level, speed)
            series: List[tuple[datetime, float, Optional[float]]] = []
            for lg in v_logs:
                ts = _to_utc(lg.timestamp)
                if ts is not None:
                    level = float(lg.filtered_level if lg.filtered_level is not None else lg.raw_level)
                    series.append((ts, level, float(lg.speed) if lg.speed is not None else None))

            if f_state is not None:
                state_ts = _to_utc(f_state.last_updated_at) or now
                state_level = float(f_state.current_level)
                vcl_speed = float(vcl.speed) if (vcl is not None and vcl.speed is not None) else None
                if not series:
                    series.append((state_ts, state_level, vcl_speed))
                else:
                    last_ts, last_lvl, last_spd = series[-1]
                    if state_ts > last_ts:
                        series.append(
                            (state_ts, state_level, vcl_speed if vcl_speed is not None else last_spd)
                        )
                    elif state_ts == last_ts and state_level < last_lvl:
                        series[-1] = (
                            state_ts,
                            state_level,
                            vcl_speed if vcl_speed is not None else last_spd,
                        )

            if len(series) < 2:
                continue

            latest_ts, latest_level, latest_speed = series[-1]
            if latest_speed is None or latest_speed > STATIONARY_MAX_SPEED_KMH:
                continue

            # Walk backward over contiguous stationary points to measure duration & peak fuel
            stationary_start_ts = latest_ts
            peak_stationary_level = latest_level
            for ts, lvl, spd in reversed(series[:-1]):
                if spd is None or spd > STATIONARY_MAX_SPEED_KMH:
                    break
                stationary_start_ts = ts
                if lvl > peak_stationary_level:
                    peak_stationary_level = lvl

            stationary_minutes = (latest_ts - stationary_start_ts).total_seconds() / 60.0
            drop_liters = peak_stationary_level - latest_level

            if (
                stationary_minutes > STATIONARY_DURATION_MIN_MINUTES
                and drop_liters > STATIONARY_FUEL_DROP_MIN_LITERS
            ):
                reg = veh.registration_number
                alerts.append(
                    WatchtowerAlert(
                        rule="STATIONARY_FUEL_DROP",
                        severity="critical",
                        vehicle_id=veh.id,
                        vehicle_reg=reg,
                        finding_key=f"watchtower:STATIONARY_FUEL_DROP:{veh.id}",
                        title=_scrub_pii_and_uuids(f"Stationary Fuel Drop — {reg}")[:160],
                        body=_scrub_pii_and_uuids(
                            f"Vehicle {reg} dropped {drop_liters:.1f}L while stationary "
                            f"for {int(round(stationary_minutes))} minutes."
                        )[:400],
                        deep_link=(
                            f"fleetguard://copilot?vehicle_id={veh.id}"
                            f"&prompt=Investigate+stationary+fuel+drop+on+{quote_plus(reg)}"
                        ),
                        citation_event_id=_safe_uuid_str(
                            f_state.last_operational_event_id if f_state else None
                        ),
                    )
                )

        return alerts

    # ------------------------------------------------------------------
    # Rule 2: DRIVER_INCIDENT
    # ------------------------------------------------------------------

    async def _eval_driver_incident(
        self,
        *,
        vehicle_id: Optional[int] = None,
    ) -> List[WatchtowerAlert]:
        stmt = (
            select(CopilotApprovalQueueItem, Vehicle.registration_number)
            .outerjoin(
                Vehicle,
                and_(
                    Vehicle.id == CopilotApprovalQueueItem.vehicle_id,
                    Vehicle.company_id == self.company_id,
                ),
            )
            .where(
                CopilotApprovalQueueItem.company_id == self.company_id,
                CopilotApprovalQueueItem.submission_type == "INCIDENT_REPORT",
                CopilotApprovalQueueItem.status == "PENDING",
            )
            .order_by(CopilotApprovalQueueItem.created_at.desc())
            .limit(25)
        )
        if vehicle_id is not None:
            stmt = stmt.where(CopilotApprovalQueueItem.vehicle_id == int(vehicle_id))

        rows = (await self.session.execute(stmt)).all()
        alerts: List[WatchtowerAlert] = []
        for row, veh_reg in rows:
            payload = row.draft_payload or {}
            raw_title = _scrub_pii_and_uuids(str(payload.get("title") or "Driver Incident Report"))
            raw_desc = _scrub_pii_and_uuids(
                str(payload.get("description") or "Pending incident report submitted by driver.")
            )
            severity: Literal["critical", "high", "medium"] = (
                "critical" if str(payload.get("priority") or "").lower() == "critical" else "high"
            )
            suffix = f" ({veh_reg})" if veh_reg and veh_reg not in raw_title else ""
            alerts.append(
                WatchtowerAlert(
                    rule="DRIVER_INCIDENT",
                    severity=severity,
                    vehicle_id=row.vehicle_id,
                    vehicle_reg=veh_reg,
                    finding_key=f"watchtower:DRIVER_INCIDENT:{row.id}",
                    title=f"Driver Incident: {raw_title}{suffix}"[:160],
                    body=raw_desc[:400],
                    deep_link=f"fleetguard://approvals/{row.id}",
                    citation_event_id=_safe_uuid_str(row.committed_event_id),
                )
            )
        return alerts

    # ------------------------------------------------------------------
    # Rule 3: UNLOADING_DETENTION
    # ------------------------------------------------------------------

    async def _eval_unloading_detention(
        self,
        *,
        now: datetime,
        vehicle_id: Optional[int] = None,
    ) -> List[WatchtowerAlert]:
        active_statuses = [
            TripStatus.IN_PROGRESS,
            TripStatus.DELAYED,
            TripStatus.PAUSED,
            TripStatus.ON_HOLD,
            TripStatus.ACCEPTED,
            TripStatus.ASSIGNED,
        ]
        stmt = (
            select(Trip, Vehicle)
            .join(Vehicle, and_(Vehicle.id == Trip.vehicle_id, Vehicle.company_id == self.company_id))
            .where(
                Trip.company_id == self.company_id,
                Trip.status.in_(active_statuses),
                Trip.vehicle_id.isnot(None),
                Trip.destination_lat.isnot(None),
                Trip.destination_lng.isnot(None),
            )
        )
        if vehicle_id is not None:
            stmt = stmt.where(Trip.vehicle_id == int(vehicle_id))
        trip_rows = (await self.session.execute(stmt)).all()
        if not trip_rows:
            return []

        trips_only = [t for t, _ in trip_rows]
        trip_entity_ids = {str(t.id) for t in trips_only} | {t.trip_id for t in trips_only if t.trip_id}
        veh_ids = list({t.vehicle_id for t in trips_only if t.vehicle_id is not None})

        # Check UNLOADING_DONE / TRIP_COMPLETED events in OES
        unloaded_trip_keys: set[str] = set()
        if trip_entity_ids:
            ev_rows = (
                await self.session.execute(
                    select(
                        OperationalEvent.entity_id,
                        OperationalEvent.event_type,
                        OperationalEvent.payload,
                        OperationalEvent.notes,
                    ).where(
                        OperationalEvent.company_id == self.company_id,
                        OperationalEvent.entity_type == EntityType.TRIP,
                        OperationalEvent.entity_id.in_(trip_entity_ids),
                    )
                )
            ).all()
            for ent_id, ev_type, ev_payload, ev_notes in ev_rows:
                payload_text = str(ev_payload or "")
                notes_text = str(ev_notes or "")
                if (
                    ev_type == EventType.TRIP_COMPLETED
                    or "UNLOADING_DONE" in payload_text.upper()
                    or "UNLOADING_DONE" in notes_text.upper()
                ):
                    unloaded_trip_keys.add(str(ent_id))

        vcls = (
            await self.session.execute(
                select(VehicleCurrentLocation)
                .where(VehicleCurrentLocation.vehicle_id.in_(veh_ids))
                .order_by(VehicleCurrentLocation.last_timestamp.desc())
            )
        ).scalars().all()
        vcl_by_vid: Dict[int, VehicleCurrentLocation] = {}
        for vcl in vcls:
            if vcl.vehicle_id not in vcl_by_vid:
                vcl_by_vid[vcl.vehicle_id] = vcl

        locs = (
            await self.session.execute(
                select(VehicleLocation)
                .where(
                    VehicleLocation.company_id == self.company_id,
                    VehicleLocation.vehicle_id.in_(veh_ids),
                    VehicleLocation.timestamp >= now - timedelta(hours=72),
                )
                .order_by(VehicleLocation.vehicle_id.asc(), VehicleLocation.timestamp.desc())
            )
        ).scalars().all()
        locs_by_vid: Dict[int, List[VehicleLocation]] = {}
        for loc in locs:
            locs_by_vid.setdefault(loc.vehicle_id, []).append(loc)

        alerts: List[WatchtowerAlert] = []
        for trip, veh in trip_rows:
            if (trip.route_status or "").upper() == "UNLOADING_DONE":
                continue
            if str(trip.id) in unloaded_trip_keys or (trip.trip_id and trip.trip_id in unloaded_trip_keys):
                continue

            dest_lat = float(trip.destination_lat)
            dest_lng = float(trip.destination_lng)
            vid = int(trip.vehicle_id)
            vcl = vcl_by_vid.get(vid)
            v_locs = locs_by_vid.get(vid, [])

            # Latest coordinate must currently be inside destination geofence
            latest_coord: Optional[tuple[float, float, datetime]] = None
            if vcl is not None:
                latest_coord = (float(vcl.latitude), float(vcl.longitude), _to_utc(vcl.last_timestamp) or now)
            elif v_locs:
                first_loc = v_locs[0]
                latest_coord = (float(first_loc.latitude), float(first_loc.longitude), _to_utc(first_loc.timestamp) or now)

            if latest_coord is None:
                continue
            if (
                haversine_distance_meters(latest_coord[0], latest_coord[1], dest_lat, dest_lng)
                > UNLOADING_GEOFENCE_RADIUS_METERS
            ):
                continue

            # Walk backward through contiguous in-geofence VehicleLocation pings
            arrival_ts: Optional[datetime] = None
            for loc in v_locs:
                loc_ts = _to_utc(loc.timestamp)
                if loc_ts is None:
                    continue
                dist = haversine_distance_meters(float(loc.latitude), float(loc.longitude), dest_lat, dest_lng)
                if dist <= UNLOADING_GEOFENCE_RADIUS_METERS:
                    arrival_ts = loc_ts
                else:
                    break

            if arrival_ts is None:
                arrival_ts = latest_coord[2]

            detention_hours = (now - arrival_ts).total_seconds() / 3600.0
            if detention_hours > UNLOADING_DETENTION_HOURS:
                reg = veh.registration_number
                alerts.append(
                    WatchtowerAlert(
                        rule="UNLOADING_DETENTION",
                        severity="high",
                        vehicle_id=veh.id,
                        vehicle_reg=reg,
                        finding_key=f"watchtower:UNLOADING_DETENTION:{trip.id}",
                        title=_scrub_pii_and_uuids(f"Unloading Detention — {reg}")[:160],
                        body=_scrub_pii_and_uuids(
                            f"Trip {trip.trip_id} ({reg}) has remained inside destination geofence "
                            f"for {detention_hours:.1f} hours without unloading completion."
                        )[:400],
                        deep_link=f"fleetguard://trips/{trip.id}",
                        citation_event_id=_safe_uuid_str(trip.origin_id),
                    )
                )
        return alerts

    # ------------------------------------------------------------------
    # Rule 4: SILENT_GPS
    # ------------------------------------------------------------------

    async def _eval_silent_gps(
        self,
        *,
        now: datetime,
        vehicle_id: Optional[int] = None,
    ) -> List[WatchtowerAlert]:
        active_statuses = [
            TripStatus.IN_PROGRESS,
            TripStatus.DELAYED,
            TripStatus.PAUSED,
            TripStatus.ON_HOLD,
        ]
        stmt = (
            select(Trip, Vehicle)
            .join(Vehicle, and_(Vehicle.id == Trip.vehicle_id, Vehicle.company_id == self.company_id))
            .where(
                Trip.company_id == self.company_id,
                Trip.status.in_(active_statuses),
                Trip.vehicle_id.isnot(None),
            )
            .order_by(Trip.id.desc())
        )
        if vehicle_id is not None:
            stmt = stmt.where(Trip.vehicle_id == int(vehicle_id))
        trip_rows = (await self.session.execute(stmt)).all()
        if not trip_rows:
            return []

        veh_ids = list({int(t.vehicle_id) for t, _ in trip_rows if t.vehicle_id is not None})

        vcls = (
            await self.session.execute(
                select(VehicleCurrentLocation.vehicle_id, VehicleCurrentLocation.last_timestamp).where(
                    VehicleCurrentLocation.vehicle_id.in_(veh_ids)
                )
            )
        ).all()
        last_ping_by_vid: Dict[int, datetime] = {}
        for vid, ts in vcls:
            norm_ts = _to_utc(ts)
            if norm_ts and (vid not in last_ping_by_vid or norm_ts > last_ping_by_vid[vid]):
                last_ping_by_vid[vid] = norm_ts

        missing_vids = [vid for vid in veh_ids if vid not in last_ping_by_vid]
        if missing_vids:
            hist_locs = (
                await self.session.execute(
                    select(
                        VehicleLocation.vehicle_id,
                        func.max(VehicleLocation.timestamp),
                    )
                    .where(
                        VehicleLocation.company_id == self.company_id,
                        VehicleLocation.vehicle_id.in_(missing_vids),
                    )
                    .group_by(VehicleLocation.vehicle_id)
                )
            ).all()
            for vid, ts in hist_locs:
                norm_ts = _to_utc(ts)
                if norm_ts and vid not in last_ping_by_vid:
                    last_ping_by_vid[vid] = norm_ts

        alerts: List[WatchtowerAlert] = []
        seen_vids: set[int] = set()
        for trip, veh in trip_rows:
            vid = int(veh.id)
            if vid in seen_vids:
                continue
            seen_vids.add(vid)

            ref_ts = last_ping_by_vid.get(vid) or _to_utc(trip.actual_start_time) or _to_utc(trip.planned_start_time)
            if ref_ts is None:
                continue

            silent_hours = (now - ref_ts).total_seconds() / 3600.0
            if silent_hours > SILENT_GPS_HOURS:
                reg = veh.registration_number
                alerts.append(
                    WatchtowerAlert(
                        rule="SILENT_GPS",
                        severity="critical",
                        vehicle_id=veh.id,
                        vehicle_reg=reg,
                        finding_key=f"watchtower:SILENT_GPS:{veh.id}",
                        title=_scrub_pii_and_uuids(f"Silent GPS — {reg}")[:160],
                        body=_scrub_pii_and_uuids(
                            f"Vehicle {reg} on active trip {trip.trip_id} has sent no telemetry "
                            f"ping for {int(round(silent_hours))} hours."
                        )[:400],
                        deep_link=f"fleetguard://vehicles/{veh.id}",
                        citation_event_id=_safe_uuid_str(trip.origin_id),
                    )
                )
        return alerts

    # ------------------------------------------------------------------
    # Rule 5: GHOST_TOLL_DETECTED (ULIP FASTag vs GPS > 25 km)
    # ------------------------------------------------------------------

    async def _eval_ghost_toll_detected(
        self,
        *,
        now: datetime,
        vehicle_id: Optional[int] = None,
    ) -> List[WatchtowerAlert]:
        stmt = (
            select(FastagTollTransaction, Vehicle.registration_number)
            .join(
                Vehicle,
                and_(
                    Vehicle.id == FastagTollTransaction.vehicle_id,
                    Vehicle.company_id == self.company_id,
                ),
            )
            .where(
                FastagTollTransaction.company_id == self.company_id,
                FastagTollTransaction.reconciliation_status == "GHOST_TOLL",
                FastagTollTransaction.crossed_at >= now - timedelta(days=7),
            )
            .order_by(FastagTollTransaction.crossed_at.desc())
            .limit(25)
        )
        if vehicle_id is not None:
            stmt = stmt.where(FastagTollTransaction.vehicle_id == int(vehicle_id))

        rows = (await self.session.execute(stmt)).all()
        alerts: List[WatchtowerAlert] = []
        for tx, veh_reg in rows:
            alerts.append(
                WatchtowerAlert(
                    rule="GHOST_TOLL_DETECTED",
                    severity="high",
                    vehicle_id=tx.vehicle_id,
                    vehicle_reg=veh_reg,
                    finding_key=f"watchtower:GHOST_TOLL_DETECTED:{tx.id}",
                    title=_scrub_pii_and_uuids(f"Ghost Toll Detected — {veh_reg}")[:160],
                    body=_scrub_pii_and_uuids(
                        f"FASTag charge ₹{int(round(float(tx.toll_amount_inr))):,} at "
                        f"{tx.plaza_name} occurred >25 km from {veh_reg} telemetry."
                    )[:400],
                    deep_link=(
                        f"fleetguard://copilot?vehicle_id={tx.vehicle_id}"
                        f"&prompt=Investigate+ghost+toll+at+{quote_plus(tx.plaza_name)}"
                        f"+on+{quote_plus(veh_reg)}"
                    ),
                    citation_event_id=_safe_uuid_str(tx.operational_event_id),
                )
            )
        return alerts

    # ------------------------------------------------------------------
    # Rule 6: EXPIRED_COMPLIANCE_ON_ACTIVE_TRIP (ULIP VAHAN / SARATHI)
    # ------------------------------------------------------------------

    async def _eval_expired_compliance_on_active_trip(
        self,
        *,
        vehicle_id: Optional[int] = None,
    ) -> List[WatchtowerAlert]:
        active_statuses = [
            TripStatus.IN_PROGRESS,
            TripStatus.DELAYED,
            TripStatus.PAUSED,
            TripStatus.ON_HOLD,
            TripStatus.ACCEPTED,
            TripStatus.ASSIGNED,
        ]
        stmt = (
            select(Trip, Vehicle)
            .join(Vehicle, and_(Vehicle.id == Trip.vehicle_id, Vehicle.company_id == self.company_id))
            .where(
                Trip.company_id == self.company_id,
                Trip.status.in_(active_statuses),
                Trip.vehicle_id.isnot(None),
            )
            .order_by(Trip.id.desc())
        )
        if vehicle_id is not None:
            stmt = stmt.where(Trip.vehicle_id == int(vehicle_id))
        trip_rows = (await self.session.execute(stmt)).all()
        if not trip_rows:
            return []

        veh_ids = {int(t.vehicle_id) for t, _ in trip_rows if t.vehicle_id is not None}
        drv_ids = {int(t.driver_id) for t, _ in trip_rows if t.driver_id is not None}

        latest_vahan: Dict[int, ULIPVerificationRecord] = {}
        if veh_ids:
            v_recs = (
                await self.session.execute(
                    select(ULIPVerificationRecord)
                    .where(
                        ULIPVerificationRecord.company_id == self.company_id,
                        ULIPVerificationRecord.source == "VAHAN",
                        ULIPVerificationRecord.entity_type == "vehicle",
                        ULIPVerificationRecord.entity_id.in_(veh_ids),
                    )
                    .order_by(ULIPVerificationRecord.fetched_at.desc())
                )
            ).scalars().all()
            for r in v_recs:
                if r.entity_id not in latest_vahan:
                    latest_vahan[r.entity_id] = r

        latest_sarathi: Dict[int, ULIPVerificationRecord] = {}
        if drv_ids:
            d_recs = (
                await self.session.execute(
                    select(ULIPVerificationRecord)
                    .where(
                        ULIPVerificationRecord.company_id == self.company_id,
                        ULIPVerificationRecord.source == "SARATHI",
                        ULIPVerificationRecord.entity_type == "driver",
                        ULIPVerificationRecord.entity_id.in_(drv_ids),
                    )
                    .order_by(ULIPVerificationRecord.fetched_at.desc())
                )
            ).scalars().all()
            for r in d_recs:
                if r.entity_id not in latest_sarathi:
                    latest_sarathi[r.entity_id] = r

        alerts: List[WatchtowerAlert] = []
        for trip, veh in trip_rows:
            v_rec = latest_vahan.get(int(veh.id))
            d_rec = latest_sarathi.get(int(trip.driver_id)) if trip.driver_id else None

            reasons: List[str] = []
            cite_ev_id: Optional[str] = None
            if v_rec is not None and (v_rec.status or "").upper() == "EXPIRED":
                reasons.append("VAHAN vehicle compliance expired")
                cite_ev_id = _safe_uuid_str(v_rec.operational_event_id)
            if d_rec is not None and (d_rec.status or "").upper() == "EXPIRED":
                reasons.append("SARATHI driver license expired")
                if cite_ev_id is None:
                    cite_ev_id = _safe_uuid_str(d_rec.operational_event_id)

            if not reasons:
                continue

            reg = veh.registration_number
            alerts.append(
                WatchtowerAlert(
                    rule="EXPIRED_COMPLIANCE_ON_ACTIVE_TRIP",
                    severity="critical",
                    vehicle_id=veh.id,
                    vehicle_reg=reg,
                    finding_key=f"watchtower:EXPIRED_COMPLIANCE_ON_ACTIVE_TRIP:{trip.id}",
                    title=_scrub_pii_and_uuids(f"Expired Compliance on Active Trip — {reg}")[:160],
                    body=_scrub_pii_and_uuids(
                        f"Active trip {trip.trip_id} ({reg}) flagged: {'; '.join(reasons)}."
                    )[:400],
                    deep_link=f"fleetguard://trips/{trip.id}",
                    citation_event_id=cite_ev_id,
                )
            )
        return alerts

    # ------------------------------------------------------------------
    # Anti-Fatigue & Dispatch
    # ------------------------------------------------------------------

    async def _fetch_suppressed_finding_keys(
        self,
        finding_keys: Iterable[str],
        *,
        now: datetime,
    ) -> set[str]:
        keys = [k for k in set(finding_keys) if k]
        if not keys:
            return set()
        rows = (
            await self.session.execute(
                select(FindingResolution).where(
                    FindingResolution.company_id == self.company_id,
                    FindingResolution.finding_key.in_(keys),
                )
            )
        ).scalars().all()

        suppressed: set[str] = set()
        for row in rows:
            status = (row.status or "").upper()
            if status == "RESOLVED":
                suppressed.add(row.finding_key)
            elif status == "SNOOZED":
                snooze_until = _to_utc(row.snooze_until)
                if snooze_until is not None and snooze_until > now:
                    suppressed.add(row.finding_key)
        return suppressed

    def _cooldown_key(self, alert: WatchtowerAlert) -> str:
        target = (
            str(alert.vehicle_id)
            if alert.vehicle_id is not None
            else alert.finding_key.rsplit(":", 1)[-1]
        )
        return f"company:{self.company_id}:watchtower:{alert.rule}:{target}"

    async def _acquire_cooldown(self, alert: WatchtowerAlert) -> bool:
        key = self._cooldown_key(alert)
        if self.redis_client is not None:
            try:
                res = self.redis_client.set(
                    key,
                    "1",
                    ex=WATCHTOWER_COOLDOWN_SECONDS,
                    nx=True,
                )
                if inspect.isawaitable(res):
                    res = await res
                return bool(res)
            except TypeError:
                # Compatibility shim for minimal fake Redis implementations lacking nx/ex kwargs
                existing = self.redis_client.get(key)
                if inspect.isawaitable(existing):
                    existing = await existing
                if existing:
                    return False
                setex_res = self.redis_client.setex(key, WATCHTOWER_COOLDOWN_SECONDS, "1")
                if inspect.isawaitable(setex_res):
                    await setex_res
                return True
            except Exception as exc:
                logger.warning("Redis Watchtower cooldown lock error (%s): %s", key, exc)

        # Process-local atomic fallback when no Redis client is configured
        now_mono = time.monotonic()
        exp = _INMEM_COOLDOWN_LOCK_EXPIRIES.get(key)
        if exp is not None and now_mono < exp:
            return False
        _INMEM_COOLDOWN_LOCK_EXPIRIES[key] = now_mono + WATCHTOWER_COOLDOWN_SECONDS
        return True

    async def _dispatch_alert(self, alert: WatchtowerAlert) -> None:
        alert_dict = alert.model_dump()
        room = f"company:{self.company_id}:owners"

        if self.ws_broadcaster is not None:
            if callable(self.ws_broadcaster):
                res = self.ws_broadcaster(room, "watchtower.alert", alert_dict)
                if inspect.isawaitable(res):
                    await res
            elif hasattr(self.ws_broadcaster, "broadcast_to_company"):
                res = self.ws_broadcaster.broadcast_to_company(
                    self.company_id,
                    {"event": "watchtower.alert", "data": alert_dict},
                )
                if inspect.isawaitable(res):
                    await res

        if self.push_notifier is not None:
            # Strictly PII-free & UUID-free push notification payload
            push_payload = {
                "company_id": self.company_id,
                "rule": alert.rule,
                "severity": alert.severity,
                "vehicle_id": alert.vehicle_id,
                "vehicle_reg": alert.vehicle_reg,
                "finding_key": alert.finding_key,
                "title": alert.title,
                "body": alert.body,
                "deep_link": alert.deep_link,
            }
            if callable(self.push_notifier):
                res = self.push_notifier(push_payload)
                if inspect.isawaitable(res):
                    await res
            elif hasattr(self.push_notifier, "send_alert"):
                res = self.push_notifier.send_alert(push_payload)
                if inspect.isawaitable(res):
                    await res
