from datetime import datetime, timedelta, timezone
import logging
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import get_db
from models.admin_domain import AdminInvitation, AdminRole, AdminUser
from schemas.admin_domain import (
    AdminAcceptInviteRequest,
    AdminLogin,
    AdminRoleResponse,
    AdminUserResponse,
    Token,
)
from services.admin_auth_service import (
    ACCESS_TOKEN_EXPIRE_MINUTES,
    authenticate_admin,
    create_access_token,
    get_current_admin,
    get_password_hash,
    oauth2_scheme,
    revoke_admin_token_db,
)
from services.admin_rbac import (
    get_admin_role_name,
    get_effective_admin_permissions,
    record_admin_audit,
)
from services.iam_service import hash_token
from utils.auth_cookies import (
    clear_auth_cookies,
    extract_bearer_or_cookie_token,
    is_web_client_request,
    set_auth_cookies,
    sync_csrf_response_header,
)
from utils.rate_limiter import limiter

logger = logging.getLogger("fleetguard.admin_auth")

router = APIRouter(prefix="/api/v1/admin/auth", tags=["Admin Auth"])


@router.post("/login", response_model=Token, summary="Admin Login")
@limiter.limit("5/minute")
async def login(
    request: Request,
    response: Response,
    payload: AdminLogin,
    db: AsyncSession = Depends(get_db),
):
    admin = await authenticate_admin(payload.email, payload.password, db, request=request)
    role_value = get_admin_role_name(admin) or "UNKNOWN"

    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={"admin_id": str(admin.id), "role": role_value},
        expires_delta=access_token_expires,
    )
    set_auth_cookies(response, access_token=access_token, remember_me=False, request=request)

    await record_admin_audit(
        db,
        action="ADMIN_LOGIN_SUCCESS",
        admin=admin,
        resource_type="ADMIN_SESSION",
        resource_id=str(admin.id),
        new_value={"role": role_value},
        request=request,
        commit=True,
    )

    if is_web_client_request(request):
        return {"access_token": None, "token_type": "bearer"}
    return {"access_token": access_token, "token_type": "bearer"}


@router.get("/me", response_model=AdminUserResponse, summary="Get Current Admin")
async def get_me(
    request: Request,
    response: Response,
    current_admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    sync_csrf_response_header(request, response)
    perms = await get_effective_admin_permissions(current_admin, db)
    return AdminUserResponse(
        id=current_admin.id,
        full_name=current_admin.full_name,
        email=current_admin.email,
        phone=current_admin.phone,
        role_id=current_admin.role_id,
        is_active=current_admin.is_active,
        account_status=getattr(current_admin, "account_status", "ACTIVE"),
        notes=getattr(current_admin, "notes", None),
        created_by=current_admin.created_by,
        created_at=current_admin.created_at,
        last_login=current_admin.last_login,
        role=AdminRoleResponse.model_validate(current_admin.role) if current_admin.role else None,
        permissions=perms,
    )


@router.post("/logout", summary="Admin Logout")
async def logout(
    request: Request,
    response: Response,
    token: Optional[str] = Depends(oauth2_scheme),
    current_admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    resolved_token = extract_bearer_or_cookie_token(request, token, settings.AUTH_COOKIE_NAME)
    if resolved_token:
        await revoke_admin_token_db(resolved_token, db=db, admin_id=current_admin.id)
    await record_admin_audit(
        db,
        action="ADMIN_LOGOUT",
        admin=current_admin,
        resource_type="ADMIN_SESSION",
        resource_id=str(current_admin.id),
        request=request,
        commit=True,
    )
    clear_auth_cookies(response, request=request)
    return {"message": "Admin session revoked successfully"}


def _ensure_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


async def _resolve_valid_invitation(token: str, db: AsyncSession) -> tuple[AdminInvitation, AdminUser]:
    tok_hash = hash_token(token.strip())
    inv = (
        await db.execute(select(AdminInvitation).where(AdminInvitation.token_hash == tok_hash))
    ).scalar_one_or_none()

    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invalid invitation or reset link.")
    if inv.revoked_at is not None:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="This link has been revoked. Request a new invitation.")
    if inv.used_at is not None:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="This single-use link has already been used.")

    now_utc = datetime.now(timezone.utc)
    exp = _ensure_utc(inv.expires_at)
    if exp is None or exp < now_utc:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="This invitation link has expired.")

    admin_user = await db.get(AdminUser, inv.admin_user_id)
    if not admin_user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Associated admin account was not found.")
    if inv.invitation_type == "PASSWORD_RESET" and not admin_user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin account is deactivated.")

    return inv, admin_user


@router.get("/accept-invite", summary="Validate single-use Admin activation or password-reset token")
@limiter.limit("20/minute")
async def validate_admin_invite(
    request: Request,
    token: str = Query(..., min_length=16, max_length=256),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    inv, admin_user = await _resolve_valid_invitation(token, db)
    role_row = await db.get(AdminRole, admin_user.role_id)
    role_name = getattr(role_row.name, "value", str(role_row.name)) if role_row else "EMPLOYEE"
    return {
        "valid": True,
        "full_name": admin_user.full_name,
        "email": admin_user.email,
        "role": role_name,
        "invitation_type": inv.invitation_type,
        "expires_at": inv.expires_at,
    }


@router.post("/accept-invite", summary="Complete Admin account activation or password reset")
@limiter.limit("10/minute")
async def accept_admin_invite(
    request: Request,
    payload: AdminAcceptInviteRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if payload.password != payload.confirm_password:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Passwords do not match.")

    inv, admin_user = await _resolve_valid_invitation(payload.token, db)
    now_utc = datetime.now(timezone.utc)

    admin_user.password_hash = get_password_hash(payload.password)
    admin_user.is_active = True
    admin_user.account_status = "ACTIVE"
    admin_user.tokens_valid_after = now_utc
    inv.used_at = now_utc

    role_row = await db.get(AdminRole, admin_user.role_id)
    role_name = getattr(role_row.name, "value", str(role_row.name)) if role_row else "EMPLOYEE"

    action_name = (
        "ADMIN_PASSWORD_RESET_COMPLETED"
        if inv.invitation_type == "PASSWORD_RESET"
        else "ADMIN_INVITATION_ACCEPTED"
    )
    await record_admin_audit(
        db,
        action=action_name,
        admin_id=admin_user.id,
        actor_name=admin_user.full_name,
        actor_email=admin_user.email,
        actor_role=role_name,
        resource_type="ADMIN_USER",
        resource_id=str(admin_user.id),
        new_value={"account_status": "ACTIVE", "invitation_type": inv.invitation_type},
        request=request,
        commit=True,
    )

    return {
        "message": "Your administrative password has been set and your account is now active.",
        "email": admin_user.email,
        "role": role_name,
    }
