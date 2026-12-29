"""
FleetGuard — Provider-Abstracted Google Maps Service with Zero-Bill Cost Guardrails

Implements:
1. Event-gated reverse geocoding (strictly forbidden on raw GPS pings; allowed only on
   discrete events: trip_start, trip_end, fuel_stop, geofence_breach, manual_lookup).
2. 3-decimal grid caching (~110m precision) backed by Redis (with in-memory fallback)
   and the persistent `geocode_cache` table (unique index on `(lat_grid, lng_grid)`).
3. Tier-aware Google Routes API (`compute_route`) with strict hardcoded `X-Goog-FieldMask`
   (`routes.duration,routes.distanceMeters,routes.polyline.encodedPolyline`), explicit
   `essentials` (`TRAFFIC_UNAWARE`) vs `pro` (`TRAFFIC_AWARE`) modes, and graceful
   `stale: true` fallback on HTTP 429 / `RESOURCE_EXHAUSTED`.
"""

from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from typing import Any, Dict, Optional, Tuple

import httpx
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from models.geocode_cache import GeocodeCache
from services.cache_service import CacheService, cache_service

logger = logging.getLogger("fleetguard.maps")

ROUTES_API_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
GEOCODE_API_URL = "https://maps.googleapis.com/maps/api/geocode/json"
ROUTES_FIELD_MASK = "routes.duration,routes.distanceMeters,routes.polyline.encodedPolyline"

ESSENTIALS_MODE = "essentials"
PRO_MODE = "pro"
MODE_TO_ROUTING_PREFERENCE: Dict[str, str] = {
    ESSENTIALS_MODE: "TRAFFIC_UNAWARE",
    PRO_MODE: "TRAFFIC_AWARE",
}

ALLOWED_GEOCODE_EVENTS = frozenset({
    "trip_start",
    "trip_end",
    "fuel_stop",
    "geofence_breach",
    "manual_lookup",
})

GEOCODE_CACHE_TTL_SECONDS = 30 * 24 * 3600  # 30 days
NEGATIVE_GEOCODE_CACHE_TTL_SECONDS = 300  # 5 minutes short TTL for ZERO_RESULTS only
STALE_FALLBACK_TTL_SECONDS = 7 * 24 * 3600  # 7 days


class DisallowedGeocodeEventError(ValueError):
    """Raised when reverse geocoding is requested for a disallowed event (e.g. raw GPS ping)."""


class MapsQuotaExceededError(RuntimeError):
    """Raised internally when Google Maps returns HTTP 429 or RESOURCE_EXHAUSTED."""


class MapsProviderError(RuntimeError):
    """Raised when upstream Google Maps returns a non-OK status (e.g. REQUEST_DENIED)."""


@dataclass
class GeocodeResult:
    lat_grid: float
    lng_grid: float
    formatted_address: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    provider: str = "google"
    cached: bool = False
    stale: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class RouteComputeResult:
    distance_meters: int = 0
    distance_km: float = 0.0
    duration_seconds: int = 0
    duration_hours: float = 0.0
    encoded_polyline: str = ""
    mode: str = ESSENTIALS_MODE
    provider: str = "google"
    cached: bool = False
    stale: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def grid_round(lat: float, lng: float) -> Tuple[float, float]:
    """Round coordinates to 3 decimal places (~110m grid cell)."""
    return round(float(lat), 3), round(float(lng), 3)


def _sanitize_secret(msg: Any, api_key: Optional[str]) -> str:
    txt = str(msg)
    if api_key and api_key in txt:
        return txt.replace(api_key, "[REDACTED_API_KEY]")
    return txt


def _parse_google_geocode_payload(data: Dict[str, Any]) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    results = data.get("results") or []
    if not results:
        return None, None, None
    first = results[0]
    formatted_address = first.get("formatted_address")
    city = None
    state = None
    for comp in first.get("address_components") or []:
        types = comp.get("types") or []
        if not city and ("locality" in types or "administrative_area_level_2" in types):
            city = (comp.get("long_name") or "").strip() or None
        if not state and "administrative_area_level_1" in types:
            state = (comp.get("long_name") or "").strip() or None
    return formatted_address, city, state


def _is_quota_payload(status_code: int, data: Optional[Dict[str, Any]]) -> bool:
    if status_code == 429:
        return True
    if not isinstance(data, dict):
        return False
    top_status = str(data.get("status") or "").upper()
    if top_status in {"OVER_QUERY_LIMIT", "RESOURCE_EXHAUSTED"}:
        return True
    err = data.get("error")
    if isinstance(err, dict) and str(err.get("status") or "").upper() == "RESOURCE_EXHAUSTED":
        return True
    return False


