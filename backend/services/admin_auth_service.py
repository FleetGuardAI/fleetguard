import os
import sys
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional
import jwt
from passlib.context import CryptContext
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from fastapi import HTTPException, status, Depends, Request
from fastapi.security import OAuth2PasswordBearer

from models.admin_domain import AdminUser, AdminRole, Permission, AdminRolePermission, RevokedAdminToken
from schemas.admin_domain import AdminLogin, Token
from config import settings
from database import get_db
from utils.auth_cookies import extract_bearer_or_cookie_token

logger = logging.getLogger("fleetguard.admin_auth")

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60  # 60 minutes (FG-SEC-053)
_TEST_ADMIN_SECRET = "test-only-admin-jwt-secret-not-for-production-min32chars"

# FG-SEC-055: Admin Token Revocation Registry (DB-backed + process cache for sync helpers)
_REVOKED_ADMIN_JTIS: set[str] = set()
_REVOKED_ADMIN_USERS: dict[int, datetime] = {}


def _extract_jti_and_exp(token_or_jti: str) -> tuple[str, Optional[datetime], Optional[int]]:
    """Extract JTI, expiration timestamp, and admin_id from a raw JWT or bare JTI."""
    jti = token_or_jti
    expires_at: Optional[datetime] = None
    parsed_admin_id: Optional[int] = None
    if "." in token_or_jti:
        try:
            payload = jwt.decode(
                token_or_jti,
                get_admin_jwt_secret(),
                algorithms=[ALGORITHM],
                options={"verify_exp": False},
            )
            jti = payload.get("jti") or token_or_jti
            raw_exp = payload.get("exp")
            if raw_exp is not None:
                expires_at = datetime.fromtimestamp(int(raw_exp), tz=timezone.utc)
            raw_aid = payload.get("admin_id")
            if raw_aid is not None:
                parsed_admin_id = int(raw_aid)
        except Exception:
            jti = token_or_jti
    return jti, expires_at, parsed_admin_id


def revoke_admin_token(token_or_jti: str) -> None:
    """Synchronously revoke an individual admin token in local memory (use revoke_admin_token_db in async handlers)."""
    jti, _, _ = _extract_jti_and_exp(token_or_jti)
    if jti:
        _REVOKED_ADMIN_JTIS.add(jti)


async def revoke_admin_token_db(
    token_or_jti: str,
    db: AsyncSession,
    admin_id: Optional[int] = None,
) -> None:
    """Persistently revoke an admin token JTI in PostgreSQL across all workers and restarts."""
    jti, expires_at, token_admin_id = _extract_jti_and_exp(token_or_jti)
    if not jti:
        return
    _REVOKED_ADMIN_JTIS.add(jti)
    resolved_admin_id = admin_id if admin_id is not None else token_admin_id
    existing = await db.execute(select(RevokedAdminToken).where(RevokedAdminToken.jti == jti))
    if existing.scalar_one_or_none() is None:
        db.add(
            RevokedAdminToken(
                jti=jti,
                admin_id=resolved_admin_id,
                expires_at=expires_at,
            )
        )
        await db.commit()


def revoke_all_admin_tokens_for_user(admin_id: int) -> None:
    """Synchronously record per-admin token cutoff in local memory (use revoke_all_admin_tokens_for_user_db with DB)."""
    _REVOKED_ADMIN_USERS[admin_id] = datetime.now(timezone.utc)


async def revoke_all_admin_tokens_for_user_db(admin_id: int, db: AsyncSession) -> None:
    """Persistently invalidate all existing tokens for an admin user in PostgreSQL."""
    now = datetime.now(timezone.utc)
    _REVOKED_ADMIN_USERS[admin_id] = now
    res = await db.execute(select(AdminUser).where(AdminUser.id == admin_id))
    admin = res.scalar_one_or_none()
    if admin is not None:
        admin.tokens_valid_after = now
        await db.commit()


def _is_cutoff_revoked(cutoff: Optional[datetime], token_iat: Optional[int]) -> bool:
    if cutoff is None:
        return False
    if token_iat is None:
        return True
    aware_cutoff = cutoff.replace(tzinfo=timezone.utc) if cutoff.tzinfo is None else cutoff
    return int(token_iat) <= int(aware_cutoff.timestamp())


