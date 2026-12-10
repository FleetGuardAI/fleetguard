"""
FleetGuard — ULIP (Unified Logistics Interface Platform) Client & Provider Abstraction

Supports:
- `MockULIPProvider`: Deterministic VAHAN, SARATHI, and FASTag fixtures for dev, pytest, and CI.
- `LiveULIPProvider`: SSRF-hardened client pinned strictly to `settings.ULIP_BASE_URL` with
  8s HTTP timeout, Redis-backed Bearer token caching (`ulip:auth:token`) protected against
  login stampedes by an `asyncio.Lock`, and bounded exponential backoff on 429/502/503.
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import logging
import time
from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx

from config import settings
from services.cache_service import cache_service

logger = logging.getLogger("fleetguard.infrastructure.ulip")

_ULIP_TOKEN_CACHE_KEY = "ulip:auth:token"
_RETRYABLE_STATUS_CODES = frozenset({429, 502, 503})
_DEFAULT_TOKEN_EXPIRY_SECONDS = 1800
_TOKEN_SAFETY_MARGIN_SECONDS = 300
_HTTP_TIMEOUT_SECONDS = 8.0
_MAX_RETRIES = 3


class ULIPServiceError(Exception):
    """Sanitized ULIP upstream/transport error."""


class ULIPProvider(ABC):
    """Abstract ULIP data provider."""

    @abstractmethod
    async def fetch_vahan(self, reg_no: str) -> Dict[str, Any]:
        """Fetch vehicle RC / fitness / insurance / permit / PUCC compliance metadata."""

    @abstractmethod
    async def fetch_sarathi(self, dl_number: str, dob: str) -> Dict[str, Any]:
        """Fetch driving license validity & authorized vehicle classes."""

    @abstractmethod
    async def fetch_fastag_transactions(
        self,
        reg_no: str,
        from_dt: datetime,
        to_dt: datetime,
    ) -> List[Dict[str, Any]]:
        """Fetch FASTag toll plaza crossings within `[from_dt, to_dt]`."""


class LiveULIPProvider(ULIPProvider):
    """
    Production ULIP HTTP client:
    - Base URL pinned strictly to `settings.ULIP_BASE_URL` (no caller-supplied URLs).
    - Strict 8-second HTTP timeout.
    - Retries ONLY on 429 / 502 / 503 with bounded exponential backoff.
    - Bearer token cached in Redis under `ulip:auth:token` with TTL = expiry - 5 min
      and an `asyncio.Lock` to prevent login stampedes.
    """

    def __init__(
        self,
        *,
        redis_client: Any = None,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        raw_base = (settings.ULIP_BASE_URL or "").strip().rstrip("/")
        parsed = urlparse(raw_base)
        if parsed.scheme not in ("https", "http") or not parsed.netloc:
            raise ValueError("Invalid pinned ULIP_BASE_URL configuration.")
        if parsed.scheme != "https" and not settings.DEBUG:
            raise ValueError("ULIP_BASE_URL must use HTTPS outside DEBUG mode.")

        self.base_url = raw_base
        self.username = settings.ULIP_USERNAME
        self.password = settings.ULIP_PASSWORD
        self.redis_client = (
            redis_client
            if redis_client is not None
            else getattr(cache_service, "redis_client", None)
        )
        self._external_http_client = http_client
        self._login_lock = asyncio.Lock()
        self._mem_token: Optional[str] = None
        self._mem_token_exp: float = 0.0

    def _build_client(self) -> httpx.AsyncClient:
        if self._external_http_client is not None:
            return self._external_http_client
        return httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(_HTTP_TIMEOUT_SECONDS),
            follow_redirects=False,
        )

    async def _get_cached_token(self) -> Optional[str]:
        if self.redis_client is not None:
            try:
                val = self.redis_client.get(_ULIP_TOKEN_CACHE_KEY)
                if inspect.isawaitable(val):
                    val = await val
                if val:
                    return val.decode("utf-8") if isinstance(val, (bytes, bytearray)) else str(val)
            except Exception as exc:
                logger.warning("Redis ULIP token read failed: %s", exc)
        if self._mem_token and time.monotonic() < self._mem_token_exp:
            return self._mem_token
        return None

    async def _set_cached_token(self, token: str, ttl_seconds: int) -> None:
        ttl = max(60, int(ttl_seconds))
        self._mem_token = token
        self._mem_token_exp = time.monotonic() + ttl
        if self.redis_client is not None:
            try:
                res = self.redis_client.set(_ULIP_TOKEN_CACHE_KEY, token, ex=ttl)
                if inspect.isawaitable(res):
                    await res
            except Exception as exc:
                logger.warning("Redis ULIP token write failed: %s", exc)

    async def _clear_cached_token(self) -> None:
        self._mem_token = None
        self._mem_token_exp = 0.0
        if self.redis_client is not None:
            try:
                res = self.redis_client.delete(_ULIP_TOKEN_CACHE_KEY)
                if inspect.isawaitable(res):
                    await res
            except Exception:
                pass

    async def _authenticate(self, force_refresh: bool = False) -> str:
        if not force_refresh:
            cached = await self._get_cached_token()
            if cached:
                return cached

        async with self._login_lock:
            if not force_refresh:
                cached = await self._get_cached_token()
                if cached:
                    return cached

            if not self.username or not self.password:
                raise ULIPServiceError("ULIP credentials are not configured.")

            owns_client = self._external_http_client is None
            client = self._build_client()
            try:
                resp = await self._request_with_backoff(
                    client,
                    "POST",
                    "/ulip/v1.0.0/user/login",
                    json={"username": self.username, "password": self.password},
                    headers={"Content-Type": "application/json", "Accept": "application/json"},
                )
            finally:
                if owns_client:
                    await client.aclose()

            if resp.status_code >= 400:
                raise ULIPServiceError(f"ULIP authentication failed with HTTP {resp.status_code}.")

            data = resp.json()
            response_obj = data.get("response") if isinstance(data.get("response"), dict) else data
            token = (
                response_obj.get("id")
                or response_obj.get("token")
                or response_obj.get("access_token")
                or data.get("token")
            )
            if not token:
                raise ULIPServiceError("ULIP login response did not include a bearer token.")

            raw_expires = (
                response_obj.get("expires_in")
                or response_obj.get("expiry")
                or _DEFAULT_TOKEN_EXPIRY_SECONDS
            )
            try:
                expiry_secs = int(raw_expires)
            except (TypeError, ValueError):
                expiry_secs = _DEFAULT_TOKEN_EXPIRY_SECONDS

            ttl = max(60, expiry_secs - _TOKEN_SAFETY_MARGIN_SECONDS)
            await self._set_cached_token(str(token), ttl)
            return str(token)

    async def _request_with_backoff(
        self,
        client: httpx.AsyncClient,
        method: str,
        path: str,
        **kwargs: Any,
    ) -> httpx.Response:
        last_exc: Optional[Exception] = None
        for attempt in range(_MAX_RETRIES + 1):
            try:
                resp = await client.request(method, path, **kwargs)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = exc
                if attempt < _MAX_RETRIES:
                    await asyncio.sleep(min(2.0, 0.25 * (2**attempt)))
                    continue
                raise ULIPServiceError("ULIP upstream request timed out or failed.") from exc

            if resp.status_code in _RETRYABLE_STATUS_CODES and attempt < _MAX_RETRIES:
                await asyncio.sleep(min(2.0, 0.25 * (2**attempt)))
                continue
            return resp

        raise ULIPServiceError("ULIP upstream request exhausted retries.") from last_exc

    async def _post_ulip_api(self, path: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        token = await self._authenticate(force_refresh=False)
        owns_client = self._external_http_client is None
        client = self._build_client()
        try:
            headers = {
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            }
            resp = await self._request_with_backoff(client, "POST", path, json=payload, headers=headers)
            if resp.status_code == 401:
                await self._clear_cached_token()
                token = await self._authenticate(force_refresh=True)
                headers["Authorization"] = f"Bearer {token}"
                resp = await self._request_with_backoff(
                    client, "POST", path, json=payload, headers=headers
                )
        finally:
            if owns_client:
                await client.aclose()

        if resp.status_code >= 400:
            raise ULIPServiceError(f"ULIP API error HTTP {resp.status_code}.")
        data = resp.json()
        if isinstance(data, dict) and isinstance(data.get("response"), list) and data["response"]:
            first = data["response"][0]
            if isinstance(first, dict) and isinstance(first.get("response"), dict):
                return first["response"]
            if isinstance(first, dict):
                return first
        return data if isinstance(data, dict) else {}

    async def fetch_vahan(self, reg_no: str) -> Dict[str, Any]:
        cleaned = str(reg_no or "").replace("-", "").replace(" ", "").upper()
        return await self._post_ulip_api("/ulip/v1.0.0/VAHAN/01", {"vehiclenumber": cleaned})

    async def fetch_sarathi(self, dl_number: str, dob: str) -> Dict[str, Any]:
        cleaned = str(dl_number or "").replace(" ", "").upper()
        return await self._post_ulip_api(
            "/ulip/v1.0.0/SARATHI/01",
            {"dlnumber": cleaned, "dob": str(dob or "").strip()},
        )

    async def fetch_fastag_transactions(
        self,
        reg_no: str,
        from_dt: datetime,
        to_dt: datetime,
    ) -> List[Dict[str, Any]]:
        cleaned = str(reg_no or "").replace("-", "").replace(" ", "").upper()
        data = await self._post_ulip_api(
            "/ulip/v1.0.0/FASTAG/01",
            {
                "vehiclenumber": cleaned,
                "from": from_dt.astimezone(timezone.utc).isoformat(),
                "to": to_dt.astimezone(timezone.utc).isoformat(),
            },
        )
        txns = data.get("transactions") or data.get("txnList") or []
        return list(txns) if isinstance(txns, list) else []


class MockULIPProvider(ULIPProvider):
    """Deterministic ULIP mock provider for local development, pytest, and CI."""

    async def fetch_vahan(self, reg_no: str) -> Dict[str, Any]:
        norm = str(reg_no or "").upper().strip()
        today = datetime.now(timezone.utc).date()

        if "EXPIR" in norm and "SOON" not in norm:
            rc_status = "ACTIVE"
            fitness_date = today - timedelta(days=12)
            insurance_date = today + timedelta(days=90)
            permit_date = today + timedelta(days=180)
            pucc_date = today + timedelta(days=60)
        elif "SOON" in norm:
            rc_status = "ACTIVE"
            fitness_date = today + timedelta(days=7)
            insurance_date = today + timedelta(days=120)
            permit_date = today + timedelta(days=200)
            pucc_date = today + timedelta(days=80)
        else:
            rc_status = "ACTIVE"
            fitness_date = today + timedelta(days=240)
            insurance_date = today + timedelta(days=180)
            permit_date = today + timedelta(days=300)
            pucc_date = today + timedelta(days=150)

        return {
            "rc_status": rc_status,
            "fitness_upto": fitness_date.isoformat(),
            "insurance_upto": insurance_date.isoformat(),
            "permit_upto": permit_date.isoformat(),
            "pucc_upto": pucc_date.isoformat(),
            "vehicle_class": "Heavy Goods Vehicle (HGV)",
            # Raw PII fields below intentionally test scrubbing in ULIPService
            "owner_name": "Demo Fleet Pvt Ltd",
            "father_name": "R. K. Sharma",
            "owner_mobile": "+919999900000",
            "present_address": "123 Industrial Area, Noida",
        }

    async def fetch_sarathi(self, dl_number: str, dob: str) -> Dict[str, Any]:
        norm = str(dl_number or "").upper().strip()
        today = datetime.now(timezone.utc).date()

        if "LMVONLY" in norm or "NOMHV" in norm:
            classes = ["MCWG", "LMV"]
        else:
            classes = ["LMV", "TRANS", "HMV"]

        return {
            "dl_status": "ACTIVE",
            "validity_nt": (today + timedelta(days=1200)).isoformat(),
            "validity_tr": (today + timedelta(days=365)).isoformat(),
            "vehicle_classes": classes,
            # Raw PII included intentionally to verify scrubbing
            "aadhaar": "1234-5678-9012",
            "address": "42 Transport Nagar, Delhi",
            "father_name": "Mohan Lal",
            "phone_number": "+919811122233",
        }

    async def fetch_fastag_transactions(
        self,
        reg_no: str,
        from_dt: datetime,
        to_dt: datetime,
    ) -> List[Dict[str, Any]]:
        norm = str(reg_no or "").replace("-", "").replace(" ", "").upper()
        span = max(timedelta(minutes=30), to_dt - from_dt)
        t1 = from_dt + span * 0.35
        t2 = from_dt + span * 0.70
        seed = hashlib.sha256(norm.encode("utf-8")).hexdigest()[:8].upper()
        return [
            {
                "external_txn_id": f"FT-{seed}-{int(t1.timestamp())}-1",
                "plaza_code": "NH48-KHERKI",
                "plaza_name": "Kherki Daula Toll Plaza",
                "plaza_lat": 28.3965,
                "plaza_lng": 76.9822,
                "toll_amount_inr": 245.0,
                "crossed_at": t1.astimezone(timezone.utc).isoformat(),
            },
            {
                "external_txn_id": f"FT-{seed}-{int(t2.timestamp())}-2",
                "plaza_code": "NH48-SHAHJAHANPUR",
                "plaza_name": "Shahjahanpur Toll Plaza",
                "plaza_lat": 27.9892,
                "plaza_lng": 76.4470,
                "toll_amount_inr": 320.0,
                "crossed_at": t2.astimezone(timezone.utc).isoformat(),
            },
        ]


def get_ulip_provider(redis_client: Any = None) -> ULIPProvider:
    if (settings.ULIP_MODE or "mock").strip().lower() == "live":
        return LiveULIPProvider(redis_client=redis_client)
    return MockULIPProvider()