class _InMemoryTTLCache:
    """Process-local fallback cache when Redis is not configured."""

    def __init__(self) -> None:
        self._store: Dict[str, Tuple[float, Dict[str, Any]]] = {}

    def get(self, key: str) -> Optional[Dict[str, Any]]:
        item = self._store.get(key)
        if not item:
            return None
        expires_at, payload = item
        if expires_at <= time.monotonic():
            self._store.pop(key, None)
            return None
        return dict(payload)

    def set(self, key: str, value: Dict[str, Any], ttl: int) -> None:
        self._store[key] = (time.monotonic() + max(1, ttl), dict(value))

    def clear(self) -> None:
        self._store.clear()


class BaseMapsProvider(ABC):
    """Abstract interface for geocoding and routing backends."""

    @property
    @abstractmethod
    def name(self) -> str:
        pass

    @abstractmethod
    async def reverse_geocode(self, lat: float, lng: float) -> Optional[Dict[str, Any]]:
        pass

    @abstractmethod
    async def compute_route(
        self,
        origin_lat: float,
        origin_lng: float,
        destination_lat: float,
        destination_lng: float,
        *,
        mode: str = ESSENTIALS_MODE,
        avoid_tolls: bool = False,
        avoid_highways: bool = False,
    ) -> Optional[RouteComputeResult]:
        pass


