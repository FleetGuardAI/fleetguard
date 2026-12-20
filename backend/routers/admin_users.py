"""
FleetGuard — Super Admin Portal User Management Router (SUPER_ADMIN Only)

Manages the two internal portal roles (`SUPER_ADMIN` and `EMPLOYEE`):
- Paginated, searchable, filterable, sortable directory + KPI counts
- Secure invitation-based admin account creation (no plaintext/default passwords)
- Edit details, role assignment, activate/deactivate with last-active-SUPER_ADMIN protection
- Resend activation link and initiate single-use password reset
- Full audit logging for every administrative action
"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import get_db
from models.admin_domain import (
    AdminAuditLog,
    AdminInvitation,
    AdminRole,
    AdminRoleType,
    AdminUser,
)
from schemas.admin_domain import AdminUserCreate, AdminUserUpdate
from services.admin_auth_service import (
    get_password_hash,
    require_super_admin,
    revoke_all_admin_tokens_for_user_db,
)
from services.admin_email_service import is_smtp_configured, send_admin_invitation_email
from services.admin_rbac import (
    ensure_admin_roles_and_permissions_seeded,
    get_admin_role_name,
    record_admin_audit,
)
from services.iam_service import hash_token

router = APIRouter(prefix="/api/v1/admin/admin-users", tags=["Admin Portal User Management"])


def _build_admin_invite_url(raw_token: str) -> str:
    base = (settings.ADMIN_FRONTEND_URL or "").strip().rstrip("/")
    return f"{base}/accept-invite?token={raw_token}" if base else f"/accept-invite?token={raw_token}"


async def _issue_admin_invitation(
    db: AsyncSession,
    *,
    target_admin: AdminUser,
    role_name: str,
    actor_admin: AdminUser,
    invitation_type: str = "ACTIVATION",
    ttl_hours: int = 48,
) -> tuple[AdminInvitation, str]:
    now_utc = datetime.now(timezone.utc)

    # Revoke any previously unused invitations of same type so only latest token is valid
    prior_rows = (
        await db.execute(
            select(AdminInvitation).where(
                AdminInvitation.admin_user_id == target_admin.id,
                AdminInvitation.used_at.is_(None),
                AdminInvitation.revoked_at.is_(None),
            )
        )
    ).scalars().all()
    for prior in prior_rows:
        prior.revoked_at = now_utc

    raw_token = secrets.token_urlsafe(36)
    activation_url = _build_admin_invite_url(raw_token)
    delivery_status, delivery_error = await send_admin_invitation_email(
        to_email=target_admin.email,
        full_name=target_admin.full_name,
        role_name=role_name,
        activation_url=activation_url,
        invitation_type=invitation_type,
    )

    inv = AdminInvitation(
        admin_user_id=target_admin.id,
        email=target_admin.email,
        invitation_type=invitation_type,
        token_hash=hash_token(raw_token),
        expires_at=now_utc + timedelta(hours=ttl_hours),
        delivery_status=delivery_status,
        delivery_error=delivery_error,
        created_by_admin_id=actor_admin.id,
    )
    db.add(inv)
    await db.flush()
    return inv, activation_url


def _serialize_admin_user(
    user: AdminUser,
    *,
    role_name: str,
    creator_name: Optional[str] = None,
    latest_invite: Optional[AdminInvitation] = None,
) -> dict[str, Any]:
    inv_status = None
    if latest_invite is not None:
        now_utc = datetime.now(timezone.utc)
        exp = latest_invite.expires_at
        if exp is not None and exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if latest_invite.used_at is not None:
            inv_status = "ACCEPTED"
        elif latest_invite.revoked_at is not None:
            inv_status = "REVOKED"
        elif exp is not None and exp < now_utc:
            inv_status = "EXPIRED"
        else:
            inv_status = "PENDING"

    return {
        "id": user.id,
        "full_name": user.full_name,
        "email": user.email,
        "phone": user.phone,
        "role": role_name,
        "role_id": user.role_id,
        "is_active": bool(user.is_active),
        "account_status": getattr(user, "account_status", "ACTIVE" if user.is_active else "INACTIVE"),
        "notes": getattr(user, "notes", None),
        "created_by": user.created_by,
        "created_by_name": creator_name or "System",
        "created_at": user.created_at,
        "updated_at": user.updated_at,
        "last_login": user.last_login,
        "invitation_status": inv_status,
        "invitation_type": latest_invite.invitation_type if latest_invite else None,
        "delivery_status": latest_invite.delivery_status if latest_invite else None,
        "delivery_error": latest_invite.delivery_error if latest_invite else None,
        "invitation_expires_at": latest_invite.expires_at if latest_invite else None,
    }


@router.get("")
@router.get("/")
async def list_admin_users(
    q: Optional[str] = Query(None, max_length=120),
    role: Optional[str] = Query(None, pattern="^(SUPER_ADMIN|EMPLOYEE)$"),
    status_filter: Optional[str] = Query(None, alias="status", pattern="^(ACTIVE|INACTIVE|PENDING_ACTIVATION)$"),
    sort_by: str = Query("created_at", pattern="^(created_at|full_name|email|last_login|id)$"),
    sort_dir: str = Query("desc", pattern="^(asc|desc)$"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    admin: AdminUser = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    await ensure_admin_roles_and_permissions_seeded(db)
    await db.commit()

    # Global KPI summary counts across all portal accounts
    all_rows = (
        await db.execute(
            select(AdminUser, AdminRole).join(AdminRole, AdminUser.role_id == AdminRole.id)
        )
    ).all()
    total_users = len(all_rows)
    active_count = sum(1 for u, _ in all_rows if u.is_active)
    inactive_count = sum(1 for u, _ in all_rows if not u.is_active)
    pending_count = sum(
        1 for u, _ in all_rows if getattr(u, "account_status", "ACTIVE") == "PENDING_ACTIVATION"
    )
    super_admin_count = sum(
        1 for _, r in all_rows if getattr(r.name, "value", str(r.name)).upper() == "SUPER_ADMIN"
    )
    employee_count = sum(
        1 for _, r in all_rows if getattr(r.name, "value", str(r.name)).upper() == "EMPLOYEE"
    )
    creator_names = {u.id: u.full_name for u, _ in all_rows}

    stmt = select(AdminUser, AdminRole).join(AdminRole, AdminUser.role_id == AdminRole.id)
    if q and q.strip():
        like_q = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                AdminUser.full_name.ilike(like_q),
                AdminUser.email.ilike(like_q),
                AdminUser.phone.ilike(like_q),
            )
        )
    if role:
        stmt = stmt.where(AdminRole.name == AdminRoleType(role))
    if status_filter == "ACTIVE":
        stmt = stmt.where(AdminUser.is_active == True, AdminUser.account_status != "PENDING_ACTIVATION")  # noqa: E712
    elif status_filter == "INACTIVE":
        stmt = stmt.where(AdminUser.is_active == False, AdminUser.account_status != "PENDING_ACTIVATION")  # noqa: E712
    elif status_filter == "PENDING_ACTIVATION":
        stmt = stmt.where(AdminUser.account_status == "PENDING_ACTIVATION")

    sort_map = {
        "id": AdminUser.id,
        "created_at": AdminUser.created_at,
        "full_name": AdminUser.full_name,
        "email": AdminUser.email,
        "last_login": AdminUser.last_login,
    }
    col = sort_map.get(sort_by, AdminUser.created_at)
    stmt = stmt.order_by(col.asc() if sort_dir == "asc" else col.desc())

    filtered_rows = (await db.execute(stmt)).all()
    total_filtered = len(filtered_rows)
    page_rows = filtered_rows[offset : offset + limit]

    page_ids = [u.id for u, _ in page_rows]
    latest_invites: dict[int, AdminInvitation] = {}
    if page_ids:
        inv_rows = (
            await db.execute(
                select(AdminInvitation)
                .where(AdminInvitation.admin_user_id.in_(page_ids))
                .order_by(AdminInvitation.id.desc())
            )
        ).scalars().all()
        for inv in inv_rows:
            latest_invites.setdefault(inv.admin_user_id, inv)

    items = [
        _serialize_admin_user(
            u,
            role_name=getattr(r.name, "value", str(r.name)).upper(),
            creator_name=creator_names.get(u.created_by) if u.created_by else None,
            latest_invite=latest_invites.get(u.id),
        )
        for u, r in page_rows
    ]

    return {
        "summary": {
            "total": total_users,
            "active": active_count,
            "inactive": inactive_count,
            "pending_activation": pending_count,
            "super_admin_count": super_admin_count,
            "employee_count": employee_count,
            "smtp_configured": is_smtp_configured(),
        },
        "total": total_filtered,
        "items": items,
    }


@router.get("/{admin_id}")
async def get_admin_user_detail(
    admin_id: int,
    admin: AdminUser = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    target = await db.get(AdminUser, admin_id)
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Administrative user not found.")

    creator = await db.get(AdminUser, target.created_by) if target.created_by else None
    latest_inv = (
        await db.execute(
            select(AdminInvitation)
            .where(AdminInvitation.admin_user_id == target.id)
            .order_by(AdminInvitation.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    recent_logs = (
        await db.execute(
            select(AdminAuditLog)
            .where(
                or_(
                    AdminAuditLog.admin_id == target.id,
                    (
                        (AdminAuditLog.resource_type == "ADMIN_USER")
                        & (AdminAuditLog.resource_id == str(target.id))
                    ),
                )
            )
            .order_by(AdminAuditLog.created_at.desc())
            .limit(20)
        )
    ).scalars().all()

    return {
        "user": _serialize_admin_user(
            target,
            role_name=get_admin_role_name(target),
            creator_name=creator.full_name if creator else None,
            latest_invite=latest_inv,
        ),
        "recent_audit": [
            {
                "id": l.id,
                "event_id": l.event_id,
                "action": l.action,
                "status": l.status,
                "created_at": l.created_at,
                "ip_address": l.ip_address,
                "reason": l.reason,
            }
            for l in recent_logs
        ],
    }


@router.post("", status_code=status.HTTP_201_CREATED)
@router.post("/", status_code=status.HTTP_201_CREATED)
async def create_admin_user(
    request: Request,
    payload: AdminUserCreate,
    admin: AdminUser = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    roles = await ensure_admin_roles_and_permissions_seeded(db)
    target_role = roles.get(payload.role)
    if not target_role:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid role selection.")

    norm_email = str(payload.email).strip().lower()
    existing = (
        await db.execute(select(AdminUser).where(func.lower(AdminUser.email) == norm_email))
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An administrative user with this email address already exists.",
        )

    # Random unguessable hash until user completes secure invitation activation
    unusable_secret = secrets.token_urlsafe(48)
    new_admin = AdminUser(
        full_name=payload.full_name,
        email=norm_email,
        phone=payload.phone,
        password_hash=get_password_hash(unusable_secret),
        role_id=target_role.id,
        is_active=False,
        account_status="PENDING_ACTIVATION",
        notes=payload.notes.strip() if payload.notes else None,
        created_by=admin.id,
    )
    db.add(new_admin)
    await db.flush()

    inv, activation_url = await _issue_admin_invitation(
        db,
        target_admin=new_admin,
        role_name=payload.role,
        actor_admin=admin,
        invitation_type="ACTIVATION",
        ttl_hours=48,
    )

    await record_admin_audit(
        db,
        action="ADMIN_USER_CREATED",
        admin=admin,
        resource_type="ADMIN_USER",
        resource_id=str(new_admin.id),
        new_value={
            "email": new_admin.email,
            "full_name": new_admin.full_name,
            "role": payload.role,
            "account_status": new_admin.account_status,
            "delivery_status": inv.delivery_status,
        },
        request=request,
    )
    await db.commit()
    await db.refresh(new_admin)

    return {
        "user": _serialize_admin_user(
            new_admin,
            role_name=payload.role,
            creator_name=admin.full_name,
            latest_invite=inv,
        ),
        "activation_url": activation_url,
        "delivery_status": inv.delivery_status,
        "delivery_error": inv.delivery_error,
        "expires_at": inv.expires_at,
    }


@router.patch("/{admin_id}")
async def update_admin_user(
    admin_id: int,
    request: Request,
    payload: AdminUserUpdate,
    admin: AdminUser = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    roles = await ensure_admin_roles_and_permissions_seeded(db)
    target = await db.get(AdminUser, admin_id)
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Administrative user not found.")

    old_role = get_admin_role_name(target)
    old_active = bool(target.is_active)
    old_status = getattr(target, "account_status", "ACTIVE")
    old_snapshot = {
        "full_name": target.full_name,
        "phone": target.phone,
        "role": old_role,
        "is_active": old_active,
        "account_status": old_status,
        "notes": getattr(target, "notes", None),
    }

    # Prevent self role change or self deactivation
    if target.id == admin.id:
        if payload.role is not None and payload.role != old_role:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="You cannot change your own role.")
        if payload.is_active is False:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="You cannot deactivate your own active account.")

    # Count active SUPER_ADMINs to enforce last-Super-Admin protection
    demoting_sa = old_role == "SUPER_ADMIN" and payload.role is not None and payload.role != "SUPER_ADMIN"
    deactivating_sa = old_role == "SUPER_ADMIN" and old_active and payload.is_active is False
    if demoting_sa or deactivating_sa:
        sa_role = roles["SUPER_ADMIN"]
        other_active_sa = (
            await db.execute(
                select(func.count(AdminUser.id)).where(
                    AdminUser.role_id == sa_role.id,
                    AdminUser.is_active == True,  # noqa: E712
                    AdminUser.id != target.id,
                )
            )
        ).scalar() or 0
        if other_active_sa == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot demote or deactivate the last active SUPER_ADMIN account.",
            )

    if payload.full_name is not None:
        target.full_name = payload.full_name
    if payload.phone is not None:
        target.phone = payload.phone.strip() or None
    if payload.notes is not None:
        target.notes = payload.notes.strip() or None

    new_role = old_role
    if payload.role is not None and payload.role != old_role:
        target.role_id = roles[payload.role].id
        new_role = payload.role

    if payload.is_active is not None:
        if payload.is_active and getattr(target, "account_status", "ACTIVE") == "PENDING_ACTIVATION":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Account cannot be activated before the user completes invitation password setup. Resend the activation invitation instead.",
            )
        target.is_active = payload.is_active
        target.account_status = "ACTIVE" if payload.is_active else "INACTIVE"

    new_snapshot = {
        "full_name": target.full_name,
        "phone": target.phone,
        "role": new_role,
        "is_active": bool(target.is_active),
        "account_status": target.account_status,
        "notes": target.notes,
    }

    action_name = "ADMIN_USER_UPDATED"
    if new_role != old_role:
        action_name = "ADMIN_ROLE_CHANGED"
    elif payload.is_active is not None and payload.is_active != old_active:
        action_name = "ADMIN_USER_ACTIVATED" if payload.is_active else "ADMIN_USER_DEACTIVATED"

    await record_admin_audit(
        db,
        action=action_name,
        admin=admin,
        resource_type="ADMIN_USER",
        resource_id=str(target.id),
        old_value=old_snapshot,
        new_value=new_snapshot,
        request=request,
    )
    await db.commit()

    # Revoke active sessions immediately when deactivated or role changed
    if (not target.is_active and old_active) or (new_role != old_role):
        await revoke_all_admin_tokens_for_user_db(target.id, db)

    await db.refresh(target)
    return {
        "user": _serialize_admin_user(target, role_name=new_role),
    }


@router.post("/{admin_id}/resend-invite")
async def resend_admin_invitation(
    admin_id: int,
    request: Request,
    admin: AdminUser = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    target = await db.get(AdminUser, admin_id)
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Administrative user not found.")
    if getattr(target, "account_status", "ACTIVE") != "PENDING_ACTIVATION":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only accounts pending activation can receive a new activation link. Use Initiate Password Reset for active accounts.",
        )

    role_name = get_admin_role_name(target)
    inv, activation_url = await _issue_admin_invitation(
        db,
        target_admin=target,
        role_name=role_name,
        actor_admin=admin,
        invitation_type="ACTIVATION",
        ttl_hours=48,
    )
    await record_admin_audit(
        db,
        action="ADMIN_INVITATION_REISSUED",
        admin=admin,
        resource_type="ADMIN_USER",
        resource_id=str(target.id),
        new_value={"email": target.email, "delivery_status": inv.delivery_status},
        request=request,
    )
    await db.commit()
    return {
        "activation_url": activation_url,
        "delivery_status": inv.delivery_status,
        "delivery_error": inv.delivery_error,
        "expires_at": inv.expires_at,
    }


@router.post("/{admin_id}/initiate-password-reset")
async def initiate_admin_password_reset(
    admin_id: int,
    request: Request,
    admin: AdminUser = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    target = await db.get(AdminUser, admin_id)
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Administrative user not found.")
    if not target.is_active and getattr(target, "account_status", "ACTIVE") != "ACTIVE":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot reset password for an inactive or unactivated account.",
        )

    role_name = get_admin_role_name(target)
    inv, activation_url = await _issue_admin_invitation(
        db,
        target_admin=target,
        role_name=role_name,
        actor_admin=admin,
        invitation_type="PASSWORD_RESET",
        ttl_hours=24,
    )
    await record_admin_audit(
        db,
        action="ADMIN_PASSWORD_RESET_INITIATED",
        admin=admin,
        resource_type="ADMIN_USER",
        resource_id=str(target.id),
        new_value={"email": target.email, "delivery_status": inv.delivery_status},
        request=request,
    )
    await db.commit()
    return {
        "reset_url": activation_url,
        "delivery_status": inv.delivery_status,
        "delivery_error": inv.delivery_error,
        "expires_at": inv.expires_at,
    }
