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

from models.admin_domain import AdminUser, AdminRole, Permission, AdminRolePermission
from schemas.admin_domain import AdminLogin, Token
from config import settings
from database import get_db
from utils.auth_cookies import extract_bearer_or_cookie_token

logger = logging.getLogger("fleetguard.admin_auth")

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60  # 60 minutes (FG-SEC-053)
_TEST_ADMIN_SECRET = "test-only-admin-jwt-secret-not-for-production-min32chars"

# FG-SEC-055: Admin Token Revocation Registry
_REVOKED_ADMIN_JTIS: set[str] = set()
_REVOKED_ADMIN_USERS: dict[int, datetime] = {}

def revoke_admin_token(token_or_jti: str) -> None:
    """Revoke an individual admin token by its JTI or raw token string."""
    jti = token_or_jti
    if "." in token_or_jti:
        try:
            payload = jwt.decode(
                token_or_jti,
                get_admin_jwt_secret(),
                algorithms=[ALGORITHM],
                options={"verify_exp": False},
            )
            jti = payload.get("jti") or token_or_jti
        except Exception:
            jti = token_or_jti
    if jti:
        _REVOKED_ADMIN_JTIS.add(jti)

def revoke_all_admin_tokens_for_user(admin_id: int) -> None:
    """Invalidate all tokens for an admin user issued prior to now."""
    _REVOKED_ADMIN_USERS[admin_id] = datetime.now(timezone.utc)

def is_admin_token_revoked(
    jti: Optional[str],
    admin_id: Optional[int] = None,
    token_iat: Optional[int] = None,
) -> bool:
    """Check if an admin token has been explicitly revoked."""
    if jti and jti in _REVOKED_ADMIN_JTIS:
        return True
    if admin_id and admin_id in _REVOKED_ADMIN_USERS:
        revoked_at = _REVOKED_ADMIN_USERS[admin_id]
        if token_iat is None:
            return True
        if int(token_iat) <= int(revoked_at.timestamp()):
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

async def authenticate_admin(email: str, password: str, db: AsyncSession) -> AdminUser:
    result = await db.execute(select(AdminUser).where(AdminUser.email == email))
    admin = result.scalar_one_or_none()
    if not admin:
        dummy_verify()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    if not verify_password(password, admin.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    if not admin.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin account is inactive")

    # Update last login
    admin.last_login = datetime.now(timezone.utc).replace(tzinfo=None)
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
        if is_admin_token_revoked(token_jti, admin_id=parsed_admin_id, token_iat=token_iat):
            logger.warning(f"Rejected revoked admin token for admin_id={parsed_admin_id}")
            raise credentials_exception
    except (jwt.PyJWTError, ValueError, TypeError):
        raise credentials_exception

    result = await db.execute(select(AdminUser).where(AdminUser.id == parsed_admin_id))
    admin = result.scalar_one_or_none()
    if admin is None:
        raise credentials_exception
    if not admin.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin account is inactive")
    return admin

def require_admin_permission(permission_name: str):
    async def permission_checker(admin: AdminUser = Depends(get_current_admin), db: AsyncSession = Depends(get_db)):
        from models.admin_domain import AdminRole, Permission, AdminRolePermission
        from sqlalchemy import select

        # Super admin has all permissions
        role_name = getattr(admin.role.name, "value", str(admin.role.name)) if (admin.role and getattr(admin.role, 'name', None)) else ""
        if role_name == "SUPER_ADMIN" or (admin.role and getattr(admin.role, 'name', None) == "SUPER_ADMIN"):
            return admin

        result = await db.execute(
            select(Permission.name)
            .join(AdminRolePermission, AdminRolePermission.permission_id == Permission.id)
            .where(AdminRolePermission.role_id == admin.role_id)
        )
        permissions = result.scalars().all()

        if permission_name not in permissions:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Missing required permission: {permission_name}"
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
    reason: Optional[str] = None
):
    from models.admin_domain import AdminAuditLog
    log = AdminAuditLog(
        admin_id=admin_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        old_value=old_value,
        new_value=new_value,
        reason=reason
    )
    db.add(log)
    await db.commit()
