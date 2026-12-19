"""
FleetGuard — Authentication Service

All authentication business logic lives here. Routers are kept intentionally
thin and delegate entirely to this module.

Responsibilities:
  - Company registration (atomic: company + admin user + JWT)
  - Dual-identifier login (email OR mobile number)
  - Remember-me session persistence with company/user mapping
  - Forgot-password and reset-password token workflows
  - JWT creation and decoding
  - FastAPI dependency: get_current_user()
"""

import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import httpx
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
import jwt
from sqlalchemy import or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from config import settings
from database import bind_request_tenant_sessions, get_db
from models.auth_session import AuthSession
from models.company import Company, CompanyStatus
from models.password_reset_token import PasswordResetToken
from models.user import User, UserRole
from schemas.auth import (
    CompanyOut,
    CompanyRegistrationRequest,
        ForgotPasswordRequest,
        ForgotPasswordResponse,
        GenericMessageResponse,
    RegisterCompanyResponse,
        ResetPasswordRequest,
    TokenResponse,
    UserOut,
)

logger = logging.getLogger("fleetguard.auth")

from utils.security import (
    create_access_token,
    decode_access_token,
    dummy_verify,
    hash_password,
    verify_password,
)
from utils.auth_cookies import extract_bearer_or_cookie_token

# OAuth2 bearer scheme — tokenUrl is informational for Swagger UI; auto_error=False allows HttpOnly cookie fallback
_oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)


# ---------------------------------------------------------------------------
# Internal helpers — not exported; used only within this module
# ---------------------------------------------------------------------------

def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


