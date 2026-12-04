"""
FleetGuard — Tenant-Scoped Analytics Cache & Invalidation Helper

Combines Redis (when configured in production) with a bounded in-process TTL cache
using per-company version epochs so operational mutations (trips, expenses, payments,
fuel, maintenance, documents) immediately invalidate stale report aggregates cleanly.
"""

import time
from typing import Any, Optional

from services.cache_service import cache_service

_DEFAULT_TTL_SECONDS = 120
_MAX_ENTRIES = 512

# In-process store: key -> (expires_at_monotonic, payload)
_mem_cache: dict[str, tuple[float, Any]] = {}
# Per-company version counter for O(1) tenant-wide invalidation
_company_versions: dict[int, int] = {}


def get_company_cache_version(company_id: int) -> int:
    return _company_versions.get(company_id, 1)


async def invalidate_company_analytics(company_id: Optional[int]) -> None:
    if not company_id:
        return
    cid = int(company_id)
    new_ver = _company_versions.get(cid, 1) + 1
    _company_versions[cid] = new_ver

    prefix = f"analytics:c{cid}:"
    stale_keys = [k for k in _mem_cache if k.startswith(prefix)]
    for k in stale_keys:
        _mem_cache.pop(k, None)

    if cache_service.redis_client:
        try:
            await cache_service.redis_client.set(f"analytics:ver:{cid}", str(new_ver), ex=86400)
        except Exception:
            pass


async def _resolve_version(company_id: int) -> int:
    if cache_service.redis_client:
        try:
            raw = await cache_service.redis_client.get(f"analytics:ver:{company_id}")
            if raw is not None:
                return int(raw)
        except Exception:
            pass
    return get_company_cache_version(company_id)


async def get_analytics_cached(company_id: int, scope: str, params_key: str) -> Optional[Any]:
    ver = await _resolve_version(company_id)
    full_key = f"analytics:c{company_id}:v{ver}:{scope}:{params_key}"

    entry = _mem_cache.get(full_key)
    if entry is not None:
        exp, val = entry
        if time.monotonic() < exp:
            return val
        _mem_cache.pop(full_key, None)

    redis_val = await cache_service.get(full_key)
    if redis_val is not None:
        _mem_cache[full_key] = (time.monotonic() + _DEFAULT_TTL_SECONDS, redis_val)
        return redis_val
    return None


async def set_analytics_cached(
    company_id: int,
    scope: str,
    params_key: str,
    payload: Any,
    *,
    ttl: int = _DEFAULT_TTL_SECONDS,
) -> None:
    ver = await _resolve_version(company_id)
    full_key = f"analytics:c{company_id}:v{ver}:{scope}:{params_key}"

    if len(_mem_cache) >= _MAX_ENTRIES:
        # Evict oldest inserted key safely
        oldest_key = next(iter(_mem_cache), None)
        if oldest_key:
            _mem_cache.pop(oldest_key, None)

    _mem_cache[full_key] = (time.monotonic() + ttl, payload)
    await cache_service.set(full_key, payload, ttl=ttl)
