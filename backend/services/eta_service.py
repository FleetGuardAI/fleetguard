"""
FleetGuard — Tier-Aware Live ETA Service

Enforces zero-bill Routes API Pro (`TRAFFIC_AWARE`) throttling:
- Minimum 60-minute cooldown per active trip before making another `pro` ETA call.
- Bypasses the 60-minute cooldown ONLY when:
  1. The truck deviates from its planned polyline beyond `ROUTE_DEVIATION_THRESHOLD_METERS`, OR
  2. A dispatcher explicitly opens the truck/trip detail drawer (`drawer_open=True`),
     which is itself rate-limited to once every 10 minutes per vehicle.
- On HTTP 429 / `RESOURCE_EXHAUSTED`, returns the last cached ETA with `stale=True`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging
import time
from typing import Any, Dict, Optional

import polyline as polyline_codec
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from models.location_tracking import DriverLocation, VehicleCurrentLocation
from models.trip_domain import Trip, TripStatus
from services.cache_service import CacheService, cache_service
from services.deviation_service import calculate_min_distance_to_polyline
from services.maps_service import MapsService, PRO_MODE, maps_service

logger = logging.getLogger("fleetguard.eta")

_ETA_MEMORY_CACHE: Dict[str, tuple[float, Dict[str, Any]]] = {}


def clear_eta_throttle_cache() -> None:
    """Test helper to reset process-local ETA cooldowns and cached values."""
    _ETA_MEMORY_CACHE.clear()


@dataclass
class EtaResult:
    estimated_arrival_time: Optional[datetime]
    stale: bool = False
    cached: bool = False
    mode: str = PRO_MODE


class EtaService:
    def __init__(
        self,
        db: Optional[AsyncSession],
        *,
        maps_svc: Optional[MapsService] = None,
        cache: Optional[CacheService] = None,
    ):
        self.db = db
        self.maps_service = maps_svc or maps_service
        self.cache = cache or cache_service

    async def _get_cached(self, key: str) -> Optional[Dict[str, Any]]:
        if self.cache and getattr(self.cache, "redis_client", None):
            val = await self.cache.get(key)
            if isinstance(val, dict):
                return val
        item = _ETA_MEMORY_CACHE.get(key)
        if not item:
            return None
        expires_at, payload = item
        if expires_at <= time.monotonic():
            _ETA_MEMORY_CACHE.pop(key, None)
            return None
        return dict(payload)

    async def _set_cached(self, key: str, value: Dict[str, Any], ttl: int) -> None:
        _ETA_MEMORY_CACHE[key] = (time.monotonic() + max(1, ttl), dict(value))
        if self.cache and getattr(self.cache, "redis_client", None):
            await self.cache.set(key, value, ttl=ttl)

    async def _resolve_current_coordinates(self, trip: Trip) -> tuple[Optional[float], Optional[float]]:
        """Resolves the most recent verified coordinates for a vehicle or driver on a trip."""
        if self.db is not None:
            if trip.vehicle_id:
                stmt_v = select(VehicleCurrentLocation).where(VehicleCurrentLocation.vehicle_id == trip.vehicle_id)
                res_v = await self.db.execute(stmt_v)
                v_loc = res_v.scalars().first()
                if v_loc and v_loc.latitude is not None and v_loc.longitude is not None:
                    return v_loc.latitude, v_loc.longitude

            if trip.driver_id:
                stmt_d = (
                    select(DriverLocation)
                    .where(DriverLocation.driver_id == trip.driver_id)
                    .order_by(desc(DriverLocation.timestamp))
                    .limit(1)
                )
                res_d = await self.db.execute(stmt_d)
                d_loc = res_d.scalars().first()
                if d_loc and d_loc.latitude is not None and d_loc.longitude is not None:
                    return d_loc.latitude, d_loc.longitude

        if trip.origin_lat is not None and trip.origin_lng is not None:
            return trip.origin_lat, trip.origin_lng

        return None, None

    @staticmethod
    def _is_deviated_from_planned_route(
        trip: Trip,
        curr_lat: float,
        curr_lng: float,
    ) -> bool:
        encoded = getattr(trip, "route_polyline", None)
        if not encoded:
            return False
        try:
            coords = polyline_codec.decode(encoded)
            if not coords:
                return False
            dist_m = calculate_min_distance_to_polyline(curr_lat, curr_lng, coords)
            return dist_m > float(settings.ROUTE_DEVIATION_THRESHOLD_METERS)
        except Exception:
            return False

    @staticmethod
    def _parse_iso_dt(raw: Optional[str]) -> Optional[datetime]:
        if not raw:
            return None
        try:
            dt = datetime.fromisoformat(raw)
            if dt.tzinfo is None:
                return dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except ValueError:
            return None

    async def calculate_eta_result_for_trip(
        self,
        trip: Trip,
        *,
        curr_lat: Optional[float] = None,
        curr_lng: Optional[float] = None,
        drawer_open: bool = False,
        deviated: Optional[bool] = None,
    ) -> EtaResult:
        """
        Calculates the real-time ETA for an `IN_PROGRESS` trip using Google Routes API
        `pro` mode (`TRAFFIC_AWARE`), gated by a 60-minute trip cooldown, 10-minute
        per-vehicle dispatcher drawer limit, and route-deviation bypass.
        """
        if trip.status != TripStatus.IN_PROGRESS:
            return EtaResult(estimated_arrival_time=None)

        if trip.destination_lat is None or trip.destination_lng is None:
            return EtaResult(estimated_arrival_time=None)

        if curr_lat is None or curr_lng is None:
            curr_lat, curr_lng = await self._resolve_current_coordinates(trip)
        if curr_lat is None or curr_lng is None:
            return EtaResult(estimated_arrival_time=None)

        trip_cooldown_key = f"eta:pro:trip:{trip.id}"
        vehicle_scope = trip.vehicle_id if trip.vehicle_id is not None else f"trip:{trip.id}"
        drawer_cooldown_key = f"eta:pro:drawer:vehicle:{vehicle_scope}"
        last_eta_key = f"eta:last:trip:{trip.id}"

        last_eta_payload = await self._get_cached(last_eta_key)
        last_eta_dt = self._parse_iso_dt((last_eta_payload or {}).get("estimated_arrival_time"))

        is_deviated = (
            bool(deviated)
            if deviated is not None
            else self._is_deviated_from_planned_route(trip, curr_lat, curr_lng)
        )
        trip_cooldown_active = (await self._get_cached(trip_cooldown_key)) is not None
        drawer_cooldown_active = (await self._get_cached(drawer_cooldown_key)) is not None

        allow_pro_call = (
            (not trip_cooldown_active)
            or is_deviated
            or (drawer_open and not drawer_cooldown_active)
        )

        if not allow_pro_call:
            return EtaResult(
                estimated_arrival_time=last_eta_dt,
                stale=bool((last_eta_payload or {}).get("stale", False)),
                cached=True,
                mode=PRO_MODE,
            )

        try:
            route_res = await self.maps_service.compute_route(
                curr_lat,
                curr_lng,
                trip.destination_lat,
                trip.destination_lng,
                mode=PRO_MODE,
            )
        except Exception as exc:
            logger.error("Failed to calculate real-time ETA for trip %s: %s", trip.id, exc)
            return EtaResult(
                estimated_arrival_time=last_eta_dt,
                stale=True,
                cached=last_eta_dt is not None,
                mode=PRO_MODE,
            )

        now = datetime.now(timezone.utc)
        if route_res is None or (route_res.stale and route_res.duration_seconds <= 0):
            # Quota exceeded and no route cache hit in maps_service; return last ETA as stale
            return EtaResult(
                estimated_arrival_time=last_eta_dt,
                stale=True,
                cached=last_eta_dt is not None,
                mode=PRO_MODE,
            )

        if route_res.duration_seconds <= 0:
            return EtaResult(
                estimated_arrival_time=last_eta_dt,
                stale=bool(route_res.stale),
                cached=bool(route_res.cached),
                mode=PRO_MODE,
            )

        eta_dt = now + timedelta(seconds=route_res.duration_seconds)
        trip_ttl = max(60, int(settings.ETA_PRO_COOLDOWN_MINUTES) * 60)
        drawer_ttl = max(60, int(settings.ETA_DRAWER_COOLDOWN_MINUTES) * 60)

        await self._set_cached(
            last_eta_key,
            {
                "estimated_arrival_time": eta_dt.isoformat(),
                "duration_seconds": route_res.duration_seconds,
                "stale": bool(route_res.stale),
                "updated_at": now.isoformat(),
            },
            ttl=86400,
        )
        await self._set_cached(trip_cooldown_key, {"active": True}, ttl=trip_ttl)
        if drawer_open:
            await self._set_cached(drawer_cooldown_key, {"active": True}, ttl=drawer_ttl)

        return EtaResult(
            estimated_arrival_time=eta_dt,
            stale=bool(route_res.stale),
            cached=bool(route_res.cached),
            mode=PRO_MODE,
        )

    async def calculate_eta_for_trip(
        self,
        trip: Trip,
        *,
        drawer_open: bool = False,
        deviated: Optional[bool] = None,
    ) -> Optional[datetime]:
        res = await self.calculate_eta_result_for_trip(
            trip,
            drawer_open=drawer_open,
            deviated=deviated,
        )
        return res.estimated_arrival_time

    async def enrich_trip_response(self, trip: Trip, *, drawer_open: bool = False) -> dict:
        res = await self.calculate_eta_result_for_trip(trip, drawer_open=drawer_open)
        return {
            "estimated_arrival_time": res.estimated_arrival_time,
            "eta_stale": res.stale,
        }
