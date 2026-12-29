"""
FleetGuard — Hardened Telemetry Ingestion Service

Provides:
1. Deterministic SHA-256 `external_event_key` calculation & two-layer deduplication
   (Redis `SET company:{cid}:ingest:seen:{key} 1 NX EX 172800` + PostgreSQL/SQLite
   partial unique constraint on `operational_events(company_id, external_event_key)`).
2. Schema, device-mapping, and physics-sanity quarantine into `telemetry_dead_letter_queue`:
   - Null-island `(0.0, 0.0)`
   - Clock skew (`> now + 5m` or `< now - max_age_days`)
   - Impossible teleportation (`implied speed > 180 km/h`)
   - Odometer rollback (`new_odometer < last_odometer - 5.0`)
3. Out-of-order protection (`is_late_arrival = ingested_at - occurred_at > 15m`) and
   strict monotonic watermarks on `VehicleCurrentLocation` and `FuelState` while still
   appending immutable `OperationalEvent` records.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import logging
import math
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import bind_session_tenant
from models.asset_domain import (
    Asset,
    AssetInstallationStatus,
    AssetOperationalStatus,
    AssetType,
    ConnectionStatus,
)
from models.fuel_domain import FuelSource, FuelState, FuelStateReliability
from models.location_tracking import LocationSource, VehicleCurrentLocation, VehicleLocation
from models.operational_event import (
    CaptureMethod,
    EntityType,
    EventType,
    OperationalEvent,
    VerificationStatus as OESVerificationStatus,
)
from models.outbox_event import OutboxEvent, OutboxStatus
from models.telemetry_dlq import TelemetryDeadLetterItem
from models.vehicle_domain import Vehicle, VehicleStatus
from schemas.operational_event import OperationalEventResponse
from services.cache_service import cache_service
from utils.geo_analytics import haversine_distance_meters

logger = logging.getLogger("fleetguard.services.telemetry_ingestion")

DEDUPE_TTL_SECONDS = 48 * 3600  # 172800 seconds
MAX_FUTURE_SKEW = timedelta(minutes=5)
DEFAULT_MAX_AGE_DAYS = 30
LATE_ARRIVAL_THRESHOLD = timedelta(minutes=15)
MAX_IMPLIED_SPEED_KMH = 180.0
ODOMETER_ROLLBACK_TOLERANCE_KM = 5.0
ANCHOR_RECOVERY_STALENESS = timedelta(minutes=30)
ANCHOR_CONSENSUS_WINDOW = timedelta(minutes=30)


def to_utc(dt: Any) -> Optional[datetime]:
    if dt is None:
        return None
    if isinstance(dt, str):
        s = dt.strip()
        if not s:
            return None
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(dt, datetime):
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_external_event_key(
    *,
    company_id: Optional[int],
    device_id: str,
    packet_type: str,
    occurred_at: Optional[datetime],
    raw_payload: Dict[str, Any],
) -> str:
    occ_iso = occurred_at.astimezone(timezone.utc).isoformat() if occurred_at else ""
    canonical_json = json.dumps(raw_payload, sort_keys=True, separators=(",", ":"), default=str)
    cid_str = str(company_id) if company_id is not None else "unknown"
    material = f"{cid_str}:{device_id}:{packet_type}:{occ_iso}:{canonical_json}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _extract_optional_float(raw: Dict[str, Any], *keys: str) -> Optional[float]:
    meta = raw.get("source_metadata") if isinstance(raw.get("source_metadata"), dict) else {}
    attrs = meta.get("attributes") if isinstance(meta.get("attributes"), dict) else {}
    for src in (raw, meta, attrs):
        for k in keys:
            val = src.get(k)
            if val is not None and val != "":
                try:
                    f = float(val)
                    if not (math.isnan(f) or math.isinf(f)):
                        return f
                except (TypeError, ValueError):
                    continue
    return None


class TelemetryIngestionService:
    """Hardened single-packet ingestion pipeline with DLQ quarantine & replay support."""

    @staticmethod
    async def _acquire_redis_seen(
        redis_client: Any,
        company_id: int,
        external_event_key: str,
    ) -> bool:
        client = (
            redis_client
            if redis_client is not None
            else getattr(cache_service, "redis_client", None)
        )
        if client is None:
            return True

        key = f"company:{int(company_id)}:ingest:seen:{external_event_key}"
        try:
            res = client.set(key, "1", ex=DEDUPE_TTL_SECONDS, nx=True)
            if inspect.isawaitable(res):
                res = await res
            return bool(res)
        except TypeError:
            existing = client.get(key)
            if inspect.isawaitable(existing):
                existing = await existing
            if existing:
                return False
            res2 = client.setex(key, DEDUPE_TTL_SECONDS, "1")
            if inspect.isawaitable(res2):
                await res2
            return True
        except Exception as exc:
            logger.warning("Redis dedupe check failed (%s): %s", key, exc)
            return True

    @staticmethod
    async def quarantine_packet(
        db: AsyncSession,
        *,
        company_id: Optional[int],
        device_id: str,
        external_event_key: str,
        raw_payload: Dict[str, Any],
        failure_stage: str,
        error_code: str,
        error_detail: Optional[str],
        occurred_at: Optional[datetime],
        received_at: datetime,
        create_dlq_row: bool = True,
    ) -> Optional[str]:
        if not create_dlq_row:
            return None
        if company_id is not None:
            await bind_session_tenant(db, company_id)
        safe_raw = json.loads(json.dumps(raw_payload, default=str))
        dlq = TelemetryDeadLetterItem(
            id=uuid.uuid4(),
            company_id=company_id,
            device_id=(device_id or "UNKNOWN")[:128],
            external_event_key=external_event_key[:64],
            raw_payload=safe_raw,
            failure_stage=failure_stage[:32],
            error_code=error_code[:64],
            error_detail=(error_detail or "")[:500] or None,
            retry_count=0,
            status="QUARANTINED",
            occurred_at=occurred_at,
            received_at=received_at,
        )
        # Use a savepoint so nullable company_id under strict PostgreSQL RLS
        # fails gracefully without rolling back or breaking webhook HTTP 200.
        try:
            async with db.begin_nested():
                db.add(dlq)
                await db.flush()
            return str(dlq.id)
        except Exception as exc:
            logger.warning(
                "Skipped DLQ DB insert (company_id=%s, error_code=%s): %s",
                company_id,
                error_code,
                exc,
            )
            return None

    @classmethod
    async def ingest_single_packet(
        cls,
        *,
        db: AsyncSession,
        raw_packet: Any,
        allow_registration_only: bool = False,
        expected_company_id: Optional[int] = None,
        redis_client: Any = None,
        max_age_days: int = DEFAULT_MAX_AGE_DAYS,
        replay_mode: bool = False,
        create_dlq_row: bool = True,
        require_vehicle_mapping: bool = True,
        ingested_at: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """
        Process a single telemetry packet through:
        1. Schema validation
        2. Device / Vehicle resolution (tenant-scoped when expected_company_id is set)
        3. Two-layer deduplication (Redis SET NX + OES unique index)
        4. Physics sanity checks -> DLQ quarantine
        5. Monotonic projection updates (`VehicleCurrentLocation`, `FuelState`, `Vehicle`)
           + immutable `OperationalEvent` append
        """
        now = to_utc(ingested_at) or datetime.now(timezone.utc)
        raw_dict: Dict[str, Any] = (
            dict(raw_packet) if isinstance(raw_packet, dict) else {"raw": str(raw_packet)}
        )

        # ------------------------------------------------------------------
        # 1. Schema Extraction & Validation
        # ------------------------------------------------------------------
        device_ident = str(
            raw_dict.get("device_imei")
            or raw_dict.get("device_id")
            or raw_dict.get("imei")
            or ""
        ).strip()
        veh_reg = (
            str(raw_dict.get("vehicle_registration") or "").strip()
            if raw_dict.get("vehicle_registration")
            else None
        )
        packet_type = str(
            raw_dict.get("packet_type")
            or (
                raw_dict.get("source_metadata", {}).get("packet_type")
                if isinstance(raw_dict.get("source_metadata"), dict)
                else None
            )
            or "LOCATION"
        ).strip().upper()[:32]

        occ_dt = to_utc(raw_dict.get("occurred_at") or raw_dict.get("timestamp"))
        raw_lat = raw_dict.get("latitude") if raw_dict.get("latitude") is not None else raw_dict.get("lat")
        raw_lng = raw_dict.get("longitude") if raw_dict.get("longitude") is not None else raw_dict.get("lng")

        raw_cid = expected_company_id if expected_company_id is not None else raw_dict.get("company_id")
        try:
            hint_company_id = int(raw_cid) if raw_cid is not None else None
        except (TypeError, ValueError):
            hint_company_id = None
        if hint_company_id is not None:
            await bind_session_tenant(db, hint_company_id)

        fallback_key = compute_external_event_key(
            company_id=hint_company_id,
            device_id=device_ident or veh_reg or "UNKNOWN",
            packet_type=packet_type,
            occurred_at=occ_dt,
            raw_payload=raw_dict,
        )

        if (not device_ident and not veh_reg) or occ_dt is None:
            dlq_id = await cls.quarantine_packet(
                db,
                company_id=hint_company_id,
                device_id=device_ident or veh_reg or "UNKNOWN",
                external_event_key=fallback_key,
                raw_payload=raw_dict,
                failure_stage="SCHEMA",
                error_code="MISSING_REQUIRED_FIELDS",
                error_detail="Telemetry packet missing device_id/device_imei or valid occurred_at/timestamp.",
                occurred_at=occ_dt,
                received_at=now,
                create_dlq_row=create_dlq_row,
            )
            return {
                "status": "quarantined",
                "reason": "missing_required_fields",
                "failure_stage": "SCHEMA",
                "error_code": "MISSING_REQUIRED_FIELDS",
                "dlq_id": dlq_id,
                "timestamp": occ_dt,
                "external_event_key": fallback_key,
            }

        try:
            lat = float(raw_lat)
            lng = float(raw_lng)
            if math.isnan(lat) or math.isinf(lat) or math.isnan(lng) or math.isinf(lng):
                raise ValueError("NaN/Inf coordinate")
        except (TypeError, ValueError):
            dlq_id = await cls.quarantine_packet(
                db,
                company_id=hint_company_id,
                device_id=device_ident or veh_reg or "UNKNOWN",
                external_event_key=fallback_key,
                raw_payload=raw_dict,
                failure_stage="SCHEMA",
                error_code="INVALID_COORDINATES",
                error_detail="Latitude/longitude missing or non-numeric.",
                occurred_at=occ_dt,
                received_at=now,
                create_dlq_row=create_dlq_row,
            )
            return {
                "status": "quarantined",
                "reason": "invalid_coordinates",
                "failure_stage": "SCHEMA",
                "error_code": "INVALID_COORDINATES",
                "dlq_id": dlq_id,
                "timestamp": occ_dt,
                "external_event_key": fallback_key,
            }

        if abs(lat) > 90.0 or abs(lng) > 180.0:
            dlq_id = await cls.quarantine_packet(
                db,
                company_id=hint_company_id,
                device_id=device_ident or veh_reg or "UNKNOWN",
                external_event_key=fallback_key,
                raw_payload=raw_dict,
                failure_stage="SCHEMA",
                error_code="INVALID_COORDINATES",
                error_detail=f"Coordinates ({lat}, {lng}) out of WGS84 bounds.",
                occurred_at=occ_dt,
                received_at=now,
                create_dlq_row=create_dlq_row,
            )
            return {
                "status": "invalid",
                "reason": "invalid_coordinates",
                "failure_stage": "SCHEMA",
                "error_code": "INVALID_COORDINATES",
                "dlq_id": dlq_id,
                "timestamp": occ_dt,
                "external_event_key": fallback_key,
            }

        # ------------------------------------------------------------------
        # 2. Clock Skew Check (before heavy DB/vehicle lookups if obvious)
        # ------------------------------------------------------------------
        speed = _extract_optional_float(raw_dict, "speed")
        raw_speed_unit = (
            str(
                raw_dict.get("speed_unit")
                or (
                    raw_dict.get("source_metadata", {}).get("speed_unit")
                    if isinstance(raw_dict.get("source_metadata"), dict)
                    else ""
                )
                or ""
            )
            .strip()
            .lower()
        )
        if speed is not None and raw_speed_unit in ("km/h", "kmh", "kph"):
            speed = round(speed / 3.6, 3)
        heading = _extract_optional_float(raw_dict, "heading", "course")
        accuracy = _extract_optional_float(raw_dict, "accuracy")
        odometer = _extract_optional_float(raw_dict, "odometer", "odometer_km")
        fuel_level = _extract_optional_float(raw_dict, "fuel_level", "fuel_liters")
        ignition = raw_dict.get("ignition_status")
        if ignition is None and isinstance(raw_dict.get("source_metadata"), dict):
            ignition = raw_dict["source_metadata"].get("ignition_status")

        # Resolve device & vehicle first so DLQ rows get company_id whenever known
        vehicle: Optional[Vehicle] = None
        asset: Optional[Asset] = None
        device_db_id: Optional[int] = None
        company_id: Optional[int] = hint_company_id

        if device_ident:
            asset_filters = [
                or_(Asset.imei == device_ident, Asset.serial_number == device_ident),
                Asset.asset_type == AssetType.GPS_DEVICE,
            ]
            if expected_company_id is not None:
                asset_filters.append(Asset.company_id == int(expected_company_id))
            assets = (
                await db.execute(select(Asset).where(and_(*asset_filters)))
            ).scalars().all()

            if len(assets) == 1:
                asset = assets[0]
            elif len(assets) > 1:
                installed = [
                    a
                    for a in assets
                    if a.installation_status == AssetInstallationStatus.INSTALLED
                    and a.current_vehicle_id is not None
                ]
                if veh_reg:
                    v_match = (
                        await db.execute(
                            select(Vehicle).where(Vehicle.registration_number == veh_reg)
                        )
                    ).scalars().first()
                    if v_match:
                        reg_matches = [
                            a for a in (installed or assets) if a.current_vehicle_id == v_match.id
                        ]
                        if len(reg_matches) == 1:
                            asset = reg_matches[0]
                elif len(installed) == 1:
                    asset = installed[0]
                if asset is None:
                    dlq_id = await cls.quarantine_packet(
                        db,
                        company_id=hint_company_id,
                        device_id=device_ident,
                        external_event_key=fallback_key,
                        raw_payload=raw_dict,
                        failure_stage="UNMAPPED_DEVICE",
                        error_code="AMBIGUOUS_DEVICE",
                        error_detail="Multiple assets matched device_id without disambiguating vehicle.",
                        occurred_at=occ_dt,
                        received_at=now,
                        create_dlq_row=create_dlq_row,
                    )
                    return {
                        "status": "ambiguous_device",
                        "reason": "ambiguous_device",
                        "failure_stage": "UNMAPPED_DEVICE",
                        "error_code": "AMBIGUOUS_DEVICE",
                        "dlq_id": dlq_id,
                        "timestamp": occ_dt,
                    }

            if asset is not None:
                device_db_id = asset.id
                company_id = asset.company_id
                await bind_session_tenant(db, company_id)
                if asset.current_vehicle_id is not None:
                    vehicle = await db.get(Vehicle, asset.current_vehicle_id)
                    if vehicle is not None and (
                        expected_company_id is not None
                        and vehicle.company_id != int(expected_company_id)
                    ):
                        vehicle = None
                elif not require_vehicle_mapping:
                    # Legacy behavior for existing unassigned asset heartbeat tests
                    asset.last_communication_at = occ_dt
                    asset.last_known_lat = lat
                    asset.last_known_lng = lng
                    if speed is not None:
                        asset.last_known_speed = speed
                    if heading is not None:
                        asset.last_known_heading = heading
                    if ignition is not None:
                        asset.last_known_ignition = bool(ignition)
                    batt = _extract_optional_float(raw_dict, "battery_level", "battery")
                    if batt is not None:
                        asset.last_known_battery = batt
                    asset.connection_status = ConnectionStatus.CONNECTED.value
                    asset.operational_status = AssetOperationalStatus.OK
                    return {
                        "status": "accepted_unassigned",
                        "timestamp": occ_dt,
                        "company_id": company_id,
                    }
        elif veh_reg and allow_registration_only:
            v_filters = [Vehicle.registration_number == veh_reg]
            if expected_company_id is not None:
                v_filters.append(Vehicle.company_id == int(expected_company_id))
            vehicle = (await db.execute(select(Vehicle).where(and_(*v_filters)))).scalars().first()
            if vehicle is not None:
                company_id = vehicle.company_id
                await bind_session_tenant(db, company_id)

        # Check double-specified registration consistency
        if vehicle is not None and veh_reg and vehicle.registration_number != veh_reg:
            dlq_id = await cls.quarantine_packet(
                db,
                company_id=vehicle.company_id,
                device_id=device_ident or veh_reg,
                external_event_key=fallback_key,
                raw_payload=raw_dict,
                failure_stage="UNMAPPED_DEVICE",
                error_code="DEVICE_VEHICLE_MISMATCH",
                error_detail="Registered device vehicle differs from provided vehicle_registration.",
                occurred_at=occ_dt,
                received_at=now,
                create_dlq_row=create_dlq_row,
            )
            return {
                "status": "device_vehicle_mismatch",
                "reason": "device_vehicle_mismatch",
                "failure_stage": "UNMAPPED_DEVICE",
                "error_code": "DEVICE_VEHICLE_MISMATCH",
                "dlq_id": dlq_id,
                "timestamp": occ_dt,
            }

        if vehicle is None or vehicle.status != VehicleStatus.ACTIVE:
            dlq_id = await cls.quarantine_packet(
                db,
                company_id=company_id,
                device_id=device_ident or veh_reg or "UNKNOWN",
                external_event_key=fallback_key,
                raw_payload=raw_dict,
                failure_stage="UNMAPPED_DEVICE",
                error_code="UNMAPPED_DEVICE",
                error_detail="Device is not linked to an active vehicle.",
                occurred_at=occ_dt,
                received_at=now,
                create_dlq_row=create_dlq_row,
            )
            return {
                "status": "quarantined",
                "reason": "unknown_device",
                "failure_stage": "UNMAPPED_DEVICE",
                "error_code": "UNMAPPED_DEVICE",
                "dlq_id": dlq_id,
                "timestamp": occ_dt,
                "external_event_key": fallback_key,
            }

        company_id = int(vehicle.company_id)
        await bind_session_tenant(db, company_id)
        external_event_key = compute_external_event_key(
            company_id=company_id,
            device_id=device_ident or f"veh:{vehicle.id}",
            packet_type=packet_type,
            occurred_at=occ_dt,
            raw_payload=raw_dict,
        )

        # ------------------------------------------------------------------
        # 3. Layer-1 Edge Deduplication (Redis SET NX EX 172800)
        # ------------------------------------------------------------------
        if not replay_mode:
            is_fresh = await cls._acquire_redis_seen(redis_client, company_id, external_event_key)
            if not is_fresh:
                return {
                    "status": "duplicate_ignored",
                    "reason": "redis_dedupe",
                    "external_event_key": external_event_key,
                    "timestamp": occ_dt,
                    "vehicle_id": vehicle.id,
                    "company_id": company_id,
                }

        # ------------------------------------------------------------------
        # 4. Physics Sanity Quarantine Checks
        # ------------------------------------------------------------------
        if lat == 0.0 and lng == 0.0:
            dlq_id = await cls.quarantine_packet(
                db,
                company_id=company_id,
                device_id=device_ident or f"veh:{vehicle.id}",
                external_event_key=external_event_key,
                raw_payload=raw_dict,
                failure_stage="PHYSICS_SANITY",
                error_code="NULL_ISLAND_COORDINATES",
                error_detail="Coordinates (0.0, 0.0) quarantined as null-island.",
                occurred_at=occ_dt,
                received_at=now,
                create_dlq_row=create_dlq_row,
            )
            return {
                "status": "quarantined",
                "reason": "null_island_coordinates",
                "failure_stage": "PHYSICS_SANITY",
                "error_code": "NULL_ISLAND_COORDINATES",
                "dlq_id": dlq_id,
                "timestamp": occ_dt,
                "external_event_key": external_event_key,
            }

        if occ_dt > now + MAX_FUTURE_SKEW:
            dlq_id = await cls.quarantine_packet(
                db,
                company_id=company_id,
                device_id=device_ident or f"veh:{vehicle.id}",
                external_event_key=external_event_key,
                raw_payload=raw_dict,
                failure_stage="PHYSICS_SANITY",
                error_code="FUTURE_CLOCK_SKEW",
                error_detail=f"Packet timestamp {occ_dt.isoformat()} exceeds +5 minute skew.",
                occurred_at=occ_dt,
                received_at=now,
                create_dlq_row=create_dlq_row,
            )
            return {
                "status": "invalid",
                "reason": "future_timestamp",
                "failure_stage": "PHYSICS_SANITY",
                "error_code": "FUTURE_CLOCK_SKEW",
                "dlq_id": dlq_id,
                "timestamp": occ_dt,
                "external_event_key": external_event_key,
            }

        if occ_dt < now - timedelta(days=max_age_days):
            dlq_id = await cls.quarantine_packet(
                db,
                company_id=company_id,
                device_id=device_ident or f"veh:{vehicle.id}",
                external_event_key=external_event_key,
                raw_payload=raw_dict,
                failure_stage="PHYSICS_SANITY",
                error_code="STALE_CLOCK_SKEW",
                error_detail=f"Packet timestamp {occ_dt.isoformat()} older than {max_age_days} days.",
                occurred_at=occ_dt,
                received_at=now,
                create_dlq_row=create_dlq_row,
            )
            return {
                "status": "invalid",
                "reason": "stale_timestamp",
                "failure_stage": "PHYSICS_SANITY",
                "error_code": "STALE_CLOCK_SKEW",
                "dlq_id": dlq_id,
                "timestamp": occ_dt,
                "external_event_key": external_event_key,
            }

        # Odometer rollback check (when packet timestamp >= last odometer update)
        if odometer is not None and vehicle.current_odometer is not None:
            last_odo_ts = to_utc(vehicle.last_odometer_update_at)
            if last_odo_ts is None or last_odo_ts <= occ_dt:
                if odometer < float(vehicle.current_odometer) - ODOMETER_ROLLBACK_TOLERANCE_KM:
                    dlq_id = await cls.quarantine_packet(
                        db,
                        company_id=company_id,
                        device_id=device_ident or f"veh:{vehicle.id}",
                        external_event_key=external_event_key,
                        raw_payload=raw_dict,
                        failure_stage="PHYSICS_SANITY",
                        error_code="ODOMETER_ROLLBACK",
                        error_detail=(
                            f"Reported odometer {odometer:.1f} km rolled back below "
                            f"{float(vehicle.current_odometer):.1f} km - 5.0 km."
                        ),
                        occurred_at=occ_dt,
                        received_at=now,
                        create_dlq_row=create_dlq_row,
                    )
                    return {
                        "status": "quarantined",
                        "reason": "odometer_rollback",
                        "failure_stage": "PHYSICS_SANITY",
                        "error_code": "ODOMETER_ROLLBACK",
                        "dlq_id": dlq_id,
                        "timestamp": occ_dt,
                        "external_event_key": external_event_key,
                    }

        # Teleportation check against closest strictly prior verified ping
        current_loc = (
            await db.execute(
                select(VehicleCurrentLocation).where(
                    VehicleCurrentLocation.vehicle_id == vehicle.id,
                    VehicleCurrentLocation.source == LocationSource.HARDWARE_GPS.value,
                )
            )
        ).scalars().first()

        prev_coords: Optional[tuple[float, float, datetime]] = None
        if current_loc is not None:
            cur_ts = to_utc(current_loc.last_timestamp)
            if cur_ts is not None and cur_ts < occ_dt:
                prev_coords = (float(current_loc.latitude), float(current_loc.longitude), cur_ts)

        if prev_coords is None and current_loc is not None:
            prior_loc = (
                await db.execute(
                    select(VehicleLocation)
                    .where(
                        VehicleLocation.company_id == company_id,
                        VehicleLocation.vehicle_id == vehicle.id,
                        VehicleLocation.timestamp < occ_dt,
                    )
                    .order_by(VehicleLocation.timestamp.desc())
                    .limit(1)
                )
            ).scalars().first()
            if prior_loc is not None:
                p_ts = to_utc(prior_loc.timestamp)
                if p_ts is not None:
                    prev_coords = (float(prior_loc.latitude), float(prior_loc.longitude), p_ts)

        anchor_recovered = False
        if prev_coords is not None:
            dt_sec = (occ_dt - prev_coords[2]).total_seconds()
            if dt_sec > 0:
                dist_km = haversine_distance_meters(prev_coords[0], prev_coords[1], lat, lng) / 1000.0
                implied_kmh = dist_km / (dt_sec / 3600.0)
                if implied_kmh > MAX_IMPLIED_SPEED_KMH:
                    # Poisoned anchor guard: if old anchor is stale and consecutive
                    # quarantined pings agree physically with this ping, recover anchor.
                    if (occ_dt - prev_coords[2]) >= ANCHOR_RECOVERY_STALENESS:
                        dev_key = (device_ident or f"veh:{vehicle.id}")[:128]
                        recent_q = (
                            await db.execute(
                                select(TelemetryDeadLetterItem)
                                .where(
                                    TelemetryDeadLetterItem.company_id == company_id,
                                    TelemetryDeadLetterItem.device_id == dev_key,
                                    TelemetryDeadLetterItem.error_code == "IMPOSSIBLE_TELEPORTATION",
                                    TelemetryDeadLetterItem.status == "QUARANTINED",
                                )
                                .order_by(TelemetryDeadLetterItem.occurred_at.desc())
                                .limit(3)
                            )
                        ).scalars().all()
                        for q_item in recent_q:
                            q_ts = to_utc(q_item.occurred_at)
                            q_raw = q_item.raw_payload or {}
                            q_lat_raw = q_raw.get("latitude") if q_raw.get("latitude") is not None else q_raw.get("lat")
                            q_lng_raw = q_raw.get("longitude") if q_raw.get("longitude") is not None else q_raw.get("lng")
                            if q_ts is None or q_lat_raw is None or q_lng_raw is None:
                                continue
                            q_dt_sec = (occ_dt - q_ts).total_seconds()
                            if 0 < q_dt_sec <= ANCHOR_CONSENSUS_WINDOW.total_seconds():
                                try:
                                    q_dist_km = haversine_distance_meters(
                                        float(q_lat_raw), float(q_lng_raw), lat, lng
                                    ) / 1000.0
                                    if (q_dist_km / (q_dt_sec / 3600.0)) <= MAX_IMPLIED_SPEED_KMH:
                                        anchor_recovered = True
                                        break
                                except (TypeError, ValueError):
                                    continue

                    if not anchor_recovered:
                        dlq_id = await cls.quarantine_packet(
                            db,
                            company_id=company_id,
                            device_id=device_ident or f"veh:{vehicle.id}",
                            external_event_key=external_event_key,
                            raw_payload=raw_dict,
                            failure_stage="PHYSICS_SANITY",
                            error_code="IMPOSSIBLE_TELEPORTATION",
                            error_detail=(
                                f"Implied speed {implied_kmh:.1f} km/h ({dist_km:.1f} km in "
                                f"{dt_sec:.0f}s) exceeds {MAX_IMPLIED_SPEED_KMH:.0f} km/h."
                            ),
                            occurred_at=occ_dt,
                            received_at=now,
                            create_dlq_row=create_dlq_row,
                        )
                        return {
                            "status": "quarantined",
                            "reason": "impossible_teleportation",
                            "failure_stage": "PHYSICS_SANITY",
                            "error_code": "IMPOSSIBLE_TELEPORTATION",
                            "dlq_id": dlq_id,
                            "timestamp": occ_dt,
                            "external_event_key": external_event_key,
                        }

        # ------------------------------------------------------------------
        # 5. Layer-2 DB Dedupe Pre-Check + Monotonic Projections
        # ------------------------------------------------------------------
        dup_oe = (
            await db.execute(
                select(OperationalEvent.id)
                .where(
                    OperationalEvent.company_id == company_id,
                    OperationalEvent.external_event_key == external_event_key,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if dup_oe is not None:
            return {
                "status": "duplicate",
                "reason": "db_dedupe",
                "external_event_key": external_event_key,
                "timestamp": occ_dt,
                "vehicle_id": vehicle.id,
                "company_id": company_id,
            }

        is_late_arrival = (now - occ_dt) > LATE_ARRIVAL_THRESHOLD
        identity = str(device_db_id) if device_db_id else f"reg:{vehicle.registration_number}"
        utc_str = occ_dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        seq_no = raw_dict.get("sequence_number")
        seq_suffix = f":{seq_no}" if seq_no is not None else ""
        fp = hashlib.sha256(
            f"{LocationSource.HARDWARE_GPS.value}:{identity}:{utc_str}:{lat:.6f}:{lng:.6f}{seq_suffix}".encode("utf-8")
        ).hexdigest()

        dup_fp = (
            await db.execute(
                select(VehicleLocation.id).where(VehicleLocation.event_fingerprint == fp).limit(1)
            )
        ).scalar_one_or_none()
        if dup_fp is not None:
            return {
                "status": "duplicate",
                "reason": "fingerprint_dedupe",
                "external_event_key": external_event_key,
                "timestamp": occ_dt,
                "vehicle_id": vehicle.id,
                "company_id": company_id,
            }

        source_meta = dict(raw_dict.get("source_metadata") or {})
        if ignition is not None:
            source_meta["ignition_status"] = bool(ignition)

        try:
            async with db.begin_nested():
                db_loc = VehicleLocation(
                    vehicle_id=vehicle.id,
                    company_id=company_id,
                    device_id=device_db_id,
                    latitude=lat,
                    longitude=lng,
                    speed=speed,
                    heading=heading,
                    accuracy=accuracy,
                    timestamp=occ_dt,
                    source=LocationSource.HARDWARE_GPS,
                    event_fingerprint=fp,
                    source_metadata=source_meta or None,
                )
                db.add(db_loc)
                await db.flush()

                # Append immutable OperationalEvent (even when out-of-order!)
                ev_payload: Dict[str, Any] = {
                    "vehicle_id": vehicle.id,
                    "company_id": company_id,
                    "source": LocationSource.HARDWARE_GPS.value,
                    "latitude": lat,
                    "longitude": lng,
                    "speed": speed,
                    "heading": heading,
                    "accuracy": accuracy,
                    "location_timestamp": occ_dt.isoformat(),
                    "received_at": now.isoformat(),
                }
                if fuel_level is not None:
                    ev_payload["fuel_level"] = fuel_level
                if odometer is not None:
                    ev_payload["odometer"] = odometer

                op_event = OperationalEvent(
                    id=uuid.uuid4(),
                    company_id=company_id,
                    external_event_key=external_event_key,
                    event_type=EventType.POSITION_RECORDED,
                    entity_type=EntityType.VEHICLE,
                    entity_id=str(vehicle.id),
                    occurred_at=occ_dt,
                    capture_method=CaptureMethod.TELEMATICS,
                    verification_status=OESVerificationStatus.VERIFIED,
                    created_by=str(device_db_id) if device_db_id else (device_ident or "telematics"),
                    payload=ev_payload,
                    event_metadata={
                        "device_id": device_ident or str(device_db_id or ""),
                        "external_event_key": external_event_key,
                        "is_late_arrival": is_late_arrival,
                        "replay_mode": replay_mode,
                        "packet_type": packet_type,
                    },
                )
                db.add(op_event)
                await db.flush()

                outbox_payload = OperationalEventResponse.model_validate(op_event).model_dump(mode="json")
                db.add(
                    OutboxEvent(
                        topic=settings.KAFKA_OPERATIONAL_EVENTS_TOPIC,
                        payload=outbox_payload,
                        event_id=str(op_event.id),
                        status=OutboxStatus.PENDING,
                    )
                )

                # Monotonic Watermark 1: VehicleCurrentLocation
                if current_loc is None:
                    db.add(
                        VehicleCurrentLocation(
                            vehicle_id=vehicle.id,
                            source=LocationSource.HARDWARE_GPS,
                            latitude=lat,
                            longitude=lng,
                            speed=speed,
                            heading=heading,
                            accuracy=accuracy,
                            last_timestamp=occ_dt,
                            last_received_at=now,
                            device_id=device_db_id,
                            source_metadata=source_meta or None,
                        )
                    )
                elif anchor_recovered or to_utc(current_loc.last_event_at) is None or to_utc(current_loc.last_event_at) <= occ_dt:
                    current_loc.latitude = lat
                    current_loc.longitude = lng
                    current_loc.speed = speed
                    current_loc.heading = heading
                    current_loc.accuracy = accuracy
                    current_loc.last_timestamp = occ_dt
                    current_loc.last_received_at = now
                    current_loc.device_id = device_db_id
                    current_loc.source_metadata = source_meta or None
                else:
                    current_loc.last_received_at = now

                # Sync Vehicle cache monotonically when attributes exist
                veh_ts_attr = (
                    "last_known_at"
                    if hasattr(vehicle, "last_known_at")
                    else ("last_location_at" if hasattr(vehicle, "last_location_at") else None)
                )
                if veh_ts_attr is not None:
                    existing_v_ts = to_utc(getattr(vehicle, veh_ts_attr))
                    if anchor_recovered or existing_v_ts is None or existing_v_ts <= occ_dt:
                        if hasattr(vehicle, "last_known_lat"):
                            vehicle.last_known_lat = lat
                        if hasattr(vehicle, "last_known_lng"):
                            vehicle.last_known_lng = lng
                        setattr(vehicle, veh_ts_attr, occ_dt)
                        if hasattr(vehicle, "last_location_source"):
                            vehicle.last_location_source = LocationSource.HARDWARE_GPS.value

                # Monotonic Watermark 2: FuelState (if packet carried fuel_level)
                if fuel_level is not None:
                    existing_fuel = (
                        await db.execute(
                            select(FuelState).where(FuelState.vehicle_id == vehicle.id)
                        )
                    ).scalar_one_or_none()
                    if existing_fuel is None:
                        db.add(
                            FuelState(
                                vehicle_id=vehicle.id,
                                current_level=fuel_level,
                                source=FuelSource.SENSOR,
                                reliability=FuelStateReliability.HIGH,
                                last_operational_event_id=str(op_event.id),
                                last_event_at=occ_dt,
                            )
                        )
                    else:
                        f_ts = to_utc(existing_fuel.last_event_at)
                        if f_ts is None or f_ts < occ_dt:
                            existing_fuel.current_level = fuel_level
                            existing_fuel.source = FuelSource.SENSOR
                            existing_fuel.reliability = FuelStateReliability.HIGH
                            existing_fuel.last_operational_event_id = str(op_event.id)
                            existing_fuel.last_event_at = occ_dt

                # Monotonic Watermark 3: Vehicle odometer + Asset communication state
                if odometer is not None:
                    last_odo_ts = to_utc(vehicle.last_odometer_update_at)
                    if last_odo_ts is None or last_odo_ts < occ_dt:
                        vehicle.current_odometer = odometer
                        vehicle.last_odometer_update_at = occ_dt

                if asset is not None:
                    asset_ts = to_utc(asset.last_communication_at)
                    if anchor_recovered or asset_ts is None or asset_ts <= occ_dt:
                        asset.last_communication_at = occ_dt
                        asset.last_known_lat = lat
                        asset.last_known_lng = lng
                        if speed is not None:
                            asset.last_known_speed = speed
                        if heading is not None:
                            asset.last_known_heading = heading
                        if ignition is not None:
                            asset.last_known_ignition = bool(ignition)
                        batt = _extract_optional_float(raw_dict, "battery_level", "battery")
                        if batt is not None:
                            asset.last_known_battery = batt
                    asset.connection_status = ConnectionStatus.CONNECTED.value
                    asset.operational_status = AssetOperationalStatus.OK

        except IntegrityError as exc:
            err_msg = str(exc).lower()
            if "uq_operational_events_company_external_key" in err_msg or "external_event_key" in err_msg:
                return {
                    "status": "duplicate",
                    "reason": "db_unique_constraint",
                    "external_event_key": external_event_key,
                    "timestamp": occ_dt,
                    "vehicle_id": vehicle.id,
                    "company_id": company_id,
                }
            if "event_fingerprint" in err_msg:
                return {
                    "status": "duplicate",
                    "reason": "fingerprint_unique_constraint",
                    "external_event_key": external_event_key,
                    "timestamp": occ_dt,
                    "vehicle_id": vehicle.id,
                    "company_id": company_id,
                }
            dlq_id = await cls.quarantine_packet(
                db,
                company_id=company_id,
                device_id=device_ident or f"veh:{vehicle.id}",
                external_event_key=external_event_key,
                raw_payload=raw_dict,
                failure_stage="TRANSIENT_ERROR",
                error_code="DB_INTEGRITY_ERROR",
                error_detail=str(exc)[:450],
                occurred_at=occ_dt,
                received_at=now,
                create_dlq_row=create_dlq_row,
            )
            return {
                "status": "quarantined",
                "reason": "transient_error",
                "failure_stage": "TRANSIENT_ERROR",
                "error_code": "DB_INTEGRITY_ERROR",
                "dlq_id": dlq_id,
                "timestamp": occ_dt,
            }
        except Exception as exc:
            dlq_id = await cls.quarantine_packet(
                db,
                company_id=company_id,
                device_id=device_ident or f"veh:{vehicle.id}",
                external_event_key=external_event_key,
                raw_payload=raw_dict,
                failure_stage="TRANSIENT_ERROR",
                error_code="INGESTION_EXCEPTION",
                error_detail=str(exc)[:450],
                occurred_at=occ_dt,
                received_at=now,
                create_dlq_row=create_dlq_row,
            )
            return {
                "status": "quarantined",
                "reason": "transient_error",
                "failure_stage": "TRANSIENT_ERROR",
                "error_code": "INGESTION_EXCEPTION",
                "dlq_id": dlq_id,
                "timestamp": occ_dt,
            }

        return {
            "status": "accepted",
            "timestamp": occ_dt,
            "vehicle_id": vehicle.id,
            "company_id": company_id,
            "external_event_key": external_event_key,
            "operational_event_id": str(op_event.id),
            "is_late_arrival": is_late_arrival,
            "replay_mode": replay_mode,
        }
