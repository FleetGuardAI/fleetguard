"""
FleetGuard — ULIP Domain Service (VAHAN, SARATHI, FASTag Toll Reconciliation)

Enforces:
- Strict company_id tenant isolation on all DB queries and Redis cache keys (`company:{cid}:ulip:...`).
- Strict PII minimization before persisting `verified_payload`.
- Immutable `OperationalEvent` emission (`VEHICLE_COMPLIANCE_VERIFIED`, `DRIVER_COMPLIANCE_VERIFIED`,
  `TOLL_CROSSED`) inside the same DB transaction.
- Idempotent FASTag toll reconciliation with trip matching and >25 km GPS ghost-toll detection.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import logging
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import HTTPException, status
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from infrastructure.ulip.ulip_client import ULIPProvider, get_ulip_provider
from models.driver_domain import Driver
from models.location_tracking import VehicleCurrentLocation, VehicleLocation
from models.operational_event import (
    CaptureMethod,
    EntityType,
    EventType,
    VerificationStatus as OESVerificationStatus,
)
from models.trip_domain import Trip, TripStatus
from models.ulip import FastagTollTransaction, ULIPVerificationRecord
from models.vehicle_domain import Vehicle
from repositories.operational_event_repository import OperationalEventRepository
from schemas.ulip import (
    FastagReconcileResponse,
    FastagTollOut,
    ULIPVerificationOut,
)
from services.cache_service import cache_service
from services.watchtower_service import WatchtowerService
from utils.geo_analytics import haversine_distance_meters

logger = logging.getLogger("fleetguard.services.ulip")

VAHAN_CACHE_TTL_SECONDS = 24 * 3600  # 24 hours
SARATHI_CACHE_TTL_SECONDS = 7 * 24 * 3600  # 7 days
EXPIRING_SOON_DAYS = 15
GHOST_TOLL_DISTANCE_METERS = 25000.0  # 25 km
TOLL_GPS_WINDOW_SECONDS = 30 * 60  # +/- 30 min

_HEAVY_VEHICLE_CLASSES = frozenset({"HEAVY_DUTY", "TRAILER", "TANKER", "HGV", "HMV", "HCV"})
_HEAVY_DL_CLASSES = frozenset({"TRANS", "HMV", "HGV", "HTV", "PSVBUS"})

# Process-local fallback used ONLY when no Redis client is configured/injected.
_ULIP_MEM_CACHE: Dict[str, tuple[float, str]] = {}


def _unwrap_session(db_or_uow: Any) -> AsyncSession:
    session = getattr(db_or_uow, "session", None) or getattr(db_or_uow, "_session", None)
    return session if session is not None else db_or_uow


def _to_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_date_opt(raw: Any) -> Optional[date]:
    if raw is None or raw == "":
        return None
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    s = str(raw).strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def _parse_dt(raw: Any, fallback: datetime) -> datetime:
    if isinstance(raw, datetime):
        return _to_utc(raw) or fallback
    if isinstance(raw, str) and raw.strip():
        try:
            return _to_utc(datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))) or fallback
        except ValueError:
            pass
    return fallback


def _to_verification_out(row: ULIPVerificationRecord, *, cache_hit: bool = False) -> ULIPVerificationOut:
    return ULIPVerificationOut(
        id=str(row.id),
        company_id=row.company_id,
        source=row.source,  # type: ignore[arg-type]
        entity_type=row.entity_type,  # type: ignore[arg-type]
        entity_id=row.entity_id,
        status=row.status,  # type: ignore[arg-type]
        verified_payload=dict(row.verified_payload or {}),
        expires_at=_to_utc(row.expires_at),
        fetched_at=_to_utc(row.fetched_at) or datetime.now(timezone.utc),
        operational_event_id=str(row.operational_event_id) if row.operational_event_id else None,
        cache_hit=cache_hit,
    )


def _to_fastag_out(row: FastagTollTransaction) -> FastagTollOut:
    return FastagTollOut(
        id=str(row.id),
        company_id=row.company_id,
        vehicle_id=row.vehicle_id,
        trip_id=row.trip_id,
        plaza_code=row.plaza_code,
        plaza_name=row.plaza_name,
        plaza_lat=row.plaza_lat,
        plaza_lng=row.plaza_lng,
        toll_amount_inr=float(row.toll_amount_inr),
        crossed_at=_to_utc(row.crossed_at) or datetime.now(timezone.utc),
        external_txn_id=row.external_txn_id,
        reconciliation_status=row.reconciliation_status,  # type: ignore[arg-type]
        operational_event_id=str(row.operational_event_id) if row.operational_event_id else None,
        created_at=_to_utc(row.created_at) or datetime.now(timezone.utc),
    )


class ULIPService:
    """Tenant-scoped ULIP compliance verification and FASTag toll reconciliation."""

    def __init__(
        self,
        db: Any,
        company_id: int,
        provider: Optional[ULIPProvider] = None,
        redis_client: Any = None,
    ) -> None:
        self.uow = db
        self.session: AsyncSession = _unwrap_session(db)
        self.company_id = int(company_id)
        self.redis_client = (
            redis_client
            if redis_client is not None
            else getattr(cache_service, "redis_client", None)
        )
        self.provider: ULIPProvider = (
            provider if provider is not None else get_ulip_provider(redis_client=self.redis_client)
        )

    async def _commit(self) -> None:
        if hasattr(self.uow, "commit"):
            await self.uow.commit()
        else:
            await self.session.commit()

    async def _cache_get_json(self, key: str) -> Optional[Dict[str, Any]]:
        if self.redis_client is not None:
            try:
                raw = self.redis_client.get(key)
                if inspect.isawaitable(raw):
                    raw = await raw
                if raw:
                    text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)
                    data = json.loads(text)
                    if isinstance(data, dict):
                        return data
            except Exception as exc:
                logger.warning("ULIP Redis cache get failed (%s): %s", key, exc)
            return None

        entry = _ULIP_MEM_CACHE.get(key)
        if entry is not None:
            exp, text = entry
            if time.monotonic() < exp:
                return json.loads(text)
            _ULIP_MEM_CACHE.pop(key, None)
        return None

    async def _cache_set_json(self, key: str, payload: Dict[str, Any], ttl_seconds: int) -> None:
        encoded = json.dumps(payload, default=str)
        if self.redis_client is not None:
            try:
                res = self.redis_client.set(key, encoded, ex=ttl_seconds)
                if inspect.isawaitable(res):
                    await res
                return
            except Exception as exc:
                logger.warning("ULIP Redis cache set failed (%s): %s", key, exc)
        _ULIP_MEM_CACHE[key] = (time.monotonic() + ttl_seconds, encoded)

    # ------------------------------------------------------------------
    # 1. VAHAN Vehicle Verification
    # ------------------------------------------------------------------

    async def verify_vehicle_vahan(
        self,
        vehicle_id: int,
        *,
        actor_user_id: Optional[int] = None,
        force_refresh: bool = False,
    ) -> ULIPVerificationOut:
        vehicle = (
            await self.session.execute(
                select(Vehicle).where(
                    Vehicle.id == int(vehicle_id),
                    Vehicle.company_id == self.company_id,
                )
            )
        ).scalar_one_or_none()
        if vehicle is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Vehicle not found.")

        cache_key = f"company:{self.company_id}:ulip:vahan:{vehicle.id}"
        if not force_refresh:
            cached = await self._cache_get_json(cache_key)
            if cached is not None:
                cached["cache_hit"] = True
                return ULIPVerificationOut.model_validate(cached)

        raw = await self.provider.fetch_vahan(vehicle.registration_number)
        rc_status = str(raw.get("rc_status") or raw.get("status") or "UNKNOWN").strip().upper()
        fitness_dt = _parse_date_opt(raw.get("fitness_upto"))
        insurance_dt = _parse_date_opt(raw.get("insurance_upto"))
        permit_dt = _parse_date_opt(raw.get("permit_upto"))
        pucc_dt = _parse_date_opt(raw.get("pucc_upto"))
        vehicle_class = str(raw.get("vehicle_class") or "").strip()[:80] or None

        # Explicit allowlist: strip all raw owner PII (phone, address, father name, etc.)
        scrubbed_payload: Dict[str, Any] = {
            "rc_status": rc_status,
            "fitness_upto": fitness_dt.isoformat() if fitness_dt else None,
            "insurance_upto": insurance_dt.isoformat() if insurance_dt else None,
            "permit_upto": permit_dt.isoformat() if permit_dt else None,
            "pucc_upto": pucc_dt.isoformat() if pucc_dt else None,
            "vehicle_class": vehicle_class,
        }

        now = datetime.now(timezone.utc)
        today = now.date()
        critical_dates = [d for d in (fitness_dt, insurance_dt, permit_dt, pucc_dt) if d is not None]
        earliest_date = min(critical_dates) if critical_dates else None
        expires_at = (
            datetime(earliest_date.year, earliest_date.month, earliest_date.day, tzinfo=timezone.utc)
            if earliest_date
            else None
        )

        if rc_status in {"EXPIRED", "SUSPENDED", "CANCELLED", "BLACKLISTED"} or any(
            d < today for d in critical_dates
        ):
            comp_status = "EXPIRED"
        elif earliest_date is not None and earliest_date <= today + timedelta(days=EXPIRING_SOON_DAYS):
            comp_status = "EXPIRING_SOON"
        else:
            comp_status = "VALID"

        op_event = await OperationalEventRepository(self.session).record_in_transaction(
            company_id=self.company_id,
            event_type=EventType.VEHICLE_COMPLIANCE_VERIFIED,
            entity_type=EntityType.VEHICLE,
            entity_id=str(vehicle.id),
            occurred_at=now,
            capture_method=CaptureMethod.API_INTEGRATION,
            verification_status=OESVerificationStatus.VERIFIED,
            created_by=f"user_{actor_user_id}" if actor_user_id else "ulip_service",
            payload={
                "source": "VAHAN",
                "vehicle_id": vehicle.id,
                "registration_number": vehicle.registration_number,
                "compliance_status": comp_status,
                **scrubbed_payload,
            },
        )

        norm_reg = "".join(ch for ch in vehicle.registration_number.upper() if ch.isalnum())
        rec = ULIPVerificationRecord(
            id=uuid.uuid4(),
            company_id=self.company_id,
            source="VAHAN",
            entity_type="vehicle",
            entity_id=vehicle.id,
            lookup_key_hash=hashlib.sha256(norm_reg.encode("utf-8")).hexdigest(),
            status=comp_status,
            verified_payload=scrubbed_payload,
            expires_at=expires_at,
            fetched_at=now,
            operational_event_id=op_event.id,
        )
        self.session.add(rec)
        await self.session.flush()
        await self._commit()
        await self.session.refresh(rec)

        out = _to_verification_out(rec, cache_hit=False)
        await self._cache_set_json(cache_key, out.model_dump(mode="json"), VAHAN_CACHE_TTL_SECONDS)
        return out

    # ------------------------------------------------------------------
    # 2. SARATHI Driver License Verification
    # ------------------------------------------------------------------

    async def _driver_assigned_to_heavy_vehicle(self, driver_id: int) -> bool:
        assigned_vehicles = (
            await self.session.execute(
                select(Vehicle).where(
                    Vehicle.company_id == self.company_id,
                    Vehicle.assigned_driver_id == driver_id,
                )
            )
        ).scalars().all()

        active_trip_rows = (
            await self.session.execute(
                select(Trip, Vehicle)
                .outerjoin(
                    Vehicle,
                    and_(Vehicle.id == Trip.vehicle_id, Vehicle.company_id == self.company_id),
                )
                .where(
                    Trip.company_id == self.company_id,
                    Trip.driver_id == driver_id,
                    Trip.status.in_(
                        [
                            TripStatus.CREATED,
                            TripStatus.ASSIGNED,
                            TripStatus.ACCEPTED,
                            TripStatus.IN_PROGRESS,
                            TripStatus.DELAYED,
                            TripStatus.PAUSED,
                            TripStatus.ON_HOLD,
                        ]
                    ),
                )
            )
        ).all()

        def _is_heavy(veh: Optional[Vehicle]) -> bool:
            if veh is None:
                return False
            if (veh.vehicle_class or "").strip().upper() in _HEAVY_VEHICLE_CLASSES:
                return True
            if (veh.gross_vehicle_weight_tonnes or 0.0) > 7.5:
                return True
            if (veh.payload_capacity_tonnes or 0.0) > 3.5:
                return True
            return False

        if any(_is_heavy(v) for v in assigned_vehicles):
            return True

        for trip, veh in active_trip_rows:
            if _is_heavy(veh):
                return True
            req_qual = (trip.required_driver_qualification or "").strip().upper()
            req_cls = (trip.required_vehicle_class or "").strip().upper()
            if req_qual in {"HGV", "HMV", "HAZMAT", "TANKER"} or req_cls in _HEAVY_VEHICLE_CLASSES:
                return True
        return False

    async def verify_driver_sarathi(
        self,
        driver_id: int,
        dl_number: str,
        dob: str,
        *,
        actor_user_id: Optional[int] = None,
        force_refresh: bool = False,
    ) -> ULIPVerificationOut:
        driver = (
            await self.session.execute(
                select(Driver).where(
                    Driver.id == int(driver_id),
                    Driver.company_id == self.company_id,
                )
            )
        ).scalar_one_or_none()
        if driver is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Driver not found.")

        cache_key = f"company:{self.company_id}:ulip:sarathi:{driver.id}"
        if not force_refresh:
            cached = await self._cache_get_json(cache_key)
            if cached is not None:
                cached["cache_hit"] = True
                return ULIPVerificationOut.model_validate(cached)

        raw = await self.provider.fetch_sarathi(dl_number, dob)
        dl_status = str(raw.get("dl_status") or raw.get("status") or "UNKNOWN").strip().upper()
        val_nt = _parse_date_opt(raw.get("validity_nt"))
        val_tr = _parse_date_opt(raw.get("validity_tr"))
        raw_classes = raw.get("vehicle_classes") or []
        vehicle_classes = [str(c).strip().upper() for c in raw_classes if str(c).strip()]

        # Strict PII minimization: ONLY store compliance status, validity dates, and classes
        scrubbed_payload: Dict[str, Any] = {
            "dl_status": dl_status,
            "validity_nt": val_nt.isoformat() if val_nt else None,
            "validity_tr": val_tr.isoformat() if val_tr else None,
            "vehicle_classes": vehicle_classes,
        }

        now = datetime.now(timezone.utc)
        today = now.date()
        valid_dates = [d for d in (val_tr, val_nt) if d is not None]
        effective_expiry = val_tr or (min(valid_dates) if valid_dates else None)
        expires_at = (
            datetime(
                effective_expiry.year,
                effective_expiry.month,
                effective_expiry.day,
                tzinfo=timezone.utc,
            )
            if effective_expiry
            else None
        )

        needs_heavy = await self._driver_assigned_to_heavy_vehicle(driver.id)
        has_heavy_class = bool(set(vehicle_classes) & _HEAVY_DL_CLASSES)

        if dl_status in {"EXPIRED", "SUSPENDED", "REVOKED", "CANCELLED"} or (
            effective_expiry is not None and effective_expiry < today
        ):
            comp_status = "EXPIRED"
        elif needs_heavy and not has_heavy_class:
            comp_status = "MISMATCH"
            scrubbed_payload["mismatch_reason"] = (
                "CLASS_MISMATCH: Driver assigned to heavy commercial vehicle without TRANS/HMV endorsement."
            )
        elif effective_expiry is not None and effective_expiry <= today + timedelta(days=EXPIRING_SOON_DAYS):
            comp_status = "EXPIRING_SOON"
        else:
            comp_status = "VALID"

        op_event = await OperationalEventRepository(self.session).record_in_transaction(
            company_id=self.company_id,
            event_type=EventType.DRIVER_COMPLIANCE_VERIFIED,
            entity_type=EntityType.DRIVER,
            entity_id=str(driver.id),
            occurred_at=now,
            capture_method=CaptureMethod.API_INTEGRATION,
            verification_status=(
                OESVerificationStatus.DISPUTED
                if comp_status in ("MISMATCH", "EXPIRED")
                else OESVerificationStatus.VERIFIED
            ),
            created_by=f"user_{actor_user_id}" if actor_user_id else "ulip_service",
            payload={
                "source": "SARATHI",
                "driver_id": driver.id,
                "compliance_status": comp_status,
                **scrubbed_payload,
            },
        )

        dl_norm = "".join(ch for ch in dl_number.upper() if ch.isalnum())
        key_hash = hashlib.sha256(f"{dl_norm}:{dob.strip()}".encode("utf-8")).hexdigest()
        rec = ULIPVerificationRecord(
            id=uuid.uuid4(),
            company_id=self.company_id,
            source="SARATHI",
            entity_type="driver",
            entity_id=driver.id,
            lookup_key_hash=key_hash,
            status=comp_status,
            verified_payload=scrubbed_payload,
            expires_at=expires_at,
            fetched_at=now,
            operational_event_id=op_event.id,
        )
        self.session.add(rec)
        await self.session.flush()
        await self._commit()
        await self.session.refresh(rec)

        out = _to_verification_out(rec, cache_hit=False)
        await self._cache_set_json(cache_key, out.model_dump(mode="json"), SARATHI_CACHE_TTL_SECONDS)
        return out

    # ------------------------------------------------------------------
    # 3. FASTag Toll Reconciliation
    # ------------------------------------------------------------------

    async def reconcile_fastag_tolls(
        self,
        vehicle_id: int,
        lookback_hours: int = 24,
        *,
        actor_user_id: Optional[int] = None,
    ) -> FastagReconcileResponse:
        vehicle = (
            await self.session.execute(
                select(Vehicle).where(
                    Vehicle.id == int(vehicle_id),
                    Vehicle.company_id == self.company_id,
                )
            )
        ).scalar_one_or_none()
        if vehicle is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Vehicle not found.")

        now = datetime.now(timezone.utc)
        from_dt = now - timedelta(hours=int(lookback_hours))
        raw_txns = await self.provider.fetch_fastag_transactions(
            vehicle.registration_number,
            from_dt=from_dt,
            to_dt=now,
        )

        candidate_ids = [
            str(t.get("external_txn_id") or "").strip()
            for t in raw_txns
            if str(t.get("external_txn_id") or "").strip()
        ]
        existing_ids: set[str] = set()
        if candidate_ids:
            existing_ids = set(
                (
                    await self.session.execute(
                        select(FastagTollTransaction.external_txn_id).where(
                            FastagTollTransaction.company_id == self.company_id,
                            FastagTollTransaction.external_txn_id.in_(candidate_ids),
                        )
                    )
                )
                .scalars()
                .all()
            )

        trips = (
            await self.session.execute(
                select(Trip)
                .where(
                    Trip.company_id == self.company_id,
                    Trip.vehicle_id == vehicle.id,
                    Trip.status != TripStatus.CANCELLED,
                )
                .order_by(Trip.id.desc())
            )
        ).scalars().all()

        hist_locs = (
            await self.session.execute(
                select(VehicleLocation)
                .where(
                    VehicleLocation.company_id == self.company_id,
                    VehicleLocation.vehicle_id == vehicle.id,
                    VehicleLocation.timestamp >= from_dt - timedelta(minutes=30),
                    VehicleLocation.timestamp <= now + timedelta(minutes=30),
                )
                .order_by(VehicleLocation.timestamp.asc())
            )
        ).scalars().all()

        vcls = (
            await self.session.execute(
                select(VehicleCurrentLocation).where(VehicleCurrentLocation.vehicle_id == vehicle.id)
            )
        ).scalars().all()

        gps_samples: List[tuple[datetime, float, float]] = [
            (t_utc, float(loc.latitude), float(loc.longitude))
            for loc in hist_locs
            if (t_utc := _to_utc(loc.timestamp)) is not None
        ]
        for vcl in vcls:
            vcl_ts = _to_utc(vcl.last_timestamp)
            if vcl_ts is not None:
                gps_samples.append((vcl_ts, float(vcl.latitude), float(vcl.longitude)))

        new_rows: List[FastagTollTransaction] = []
        seen_batch_ids: set[str] = set(existing_ids)
        duplicate_skipped = 0
        matched_count = 0
        unassigned_count = 0
        ghost_count = 0

        for raw in raw_txns:
            ext_id = str(raw.get("external_txn_id") or "").strip()[:128]
            if not ext_id or ext_id in seen_batch_ids:
                duplicate_skipped += 1
                continue
            seen_batch_ids.add(ext_id)

            crossed_at = _parse_dt(raw.get("crossed_at"), fallback=now)
            plaza_code = str(raw.get("plaza_code") or "UNKNOWN")[:64]
            plaza_name = str(raw.get("plaza_name") or plaza_code)[:160]
            plaza_lat = float(raw["plaza_lat"]) if raw.get("plaza_lat") is not None else None
            plaza_lng = float(raw["plaza_lng"]) if raw.get("plaza_lng") is not None else None
            amount_inr = round(float(raw.get("toll_amount_inr") or 0.0), 2)

            # Match trip active at crossed_at
            matched_trip: Optional[Trip] = None
            for trip in trips:
                started = _to_utc(trip.actual_start_time) or _to_utc(trip.planned_start_time)
                if started is None:
                    continue
                ended = _to_utc(trip.actual_end_time) or (now + timedelta(minutes=5))
                if started <= crossed_at <= ended:
                    matched_trip = trip
                    break

            rec_status = "MATCHED" if matched_trip is not None else "UNASSIGNED"

            # GPS proximity check (+/- 30 min -> flag GHOST_TOLL if > 25 km)
            nearest_dist_km: Optional[float] = None
            if plaza_lat is not None and plaza_lng is not None and gps_samples:
                within_window = [
                    (abs((ts - crossed_at).total_seconds()), lat, lng)
                    for ts, lat, lng in gps_samples
                    if abs((ts - crossed_at).total_seconds()) <= TOLL_GPS_WINDOW_SECONDS
                ]
                if within_window:
                    within_window.sort(key=lambda item: item[0])
                    _, gps_lat, gps_lng = within_window[0]
                    dist_m = haversine_distance_meters(plaza_lat, plaza_lng, gps_lat, gps_lng)
                    nearest_dist_km = round(dist_m / 1000.0, 2)
                    if dist_m > GHOST_TOLL_DISTANCE_METERS:
                        rec_status = "GHOST_TOLL"

            op_event = await OperationalEventRepository(self.session).record_in_transaction(
                company_id=self.company_id,
                event_type=EventType.TOLL_CROSSED,
                entity_type=EntityType.VEHICLE,
                entity_id=str(vehicle.id),
                occurred_at=crossed_at,
                capture_method=CaptureMethod.API_INTEGRATION,
                verification_status=(
                    OESVerificationStatus.DISPUTED
                    if rec_status == "GHOST_TOLL"
                    else OESVerificationStatus.VERIFIED
                ),
                created_by=f"user_{actor_user_id}" if actor_user_id else "ulip_fastag",
                payload={
                    "vehicle_id": vehicle.id,
                    "registration_number": vehicle.registration_number,
                    "trip_id": matched_trip.id if matched_trip else None,
                    "plaza_code": plaza_code,
                    "plaza_name": plaza_name,
                    "toll_amount_inr": amount_inr,
                    "external_txn_id": ext_id,
                    "reconciliation_status": rec_status,
                    "gps_distance_km": nearest_dist_km,
                },
            )

            toll_row = FastagTollTransaction(
                id=uuid.uuid4(),
                company_id=self.company_id,
                vehicle_id=vehicle.id,
                trip_id=matched_trip.id if matched_trip else None,
                plaza_code=plaza_code,
                plaza_name=plaza_name,
                plaza_lat=plaza_lat,
                plaza_lng=plaza_lng,
                toll_amount_inr=amount_inr,
                crossed_at=crossed_at,
                external_txn_id=ext_id,
                reconciliation_status=rec_status,
                operational_event_id=op_event.id,
            )
            self.session.add(toll_row)
            new_rows.append(toll_row)

            if rec_status == "GHOST_TOLL":
                ghost_count += 1
            elif rec_status == "MATCHED":
                matched_count += 1
            else:
                unassigned_count += 1

        await self.session.flush()
        await self._commit()
        for row in new_rows:
            await self.session.refresh(row)

        if ghost_count > 0:
            try:
                await WatchtowerService(
                    db=self.session,
                    company_id=self.company_id,
                    redis_client=self.redis_client,
                ).evaluate_and_dispatch(rules=["GHOST_TOLL_DETECTED"], vehicle_id=vehicle.id)
            except Exception as exc:
                logger.debug("Post-commit Watchtower ghost-toll dispatch skipped: %s", exc)

        total_inr = round(sum(float(r.toll_amount_inr) for r in new_rows), 2)
        return FastagReconcileResponse(
            vehicle_id=vehicle.id,
            vehicle_reg=vehicle.registration_number,
            lookback_hours=int(lookback_hours),
            new_transactions_count=len(new_rows),
            duplicate_skipped_count=duplicate_skipped,
            matched_count=matched_count,
            unassigned_count=unassigned_count,
            ghost_toll_count=ghost_count,
            total_toll_inr=total_inr,
            transactions=[_to_fastag_out(r) for r in new_rows],
        )
