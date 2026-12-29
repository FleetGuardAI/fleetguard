"""
FleetGuard TMS — Rate Limiter Utility (FG-SEC-021)
Centralized SlowAPI rate limiter using configurable Redis backing store
and trusted reverse-proxy hop extraction.
"""

import ipaddress
import os
import sys
from typing import Optional
from fastapi import Request
from slowapi import Limiter
from slowapi.util import get_remote_address
from config import settings


def resolve_rate_limit_storage_uri(
    redis_url: Optional[str] = None,
    *,
    is_test_env: Optional[bool] = None,
) -> str:
    """
    Resolve SlowAPI storage backend URI.
    Uses configured REDIS_URL in staging/production, falling back to 'memory://'
    in local dev (when unset) and automated test runs.
    """
    if is_test_env is None:
        is_test_env = (
            "pytest" in sys.modules
            or bool(os.getenv("PYTEST_CURRENT_TEST"))
            or bool(os.getenv("TEST_DATABASE_URL"))
        )
    if is_test_env:
        return "memory://"
    candidate = redis_url if redis_url is not None else getattr(settings, "REDIS_URL", None)
    if candidate and str(candidate).strip():
        return str(candidate).strip()
    return "memory://"


def get_client_ip(request: Request) -> str:
    """
    Extract client IP safely across N trusted reverse proxies.
    Reads `TRUSTED_PROXY_COUNT` hops from the right of X-Forwarded-For
    (ignoring leftmost client-spoofed entries) and validates IP syntax.
    """
    trusted_proxies = int(getattr(settings, "TRUSTED_PROXY_COUNT", 1) or 0)
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded and trusted_proxies > 0:
        parts = [part.strip() for part in forwarded.split(",") if part.strip()]
        if len(parts) >= trusted_proxies:
            candidate = parts[-trusted_proxies]
            try:
                return str(ipaddress.ip_address(candidate))
            except ValueError:
                pass
    return get_remote_address(request)


_rate_limit_storage_uri = resolve_rate_limit_storage_uri()
_limiter_kwargs = {
    "key_func": get_client_ip,
    "default_limits": ["300/minute"],
    "headers_enabled": False,
    "storage_uri": _rate_limit_storage_uri,
    "in_memory_fallback_enabled": True,
    "enabled": getattr(settings, "RATE_LIMIT_ENABLED", True),
}
if _rate_limit_storage_uri != "memory://":
    _limiter_kwargs["storage_options"] = {
        "socket_connect_timeout": 1.5,
        "socket_timeout": 1.5,
        "retry_on_timeout": False,
    }

limiter = Limiter(**_limiter_kwargs)
