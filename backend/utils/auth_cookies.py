"""
FleetGuard TMS — HttpOnly Cookie & Double-Submit CSRF Utilities

Centralizes setting/clearing auth + CSRF cookies and enforcing double-submit
CSRF validation on state-changing requests authenticated via cookies.
"""

import hmac
import secrets
from typing import Optional

from fastapi import Request, Response
from fastapi.responses import JSONResponse

from config import settings

_STATE_CHANGING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

_CSRF_EXEMPT_PATHS = frozenset({
    "/api/v1/auth/login",
    "/api/v1/auth/register",
    "/api/v1/auth/forgot-password/request",
    "/api/v1/auth/forgot-password/reset",
    "/api/v1/auth/request-otp",
    "/api/v1/auth/verify-otp",
    "/api/v1/auth/resend-otp",
    "/api/v1/auth/owner-qr/verify",
    "/api/v1/admin/auth/login",
    "/api/v1/driver-app/send-otp",
    "/api/v1/driver-app/verify-otp",
})

_CSRF_EXEMPT_PREFIXES = (
    "/api/v1/tracking/telematics",
    "/api/tracking/telematics",
    "/api/v1/webhooks",
)


def is_web_client_request(request: Request) -> bool:
    """Return True when the caller explicitly declares itself a web browser client."""
    return (request.headers.get("X-Client-Type") or "").strip().lower() == "web"


def has_bearer_authorization(request: Request) -> bool:
    """Return True if the request presents a non-empty Bearer token header."""
    auth_header = (request.headers.get("Authorization") or "").strip()
    if not auth_header.lower().startswith("bearer "):
        return False
    return bool(auth_header[7:].strip())


def extract_bearer_or_cookie_token(
    request: Optional[Request],
    bearer_token: Optional[str],
    cookie_name: Optional[str] = None,
) -> Optional[str]:
    """
    Extract a JWT from Authorization Bearer first, falling back to HttpOnly cookie.
    """
    if bearer_token and str(bearer_token).strip():
        return str(bearer_token).strip()

    if request is not None:
        auth_header = (request.headers.get("Authorization") or "").strip()
        if auth_header.lower().startswith("bearer "):
            raw = auth_header[7:].strip()
            if raw:
                return raw

        target_cookie = cookie_name or settings.AUTH_COOKIE_NAME
        cookie_val = request.cookies.get(target_cookie)
        if cookie_val and str(cookie_val).strip():
            return str(cookie_val).strip()

    return None


def set_auth_cookies(
    response: Response,
    access_token: Optional[str],
    refresh_token: Optional[str] = None,
    *,
    remember_me: bool = False,
) -> str:
    """
    Set HttpOnly auth cookies and a readable non-HttpOnly double-submit CSRF cookie.
    """
    csrf_token = secrets.token_urlsafe(32)
    session_max_age = (settings.REMEMBER_ME_EXPIRE_DAYS * 86400) if remember_me else 86400

    if access_token:
        response.set_cookie(
            key=settings.AUTH_COOKIE_NAME,
            value=access_token,
            max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            path="/",
            domain=settings.COOKIE_DOMAIN,
            secure=settings.COOKIE_SECURE,
            httponly=True,
            samesite=settings.COOKIE_SAMESITE,
        )

    if refresh_token:
        response.set_cookie(
            key=settings.REFRESH_COOKIE_NAME,
            value=refresh_token,
            max_age=session_max_age,
            path="/api/v1/auth/refresh",
            domain=settings.COOKIE_DOMAIN,
            secure=settings.COOKIE_SECURE,
            httponly=True,
            samesite=settings.COOKIE_SAMESITE,
        )

    response.set_cookie(
        key=settings.CSRF_COOKIE_NAME,
        value=csrf_token,
        max_age=session_max_age,
        path="/",
        domain=settings.COOKIE_DOMAIN,
        secure=settings.COOKIE_SECURE,
        httponly=False,
        samesite=settings.COOKIE_SAMESITE,
    )
    return csrf_token


def clear_auth_cookies(response: Response) -> None:
    """Clear access, refresh, and CSRF cookies from the client."""
    response.delete_cookie(
        key=settings.AUTH_COOKIE_NAME,
        path="/",
        domain=settings.COOKIE_DOMAIN,
        secure=settings.COOKIE_SECURE,
        httponly=True,
        samesite=settings.COOKIE_SAMESITE,
    )
    response.delete_cookie(
        key=settings.REFRESH_COOKIE_NAME,
        path="/api/v1/auth/refresh",
        domain=settings.COOKIE_DOMAIN,
        secure=settings.COOKIE_SECURE,
        httponly=True,
        samesite=settings.COOKIE_SAMESITE,
    )
    response.delete_cookie(
        key=settings.CSRF_COOKIE_NAME,
        path="/",
        domain=settings.COOKIE_DOMAIN,
        secure=settings.COOKIE_SECURE,
        httponly=False,
        samesite=settings.COOKIE_SAMESITE,
    )


def enforce_double_submit_csrf(request: Request) -> Optional[JSONResponse]:
    """
    Validate X-CSRF-Token header against fg_csrf_token cookie on state-changing
    cookie-authenticated requests. Returns a 403 JSONResponse on mismatch or None.
    """
    if request.method.upper() not in _STATE_CHANGING_METHODS:
        return None

    # Mobile/API clients authenticating via Bearer header skip CSRF validation.
    if has_bearer_authorization(request):
        return None

    normalized_path = request.url.path.rstrip("/") or "/"
    if normalized_path in _CSRF_EXEMPT_PATHS or any(
        normalized_path.startswith(prefix) for prefix in _CSRF_EXEMPT_PREFIXES
    ):
        return None

    has_access_cookie = bool(request.cookies.get(settings.AUTH_COOKIE_NAME))
    has_refresh_cookie = normalized_path == "/api/v1/auth/refresh" and bool(
        request.cookies.get(settings.REFRESH_COOKIE_NAME)
    )
    if not (has_access_cookie or has_refresh_cookie):
        return None

    csrf_cookie = request.cookies.get(settings.CSRF_COOKIE_NAME)
    csrf_header = request.headers.get("X-CSRF-Token")
    if not csrf_cookie or not csrf_header or not hmac.compare_digest(csrf_cookie, csrf_header):
        return JSONResponse(
            status_code=403,
            content={"detail": "CSRF validation failed."},
        )

    return None
