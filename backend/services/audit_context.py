"""
FleetGuard — Audit Request Context Carrier

Uses Python contextvars populated by FastAPI HTTP middleware so any service or router
emitting an audit event automatically captures authentic server-observed request
correlation metadata (request_id, IP, User-Agent, device summary, endpoint, method, source_app)
without trusting client-forged actor or tenant identifiers.
"""

import contextvars
from typing import Any, Optional

from fastapi import Request


audit_req_ctx: contextvars.ContextVar[Optional[dict[str, Any]]] = contextvars.ContextVar(
    "audit_req_ctx", default=None
)


def extract_client_ip(request: Optional[Request]) -> Optional[str]:
    if request is None:
        return None
    xff = request.headers.get("x-forwarded-for") or request.headers.get("X-Forwarded-For")
    if xff:
        first_ip = xff.split(",")[0].strip()
        if first_ip:
            return first_ip[:64]
    xri = request.headers.get("x-real-ip") or request.headers.get("X-Real-IP")
    if xri:
        return xri.strip()[:64]
    if request.client and request.client.host:
        return str(request.client.host)[:64]
    return None


def parse_device_info(user_agent: Optional[str]) -> Optional[str]:
    if not user_agent:
        return None
    ua = user_agent.strip()
    ua_low = ua.lower()

    if "dart" in ua_low or "flutter" in ua_low:
        os_part = "Android" if "android" in ua_low else ("iOS" if ("iphone" in ua_low or "ios" in ua_low) else "Mobile")
        return f"Flutter App · {os_part}"
    if "okhttp" in ua_low:
        return "Mobile Client · Android"
    if "cfnetwork" in ua_low or "darwin" in ua_low:
        return "Mobile Client · iOS"

    browser = "Browser"
    if "edg/" in ua_low:
        browser = "Edge"
    elif "chrome/" in ua_low and "chromium" not in ua_low:
        browser = "Chrome"
    elif "firefox/" in ua_low:
        browser = "Firefox"
    elif "safari/" in ua_low and "chrome/" not in ua_low:
        browser = "Safari"
    elif "postman" in ua_low:
        browser = "Postman"
    elif "curl" in ua_low or "httpx" in ua_low or "python" in ua_low:
        browser = "API Client"
    elif "testclient" in ua_low:
        browser = "Automated Client"

    os_name = "Unknown OS"
    if "windows" in ua_low:
        os_name = "Windows"
    elif "android" in ua_low:
        os_name = "Android"
    elif "iphone" in ua_low or "ipad" in ua_low:
        os_name = "iOS"
    elif "mac os" in ua_low or "macintosh" in ua_low:
        os_name = "macOS"
    elif "linux" in ua_low:
        os_name = "Linux"

    return f"{browser} · {os_name}"[:250]


def infer_source_app(request: Optional[Request], path: Optional[str] = None) -> str:
    if request is None:
        return "SYSTEM_AUTOMATION"

    header_app = (
        request.headers.get("x-client-app")
        or request.headers.get("x-vahan-app")
        or ""
    ).strip().upper()

    if header_app in ("DRIVER_APP", "OWNER_APP", "OWNER_WEB", "SUPER_ADMIN_CONSOLE"):
        return header_app
    if "DRIVER" in header_app:
        return "DRIVER_APP"
    if "OWNER" in header_app and "MOBILE" in header_app:
        return "OWNER_APP"

    req_path = (path or request.url.path or "").lower()
    if req_path.startswith("/api/v1/driver") or "/fleet-invites/" in req_path and "verify" in req_path:
        return "DRIVER_APP"
    if req_path.startswith("/api/v1/owner") or req_path.startswith("/api/v1/auth/owner-qr/verify"):
        return "OWNER_APP"
    if req_path.startswith("/api/v1/admin") or req_path.startswith("/admin"):
        return "SUPER_ADMIN_CONSOLE"

    ua_low = (request.headers.get("user-agent") or "").lower()
    if "dart" in ua_low or "flutter" in ua_low:
        return "OWNER_APP"

    if req_path.startswith("/api/"):
        return "OWNER_WEB"
    return "BACKEND_API"


def build_request_audit_context(request: Request, req_id: str) -> dict[str, Any]:
    ua = request.headers.get("user-agent")
    path = request.url.path
    return {
        "request_id": req_id,
        "ip_address": extract_client_ip(request),
        "user_agent": ua[:250] if ua else None,
        "device_info": parse_device_info(ua),
        "endpoint": path[:250] if path else None,
        "http_method": request.method[:16] if request.method else None,
        "source_app": infer_source_app(request, path),
    }


def get_audit_request_context() -> dict[str, Any]:
    return dict(audit_req_ctx.get() or {})