LAST_SEEN_THROTTLE_INTERVAL = timedelta(minutes=5)


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    """Normalize naive/aware datetimes to UTC for safe comparison across SQLite and PostgreSQL."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


async def touch_auth_session_last_seen(
    db: AsyncSession,
    auth_session: AuthSession,
    now: Optional[datetime] = None,
) -> bool:
    """
    Throttled, non-blocking update of ``auth_sessions.last_seen_at``.

    Skips writes completely if ``last_seen_at`` is within the last 5 minutes.
    When an update is needed, executes an explicit conditional UPDATE (using
    ``FOR UPDATE SKIP LOCKED`` on PostgreSQL) and commits immediately so
    concurrent requests never hold a row lock across the entire request.
    """
    current_time = now or _utcnow()
    cutoff = current_time - LAST_SEEN_THROTTLE_INTERVAL
    last_seen = _as_utc(getattr(auth_session, "last_seen_at", None))
    if last_seen is not None and last_seen >= cutoff:
        return False

    bind = None
    try:
        bind = db.get_bind()
    except Exception:
        bind = None
    dialect_name = getattr(getattr(bind, "dialect", None), "name", None)

    if dialect_name == "postgresql":
        stmt = text(
            "UPDATE auth_sessions "
            "SET last_seen_at = :now "
            "WHERE id IN ("
            "    SELECT id FROM auth_sessions "
            "    WHERE id = :id AND (last_seen_at IS NULL OR last_seen_at < :cutoff) "
            "    FOR UPDATE SKIP LOCKED"
            ")"
        )
        await db.execute(
            stmt,
            {"now": current_time, "id": auth_session.id, "cutoff": cutoff},
        )
    else:
        stmt = (
            update(AuthSession)
            .where(
                AuthSession.id == auth_session.id,
                or_(
                    AuthSession.last_seen_at.is_(None),
                    AuthSession.last_seen_at < cutoff,
                ),
            )
            .values(last_seen_at=current_time)
            .execution_options(synchronize_session=False)
        )
        await db.execute(stmt)

    # Keep the identity-map instance in sync without dirtying it so SQLAlchemy
    # does not emit an ORM UPDATE later in the request lifecycle.
    if getattr(auth_session, "_sa_instance_state", None) is not None:
        set_committed_value(auth_session, "last_seen_at", current_time)
    else:
        auth_session.last_seen_at = current_time

    if not getattr(type(db), "__module__", "").startswith("unittest.mock"):
        try:
            if db.in_transaction() and not db.in_nested_transaction():
                await db.commit()
        except Exception:
            try:
                await db.rollback()
            except Exception:
                pass

    return True


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _build_token_payload(user: User, jti: str, remember_me: bool) -> dict:
    """Assemble JWT claims dict for *user*."""
    return {
        "sub": str(user.id),
        "company_id": user.company_id,
        "role": user.role.value,
        "user_type": getattr(user, "user_type", None) or (
            "DRIVER" if user.role == UserRole.DRIVER else (
                "COMPANY_OWNER" if user.role == UserRole.COMPANY_ADMIN else "COMPANY_EMPLOYEE"
            )
        ),
        "allowed_platforms": getattr(user, "allowed_platforms", None) or (
            ["DRIVER_APP"] if user.role == UserRole.DRIVER else ["OWNER_WEB", "OWNER_APP"]
        ),
        "jti": jti,
        "remember_me": remember_me,
    }


def _session_expiry(remember_me: bool) -> datetime:
    if remember_me:
        return _utcnow() + timedelta(days=settings.REMEMBER_ME_EXPIRE_DAYS)
    return _utcnow() + timedelta(days=1)


def _create_access_token(user: User, jti: str, remember_me: bool) -> str:
    """
    Encode a signed JWT for *user*.
    FG-SEC-053: Access token lifetime is strictly bounded to ACCESS_TOKEN_EXPIRE_MINUTES
    (60 minutes) regardless of remember_me status.
    """
    payload = _build_token_payload(user, jti=jti, remember_me=remember_me)
    payload["type"] = "access"
    return create_access_token(
        payload,
        expires_delta=timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
    )

def _create_refresh_token(user: User, jti: str, remember_me: bool) -> str:
    payload = _build_token_payload(user, jti=jti, remember_me=remember_me)
    payload["type"] = "refresh"
    # Refresh tokens last for the session duration
    expires_delta = timedelta(days=settings.REMEMBER_ME_EXPIRE_DAYS) if remember_me else timedelta(days=1)
    return create_access_token(payload, expires_delta=expires_delta)


def _user_to_out(
    user: User,
    *,
    department_name: Optional[str] = None,
    role_name: Optional[str] = None,
) -> UserOut:
    return UserOut(
        id=user.id,
        company_id=user.company_id,
        full_name=user.full_name,
        mobile_number=user.mobile_number,
        email=user.email,
        role=user.role,
        user_type=getattr(user, "user_type", None),
        department_id=getattr(user, "department_id", None),
        department_name=department_name,
        primary_role_id=getattr(user, "primary_role_id", None),
        role_name=role_name,
        allowed_platforms=list(getattr(user, "allowed_platforms", None) or []),
        account_status=getattr(user, "account_status", "ACTIVE"),
        is_active=user.is_active,
        last_login=getattr(user, "last_login", None),
    )


async def _assert_mobile_not_taken(
    mobile: str, db: AsyncSession, *, exclude_user_id: Optional[int] = None
) -> None:
    """
    Raise HTTP 409 if *mobile* already exists in users or companies table.
    """
    q1 = select(User).where(User.mobile_number == mobile)
    if exclude_user_id is not None:
        q1 = q1.where(User.id != exclude_user_id)
    res1 = await db.execute(q1)
    if res1.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="User already registered with this mobile number. Please log in.",
        )

    q2 = select(Company).where(Company.mobile_number == mobile)
    res2 = await db.execute(q2)
    if res2.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="User already registered with this mobile number. Please log in.",
        )


async def _assert_email_not_taken(
    email: str, db: AsyncSession, *, exclude_user_id: Optional[int] = None
) -> None:
    """
    Raise HTTP 409 if *email* already exists in users or companies table.
    """
    if not email:
        return
    q1 = select(User).where(User.email == email)
    if exclude_user_id is not None:
        q1 = q1.where(User.id != exclude_user_id)
    res1 = await db.execute(q1)
    if res1.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="User already registered with this email address. Please log in.",
        )

    q2 = select(Company).where(Company.email == email)
    res2 = await db.execute(q2)
    if res2.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="User already registered with this email address. Please log in.",
        )




# ---------------------------------------------------------------------------
# Public service functions
# ---------------------------------------------------------------------------

async def register_company(
    payload: CompanyRegistrationRequest,
    db: AsyncSession,
) -> RegisterCompanyResponse:
    """
    Register a new company and create its first COMPANY_ADMIN user.

    The entire operation is atomic: if anything fails after the company row
    is inserted (e.g., a race-condition duplicate on the user insert), the
    session is rolled back by the ``get_db`` dependency and no partial data
    is persisted.

    Steps
    -----
    1. Pre-flight uniqueness checks (fast, readable 409 errors).
    2. Create Company row.
    3. Flush to obtain company.id (still within the transaction).
    4. Create User row referencing company.id.
    5. Flush to obtain user.id.
    6. Issue JWT (pure in-memory — no DB write).
    7. Commit.  The ``get_db`` dependency calls commit on successful yield.
    8. Refresh both ORM objects so all server-defaults (timestamps) load.
    9. Build and return the response schema.
    """
    # 1. Uniqueness pre-flight
    await _assert_mobile_not_taken(payload.mobile_number, db)
    if payload.email:
        await _assert_email_not_taken(payload.email, db)

    try:
        # 2. Create company
        company = Company(
            company_name=payload.company_name,
            owner_name=payload.owner_name,
            mobile_number=payload.mobile_number,
            email=payload.email or None,
            status=CompanyStatus.ACTIVE,
        )
        db.add(company)
        # 3. Flush → get company.id without committing
        await db.flush()

        # 4. Create the primary admin user & seed enterprise IAM defaults
        from services.iam_service import ensure_company_iam_seeded
        dept_map, role_map = await ensure_company_iam_seeded(company.id, db)
        owner_role = role_map.get("COMPANY_OWNER")
        admin_dept = dept_map.get("ADMINISTRATION")

        admin_user = User(
            company_id=company.id,
            full_name=payload.owner_name,
            mobile_number=payload.mobile_number,
            email=payload.email or None,
            password_hash=hash_password(payload.password),
            role=UserRole.COMPANY_ADMIN,
            user_type="COMPANY_OWNER",
            department_id=admin_dept.id if admin_dept else None,
            primary_role_id=owner_role.id if owner_role else None,
            allowed_platforms=["OWNER_WEB", "OWNER_APP"],
            account_status="ACTIVE",
            last_login=_utcnow(),
            is_active=True,
        )
        db.add(admin_user)
        await db.flush()
        if owner_role:
            from models.iam_domain import UserRoleAssignment
            db.add(
                UserRoleAssignment(
                    user_id=admin_user.id,
                    role_id=owner_role.id,
                    company_id=company.id,
                    assigned_by=admin_user.id,
                )
            )
            await db.flush()

        # 5b. Assign grandfathered subscription record for company isolation & capacity safety
        from models.subscription_domain import CompanySubscription, SubscriptionStatus
        from services.subscription_catalog import ensure_default_plans_seeded
        plans = await ensure_default_plans_seeded(db)
        legacy_plan = plans["LEGACY"]
        db.add(
            CompanySubscription(
                company_id=company.id,
                plan_id=legacy_plan.id,
                vehicle_limit=100,
                subscription_status=SubscriptionStatus.ACTIVE.value,
                start_date=_utcnow(),
                monthly_amount=0,
            )
        )
        await db.flush()

        # 6. Issue token while still in the transaction
        token = await create_token_for_user(
            admin_user, db=db, remember_me=True, platform="OWNER_WEB", login_action="COMPANY_REGISTERED"
        )

        # 7. Commit is handled by get_db on successful exit — nothing to do here.

        # 8. Refresh to load server-default columns (timestamps, status enum)
        await db.refresh(company)
        await db.refresh(admin_user)

    except IntegrityError as exc:
        # Surface-safe message — do NOT leak raw DB constraint text to clients
        logger.warning("register_company IntegrityError: %s", exc.orig)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Registration failed: duplicate mobile number or email address.",
        ) from exc

    logger.info(
        "Company registered: id=%d name='%s', admin user id=%d",
        company.id,
        company.company_name,
        admin_user.id,
    )

    # 9. Build response — never touch password_hash
    return RegisterCompanyResponse(
        company=CompanyOut.model_validate(company),
        user=_user_to_out(admin_user),
        token=token,
    )


async def _audit_auth_denial_and_raise(
    db: AsyncSession,
    *,
    company_id: Optional[int],
    actor_user: Optional[User],
    action: str,
    detail: str,
    status_code: int = status.HTTP_403_FORBIDDEN,
    resource_type: str = "USER_AUTH",
    resource_id: Optional[str] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> None:
    if company_id and not getattr(type(db), "__module__", "").startswith("unittest.mock"):
        try:
            from services.audit_service import record_audit_event
            await record_audit_event(
                db,
                company_id=company_id,
                actor_user=actor_user,
                action=action,
                category="AUTH_SECURITY",
                resource_type=resource_type,
                resource_id=resource_id,
                result="DENIED",
                failure_reason=detail,
                metadata=metadata,
            )
            await db.commit()
        except Exception:
            try:
                await db.rollback()
            except Exception:
                pass
    raise HTTPException(status_code=status_code, detail=detail)


async def _assert_dashboard_access_allowed_with_audit(
    user: User, db: AsyncSession, platform: Optional[str] = None
) -> None:
    try:
        _assert_dashboard_access_allowed(user, platform=platform)
    except HTTPException as exc:
        is_driver = user.role == UserRole.DRIVER or getattr(user, "user_type", None) == "DRIVER"
        action = "PRIVILEGE_ESCALATION_ATTEMPT" if is_driver else "ACCESS_DENIED"
        await _audit_auth_denial_and_raise(
            db,
            company_id=user.company_id,
            actor_user=user,
            action=action,
            detail=str(exc.detail),
            status_code=exc.status_code,
            resource_id=str(user.id),
            metadata={"platform": platform} if platform else None,
        )


def _assert_dashboard_access_allowed(user: User, platform: Optional[str] = None) -> None:
    """Strictly isolate DRIVER accounts and validate account status & platform access."""
    if user.role == UserRole.DRIVER or getattr(user, "user_type", None) == "DRIVER":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Driver accounts are restricted to the Driver Mobile App and cannot access Owner/Dashboard interfaces.",
        )

    acct_status = getattr(user, "account_status", "ACTIVE") or "ACTIVE"
    if acct_status == "SUSPENDED":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account has been suspended by your administrator.",
        )
    if acct_status == "PENDING_INVITATION":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Please accept your invitation and activate your account before logging in.",
        )
    if not user.is_active or acct_status == "INACTIVE":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account has been deactivated. Contact your administrator.",
        )

    if platform:
        allowed = list(getattr(user, "allowed_platforms", None) or ["OWNER_WEB", "OWNER_APP"])
        if platform.upper() not in {p.upper() for p in allowed}:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Your account does not have access permission for platform '{platform}'.",
            )


async def authenticate_user(
    login_identifier: str,
    password: str,
    db: AsyncSession,
    *,
    platform: Optional[str] = None,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> User:
    """Verify credentials, enforce lockout/platform/driver isolation, and record audit logs."""
    _INVALID_CREDENTIALS = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid credentials.",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if "@" in login_identifier:
        query = select(User).where(User.email == login_identifier)
        logger.debug("Login attempt via email")
    else:
        query = select(User).where(User.mobile_number == login_identifier)
        logger.debug("Login attempt via mobile")

    result = await db.execute(query)
    user: Optional[User] = result.scalar_one_or_none()

    if user is None:
        dummy_verify()
        raise _INVALID_CREDENTIALS

    now = _utcnow()
    locked_until = getattr(user, "locked_until", None)
    if locked_until is not None:
        if locked_until.tzinfo is None:
            locked_until = locked_until.replace(tzinfo=timezone.utc)
        if locked_until > now:
            from services.audit_service import record_audit_event
            await record_audit_event(
                db,
                company_id=user.company_id,
                actor_user=user,
                action="LOGIN_FAILED",
                category="AUTH_SECURITY",
                resource_type="USER_AUTH",
                resource_id=str(user.id),
                target_user_id=user.id,
                ip_address=ip_address,
                user_agent=user_agent,
                result="FAILURE",
                failure_reason="Account temporarily locked",
            )
            await db.commit()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Account temporarily locked due to repeated failed login attempts. Try again later.",
            )

    if not verify_password(password, user.password_hash):
        from services.iam_service import write_audit_log
        attempts = (getattr(user, "failed_login_attempts", 0) or 0) + 1
        user.failed_login_attempts = attempts
        action = "LOGIN_FAILED"
        if attempts >= 5:
            user.locked_until = now + timedelta(minutes=15)
            action = "ACCOUNT_LOCKED"
        await write_audit_log(
            db,
            company_id=user.company_id,
            actor_user=user,
            target_user_id=user.id,
            action=action,
            resource_type="USER_AUTH",
            resource_id=str(user.id),
            new_value={"failed_attempts": attempts},
            ip_address=ip_address,
            user_agent=user_agent,
            result="FAILURE",
            failure_reason="Invalid password" if action == "LOGIN_FAILED" else "Account locked after 5 failed logins",
        )
        await db.commit()
        raise _INVALID_CREDENTIALS

    await _assert_dashboard_access_allowed_with_audit(user, db, platform=platform)

    user.failed_login_attempts = 0
    user.locked_until = None
    user.last_login = now
    logger.info("Successful login: user_id=%d, role=%s", user.id, user.role.value)
    return user


async def create_forgot_password_request(
    payload: ForgotPasswordRequest,
    db: AsyncSession,
) -> ForgotPasswordResponse:
    """Create one-time password reset token while preserving account privacy."""
    identifier = payload.identifier.strip()
    now = _utcnow()
    identifier = payload.identifier.strip()
    generic_message = (
        "If an account exists for that identifier, a password reset request has been submitted for Super Admin approval."
    )

    if "@" in identifier:
        result = await db.execute(select(User).where(User.email.ilike(identifier)))
    else:
        result = await db.execute(select(User).where(User.mobile_number == identifier))

    user = result.scalar_one_or_none()
    if user is None:
        dummy_verify()
        return ForgotPasswordResponse(message=generic_message)

    from models.support_domain import PasswordResetRequestAdmin, RequesterType

    # Check for existing pending request to prevent duplicate submissions
    existing_q = (
        select(PasswordResetRequestAdmin)
        .where(
            PasswordResetRequestAdmin.requester_email_phone.ilike(identifier),
            PasswordResetRequestAdmin.status == "PENDING"
        )
        .order_by(PasswordResetRequestAdmin.id.desc())
    )
    existing_res = await db.execute(existing_q)
    existing_req = existing_res.scalar_one_or_none()
    if existing_req:
        return ForgotPasswordResponse(
            message="A password reset request for this account is already pending Super Admin approval. Please wait for an administrator to review your request.",
            request_id=existing_req.id,
            status="PENDING",
            reset_token=None,
            expires_at=None,
        )

    requester_type = RequesterType.DRIVER if user.role == UserRole.DRIVER else RequesterType.FLEET_OWNER
    admin_req = PasswordResetRequestAdmin(
        user_id=user.id,
        requester_type=requester_type,
        requester_email_phone=identifier,
        reason="User requested password reset via Forgot Password portal",
        status="PENDING",
    )
    db.add(admin_req)
    await db.flush()
    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=user.company_id,
        actor_user=user,
        action="PASSWORD_RESET_REQUESTED",
        category="AUTH_SECURITY",
        resource_type="PASSWORD_RESET",
        resource_id=str(admin_req.id),
        target_user_id=user.id,
        new_value={"status": "PENDING", "requester_type": requester_type.value},
    )
    await db.commit()
    await db.refresh(admin_req)

    logger.info(
        "Password reset request created: id=%d user_id=%d company_id=%d",
        admin_req.id,
        user.id,
        user.company_id,
    )

    # Note: Tokens are generated ONLY upon Super Admin approval. No token is returned here.
    return ForgotPasswordResponse(
        message="Your password reset request has been submitted successfully and is awaiting Super Admin approval. Once approved, the Super Admin will securely provide your reset token.",
        request_id=admin_req.id,
        status="PENDING",
        reset_token=None,
        expires_at=None,
    )


async def reset_password_with_token(
    payload: ResetPasswordRequest,
    db: AsyncSession,
) -> GenericMessageResponse:
    """Reset password using valid approved one-time token and revoke all active sessions."""
    now = _utcnow()
    raw_token = payload.reset_token.strip() if payload.reset_token else ""
    token_hash = _hash_token(raw_token)

    from models.support_domain import PasswordResetRequestAdmin
    from models.password_reset_token import PasswordResetToken
    from sqlalchemy import or_

    # 1. Fetch token record from password_reset_tokens
    result = await db.execute(
        select(PasswordResetToken).where(
            PasswordResetToken.token_hash == token_hash
        )
    )
    reset_entry = result.scalar_one_or_none()

    # 2. Fetch associated admin request record
    admin_req = None
    if reset_entry and reset_entry.reset_request_id:
        admin_req = await db.get(PasswordResetRequestAdmin, reset_entry.reset_request_id)
    if not admin_req:
        admin_res = await db.execute(
            select(PasswordResetRequestAdmin)
            .where(PasswordResetRequestAdmin.token_hash == token_hash)
            .order_by(PasswordResetRequestAdmin.id.desc())
        )
        admin_req = admin_res.scalar_one_or_none()

    if reset_entry is None and admin_req is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Reset token is invalid or expired.",
        )

    # 3. Secure constant-time comparison of token hashes
    stored_hash = reset_entry.token_hash if reset_entry else admin_req.token_hash
    if not secrets.compare_digest(stored_hash, token_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Reset token is invalid.",
        )

    # 4. Check if token has already been used
    is_used = (
        (reset_entry and reset_entry.used_at is not None)
        or (admin_req and admin_req.token_used_at is not None)
        or (admin_req and admin_req.status == "COMPLETED")
    )
    if is_used:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This reset token has already been used.",
        )

    # 5. Check if token or request has been revoked
    is_revoked = (admin_req and admin_req.token_revoked_at is not None)
    if is_revoked:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This reset token has been revoked.",
        )

    # 6. Check token expiration
    expires_at = reset_entry.expires_at if reset_entry else admin_req.token_expires_at
    if expires_at:
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at <= now:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This reset token has expired.",
            )

    # 7. Check request approval status
    if not admin_req or admin_req.status != "APPROVED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password reset request is not approved by administrator.",
        )

    # 8. If user submitted an email/mobile identifier, verify it matches
    if payload.identifier and payload.identifier.strip():
        submitted_id = payload.identifier.strip().lower()
        req_id = admin_req.requester_email_phone.strip().lower()
        tok_id = reset_entry.requested_identifier.strip().lower() if reset_entry else req_id
        if submitted_id not in (req_id, tok_id):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="The reset token does not belong to the submitted email or mobile.",
            )

    # 9. Resolve user account and verify eligibility
    user_id = admin_req.user_id or (reset_entry.user_id if reset_entry else None)
    if not user_id:
        user_q = select(User).where(
            or_(
                User.email.ilike(admin_req.requester_email_phone),
                User.mobile_number == admin_req.requester_email_phone
            )
        )
        user_res = await db.execute(user_q)
        user = user_res.scalar_one_or_none()
    else:
        user = await db.get(User, user_id)

    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Could not resolve eligible account for this reset token.",
        )

    # 10. Atomically update password, mark token used, complete request, invalidate other tokens & sessions
    user.password_hash = hash_password(payload.new_password)
    user.updated_at = now

    if reset_entry:
        reset_entry.used_at = now

    admin_req.status = "COMPLETED"
    admin_req.token_used_at = now
    admin_req.updated_at = now

    # Invalidate all other active reset tokens for this user
    await db.execute(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.used_at.is_(None)
        )
        .values(used_at=now)
    )

    # Revoke all active sessions for this account
    await db.execute(
        update(AuthSession)
        .where(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )

    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=user.company_id,
        actor_user=user,
        action="PASSWORD_RESET_COMPLETED",
        category="AUTH_SECURITY",
        resource_type="PASSWORD_RESET",
        resource_id=str(admin_req.id),
        target_user_id=user.id,
        new_value={"status": "COMPLETED", "sessions_revoked": True},
    )

    await db.commit()

    logger.info("Password reset completed successfully: user_id=%d company_id=%d request_id=%d", user.id, user.company_id, admin_req.id)
    return GenericMessageResponse(message="Password has been reset successfully. Please log in with your new password.")



async def get_current_user(
    request: Request,
    token: Optional[str] = Depends(_oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    """
    FastAPI dependency that decodes the Bearer or HttpOnly-cookie JWT and returns the live User.

    Usage in a router
    -----------------
    ::

        @router.get("/me")
        async def me(current_user: User = Depends(get_current_user)):
            ...

    Raises HTTP 401 on any token issue (expired, tampered, unknown user).
    """
    _CREDENTIALS_EXCEPTION = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials.",
        headers={"WWW-Authenticate": "Bearer"},
    )

    resolved_token = extract_bearer_or_cookie_token(request, token, settings.AUTH_COOKIE_NAME)
    if not resolved_token:
        raise _CREDENTIALS_EXCEPTION

    try:
        payload = decode_access_token(resolved_token)
        user_id_str: Optional[str] = payload.get("sub")
        token_jti: Optional[str] = payload.get("jti")
        token_company_id: Optional[int] = payload.get("company_id")
        if user_id_str is None:
            raise _CREDENTIALS_EXCEPTION
        if token_jti is None:
            raise _CREDENTIALS_EXCEPTION
        if payload.get("type") == "refresh":
            raise _CREDENTIALS_EXCEPTION
        user_id = int(user_id_str)
    except (jwt.PyJWTError, ValueError):
        raise _CREDENTIALS_EXCEPTION

    now = _utcnow()
    session_result = await db.execute(
        select(AuthSession).where(
            AuthSession.session_jti == token_jti,
            AuthSession.user_id == user_id,
            AuthSession.revoked_at.is_(None),
            AuthSession.expires_at > now,
        )
    )
    auth_session = session_result.scalar_one_or_none()
    if auth_session is None:
        raise _CREDENTIALS_EXCEPTION

    result = await db.execute(select(User).where(User.id == user_id))
    user: Optional[User] = result.scalar_one_or_none()

    if user is None:
        raise _CREDENTIALS_EXCEPTION
    if token_company_id is not None and user.company_id != int(token_company_id):
        raise _CREDENTIALS_EXCEPTION

    acct_status = getattr(user, "account_status", "ACTIVE") or "ACTIVE"
    if not user.is_active or acct_status in ("SUSPENDED", "INACTIVE", "PENDING_INVITATION"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Your account has been suspended."
                if acct_status == "SUSPENDED"
                else "Your account has been deactivated."
            ),
        )

    await touch_auth_session_last_seen(db, auth_session, now=now)
    await bind_request_tenant_sessions(request, db, user.company_id)
    return user


async def get_current_user_allow_inactive(
    request: Request,
    token: Optional[str] = Depends(_oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    """
    FastAPI dependency that decodes the Bearer or HttpOnly-cookie JWT and returns the live User.

    Unlike ``get_current_user``, this variant allows **DRIVER**-role users
    whose ``is_active`` flag is False to pass through.  This is required so
    that newly registered drivers (who start inactive until admin approval)
    can still complete their onboarding (profile creation, document upload).

    Non-DRIVER users that are inactive are still rejected with HTTP 403.
    """
    _CREDENTIALS_EXCEPTION = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials.",
        headers={"WWW-Authenticate": "Bearer"},
    )

    resolved_token = extract_bearer_or_cookie_token(request, token, settings.AUTH_COOKIE_NAME)
    if not resolved_token:
        raise _CREDENTIALS_EXCEPTION

    try:
        payload = decode_access_token(resolved_token)
        user_id_str: Optional[str] = payload.get("sub")
        token_jti: Optional[str] = payload.get("jti")
        token_company_id: Optional[int] = payload.get("company_id")
        if user_id_str is None:
            raise _CREDENTIALS_EXCEPTION
        if token_jti is None:
            raise _CREDENTIALS_EXCEPTION
        if payload.get("type") == "refresh":
            raise _CREDENTIALS_EXCEPTION
        user_id = int(user_id_str)
    except (jwt.PyJWTError, ValueError):
        raise _CREDENTIALS_EXCEPTION

    now = _utcnow()
    session_result = await db.execute(
        select(AuthSession).where(
            AuthSession.session_jti == token_jti,
            AuthSession.user_id == user_id,
            AuthSession.revoked_at.is_(None),
            AuthSession.expires_at > now,
        )
    )
    auth_session = session_result.scalar_one_or_none()
    if auth_session is None:
        raise _CREDENTIALS_EXCEPTION

    result = await db.execute(select(User).where(User.id == user_id))
    user: Optional[User] = result.scalar_one_or_none()

    if user is None:
        raise _CREDENTIALS_EXCEPTION
    if token_company_id is not None and user.company_id != int(token_company_id):
        raise _CREDENTIALS_EXCEPTION

    # Allow inactive DRIVER-role users through for onboarding.
    # All other inactive users are still blocked.
    if not user.is_active and user.role != UserRole.DRIVER:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account has been deactivated.",
        )

    await touch_auth_session_last_seen(db, auth_session, now=now)
    await bind_request_tenant_sessions(request, db, user.company_id)
    return user


def requires_role(*allowed_roles: UserRole):
    """FastAPI dependency that enforces legacy enum RBAC."""
    async def role_checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed_roles and user.role != UserRole.SUPER_ADMIN:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to perform this action.",
            )
        return user
    return role_checker


async def _release_read_transaction(db: AsyncSession) -> None:
    """End read-only transaction before separate UoW sessions write (avoids SQLite locks)."""
    if getattr(type(db), "__module__", "").startswith("unittest.mock"):
        return
    try:
        if db.in_transaction() and not db.in_nested_transaction():
            await db.commit()
    except Exception:
        try:
            await db.rollback()
        except Exception:
            pass


def require_permission(*required_perms: str):
    """
    Centralized granular RBAC dependency validating ALL required `module.action` permissions.
    Explicitly denies DRIVER identities regardless of company association.
    """
    async def permission_checker(
        user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db),
    ) -> User:
        if user.role == UserRole.DRIVER or getattr(user, "user_type", None) == "DRIVER":
            await _audit_auth_denial_and_raise(
                db,
                company_id=user.company_id,
                actor_user=user,
                action="PRIVILEGE_ESCALATION_ATTEMPT",
                detail="Drivers are restricted to the Driver App and cannot access dashboard resources.",
                resource_type="RBAC_GUARD",
                resource_id=str(user.id),
                metadata={"required_permissions": list(required_perms)},
            )
        if user.role == UserRole.SUPER_ADMIN:
            await _release_read_transaction(db)
            return user

        from services.iam_service import get_user_permission_details, normalize_permission_code
        details = await get_user_permission_details(user, db)
        effective = set(details["effective"])
        needed = {normalize_permission_code(p) for p in required_perms}
        if not needed.issubset(effective):
            missing = sorted(needed - effective)
            await _audit_auth_denial_and_raise(
                db,
                company_id=user.company_id,
                actor_user=user,
                action="PERMISSION_DENIED",
                detail=f"Permission denied. Missing required permission(s): {', '.join(missing)}",
                resource_type="RBAC_GUARD",
                resource_id=str(user.id),
                metadata={"required_permissions": sorted(needed), "missing_permissions": missing},
            )
        await _release_read_transaction(db)
        return user

    return permission_checker


def require_any_permission(*allowed_perms: str):
    """Allow access if user holds AT LEAST ONE of the specified granular permissions."""
    async def permission_checker(
        user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db),
    ) -> User:
        if user.role == UserRole.DRIVER or getattr(user, "user_type", None) == "DRIVER":
            await _audit_auth_denial_and_raise(
                db,
                company_id=user.company_id,
                actor_user=user,
                action="PRIVILEGE_ESCALATION_ATTEMPT",
                detail="Drivers are restricted to the Driver App and cannot access dashboard resources.",
                resource_type="RBAC_GUARD",
                resource_id=str(user.id),
                metadata={"allowed_permissions": list(allowed_perms)},
            )
        if user.role == UserRole.SUPER_ADMIN:
            await _release_read_transaction(db)
            return user

        from services.iam_service import get_user_permission_details, normalize_permission_code
        details = await get_user_permission_details(user, db)
        effective = set(details["effective"])
        candidates = {normalize_permission_code(p) for p in allowed_perms}
        if not (effective & candidates):
            await _audit_auth_denial_and_raise(
                db,
                company_id=user.company_id,
                actor_user=user,
                action="PERMISSION_DENIED",
                detail="You do not have sufficient permissions for this resource.",
                resource_type="RBAC_GUARD",
                resource_id=str(user.id),
                metadata={"allowed_permissions": sorted(candidates)},
            )
        await _release_read_transaction(db)
        return user

    return permission_checker


async def create_token_for_user(
    user: User,
    db: AsyncSession,
    *,
    remember_me: bool = False,
    platform: Optional[str] = None,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
    login_action: str = "LOGIN_SUCCESS",
) -> TokenResponse:
    jti = secrets.token_urlsafe(24)
    session = AuthSession(
        user_id=user.id,
        company_id=user.company_id,
        session_jti=jti,
        remember_me=remember_me,
        platform=platform,
        ip_address=ip_address,
        user_agent=user_agent[:250] if user_agent else None,
        expires_at=_session_expiry(remember_me),
    )
    db.add(session)

    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=user.company_id,
        actor_user=user,
        action=login_action,
        category="AUTH_SECURITY" if login_action != "COMPANY_REGISTERED" else "COMPANY_SETTINGS",
        resource_type="USER_AUTH",
        resource_id=str(user.id),
        target_user_id=user.id,
        ip_address=ip_address,
        user_agent=user_agent,
        source_app=platform,
        new_value={"platform": platform or "OWNER_WEB", "remember_me": remember_me},
    )

    return TokenResponse(
        access_token=_create_access_token(user, jti=jti, remember_me=remember_me),
        refresh_token=_create_refresh_token(user, jti=jti, remember_me=remember_me),
        token_type="bearer",
    )


async def logout_user(token: str, db: AsyncSession) -> None:
    """Revoke the current session by JTI and record logout audit event."""
    try:
        payload = decode_access_token(token)
        token_jti = payload.get("jti")
        user_id_str = payload.get("sub")
        company_id = payload.get("company_id")
        if token_jti:
            await db.execute(
                update(AuthSession)
                .where(AuthSession.session_jti == token_jti)
                .values(revoked_at=_utcnow())
            )
            if company_id and user_id_str:
                actor = await db.get(User, int(user_id_str))
                from services.audit_service import record_audit_event
                await record_audit_event(
                    db,
                    company_id=int(company_id),
                    actor_user=actor,
                    action="LOGOUT",
                    category="AUTH_SECURITY",
                    resource_type="SESSION",
                    resource_id=token_jti[:24],
                )
    except (jwt.PyJWTError, ValueError):
        pass  # Just ignore if token is invalid

async def refresh_access_token(refresh_token: str, db: AsyncSession) -> TokenResponse:
    _CREDENTIALS_EXCEPTION = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = decode_access_token(refresh_token)
        if payload.get("type") != "refresh":
            raise _CREDENTIALS_EXCEPTION
        user_id_str: Optional[str] = payload.get("sub")
        token_jti: Optional[str] = payload.get("jti")
        if user_id_str is None or token_jti is None:
            raise _CREDENTIALS_EXCEPTION
        user_id = int(user_id_str)
    except (jwt.PyJWTError, ValueError):
        raise _CREDENTIALS_EXCEPTION

    now = _utcnow()
    # FG-SEC-054: Reject expired sessions to prevent infinite access token generation
    session_result = await db.execute(
        select(AuthSession).where(
            AuthSession.session_jti == token_jti,
            AuthSession.user_id == user_id,
            AuthSession.revoked_at.is_(None),
            AuthSession.expires_at > now,
        )
    )
    auth_session = session_result.scalar_one_or_none()
    if auth_session is None:
        raise _CREDENTIALS_EXCEPTION

    result = await db.execute(select(User).where(User.id == user_id))
    user: Optional[User] = result.scalar_one_or_none()
    if user is None:
        raise _CREDENTIALS_EXCEPTION

    if not user.is_active:
        if user.role == UserRole.DRIVER:
            from models.driver_domain import Driver, DriverStatus
            drv_res = await db.execute(select(Driver).where(Driver.user_id == user.id))
            driver = drv_res.scalar_one_or_none()
            if not driver or driver.status == DriverStatus.SUSPENDED:
                raise _CREDENTIALS_EXCEPTION
        else:
            raise _CREDENTIALS_EXCEPTION

    new_jti = secrets.token_urlsafe(24)
    auth_session.session_jti = new_jti
    auth_session.last_seen_at = now
    await db.commit()

    # Issue a new access token and rotated refresh token (single-use refresh rotation)
    return TokenResponse(
        access_token=_create_access_token(user, jti=new_jti, remember_me=auth_session.remember_me),
        refresh_token=_create_refresh_token(user, jti=new_jti, remember_me=auth_session.remember_me),
        token_type="bearer",
    )


async def generate_owner_qr_token(user: User, db: AsyncSession):
    from models.owner_pairing_token import OwnerPairingToken
    from schemas.auth import OwnerQRPairingResponse
    from datetime import datetime, timezone

    # Invalidate existing unused tokens for this company
    now_utc = datetime.now(tz=timezone.utc)
    await db.execute(
        update(OwnerPairingToken)
        .where(
            OwnerPairingToken.company_id == user.company_id,
            OwnerPairingToken.is_used == False,
            OwnerPairingToken.expires_at > now_utc
        )
        .values(is_used=True)
    )

    raw_token = secrets.token_urlsafe(32)
    token_entry = OwnerPairingToken(
        company_id=user.company_id,
        user_id=user.id,
        pairing_token=raw_token,
    )
    db.add(token_entry)
    await db.flush()
    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=user.company_id,
        actor_user=user,
        action="OWNER_QR_GENERATED",
        category="AUTH_SECURITY",
        resource_type="OWNER_QR",
        resource_id=str(token_entry.id),
    )
    await db.commit()
    await db.refresh(token_entry)

    # Calculate expires_in_seconds
    now = _utcnow()
    expires_at = token_entry.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    expires_in = int((expires_at - now).total_seconds())

    return OwnerQRPairingResponse(
        pairing_token=token_entry.pairing_token,
        expires_in_seconds=expires_in,
    )


async def verify_owner_qr_token(token: str, db: AsyncSession) -> TokenResponse:
    from models.owner_pairing_token import OwnerPairingToken
    import logging

    logger = logging.getLogger("fleetguard.auth")
    logger.info(f"[QR Verify] Received token format: {type(token)}, length: {len(token)}")
    from datetime import datetime, timezone

    token = token.strip()
    now_utc = datetime.now(tz=timezone.utc)

    # Atomically mark the token as used if it is valid
    result = await db.execute(
        update(OwnerPairingToken)
        .where(
            OwnerPairingToken.pairing_token == token,
            OwnerPairingToken.is_used == False,
            OwnerPairingToken.expires_at > now_utc
        )
        .values(is_used=True)
        .returning(OwnerPairingToken.user_id)
    )
    user_id = result.scalar_one_or_none()

    if user_id is None:
        logger.warning(f"[QR Verify] Token lookup failed. Not found in database or already used.")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired QR token."
        )

    # Get user
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()

    if user is None or not user.is_active:
        logger.warning(f"[QR Verify] User validation failed. User is None: {user is None}")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is disabled or deleted."
        )

    await _assert_dashboard_access_allowed_with_audit(user, db, platform="OWNER_APP")
    user.last_login = _utcnow()
    logger.info(f"[QR Verify] Success for user {user.id} (Company: {user.company_id})")
    return await create_token_for_user(
        user, db=db, remember_me=True, platform="OWNER_APP", login_action="OWNER_QR_LOGIN"
    )
async def request_otp(identifier: str, db: AsyncSession):
    from schemas.auth import OTPRequestResponse
    from services.otp_service import otp_provider
    generic_message = "If an account exists for that identifier, a verification code has been sent."
    identifier = identifier.strip()

    if "@" in identifier:
        result = await db.execute(select(User).where(User.email == identifier))
        user = result.scalar_one_or_none()
    else:
        result = await db.execute(select(User).where(User.mobile_number == identifier))
        user = result.scalar_one_or_none()

        # Check normalized identifier (e.g. +91 prefix)
        if user is None:
            normalized_identifier = identifier
            if len(identifier) == 10 and identifier.isdigit():
                normalized_identifier = f"+91{identifier}"
            elif identifier.startswith("91") and len(identifier) == 12:
                normalized_identifier = f"+{identifier}"

            if normalized_identifier != identifier:
                result = await db.execute(select(User).where(User.mobile_number == normalized_identifier))
                user = result.scalar_one_or_none()

    if user is None or not user.is_active:
        dummy_verify()
        return OTPRequestResponse(message=generic_message, req_id=None)

    result = await otp_provider.request_otp(identifier, db=db)
    if not result.success:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to send OTP: {result.message}"
        )
    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=user.company_id,
        actor_user=user,
        action="OTP_REQUESTED",
        category="AUTH_SECURITY",
        resource_type="USER_AUTH",
        resource_id=str(user.id),
        target_user_id=user.id,
        source_app="OWNER_APP",
    )
    return OTPRequestResponse(message=generic_message, req_id=result.provider_reference)

async def resend_otp(req_id: str, channel: str, db: AsyncSession):
    from schemas.auth import OTPRequestResponse
    from services.otp_service import otp_provider

    if req_id is None:
        # Prevents enumeration if they try to resend to a null req_id
        return OTPRequestResponse(message="OTP resent successfully.", req_id=None)

    result = await otp_provider.retry_otp(req_id, channel)
    if not result.success:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to resend OTP: {result.message}"
        )
    return OTPRequestResponse(message="OTP resent successfully.", req_id=result.provider_reference)

async def verify_otp(identifier: str, req_id: Optional[str], code: Optional[str], db: AsyncSession, msg91_token: Optional[str] = None) -> TokenResponse:
    from services.otp_service import otp_provider

    identifier = identifier.strip()
    if "@" in identifier:
        result = await db.execute(select(User).where(User.email == identifier))
        user = result.scalar_one_or_none()
    else:
        # Check raw identifier
        result = await db.execute(select(User).where(User.mobile_number == identifier))
        user = result.scalar_one_or_none()

        # Check normalized identifier (e.g. +91 prefix)
        if user is None:
            normalized_identifier = identifier
            if len(identifier) == 10 and identifier.isdigit():
                normalized_identifier = f"+91{identifier}"
            elif identifier.startswith("91") and len(identifier) == 12:
                normalized_identifier = f"+{identifier}"

            if normalized_identifier != identifier:
                result = await db.execute(select(User).where(User.mobile_number == normalized_identifier))
                user = result.scalar_one_or_none()

    if user is None:
        dummy_verify()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if msg91_token:
        otp_result = await otp_provider.verify_access_token(msg91_token, expected_identifier=identifier, db=db)
    else:
        if not req_id or not code:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Missing req_id or code for OTP verification."
            )
        # FG-SEC-002: Pre-validate identity binding before verifying OTP code
        from services.otp_service import otp_tracker
        is_bound, bind_err = await otp_tracker.validate_binding(req_id, identifier, db=db)
        if not is_bound:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired OTP.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        otp_result = await otp_provider.verify_otp(req_id, code)
        if not otp_result.success:
            if "MSG91 not fully configured" in otp_result.message:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail=f"Failed to verify OTP: {otp_result.message}"
                )
            from services.audit_service import record_audit_event
            await record_audit_event(
                db,
                company_id=user.company_id,
                actor_user=user,
                action="OTP_VERIFICATION_FAILED",
                category="AUTH_SECURITY",
                resource_type="USER_AUTH",
                resource_id=str(user.id),
                target_user_id=user.id,
                source_app="OWNER_APP",
                result="FAILURE",
                failure_reason="Invalid or expired OTP code",
            )
            await db.commit()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired OTP.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        # Atomically consume transaction only after code is verified
        is_consumed, consume_err = await otp_tracker.consume_transaction(req_id, identifier, db=db)
        if not is_consumed:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired OTP.",
                headers={"WWW-Authenticate": "Bearer"},
            )

    if not otp_result.success:
        if "MSG91 not fully configured" in otp_result.message:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to verify OTP: {otp_result.message}"
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired OTP.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account has been deactivated. Contact your administrator.",
        )

    await _assert_dashboard_access_allowed_with_audit(user, db)
    user.last_login = _utcnow()
    logger.info("Successful OTP login: user_id=%d, role=%s", user.id, user.role.value)
    return await create_token_for_user(
        user, db=db, remember_me=True, platform="OWNER_APP", login_action="OTP_VERIFIED"
    )