class GoogleMapsProvider(BaseMapsProvider):
    """Google Maps Geocoding & Routes API (v2) implementation with strict field masks."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self.api_key = api_key if api_key is not None else settings.GOOGLE_MAPS_API_KEY
        self.client = client or httpx.AsyncClient(timeout=12.0)

    @property
    def name(self) -> str:
        return "google"

    async def reverse_geocode(self, lat: float, lng: float) -> Optional[Dict[str, Any]]:
        if not self.api_key:
            return None

        params = {
            "latlng": f"{lat},{lng}",
            "key": self.api_key,
        }
        response = await self.client.get(GEOCODE_API_URL, params=params)
        data: Optional[Dict[str, Any]] = None
        try:
            data = response.json()
        except Exception:
            data = None

        if _is_quota_payload(response.status_code, data):
            raise MapsQuotaExceededError("Google Geocoding API quota exceeded (429/RESOURCE_EXHAUSTED)")

        response.raise_for_status()
        data = data or {}
        status_str = str(data.get("status") or "").strip().upper()
        if status_str == "ZERO_RESULTS":
            return {
                "formatted_address": None,
                "city": None,
                "state": None,
                "provider": self.name,
                "zero_results": True,
                "raw_payload": {"status": "ZERO_RESULTS"},
            }
        if status_str != "OK":
            err_msg = _sanitize_secret(data.get("error_message") or "", self.api_key)
            raise MapsProviderError(
                f"Google Geocoding failed with status={status_str or 'UNKNOWN'}"
                + (f": {err_msg}" if err_msg else "")
            )

        formatted_address, city, state = _parse_google_geocode_payload(data)
        if formatted_address is None and city is None and state is None:
            raise MapsProviderError("Google Geocoding status=OK returned empty results")
        return {
            "formatted_address": formatted_address,
            "city": city,
            "state": state,
            "provider": self.name,
            "raw_payload": {
                "status": status_str,
                "formatted_address": formatted_address,
                "city": city,
                "state": state,
            },
        }

    async def compute_route(
        self,
        origin_lat: float,
        origin_lng: float,
        destination_lat: float,
        destination_lng: float,
        *,
        mode: str = ESSENTIALS_MODE,
        avoid_tolls: bool = False,
        avoid_highways: bool = False,
    ) -> Optional[RouteComputeResult]:
        if mode not in MODE_TO_ROUTING_PREFERENCE:
            raise ValueError(f"Unsupported route mode '{mode}'. Must be 'essentials' or 'pro'.")

        if not self.api_key:
            return None

        headers = {
            "Content-Type": "application/json",
            "X-Goog-Api-Key": self.api_key,
            "X-Goog-FieldMask": ROUTES_FIELD_MASK,
        }
        payload = {
            "origin": {
                "location": {
                    "latLng": {"latitude": origin_lat, "longitude": origin_lng}
                }
            },
            "destination": {
                "location": {
                    "latLng": {"latitude": destination_lat, "longitude": destination_lng}
                }
            },
            "travelMode": "DRIVE",
            "routingPreference": MODE_TO_ROUTING_PREFERENCE[mode],
            "routeModifiers": {
                "avoidTolls": avoid_tolls,
                "avoidHighways": avoid_highways,
            },
        }

        response = await self.client.post(ROUTES_API_URL, headers=headers, json=payload)
        data: Optional[Dict[str, Any]] = None
        try:
            data = response.json()
        except Exception:
            data = None

        if _is_quota_payload(response.status_code, data):
            raise MapsQuotaExceededError("Google Routes API quota exceeded (429/RESOURCE_EXHAUSTED)")

        response.raise_for_status()
        data = data or {}
        routes = data.get("routes") or []
        if not routes:
            return None

        r = routes[0]
        dist_meters = int(r.get("distanceMeters") or 0)
        dur_str = str(r.get("duration") or "0s")
        dur_seconds = int(dur_str.rstrip("s")) if dur_str.endswith("s") and dur_str[:-1].isdigit() else 0
        encoded_poly = (r.get("polyline") or {}).get("encodedPolyline") or ""

        return RouteComputeResult(
            distance_meters=dist_meters,
            distance_km=round(dist_meters / 1000.0, 2),
            duration_seconds=dur_seconds,
            duration_hours=round(dur_seconds / 3600.0, 2),
            encoded_polyline=encoded_poly,
            mode=mode,
            provider=self.name,
            cached=False,
            stale=False,
        )


class MapsService:
    """
    Central cost-guarded Maps service for event-driven geocoding and tier-aware routing.
    """

    def __init__(
        self,
        provider: Optional[BaseMapsProvider] = None,
        cache: Optional[CacheService] = None,
        client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self._provider = provider or GoogleMapsProvider(client=client)
        self._cache = cache or cache_service
        self._memory = _InMemoryTTLCache()

    @property
    def provider_name(self) -> str:
        return self._provider.name

    async def _cache_get(self, key: str) -> Optional[Dict[str, Any]]:
        if self._cache and getattr(self._cache, "redis_client", None):
            val = await self._cache.get(key)
            if isinstance(val, dict):
                return val
        return self._memory.get(key)

    async def _cache_set(self, key: str, value: Dict[str, Any], ttl: int) -> None:
        self._memory.set(key, value, ttl)
        if self._cache and getattr(self._cache, "redis_client", None):
            await self._cache.set(key, value, ttl=ttl)

    def clear_memory_cache(self) -> None:
        self._memory.clear()

    async def reverse_geocode(
        self,
        lat: float,
        lng: float,
        *,
        event_type: str,
        db: Optional[AsyncSession] = None,
    ) -> GeocodeResult:
        """
        Reverse-geocode `(lat, lng)` strictly for allowed discrete operational events.
        Uses a 3-decimal grid cache (~110m precision) in Redis + `geocode_cache` table.
        """
        normalized_event = (event_type or "").strip().lower()
        if normalized_event not in ALLOWED_GEOCODE_EVENTS:
            logger.warning(
                "Blocked disallowed reverse_geocode call",
                extra={"event_type": event_type, "lat": lat, "lng": lng},
            )
            raise DisallowedGeocodeEventError(
                f"Reverse geocoding is only allowed for {sorted(ALLOWED_GEOCODE_EVENTS)}, got '{event_type}'."
            )

        lat_grid, lng_grid = grid_round(lat, lng)
        cache_key = f"maps:geocode:v1:{lat_grid:.3f}:{lng_grid:.3f}"

        # 1. Check fast Redis / in-memory cache
        cached = await self._cache_get(cache_key)
        if cached:
            has_content = any(cached.get(k) for k in ("formatted_address", "city", "state"))
            if has_content or cached.get("zero_results"):
                return GeocodeResult(
                    lat_grid=lat_grid,
                    lng_grid=lng_grid,
                    formatted_address=cached.get("formatted_address"),
                    city=cached.get("city"),
                    state=cached.get("state"),
                    provider=cached.get("provider", self.provider_name),
                    cached=True,
                    stale=False,
                )

        # 2. Check Postgres/SQLite geocode_cache table
        if db is not None:
            res = await db.execute(
                select(GeocodeCache).where(
                    GeocodeCache.lat_grid == lat_grid,
                    GeocodeCache.lng_grid == lng_grid,
                )
            )
            db_hit = res.scalar_one_or_none()
            if db_hit is not None and any((db_hit.formatted_address, db_hit.city, db_hit.state)):
                payload = {
                    "formatted_address": db_hit.formatted_address,
                    "city": db_hit.city,
                    "state": db_hit.state,
                    "provider": db_hit.provider,
                }
                await self._cache_set(cache_key, payload, ttl=GEOCODE_CACHE_TTL_SECONDS)
                return GeocodeResult(
                    lat_grid=lat_grid,
                    lng_grid=lng_grid,
                    formatted_address=db_hit.formatted_address,
                    city=db_hit.city,
                    state=db_hit.state,
                    provider=db_hit.provider,
                    cached=True,
                    stale=False,
                )

        # 3. Call provider on cache miss (only if provider enabled & configured)
        if (settings.MAPS_PROVIDER or "").strip().lower() in {"none", "manual"}:
            return GeocodeResult(
                lat_grid=lat_grid,
                lng_grid=lng_grid,
                provider="none",
                cached=False,
                stale=True,
            )

        try:
            fetched = await self._provider.reverse_geocode(lat_grid, lng_grid)
        except MapsQuotaExceededError as qe:
            logger.warning(
                "Google Geocoding quota exhausted; returning stale fallback",
                extra={"lat_grid": lat_grid, "lng_grid": lng_grid, "error": str(qe)},
            )
            return GeocodeResult(
                lat_grid=lat_grid,
                lng_grid=lng_grid,
                provider=self.provider_name,
                cached=False,
                stale=True,
            )
        except Exception as exc:
            logger.warning(
                "Reverse geocoding failed: %s",
                _sanitize_secret(exc, getattr(self._provider, "api_key", None)),
            )
            return GeocodeResult(
                lat_grid=lat_grid,
                lng_grid=lng_grid,
                provider=self.provider_name,
                cached=False,
                stale=True,
            )

        if not fetched:
            return GeocodeResult(
                lat_grid=lat_grid,
                lng_grid=lng_grid,
                provider=self.provider_name,
                cached=False,
                stale=True,
            )

        if fetched.get("zero_results"):
            zero_payload = {
                "formatted_address": None,
                "city": None,
                "state": None,
                "provider": fetched.get("provider", self.provider_name),
                "zero_results": True,
            }
            await self._cache_set(cache_key, zero_payload, ttl=NEGATIVE_GEOCODE_CACHE_TTL_SECONDS)
            return GeocodeResult(
                lat_grid=lat_grid,
                lng_grid=lng_grid,
                formatted_address=None,
                city=None,
                state=None,
                provider=zero_payload["provider"],
                cached=False,
                stale=False,
            )

        payload = {
            "formatted_address": fetched.get("formatted_address"),
            "city": fetched.get("city"),
            "state": fetched.get("state"),
            "provider": fetched.get("provider", self.provider_name),
        }
        if not any((payload["formatted_address"], payload["city"], payload["state"])):
            return GeocodeResult(
                lat_grid=lat_grid,
                lng_grid=lng_grid,
                provider=payload["provider"],
                cached=False,
                stale=True,
            )
        await self._cache_set(cache_key, payload, ttl=GEOCODE_CACHE_TTL_SECONDS)

        if db is not None:
            await self._upsert_geocode_cache(
                db=db,
                lat_grid=lat_grid,
                lng_grid=lng_grid,
                formatted_address=payload["formatted_address"],
                city=payload["city"],
                state=payload["state"],
                provider=payload["provider"],
                raw_payload=fetched.get("raw_payload"),
            )

        return GeocodeResult(
            lat_grid=lat_grid,
            lng_grid=lng_grid,
            formatted_address=payload["formatted_address"],
            city=payload["city"],
            state=payload["state"],
            provider=payload["provider"],
            cached=False,
            stale=False,
        )

    async def _upsert_geocode_cache(
        self,
        *,
        db: AsyncSession,
        lat_grid: float,
        lng_grid: float,
        formatted_address: Optional[str],
        city: Optional[str],
        state: Optional[str],
        provider: str,
        raw_payload: Optional[Dict[str, Any]],
    ) -> None:
        bind = None
        try:
            bind = db.get_bind()
        except Exception:
            bind = None
        dialect = getattr(getattr(bind, "dialect", None), "name", "sqlite")
        insert_fn = postgresql_insert if dialect == "postgresql" else sqlite_insert
        stmt = insert_fn(GeocodeCache).values(
            lat_grid=lat_grid,
            lng_grid=lng_grid,
            formatted_address=formatted_address,
            city=city,
            state=state,
            provider=provider,
            raw_payload=raw_payload,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["lat_grid", "lng_grid"],
            set_={
                "formatted_address": stmt.excluded.formatted_address,
                "city": stmt.excluded.city,
                "state": stmt.excluded.state,
                "provider": stmt.excluded.provider,
                "raw_payload": stmt.excluded.raw_payload,
            },
        )
        await db.execute(stmt)
        await db.flush()

    async def compute_route(
        self,
        origin_lat: float,
        origin_lng: float,
        destination_lat: float,
        destination_lng: float,
        *,
        mode: str = ESSENTIALS_MODE,
        avoid_tolls: bool = False,
        avoid_highways: bool = False,
    ) -> Optional[RouteComputeResult]:
        """
        Compute a route via Google Routes API with strict field masking and mode selection:
        - `mode="essentials"` (default): `TRAFFIC_UNAWARE`
        - `mode="pro"`: `TRAFFIC_AWARE`

        On HTTP 429 / `RESOURCE_EXHAUSTED`, logs a structured warning and returns the
        last cached route with `stale=True`.
        """
        if mode not in MODE_TO_ROUTING_PREFERENCE:
            raise ValueError(f"Unsupported route mode '{mode}'. Must be 'essentials' or 'pro'.")

        o_lat, o_lng = grid_round(origin_lat, origin_lng)
        d_lat, d_lng = grid_round(destination_lat, destination_lng)
        base_key = f"maps:route:v1:{o_lat:.3f}:{o_lng:.3f}:{d_lat:.3f}:{d_lng:.3f}:{mode}:{int(avoid_tolls)}:{int(avoid_highways)}"
        stale_key = f"{base_key}:stale"

        cached = await self._cache_get(base_key)
        if cached:
            return RouteComputeResult(
                distance_meters=int(cached.get("distance_meters") or 0),
                distance_km=float(cached.get("distance_km") or 0.0),
                duration_seconds=int(cached.get("duration_seconds") or 0),
                duration_hours=float(cached.get("duration_hours") or 0.0),
                encoded_polyline=str(cached.get("encoded_polyline") or ""),
                mode=mode,
                provider=str(cached.get("provider") or self.provider_name),
                cached=True,
                stale=False,
            )

        try:
            result = await self._provider.compute_route(
                origin_lat,
                origin_lng,
                destination_lat,
                destination_lng,
                mode=mode,
                avoid_tolls=avoid_tolls,
                avoid_highways=avoid_highways,
            )
        except MapsQuotaExceededError as qe:
            logger.warning(
                "Google Routes API quota exhausted; serving stale cached route",
                extra={
                    "mode": mode,
                    "origin": (o_lat, o_lng),
                    "destination": (d_lat, d_lng),
                    "error": str(qe),
                },
            )
            stale_cached = await self._cache_get(stale_key)
            if stale_cached:
                return RouteComputeResult(
                    distance_meters=int(stale_cached.get("distance_meters") or 0),
                    distance_km=float(stale_cached.get("distance_km") or 0.0),
                    duration_seconds=int(stale_cached.get("duration_seconds") or 0),
                    duration_hours=float(stale_cached.get("duration_hours") or 0.0),
                    encoded_polyline=str(stale_cached.get("encoded_polyline") or ""),
                    mode=mode,
                    provider=str(stale_cached.get("provider") or self.provider_name),
                    cached=True,
                    stale=True,
                )
            raise MapsQuotaExceededError(str(qe)) from qe

        if result is None:
            stale_cached = await self._cache_get(stale_key)
            if stale_cached:
                return RouteComputeResult(
                    distance_meters=int(stale_cached.get("distance_meters") or 0),
                    distance_km=float(stale_cached.get("distance_km") or 0.0),
                    duration_seconds=int(stale_cached.get("duration_seconds") or 0),
                    duration_hours=float(stale_cached.get("duration_hours") or 0.0),
                    encoded_polyline=str(stale_cached.get("encoded_polyline") or ""),
                    mode=mode,
                    provider=str(stale_cached.get("provider") or self.provider_name),
                    cached=True,
                    stale=True,
                )
            return None

        ttl = settings.ROUTE_CACHE_TTL_SECONDS if mode == ESSENTIALS_MODE else 600
        serialized = result.to_dict()
        await self._cache_set(base_key, serialized, ttl=ttl)
        await self._cache_set(stale_key, serialized, ttl=STALE_FALLBACK_TTL_SECONDS)
        return result


async def purge_poisoned_geocode_cache(db: AsyncSession) -> int:
    """Remove legacy poisoned geocode_cache rows where address, city, and state are all NULL."""
    stmt = delete(GeocodeCache).where(
        GeocodeCache.formatted_address.is_(None),
        GeocodeCache.city.is_(None),
        GeocodeCache.state.is_(None),
    )
    res = await db.execute(stmt)
    await db.commit()
    deleted = int(res.rowcount or 0)
    if deleted > 0:
        logger.info("Purged %d poisoned empty geocode_cache rows.", deleted)
    return deleted


maps_service = MapsService()