def is_admin_token_revoked(
    jti: Optional[str],
    admin_id: Optional[int] = None,
    token_iat: Optional[int] = None,
) -> bool:
    """Check in-memory admin revocation state."""
    if jti and jti in _REVOKED_ADMIN_JTIS:
        return True
    if admin_id and admin_id in _REVOKED_ADMIN_USERS:
        return _is_cutoff_revoked(_REVOKED_ADMIN_USERS[admin_id], token_iat)
    return False


async def is_admin_token_revoked_db(
    jti: Optional[str],
    db: AsyncSession,
    admin_id: Optional[int] = None,
    token_iat: Optional[int] = None,
) -> bool:
    """Check both DB-backed revocation records and in-memory revocation registry."""
    if is_admin_token_revoked(jti, admin_id=admin_id, token_iat=token_iat):
        return True
    if jti:
        rev_res = await db.execute(
            select(RevokedAdminToken.id).where(RevokedAdminToken.jti == jti).limit(1)
        )
        if rev_res.scalar_one_or_none() is not None:
            return True
    if admin_id is not None:
        cutoff_res = await db.execute(
            select(AdminUser.tokens_valid_after).where(AdminUser.id == admin_id).limit(1)
        )
        tokens_valid_after = cutoff_res.scalar_one_or_none()
        if _is_cutoff_revoked(tokens_valid_after, token_iat):
            return True
    return False


def clear_admin_revocations_for_testing() -> None:
    """Helper for test cleanup."""
    _REVOKED_ADMIN_JTIS.clear()
    _REVOKED_ADMIN_USERS.clear()


def get_admin_jwt_secret() -> str:
    """
    FG-SEC-003: Require a dedicated, strong admin JWT secret.
    Rejects fallback to default or shared user secrets.
    Enforces minimum 32-character key length.
    """
    secret = getattr(settings, "ADMIN_JWT_SECRET", None) or os.getenv("ADMIN_JWT_SECRET")
    if secret and str(secret).strip():
        secret_str = str(secret).strip()
        if len(secret_str) < 32:
            raise RuntimeError(
                "ADMIN_JWT_SECRET must be at least 32 characters long for production security."
            )
        return secret_str

    # In test environments, provide an isolated test secret if none was explicitly configured
    is_test_env = (
        "pytest" in sys.modules
        or bool(os.getenv("PYTEST_CURRENT_TEST"))
        or bool(os.getenv("TEST_DATABASE_URL"))
    )
    if is_test_env:
        return _TEST_ADMIN_SECRET

    raise RuntimeError(
        "CRITICAL: ADMIN_JWT_SECRET environment variable is missing or empty. "
        "Production deployment requires a dedicated, cryptographically secure 32+ character admin JWT secret."
    )


from utils.security import verify_password as utils_verify_password, hash_password, dummy_verify
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/admin/auth/login", auto_error=False)

def verify_password(plain_password, hashed_password):
    return utils_verify_password(plain_password, hashed_password)

def get_password_hash(password):
    return hash_password(password)

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    to_encode = data.copy()
    now = datetime.now(timezone.utc)
    if expires_delta:
        expire = now + expires_delta
    else:
        expire = now + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    if "jti" not in to_encode:
        import secrets
        to_encode["jti"] = secrets.token_urlsafe(24)
    if "iat" not in to_encode:
        to_encode["iat"] = int(now.timestamp())
    to_encode.update({"exp": expire, "token_type": "admin_access"})
    encoded_jwt = jwt.encode(to_encode, get_admin_jwt_secret(), algorithm=ALGORITHM)
    return encoded_jwt

async def authenticate_admin(
    email: str,
    password: str,
    db: AsyncSession,
    request: Optional[Request] = None,
) -> AdminUser:
    from sqlalchemy import func
    from services.admin_rbac import record_admin_audit

    normalized_email = (email or "").strip().lower()
    result = await db.execute(select(AdminUser).where(func.lower(AdminUser.email) == normalized_email))
    admin = result.scalar_one_or_none()
    if not admin:
        dummy_verify()
        await record_admin_audit(
            db,
            action="ADMIN_LOGIN_FAILED",
            actor_email=normalized_email,
            resource_type="ADMIN_SESSION",
            reason="Unknown administrator email",
            status="FAILURE",
            request=request,
            commit=True,
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    if not verify_password(password, admin.password_hash):
        await record_admin_audit(
            db,
            action="ADMIN_LOGIN_FAILED",
            admin=admin,
            resource_type="ADMIN_SESSION",
            resource_id=str(admin.id),
            reason="Incorrect password",
            status="FAILURE",
            request=request,
            commit=True,
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    if getattr(admin, "account_status", "ACTIVE") == "PENDING_ACTIVATION":
        await record_admin_audit(
            db,
            action="ADMIN_LOGIN_FAILED",
            admin=admin,
            resource_type="ADMIN_SESSION",
            resource_id=str(admin.id),
            reason="Account pending invitation activation",
            status="DENIED",
            request=request,
            commit=True,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account activation pending. Please set your password using the invitation link.",
        )

    if not admin.is_active:
        await record_admin_audit(
            db,
            action="ADMIN_LOGIN_FAILED",
            admin=admin,
            resource_type="ADMIN_SESSION",
            resource_id=str(admin.id),
            reason="Admin account is inactive",
            status="DENIED",
            request=request,
            commit=True,
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin account is inactive")

    # Update last login in UTC
    admin.last_login = datetime.now(timezone.utc)
    await db.commit()

    return admin


async def get_current_admin(
    request: Request = None,
    token: Optional[str] = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> AdminUser:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate admin credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    resolved_token = extract_bearer_or_cookie_token(request, token, settings.AUTH_COOKIE_NAME)
    if not resolved_token:
        raise credentials_exception
    try:
        payload = jwt.decode(
            resolved_token,
            get_admin_jwt_secret(),
            algorithms=[ALGORITHM],
            leeway=10,
        )
        if payload.get("token_type") != "admin_access":
            logger.warning("Rejected non-admin token type presented to admin endpoint")
            raise credentials_exception
        raw_admin_id = payload.get("admin_id")
        token_jti: Optional[str] = payload.get("jti")
        token_iat = payload.get("iat")
        if raw_admin_id is None:
            raise credentials_exception
        parsed_admin_id = int(raw_admin_id)
        if await is_admin_token_revoked_db(token_jti, db=db, admin_id=parsed_admin_id, token_iat=token_iat):
            logger.warning(f"Rejected revoked admin token for admin_id={parsed_admin_id}")
            raise credentials_exception
    except (jwt.PyJWTError, ValueError, TypeError):
        raise credentials_exception

    result = await db.execute(select(AdminUser).where(AdminUser.id == parsed_admin_id))
    admin = result.scalar_one_or_none()
    if admin is None:
        raise credentials_exception
    if not admin.is_active or getattr(admin, "account_status", "ACTIVE") == "PENDING_ACTIVATION":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin account is inactive")
    return admin


async def require_super_admin(
    request: Request,
    admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminUser:
    from services.admin_rbac import is_super_admin_user, record_admin_audit

    if is_super_admin_user(admin):
        return admin

    await record_admin_audit(
        db,
        action="PERMISSION_DENIED",
        admin=admin,
        resource_type="ADMIN_PRIVILEGED_ENDPOINT",
        resource_id=request.url.path,
        reason="Requires SUPER_ADMIN role",
        status="DENIED",
        request=request,
        commit=True,
    )
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Restricted: SUPER_ADMIN privileges are required for this operation.",
    )


def require_admin_permission(permission_name: str):
    async def permission_checker(
        request: Request,
        admin: AdminUser = Depends(get_current_admin),
        db: AsyncSession = Depends(get_db),
    ):
        from services.admin_rbac import (
            get_effective_admin_permissions,
            is_super_admin_user,
            record_admin_audit,
        )

        if is_super_admin_user(admin):
            return admin

        permissions = await get_effective_admin_permissions(admin, db)
        if permission_name not in permissions:
            await record_admin_audit(
                db,
                action="PERMISSION_DENIED",
                admin=admin,
                resource_type="ADMIN_PERMISSION",
                resource_id=permission_name,
                new_value={"path": request.url.path, "method": request.method},
                reason=f"Missing required permission: {permission_name}",
                status="DENIED",
                request=request,
                commit=True,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Missing required permission: {permission_name}",
            )
        return admin

    return permission_checker


async def create_audit_log(
    db: AsyncSession,
    admin_id: int,
    action: str,
    resource_type: Optional[str] = None,
    resource_id: Optional[str] = None,
    old_value: Optional[str] = None,
    new_value: Optional[str] = None,
    reason: Optional[str] = None,
    request: Optional[Request] = None,
):
    from services.admin_rbac import record_admin_audit

    admin_obj = await db.get(AdminUser, admin_id) if admin_id else None
    await record_admin_audit(
        db,
        action=action,
        admin=admin_obj,
        admin_id=admin_id,
        resource_type=resource_type,
        resource_id=resource_id,
        old_value=old_value,
        new_value=new_value,
        reason=reason,
        request=request,
        commit=True,
    )
