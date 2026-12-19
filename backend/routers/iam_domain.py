"""
FleetGuard — Enterprise System Users, RBAC Roles, Permissions, Departments,
Secure Invitations & IAM Audit Logs Router (/api/v1/iam)
"""

from datetime import datetime, timedelta, timezone
import logging
import secrets
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import get_db
from models.auth_session import AuthSession
from models.company import Company
from models.driver_domain import Driver
from models.iam_domain import (
    Department,
    IamAuditLog,
    RbacPermission,
    TenantRole,
    TenantRolePermission,
    UserInvitation,
    UserPermissionOverride,
    UserRoleAssignment,
)
from models.user import User, UserRole
from schemas.auth import TokenResponse
from schemas.iam_domain import (
    AssignRoleRequest,
    DepartmentCreateRequest,
    DepartmentUpdateRequest,
    InvitationAcceptRequest,
    InvitationCreateRequest,
    QrVerifyStaffRequest,
    RoleCreateRequest,
    RoleUpdateRequest,
    UserPermissionsUpdateRequest,
    UserStatusRequest,
    UserUpdateRequest,
)
from services.auth_service import (
    create_token_for_user,
    get_current_user,
    hash_password,
    require_any_permission,
    require_permission,
)
from services.subscription_service import require_feature
from services.iam_service import (
    DEFAULT_DEPARTMENTS,
    PERMISSION_CATALOG,
    ensure_company_iam_seeded,
    ensure_permission_catalog,
    expire_stale_invitations,
    get_user_permission_details,
    hash_token,
    map_tenant_role_to_enum,
    normalize_code,
    normalize_permission_code,
    revoke_all_user_sessions,
    validate_platforms,
    write_audit_log,
)
from utils.rate_limiter import limiter

logger = logging.getLogger("fleetguard.iam.router")

router = APIRouter(prefix="/api/v1/iam", tags=["IAM & RBAC"])


def _client_meta(request: Request) -> tuple[Optional[str], Optional[str]]:
    ip = request.client.host if request.client else None
    ua = request.headers.get("user-agent")
    return ip, ua


async def _is_owner(user: User, db: AsyncSession) -> bool:
    if user.role in (UserRole.COMPANY_ADMIN, UserRole.ADMIN):
        return True
    details = await get_user_permission_details(user, db)
    return details.get("role_code") == "COMPANY_OWNER" or details.get("hierarchy_level", 0) >= 100


async def _get_actor_context(actor: User, db: AsyncSession) -> dict[str, Any]:
    details = await get_user_permission_details(actor, db)
    is_owner = actor.role in (UserRole.COMPANY_ADMIN, UserRole.ADMIN) or details.get("role_code") == "COMPANY_OWNER"
    return {
        "is_owner": is_owner,
        "hierarchy_level": 100 if is_owner else int(details.get("hierarchy_level", 50)),
        "effective": set(details.get("effective", [])),
    }


def _assert_not_driver(user: User) -> None:
    if user.role == UserRole.DRIVER or getattr(user, "user_type", None) == "DRIVER":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Driver accounts cannot hold dashboard roles or access System Users IAM controls.",
        )


async def _count_active_owners(company_id: int, db: AsyncSession, exclude_user_id: Optional[int] = None) -> int:
    q = (
        select(func.count(User.id))
        .outerjoin(TenantRole, User.primary_role_id == TenantRole.id)
        .where(
            User.company_id == company_id,
            User.is_active == True,
            User.account_status == "ACTIVE",
            or_(User.role == UserRole.COMPANY_ADMIN, TenantRole.code == "COMPANY_OWNER"),
        )
    )
    if exclude_user_id is not None:
        q = q.where(User.id != exclude_user_id)
    res = await db.execute(q)
    return int(res.scalar() or 0)


async def _serialize_user(
    u: User,
    db: AsyncSession,
    *,
    dept_map: Optional[dict[int, Department]] = None,
    include_permissions: bool = False,
) -> dict[str, Any]:
    dept = dept_map.get(u.department_id) if (dept_map and u.department_id) else None
    if dept is None and u.department_id:
        dept = await db.get(Department, u.department_id)

    role_obj = await db.get(TenantRole, u.primary_role_id) if u.primary_role_id else None
    perm_details = await get_user_permission_details(u, db) if include_permissions else None

    role_name = role_obj.name if role_obj else (perm_details.get("role_name") if perm_details else u.role.value.replace("_", " ").title())
    role_code = role_obj.code if role_obj else (perm_details.get("role_code") if perm_details else u.role.value)

    data: dict[str, Any] = {
        "id": u.id,
        "company_id": u.company_id,
        "full_name": u.full_name,
        "email": u.email,
        "mobile_number": u.mobile_number,
        "user_type": getattr(u, "user_type", "DASHBOARD_USER") or "DASHBOARD_USER",
        "role": u.role.value if hasattr(u.role, "value") else str(u.role),
        "primary_role_id": u.primary_role_id,
        "role_code": role_code,
        "role_name": role_name,
        "department_id": u.department_id,
        "department_name": dept.name if dept else None,
        "allowed_platforms": validate_platforms(getattr(u, "allowed_platforms", None), is_driver=False),
        "account_status": getattr(u, "account_status", None) or ("ACTIVE" if u.is_active else "INACTIVE"),
        "is_active": bool(u.is_active),
        "reporting_manager_id": getattr(u, "reporting_manager_id", None),
        "account_start_date": u.account_start_date.isoformat() if getattr(u, "account_start_date", None) else None,
        "last_login": u.last_login.isoformat() if getattr(u, "last_login", None) else None,
        "locked_until": u.locked_until.isoformat() if getattr(u, "locked_until", None) else None,
        "created_at": u.created_at.isoformat() if u.created_at else None,
    }
    if perm_details is not None:
        data["permissions"] = perm_details
    return data


# ==============================================================================
# 1. KPI Summary
# ==============================================================================
@router.get("/summary")
async def get_iam_summary(
    current_user: User = Depends(require_any_permission("users.view", "users.manage", "roles.view")),
    _feature: User = Depends(require_feature("team_management")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cid = current_user.company_id
    await ensure_company_iam_seeded(cid, db)
    await expire_stale_invitations(cid, db)
    await db.commit()

    staff_filter = and_(
        User.company_id == cid,
        User.role != UserRole.DRIVER,
        or_(User.user_type.is_(None), User.user_type != "DRIVER"),
    )

    total_users = int((await db.execute(select(func.count(User.id)).where(staff_filter))).scalar() or 0)
    active_users = int(
        (
            await db.execute(
                select(func.count(User.id)).where(
                    staff_filter,
                    User.is_active == True,
                    or_(User.account_status == "ACTIVE", User.account_status.is_(None)),
                )
            )
        ).scalar()
        or 0
    )
    suspended_users = int(
        (
            await db.execute(
                select(func.count(User.id)).where(
                    staff_filter,
                    or_(User.account_status.in_(["SUSPENDED", "INACTIVE"]), User.is_active == False),
                )
            )
        ).scalar()
        or 0
    )
    pending_invites = int(
        (
            await db.execute(
                select(func.count(UserInvitation.id)).where(
                    UserInvitation.company_id == cid,
                    UserInvitation.status == "PENDING",
                )
            )
        ).scalar()
        or 0
    )
    custom_roles = int(
        (
            await db.execute(
                select(func.count(TenantRole.id)).where(
                    TenantRole.company_id == cid,
                    TenantRole.is_system == False,
                    TenantRole.is_active == True,
                )
            )
        ).scalar()
        or 0
    )
    total_roles = int(
        (
            await db.execute(
                select(func.count(TenantRole.id)).where(
                    TenantRole.company_id == cid,
                    TenantRole.is_active == True,
                )
            )
        ).scalar()
        or 0
    )
    departments_count = int(
        (
            await db.execute(
                select(func.count(Department.id)).where(
                    Department.company_id == cid,
                    Department.is_active == True,
                )
            )
        ).scalar()
        or 0
    )
    drivers_count = int(
        (
            await db.execute(
                select(func.count(Driver.id)).where(Driver.company_id == cid)
            )
        ).scalar()
        or 0
    )

    return {
        "total_dashboard_users": total_users,
        "active_users": active_users,
        "pending_invitations": pending_invites,
        "suspended_users": suspended_users,
        "custom_roles_count": custom_roles,
        "total_roles_count": total_roles,
        "departments_count": departments_count,
        "fleet_drivers_count": drivers_count,
    }


# ==============================================================================
# 2. System Users Management (Dashboard / Admin / Staff Only — Never Drivers)
# ==============================================================================
@router.get("/users")
async def list_system_users(
    search: Optional[str] = Query(None),
    department_id: Optional[int] = Query(None),
    role_id: Optional[int] = Query(None),
    account_status: Optional[str] = Query(None),
    platform: Optional[str] = Query(None),
    current_user: User = Depends(require_any_permission("users.view", "users.manage")),
    _feature: User = Depends(require_feature("team_management")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cid = current_user.company_id
    await ensure_company_iam_seeded(cid, db)

    depts_res = await db.execute(select(Department).where(Department.company_id == cid))
    dept_map = {d.id: d for d in depts_res.scalars().all()}

    q = (
        select(User)
        .where(
            User.company_id == cid,
            User.role != UserRole.DRIVER,
            or_(User.user_type.is_(None), User.user_type != "DRIVER"),
        )
        .order_by(User.created_at.desc(), User.id.desc())
    )
    if department_id is not None:
        q = q.where(User.department_id == department_id)
    if role_id is not None:
        q = q.where(User.primary_role_id == role_id)
    if account_status:
        st = account_status.strip().upper()
        if st == "ACTIVE":
            q = q.where(User.is_active == True, or_(User.account_status == "ACTIVE", User.account_status.is_(None)))
        else:
            q = q.where(User.account_status == st)
    if search and search.strip():
        s = f"%{search.strip()}%"
        q = q.where(or_(User.full_name.ilike(s), User.email.ilike(s), User.mobile_number.ilike(s)))

    users_res = await db.execute(q)
    items = []
    for u in users_res.scalars().all():
        serialized = await _serialize_user(u, db, dept_map=dept_map, include_permissions=False)
        if platform and platform.strip().upper() not in serialized["allowed_platforms"]:
            continue
        items.append(serialized)

    await db.commit()
    return {"users": items, "total": len(items)}


@router.get("/users/{user_id}")
async def get_system_user_detail(
    user_id: int,
    current_user: User = Depends(require_any_permission("users.view", "users.manage")),
    _feature: User = Depends(require_feature("team_management")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    target = await db.get(User, user_id)
    if not target or target.company_id != current_user.company_id:
        raise HTTPException(status_code=404, detail="User not found.")
    _assert_not_driver(target)

    payload = await _serialize_user(target, db, include_permissions=True)

    now = datetime.now(timezone.utc)
    sess_res = await db.execute(
        select(AuthSession)
        .where(AuthSession.user_id == target.id, AuthSession.revoked_at.is_(None), AuthSession.expires_at > now)
        .order_by(AuthSession.created_at.desc())
    )
    payload["active_sessions"] = [
        {
            "id": s.id,
            "platform": getattr(s, "platform", "OWNER_WEB") or "OWNER_WEB",
            "ip_address": getattr(s, "ip_address", None),
            "user_agent": getattr(s, "user_agent", None),
            "created_at": s.created_at.isoformat() if s.created_at else None,
            "expires_at": s.expires_at.isoformat() if s.expires_at else None,
        }
        for s in sess_res.scalars().all()
    ]

    logs_res = await db.execute(
        select(IamAuditLog)
        .where(
            IamAuditLog.company_id == current_user.company_id,
            or_(IamAuditLog.target_user_id == target.id, IamAuditLog.actor_user_id == target.id),
        )
        .order_by(IamAuditLog.created_at.desc())
        .limit(20)
    )
    payload["recent_activity"] = [
        {
            "id": l.id,
            "action": l.action,
            "resource_type": l.resource_type,
            "actor_email": l.actor_email,
            "result": l.result,
            "created_at": l.created_at.isoformat() if l.created_at else None,
            "new_value": l.new_value,
        }
        for l in logs_res.scalars().all()
    ]
    await db.commit()
    return payload


@router.patch("/users/{user_id}")
async def update_system_user(
    request: Request,
    user_id: int,
    payload: UserUpdateRequest,
    current_user: User = Depends(require_any_permission("users.update", "users.manage")),
    _feature: User = Depends(require_feature("team_management")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    target = await db.get(User, user_id)
    if not target or target.company_id != current_user.company_id:
        raise HTTPException(status_code=404, detail="User not found.")
    _assert_not_driver(target)

    updates = payload.model_dump(exclude_unset=True)
    prev = {
        "full_name": target.full_name,
        "mobile_number": target.mobile_number,
        "email": target.email,
        "department_id": target.department_id,
        "allowed_platforms": getattr(target, "allowed_platforms", None),
    }

    if "department_id" in updates and updates["department_id"] is not None:
        dept = await db.get(Department, updates["department_id"])
        if not dept or dept.company_id != current_user.company_id:
            raise HTTPException(status_code=400, detail="Department not found in your company.")
        target.department_id = dept.id
    if "full_name" in updates and updates["full_name"]:
        target.full_name = updates["full_name"].strip()
    if "mobile_number" in updates and updates["mobile_number"]:
        mob = updates["mobile_number"].strip()
        dup = (await db.execute(select(User).where(User.mobile_number == mob, User.id != target.id))).scalar_one_or_none()
        if dup:
            raise HTTPException(status_code=409, detail="Mobile number is already assigned to another user.")
        target.mobile_number = mob
    if "email" in updates and updates["email"]:
        em = updates["email"].strip().lower()
        dup = (await db.execute(select(User).where(User.email == em, User.id != target.id))).scalar_one_or_none()
        if dup:
            raise HTTPException(status_code=409, detail="Email is already assigned to another user.")
        target.email = em
    if "allowed_platforms" in updates and updates["allowed_platforms"] is not None:
        target.allowed_platforms = validate_platforms(updates["allowed_platforms"], is_driver=False)
    if "reporting_manager_id" in updates:
        if updates["reporting_manager_id"]:
            mgr = await db.get(User, updates["reporting_manager_id"])
            if not mgr or mgr.company_id != current_user.company_id:
                raise HTTPException(status_code=400, detail="Reporting manager not found in company.")
        target.reporting_manager_id = updates["reporting_manager_id"]
    if "account_start_date" in updates:
        target.account_start_date = updates["account_start_date"]

    ip, ua = _client_meta(request)
    await write_audit_log(
        db,
        company_id=current_user.company_id,
        actor_user=current_user,
        target_user_id=target.id,
        action="USER_UPDATED",
        resource_type="USER",
        resource_id=str(target.id),
        previous_value=prev,
        new_value={k: str(v) for k, v in updates.items()},
        ip_address=ip,
        user_agent=ua,
    )
    await db.commit()
    return await _serialize_user(target, db, include_permissions=True)


@router.post("/users/{user_id}/assign-role")
async def assign_role_to_user(
    request: Request,
    user_id: int,
    payload: AssignRoleRequest,
    current_user: User = Depends(require_any_permission("roles.assign", "roles.manage", "users.manage")),
    _feature: User = Depends(require_feature("team_management")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cid = current_user.company_id
    target = await db.get(User, user_id)
    if not target or target.company_id != cid:
        raise HTTPException(status_code=404, detail="User not found.")
    _assert_not_driver(target)

    role = await db.get(TenantRole, payload.role_id)
    if not role or role.company_id != cid or not role.is_active:
        raise HTTPException(status_code=404, detail="Role not found in your company.")

    actor_ctx = await _get_actor_context(current_user, db)
    if not actor_ctx["is_owner"]:
        if role.hierarchy_level >= actor_ctx["hierarchy_level"]:
            raise HTTPException(status_code=403, detail="Cannot assign a role at or above your hierarchy level.")
        rp_res = await db.execute(select(TenantRolePermission).where(TenantRolePermission.role_id == role.id))
        role_perms = {rp.permission.code for rp in rp_res.scalars().all() if rp.permission}
        if not role_perms.issubset(actor_ctx["effective"]):
            raise HTTPException(status_code=403, detail="Cannot assign a role containing permissions you do not possess.")

    if target.role == UserRole.COMPANY_ADMIN and role.code != "COMPANY_OWNER":
        if target.id == current_user.id:
            raise HTTPException(status_code=400, detail="You cannot demote yourself from Company Owner.")
        remaining_owners = await _count_active_owners(cid, db, exclude_user_id=target.id)
        if remaining_owners < 1:
            raise HTTPException(status_code=400, detail="Cannot change role of the last active Company Owner.")

    prev_role_id = target.primary_role_id
    target.primary_role_id = role.id
    target.role = map_tenant_role_to_enum(role.code)
    if payload.department_id is not None:
        dept = await db.get(Department, payload.department_id)
        if not dept or dept.company_id != cid:
            raise HTTPException(status_code=400, detail="Department not found.")
        target.department_id = dept.id
    elif role.department_id and not target.department_id:
        target.department_id = role.department_id

    await db.execute(
        delete(UserRoleAssignment).where(
            UserRoleAssignment.user_id == target.id,
            UserRoleAssignment.company_id == cid,
        )
    )
    db.add(
        UserRoleAssignment(
            user_id=target.id,
            company_id=cid,
            role_id=role.id,
            assigned_by=current_user.id,
        )
    )

    ip, ua = _client_meta(request)
    await write_audit_log(
        db,
        company_id=cid,
        actor_user=current_user,
        target_user_id=target.id,
        action="USER_ROLE_ASSIGNED",
        resource_type="USER",
        resource_id=str(target.id),
        previous_value={"primary_role_id": prev_role_id},
        new_value={"primary_role_id": role.id, "role_code": role.code},
        ip_address=ip,
        user_agent=ua,
    )
    await db.commit()
    return await _serialize_user(target, db, include_permissions=True)


@router.put("/users/{user_id}/permissions")
async def update_user_permission_overrides(
    request: Request,
    user_id: int,
    payload: UserPermissionsUpdateRequest,
    current_user: User = Depends(require_any_permission("users.update", "users.manage", "roles.manage")),
    _feature: User = Depends(require_feature("team_management")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cid = current_user.company_id
    target = await db.get(User, user_id)
    if not target or target.company_id != cid:
        raise HTTPException(status_code=404, detail="User not found.")
    _assert_not_driver(target)

    if target.id == current_user.id and not await _is_owner(current_user, db):
        raise HTTPException(status_code=403, detail="You cannot modify your own permission overrides.")

    actor_ctx = await _get_actor_context(current_user, db)
    perm_by_code = await ensure_permission_catalog(db)

    existing_res = await db.execute(
        select(UserPermissionOverride).where(
            UserPermissionOverride.user_id == target.id,
            UserPermissionOverride.company_id == cid,
        )
    )
    existing_by_perm_id = {ov.permission_id: ov for ov in existing_res.scalars().all()}
    prev_summary = [
        {"code": ov.permission.code, "effect": ov.effect}
        for ov in existing_by_perm_id.values()
        if ov.permission
    ]

    for item in payload.overrides:
        code = normalize_permission_code(item.permission_code)
        perm = perm_by_code.get(code)
        if not perm:
            raise HTTPException(status_code=400, detail=f"Unknown permission code: {item.permission_code}")

        if item.effect == "GRANT" and not actor_ctx["is_owner"] and code not in actor_ctx["effective"]:
            raise HTTPException(
                status_code=403,
                detail=f"Privilege escalation denied: you cannot grant '{code}' because you do not hold it.",
            )

        existing = existing_by_perm_id.get(perm.id)
        if item.effect == "REMOVE":
            if existing:
                await db.delete(existing)
                existing_by_perm_id.pop(perm.id, None)
        else:
            if existing:
                existing.effect = item.effect
                existing.reason = item.reason
                existing.updated_by = current_user.id
            else:
                ov = UserPermissionOverride(
                    user_id=target.id,
                    company_id=cid,
                    permission_id=perm.id,
                    effect=item.effect,
                    updated_by=current_user.id,
                    reason=item.reason,
                )
                db.add(ov)
                existing_by_perm_id[perm.id] = ov

    await db.flush()
    ip, ua = _client_meta(request)
    await write_audit_log(
        db,
        company_id=cid,
        actor_user=current_user,
        target_user_id=target.id,
        action="USER_PERMISSION_OVERRIDES_UPDATED",
        resource_type="USER",
        resource_id=str(target.id),
        previous_value={"overrides": prev_summary},
        new_value={"overrides": [{"code": i.permission_code, "effect": i.effect} for i in payload.overrides]},
        ip_address=ip,
        user_agent=ua,
    )
    await db.commit()
    return await _serialize_user(target, db, include_permissions=True)


@router.post("/users/{user_id}/status")
async def update_user_status(
    request: Request,
    user_id: int,
    payload: UserStatusRequest,
    current_user: User = Depends(require_any_permission("users.suspend", "users.manage")),
    _feature: User = Depends(require_feature("team_management")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cid = current_user.company_id
    target = await db.get(User, user_id)
    if not target or target.company_id != cid:
        raise HTTPException(status_code=404, detail="User not found.")
    _assert_not_driver(target)

    if target.id == current_user.id and payload.account_status != "ACTIVE":
        raise HTTPException(status_code=400, detail="You cannot suspend or deactivate your own account.")

    if payload.account_status != "ACTIVE" and target.role == UserRole.COMPANY_ADMIN:
        if await _count_active_owners(cid, db, exclude_user_id=target.id) < 1:
            raise HTTPException(status_code=400, detail="Cannot suspend or deactivate the last active Company Owner.")

    prev_status = getattr(target, "account_status", "ACTIVE")
    target.account_status = payload.account_status
    target.is_active = payload.account_status == "ACTIVE"
    if payload.account_status == "ACTIVE":
        target.failed_login_attempts = 0
        target.locked_until = None
    else:
        await revoke_all_user_sessions(target.id, db)

    ip, ua = _client_meta(request)
    await write_audit_log(
        db,
        company_id=cid,
        actor_user=current_user,
        target_user_id=target.id,
        action=f"USER_STATUS_{payload.account_status}",
        resource_type="USER",
        resource_id=str(target.id),
        previous_value={"account_status": prev_status},
        new_value={"account_status": payload.account_status, "reason": payload.reason},
        ip_address=ip,
        user_agent=ua,
    )
    await db.commit()
    return await _serialize_user(target, db, include_permissions=True)


@router.post("/users/{user_id}/revoke-sessions")
async def force_revoke_user_sessions(
    request: Request,
    user_id: int,
    current_user: User = Depends(require_any_permission("users.suspend", "users.manage", "users.update")),
    _feature: User = Depends(require_feature("team_management")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cid = current_user.company_id
    target = await db.get(User, user_id)
    if not target or target.company_id != cid:
        raise HTTPException(status_code=404, detail="User not found.")
    _assert_not_driver(target)

    count = await revoke_all_user_sessions(target.id, db)
    ip, ua = _client_meta(request)
    await write_audit_log(
        db,
        company_id=cid,
        actor_user=current_user,
        target_user_id=target.id,
        action="USER_SESSIONS_REVOKED",
        resource_type="SESSION",
        resource_id=str(target.id),
        new_value={"revoked_count": count},
        ip_address=ip,
        user_agent=ua,
    )
    await db.commit()
    return {"message": f"Revoked {count} active session(s).", "revoked_count": count}


@router.post("/sessions/{session_id}/revoke")
async def revoke_single_session(
    request: Request,
    session_id: int,
    current_user: User = Depends(require_any_permission("users.suspend", "users.manage", "users.update")),
    _feature: User = Depends(require_feature("team_management")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    sess = await db.get(AuthSession, session_id)
    if not sess or sess.company_id != current_user.company_id:
        raise HTTPException(status_code=404, detail="Session not found.")
    sess.revoked_at = datetime.now(timezone.utc)
    ip, ua = _client_meta(request)
    await write_audit_log(
        db,
        company_id=current_user.company_id,
        actor_user=current_user,
        target_user_id=sess.user_id,
        action="SESSION_REVOKED",
        resource_type="SESSION",
        resource_id=str(sess.id),
        ip_address=ip,
        user_agent=ua,
    )
    await db.commit()
    return {"message": "Session revoked."}


@router.post("/users/{user_id}/reset-access")
async def reset_user_access_link(
    request: Request,
    user_id: int,
    current_user: User = Depends(require_any_permission("users.update", "users.manage")),
    _feature: User = Depends(require_feature("team_management")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cid = current_user.company_id
    target = await db.get(User, user_id)
    if not target or target.company_id != cid:
        raise HTTPException(status_code=404, detail="User not found.")
    _assert_not_driver(target)

    # Clear temporary login lock & revoke existing sessions before issuing fresh one-time reset token
    target.failed_login_attempts = 0
    target.locked_until = None
    await revoke_all_user_sessions(target.id, db)

    raw_token = secrets.token_urlsafe(32)
    token_hash = hash_token(raw_token)
    now = datetime.now(timezone.utc)
    from models.password_reset_token import PasswordResetToken

    prt = PasswordResetToken(
        user_id=target.id,
        requested_identifier=target.email or target.mobile_number,
        token_hash=token_hash,
        expires_at=now + timedelta(hours=24),
        created_by_admin_id=current_user.id,
    )
    db.add(prt)
    ip, ua = _client_meta(request)
    await write_audit_log(
        db,
        company_id=cid,
        actor_user=current_user,
        target_user_id=target.id,
        action="USER_ACCESS_RESET",
        resource_type="USER",
        resource_id=str(target.id),
        ip_address=ip,
        user_agent=ua,
    )
    await db.commit()
    return {
        "message": "Existing sessions revoked and temporary access reset issued.",
        "user_id": target.id,
        "reset_token": raw_token,
        "expires_at": prt.expires_at.isoformat(),
    }


@router.delete("/users/{user_id}")
async def deactivate_or_remove_user(
    request: Request,
    user_id: int,
    current_user: User = Depends(require_any_permission("users.suspend", "users.manage")),
    _feature: User = Depends(require_feature("team_management")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await update_user_status(
        request=request,
        user_id=user_id,
        payload=UserStatusRequest(account_status="INACTIVE", reason="Removed from active team"),
        current_user=current_user,
        db=db,
    )


# ==============================================================================
# 3. Invitations & Cryptographically Secure Onboarding (Email & Staff QR)
# ==============================================================================
def _build_invite_url(raw_token: str) -> str:
    frontend_origin = next((o for o in settings.CORS_ORIGINS if "vercel.app" in o), settings.CORS_ORIGINS[0] if settings.CORS_ORIGINS else "")
    base = frontend_origin.rstrip("/") if frontend_origin else ""
    return f"{base}/accept-invite?token={raw_token}" if base else f"/accept-invite?token={raw_token}"


def _serialize_invitation(inv: UserInvitation, role: Optional[TenantRole], dept: Optional[Department]) -> dict[str, Any]:
    return {
        "id": inv.id,
        "company_id": inv.company_id,
        "full_name": inv.full_name,
        "email": inv.email,
        "phone_number": inv.phone_number,
        "department_id": inv.department_id,
        "department_name": dept.name if dept else None,
        "role_id": inv.role_id,
        "role_name": role.name if role else None,
        "role_code": role.code if role else None,
        "allowed_platforms": inv.allowed_platforms or ["OWNER_WEB"],
        "status": inv.status,
        "has_qr": bool(inv.qr_token_hash),
        "expires_at": inv.expires_at.isoformat() if inv.expires_at else None,
        "accepted_at": inv.used_at.isoformat() if inv.used_at else None,
        "revoked_at": inv.revoked_at.isoformat() if inv.revoked_at else None,
        "created_at": inv.created_at.isoformat() if inv.created_at else None,
    }


@router.get("/invitations")
async def list_invitations(
    status_filter: Optional[str] = Query(None, alias="status"),
    current_user: User = Depends(require_any_permission("users.view", "users.invite", "users.manage")),
    _feature: User = Depends(require_feature("team_management")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cid = current_user.company_id
    await expire_stale_invitations(cid, db)
    q = select(UserInvitation).where(UserInvitation.company_id == cid).order_by(UserInvitation.created_at.desc())
    if status_filter:
        q = q.where(UserInvitation.status == status_filter.strip().upper())
    invs = (await db.execute(q)).scalars().all()
    roles_map = {r.id: r for r in (await db.execute(select(TenantRole).where(TenantRole.company_id == cid))).scalars().all()}
    depts_map = {d.id: d for d in (await db.execute(select(Department).where(Department.company_id == cid))).scalars().all()}
    await db.commit()
    return {
        "invitations": [
            _serialize_invitation(inv, roles_map.get(inv.role_id), depts_map.get(inv.department_id))
            for inv in invs
        ]
    }


@router.post("/invitations", status_code=status.HTTP_201_CREATED)
async def create_invitation(
    request: Request,
    payload: InvitationCreateRequest,
    current_user: User = Depends(require_any_permission("users.invite", "users.manage")),
    _feature: User = Depends(require_feature("team_management")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cid = current_user.company_id
    await ensure_company_iam_seeded(cid, db)

    email_norm = payload.email.strip().lower()
    phone_norm = payload.phone_number.strip()
    existing_user = (
        await db.execute(select(User).where(or_(User.email == email_norm, User.mobile_number == phone_norm)))
    ).scalar_one_or_none()
    if existing_user:
        raise HTTPException(status_code=409, detail="A user account with this email or phone number already exists.")

    role = await db.get(TenantRole, payload.role_id)
    if not role or role.company_id != cid or not role.is_active:
        raise HTTPException(status_code=404, detail="Selected role not found in your company.")

    actor_ctx = await _get_actor_context(current_user, db)
    if not actor_ctx["is_owner"]:
        if role.hierarchy_level >= actor_ctx["hierarchy_level"]:
            raise HTTPException(status_code=403, detail="Cannot invite a user with a role at or above your hierarchy level.")
        rp_res = await db.execute(select(TenantRolePermission).where(TenantRolePermission.role_id == role.id))
        role_perms = {rp.permission.code for rp in rp_res.scalars().all() if rp.permission}
        if not role_perms.issubset(actor_ctx["effective"]):
            raise HTTPException(status_code=403, detail="Cannot invite a user with permissions you do not hold.")

    dept_id = payload.department_id or role.department_id
    dept = await db.get(Department, dept_id) if dept_id else None
    if dept_id and (not dept or dept.company_id != cid):
        raise HTTPException(status_code=400, detail="Department not found in your company.")

    # Revoke any older pending invitations for same email within company
    now = datetime.now(timezone.utc)
    await db.execute(
        update(UserInvitation)
        .where(
            UserInvitation.company_id == cid,
            UserInvitation.email == email_norm,
            UserInvitation.status == "PENDING",
        )
        .values(status="REVOKED", revoked_at=now)
    )

    raw_token = secrets.token_urlsafe(32)
    raw_qr = secrets.token_urlsafe(32) if payload.generate_qr else None
    platforms = validate_platforms(payload.allowed_platforms, is_driver=False)

    inv = UserInvitation(
        company_id=cid,
        email=email_norm,
        phone_number=phone_norm,
        full_name=payload.full_name.strip(),
        department_id=dept.id if dept else None,
        role_id=role.id,
        allowed_platforms=platforms,
        account_start_date=payload.account_start_date,
        reporting_manager_id=payload.reporting_manager_id,
        token_hash=hash_token(raw_token),
        qr_token_hash=hash_token(raw_qr) if raw_qr else None,
        invited_by=current_user.id,
        status="PENDING",
        expires_at=now + timedelta(hours=payload.expires_in_hours),
    )
    db.add(inv)
    await db.flush()

    ip, ua = _client_meta(request)
    await write_audit_log(
        db,
        company_id=cid,
        actor_user=current_user,
        action="USER_INVITED",
        resource_type="INVITATION",
        resource_id=str(inv.id),
        new_value={"email": email_norm, "role_code": role.code, "platforms": platforms, "generate_qr": payload.generate_qr},
        ip_address=ip,
        user_agent=ua,
    )
    await db.commit()
    await db.refresh(inv)

    resp = _serialize_invitation(inv, role, dept)
    resp["invite_token"] = raw_token
    resp["invite_url"] = _build_invite_url(raw_token)
    if raw_qr:
        resp["qr_token"] = raw_qr
        resp["qr_payload"] = f"vahan://staff-invite?token={raw_qr}"
    return resp


@router.post("/invitations/{invitation_id}/resend")
async def resend_invitation(
    request: Request,
    invitation_id: int,
    current_user: User = Depends(require_any_permission("users.invite", "users.manage")),
    _feature: User = Depends(require_feature("team_management")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cid = current_user.company_id
    inv = await db.get(UserInvitation, invitation_id)
    if not inv or inv.company_id != cid:
        raise HTTPException(status_code=404, detail="Invitation not found.")
    if inv.status == "ACCEPTED":
        raise HTTPException(status_code=400, detail="Invitation has already been accepted.")

    raw_token = secrets.token_urlsafe(32)
    inv.token_hash = hash_token(raw_token)
    inv.status = "PENDING"
    inv.revoked_at = None
    inv.expires_at = datetime.now(timezone.utc) + timedelta(hours=72)

    ip, ua = _client_meta(request)
    await write_audit_log(
        db,
        company_id=cid,
        actor_user=current_user,
        action="INVITATION_RESENT",
        resource_type="INVITATION",
        resource_id=str(inv.id),
        ip_address=ip,
        user_agent=ua,
    )
    await db.commit()
    role = await db.get(TenantRole, inv.role_id)
    dept = await db.get(Department, inv.department_id) if inv.department_id else None
    resp = _serialize_invitation(inv, role, dept)
    resp["invite_token"] = raw_token
    resp["invite_url"] = _build_invite_url(raw_token)
    return resp


@router.post("/invitations/{invitation_id}/generate-qr")
async def generate_staff_invitation_qr(
    request: Request,
    invitation_id: int,
    current_user: User = Depends(require_any_permission("users.invite", "users.manage")),
    _feature: User = Depends(require_feature("team_management")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cid = current_user.company_id
    inv = await db.get(UserInvitation, invitation_id)
    if not inv or inv.company_id != cid:
        raise HTTPException(status_code=404, detail="Invitation not found.")
    if inv.status != "PENDING":
        raise HTTPException(status_code=400, detail=f"Cannot generate QR for {inv.status} invitation.")

    raw_qr = secrets.token_urlsafe(32)
    inv.qr_token_hash = hash_token(raw_qr)
    inv.expires_at = max(inv.expires_at, datetime.now(timezone.utc) + timedelta(hours=24))
    ip, ua = _client_meta(request)
    await write_audit_log(
        db,
        company_id=cid,
        actor_user=current_user,
        action="INVITATION_QR_GENERATED",
        resource_type="INVITATION",
        resource_id=str(inv.id),
        ip_address=ip,
        user_agent=ua,
    )
    await db.commit()
    return {
        "invitation_id": inv.id,
        "qr_token": raw_qr,
        "qr_payload": f"vahan://staff-invite?token={raw_qr}",
        "expires_at": inv.expires_at.isoformat(),
    }


@router.post("/invitations/{invitation_id}/revoke")
async def revoke_invitation(
    request: Request,
    invitation_id: int,
    current_user: User = Depends(require_any_permission("users.invite", "users.manage")),
    _feature: User = Depends(require_feature("team_management")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cid = current_user.company_id
    inv = await db.get(UserInvitation, invitation_id)
    if not inv or inv.company_id != cid:
        raise HTTPException(status_code=404, detail="Invitation not found.")
    if inv.status == "ACCEPTED":
        raise HTTPException(status_code=400, detail="Cannot revoke an already accepted invitation.")

    inv.status = "REVOKED"
    inv.revoked_at = datetime.now(timezone.utc)
    ip, ua = _client_meta(request)
    await write_audit_log(
        db,
        company_id=cid,
        actor_user=current_user,
        action="INVITATION_REVOKED",
        resource_type="INVITATION",
        resource_id=str(inv.id),
        ip_address=ip,
        user_agent=ua,
    )
    await db.commit()
    return {"message": "Invitation revoked successfully."}


@router.get("/invitations/preview")
@limiter.limit("20/minute")
async def preview_invitation(
    request: Request,
    token: Optional[str] = Query(None),
    qr_token: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    raw = (token or qr_token or "").strip()
    if len(raw) < 16:
        raise HTTPException(status_code=400, detail="Invalid invitation token.")
    th = hash_token(raw)
    inv = (
        await db.execute(
            select(UserInvitation).where(or_(UserInvitation.token_hash == th, UserInvitation.qr_token_hash == th))
        )
    ).scalar_one_or_none()
    if not inv:
        raise HTTPException(status_code=404, detail="Invitation not found or invalid.")

    now = datetime.now(timezone.utc)
    exp = inv.expires_at if inv.expires_at.tzinfo else inv.expires_at.replace(tzinfo=timezone.utc)
    if inv.status == "PENDING" and exp <= now:
        inv.status = "EXPIRED"
        await db.commit()

    company = await db.get(Company, inv.company_id)
    role = await db.get(TenantRole, inv.role_id)
    dept = await db.get(Department, inv.department_id) if inv.department_id else None
    return {
        "valid": inv.status == "PENDING" and exp > now,
        "status": inv.status,
        "company_name": company.company_name if company else "VAHAN Fleet",
        "full_name": inv.full_name,
        "email": inv.email,
        "role_name": role.name if role else None,
        "department_name": dept.name if dept else None,
        "allowed_platforms": inv.allowed_platforms or ["OWNER_WEB"],
        "expires_at": inv.expires_at.isoformat(),
    }


async def _consume_and_create_invited_user(
    *,
    request: Request,
    db: AsyncSession,
    inv_id: int,
    password: Optional[str],
    full_name: Optional[str],
    phone_number: Optional[str],
    channel: str,
) -> TokenResponse:
    if not password or len(password) < 8:
        raise HTTPException(status_code=400, detail="A password of at least 8 characters is required.")

    inv = await db.get(UserInvitation, inv_id)
    if not inv:
        raise HTTPException(status_code=404, detail="Invitation not found.")

    role = await db.get(TenantRole, inv.role_id)
    if not role or not role.is_active:
        raise HTTPException(status_code=400, detail="Assigned role is no longer active.")

    final_phone = (phone_number or inv.phone_number).strip()
    dup_user = (
        await db.execute(select(User).where(or_(User.email == inv.email, User.mobile_number == final_phone)))
    ).scalar_one_or_none()

    now = datetime.now(timezone.utc)
    platforms = validate_platforms(inv.allowed_platforms, is_driver=False)

    if dup_user:
        can_activate_provisioned_user = (
            dup_user.company_id == inv.company_id
            and (dup_user.account_status or "").upper() == "PENDING_INVITATION"
            and (inv.created_user_id is None or inv.created_user_id == dup_user.id)
        )
        if not can_activate_provisioned_user:
            raise HTTPException(status_code=409, detail="An account with this email or mobile number already exists.")

        dup_user.full_name = (full_name or inv.full_name or dup_user.full_name).strip()
        dup_user.mobile_number = final_phone
        dup_user.password_hash = hash_password(password)
        dup_user.account_status = "ACTIVE"
        dup_user.is_active = True
        dup_user.last_login = now
        if not dup_user.primary_role_id:
            dup_user.primary_role_id = role.id
        if not dup_user.department_id:
            dup_user.department_id = inv.department_id or role.department_id
        new_user = dup_user
        await db.flush()
    else:
        new_user = User(
            company_id=inv.company_id,
            full_name=(full_name or inv.full_name).strip(),
            mobile_number=final_phone,
            email=inv.email,
            password_hash=hash_password(password),
            role=map_tenant_role_to_enum(role.code),
            user_type="DASHBOARD_USER",
            department_id=inv.department_id or role.department_id,
            primary_role_id=role.id,
            allowed_platforms=platforms,
            account_status="ACTIVE",
            is_active=True,
            reporting_manager_id=inv.reporting_manager_id,
            account_start_date=inv.account_start_date,
            invited_by=inv.invited_by,
            last_login=now,
        )
        db.add(new_user)
        await db.flush()
        inv.created_user_id = new_user.id

    existing_role_assignment = (
        await db.execute(
            select(UserRoleAssignment).where(
                UserRoleAssignment.user_id == new_user.id,
                UserRoleAssignment.company_id == inv.company_id,
                UserRoleAssignment.role_id == role.id,
            )
        )
    ).scalar_one_or_none()
    if not existing_role_assignment:
        db.add(
            UserRoleAssignment(
                user_id=new_user.id,
                company_id=inv.company_id,
                role_id=role.id,
                assigned_by=inv.invited_by,
            )
        )

    ip, ua = _client_meta(request)
    await write_audit_log(
        db,
        company_id=inv.company_id,
        actor_user=new_user,
        target_user_id=new_user.id,
        action="USER_INVITATION_ACCEPTED",
        resource_type="INVITATION",
        resource_id=str(inv.id),
        new_value={"channel": channel, "role_code": role.code, "platforms": platforms},
        ip_address=ip,
        user_agent=ua,
    )
    default_platform = "OWNER_WEB" if "OWNER_WEB" in platforms else platforms[0]
    return await create_token_for_user(
        user=new_user,
        db=db,
        remember_me=True,
        platform=default_platform,
        ip_address=ip,
        user_agent=ua,
    )


@router.post("/invitations/accept", response_model=TokenResponse)
@limiter.limit("10/10minute")
async def accept_invitation(
    request: Request,
    payload: InvitationAcceptRequest,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    now = datetime.now(timezone.utc)
    th = hash_token(payload.token.strip())
    claimed = (
        await db.execute(
            update(UserInvitation)
            .where(
                UserInvitation.token_hash == th,
                UserInvitation.status == "PENDING",
                UserInvitation.expires_at > now,
            )
            .values(status="ACCEPTED", used_at=now)
            .returning(UserInvitation.id)
        )
    ).scalar_one_or_none()
    if not claimed:
        raise HTTPException(status_code=400, detail="Invitation token is invalid, expired, or already used.")

    return await _consume_and_create_invited_user(
        request=request,
        db=db,
        inv_id=claimed,
        password=payload.password,
        full_name=payload.full_name,
        phone_number=payload.phone_number,
        channel="EMAIL_LINK",
    )


@router.post("/invitations/qr-verify", response_model=TokenResponse)
@limiter.limit("10/10minute")
async def verify_staff_qr_invitation(
    request: Request,
    payload: QrVerifyStaffRequest,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    now = datetime.now(timezone.utc)
    qh = hash_token(payload.qr_token.strip())
    claimed = (
        await db.execute(
            update(UserInvitation)
            .where(
                UserInvitation.qr_token_hash == qh,
                UserInvitation.status == "PENDING",
                UserInvitation.expires_at > now,
            )
            .values(status="ACCEPTED", used_at=now)
            .returning(UserInvitation.id)
        )
    ).scalar_one_or_none()
    if not claimed:
        raise HTTPException(status_code=400, detail="Staff QR invitation is invalid, expired, or already used.")

    return await _consume_and_create_invited_user(
        request=request,
        db=db,
        inv_id=claimed,
        password=payload.password,
        full_name=None,
        phone_number=None,
        channel="STAFF_QR",
    )


# ==============================================================================
# 4. Granular Permissions Catalog, Tenant Roles & Matrix
# ==============================================================================
@router.get("/permissions")
async def get_permissions_catalog(
    current_user: User = Depends(require_any_permission("roles.view", "roles.manage", "users.view")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    perm_by_code = await ensure_permission_catalog(db)
    await db.commit()
    modules: dict[str, list[dict[str, Any]]] = {}
    for p in PERMISSION_CATALOG:
        row = perm_by_code.get(p["code"])
        item = {
            "id": row.id if row else None,
            "code": p["code"],
            "module": p["module"],
            "action": p["action"],
            "label": p["label"],
            "is_sensitive": p["sensitive"],
        }
        modules.setdefault(p["module"], []).append(item)
    return {"catalog": [p["code"] for p in PERMISSION_CATALOG], "modules": modules}


async def _serialize_role(role: TenantRole, db: AsyncSession) -> dict[str, Any]:
    rp_res = await db.execute(select(TenantRolePermission).where(TenantRolePermission.role_id == role.id))
    perm_codes = sorted({rp.permission.code for rp in rp_res.scalars().all() if rp.permission})
    user_count = int(
        (
            await db.execute(
                select(func.count(User.id)).where(
                    User.company_id == role.company_id,
                    User.primary_role_id == role.id,
                    User.role != UserRole.DRIVER,
                )
            )
        ).scalar()
        or 0
    )
    dept = await db.get(Department, role.department_id) if role.department_id else None
    return {
        "id": role.id,
        "company_id": role.company_id,
        "code": role.code,
        "name": role.name,
        "description": role.description,
        "department_id": role.department_id,
        "department_name": dept.name if dept else None,
        "is_system": bool(role.is_system),
        "is_active": bool(role.is_active),
        "hierarchy_level": int(role.hierarchy_level),
        "user_count": user_count,
        "permissions": perm_codes,
    }


@router.get("/roles")
async def list_roles(
    current_user: User = Depends(require_any_permission("roles.view", "roles.manage", "users.view", "users.invite")),
    _feature: User = Depends(require_feature("team_management")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cid = current_user.company_id
    await ensure_company_iam_seeded(cid, db)
    res = await db.execute(
        select(TenantRole)
        .where(TenantRole.company_id == cid)
        .order_by(TenantRole.hierarchy_level.desc(), TenantRole.id.asc())
    )
    roles = [await _serialize_role(r, db) for r in res.scalars().all()]
    await db.commit()
    return {"roles": roles}


@router.post("/roles", status_code=status.HTTP_201_CREATED)
async def create_role(
    request: Request,
    payload: RoleCreateRequest,
    current_user: User = Depends(require_any_permission("roles.create", "roles.manage")),
    _feature: User = Depends(require_feature("team_management")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cid = current_user.company_id
    await ensure_company_iam_seeded(cid, db)
    perm_by_code = await ensure_permission_catalog(db)
    actor_ctx = await _get_actor_context(current_user, db)

    code = normalize_code(payload.code or payload.name)
    dup = (
        await db.execute(select(TenantRole).where(TenantRole.company_id == cid, TenantRole.code == code))
    ).scalar_one_or_none()
    if dup:
        raise HTTPException(status_code=409, detail=f"Role with code '{code}' already exists.")

    cleaned_codes: list[str] = []
    for raw_code in payload.permission_codes:
        c = normalize_permission_code(raw_code)
        if c not in perm_by_code:
            raise HTTPException(status_code=400, detail=f"Unknown permission code: {raw_code}")
        if not actor_ctx["is_owner"] and c not in actor_ctx["effective"]:
            raise HTTPException(status_code=403, detail=f"Cannot include permission '{c}' that you do not possess.")
        if c not in cleaned_codes:
            cleaned_codes.append(c)

    if payload.department_id:
        dept = await db.get(Department, payload.department_id)
        if not dept or dept.company_id != cid:
            raise HTTPException(status_code=400, detail="Department not found in your company.")

    hierarchy = min(actor_ctx["hierarchy_level"] - 5, 60) if not actor_ctx["is_owner"] else 60
    role = TenantRole(
        company_id=cid,
        code=code,
        name=payload.name.strip(),
        description=payload.description,
        department_id=payload.department_id,
        is_system=False,
        is_active=True,
        hierarchy_level=max(10, hierarchy),
    )
    db.add(role)
    await db.flush()
    for c in cleaned_codes:
        db.add(TenantRolePermission(role_id=role.id, permission_id=perm_by_code[c].id))
    await db.flush()

    ip, ua = _client_meta(request)
    await write_audit_log(
        db,
        company_id=cid,
        actor_user=current_user,
        action="ROLE_CREATED",
        resource_type="ROLE",
        resource_id=str(role.id),
        new_value={"code": code, "name": role.name, "permissions": cleaned_codes},
        ip_address=ip,
        user_agent=ua,
    )
    await db.commit()
    return await _serialize_role(role, db)


@router.patch("/roles/{role_id}")
async def update_role(
    request: Request,
    role_id: int,
    payload: RoleUpdateRequest,
    current_user: User = Depends(require_any_permission("roles.update", "roles.manage")),
    _feature: User = Depends(require_feature("team_management")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cid = current_user.company_id
    role = await db.get(TenantRole, role_id)
    if not role or role.company_id != cid:
        raise HTTPException(status_code=404, detail="Role not found.")
    if role.code == "COMPANY_OWNER" and payload.permission_codes is not None:
        raise HTTPException(status_code=400, detail="The built-in Company Owner role permissions cannot be stripped.")

    actor_ctx = await _get_actor_context(current_user, db)
    if not actor_ctx["is_owner"] and role.hierarchy_level >= actor_ctx["hierarchy_level"]:
        raise HTTPException(status_code=403, detail="Cannot edit a role at or above your hierarchy level.")

    perm_by_code = await ensure_permission_catalog(db)
    updates = payload.model_dump(exclude_unset=True)
    if "name" in updates and updates["name"]:
        role.name = updates["name"].strip()
    if "description" in updates:
        role.description = updates["description"]
    if "department_id" in updates:
        if updates["department_id"]:
            dept = await db.get(Department, updates["department_id"])
            if not dept or dept.company_id != cid:
                raise HTTPException(status_code=400, detail="Department not found.")
        role.department_id = updates["department_id"]
    if "is_active" in updates and updates["is_active"] is not None:
        if role.code == "COMPANY_OWNER" and not updates["is_active"]:
            raise HTTPException(status_code=400, detail="Cannot deactivate Company Owner role.")
        role.is_active = bool(updates["is_active"])

    if "permission_codes" in updates and updates["permission_codes"] is not None:
        cleaned_codes: list[str] = []
        for raw_code in updates["permission_codes"]:
            c = normalize_permission_code(raw_code)
            if c not in perm_by_code:
                raise HTTPException(status_code=400, detail=f"Unknown permission code: {raw_code}")
            if not actor_ctx["is_owner"] and c not in actor_ctx["effective"]:
                raise HTTPException(status_code=403, detail=f"Privilege escalation denied for '{c}'.")
            if c not in cleaned_codes:
                cleaned_codes.append(c)

        await db.execute(
            delete(TenantRolePermission)
            .where(TenantRolePermission.role_id == role.id)
            .execution_options(synchronize_session=False)
        )
        for c in cleaned_codes:
            db.add(TenantRolePermission(role_id=role.id, permission_id=perm_by_code[c].id))

    ip, ua = _client_meta(request)
    await write_audit_log(
        db,
        company_id=cid,
        actor_user=current_user,
        action="ROLE_UPDATED",
        resource_type="ROLE",
        resource_id=str(role.id),
        new_value={"name": role.name, "permission_codes": updates.get("permission_codes")},
        ip_address=ip,
        user_agent=ua,
    )
    await db.commit()
    return await _serialize_role(role, db)


@router.post("/roles/{role_id}/duplicate", status_code=status.HTTP_201_CREATED)
async def duplicate_role(
    request: Request,
    role_id: int,
    name: Optional[str] = Query(None),
    current_user: User = Depends(require_any_permission("roles.create", "roles.manage")),
    _feature: User = Depends(require_feature("team_management")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cid = current_user.company_id
    src = await db.get(TenantRole, role_id)
    if not src or src.company_id != cid:
        raise HTTPException(status_code=404, detail="Source role not found.")
    src_data = await _serialize_role(src, db)
    new_name = (name or f"{src.name} Copy").strip()
    new_code = normalize_code(f"{new_name}_{secrets.token_hex(2)}")
    return await create_role(
        request=request,
        payload=RoleCreateRequest(
            name=new_name,
            code=new_code,
            description=src.description,
            department_id=src.department_id,
            permission_codes=src_data["permissions"],
        ),
        current_user=current_user,
        db=db,
    )


@router.delete("/roles/{role_id}")
async def delete_custom_role(
    request: Request,
    role_id: int,
    current_user: User = Depends(require_any_permission("roles.delete", "roles.manage")),
    _feature: User = Depends(require_feature("team_management")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cid = current_user.company_id
    role = await db.get(TenantRole, role_id)
    if not role or role.company_id != cid:
        raise HTTPException(status_code=404, detail="Role not found.")
    if role.is_system:
        raise HTTPException(status_code=400, detail="System predefined roles cannot be deleted.")

    assigned_count = int(
        (await db.execute(select(func.count(User.id)).where(User.company_id == cid, User.primary_role_id == role.id))).scalar() or 0
    )
    if assigned_count > 0:
        raise HTTPException(status_code=400, detail="Reassign active users off this role before deleting it.")

    await db.execute(
        delete(TenantRolePermission)
        .where(TenantRolePermission.role_id == role.id)
        .execution_options(synchronize_session=False)
    )
    await db.delete(role)
    ip, ua = _client_meta(request)
    await write_audit_log(
        db,
        company_id=cid,
        actor_user=current_user,
        action="ROLE_DELETED",
        resource_type="ROLE",
        resource_id=str(role_id),
        previous_value={"code": role.code, "name": role.name},
        ip_address=ip,
        user_agent=ua,
    )
    await db.commit()
    return {"message": f"Role '{role.name}' deleted."}


# ==============================================================================
# 5. Departments Management
# ==============================================================================
@router.get("/departments")
async def list_departments(
    current_user: User = Depends(require_any_permission("users.view", "roles.view", "users.invite")),
    _feature: User = Depends(require_feature("multi_branch")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cid = current_user.company_id
    await ensure_company_iam_seeded(cid, db)
    res = await db.execute(select(Department).where(Department.company_id == cid).order_by(Department.id.asc()))
    depts = res.scalars().all()
    items = []
    for d in depts:
        cnt = int(
            (
                await db.execute(
                    select(func.count(User.id)).where(
                        User.company_id == cid,
                        User.department_id == d.id,
                        User.role != UserRole.DRIVER,
                    )
                )
            ).scalar()
            or 0
        )
        items.append(
            {
                "id": d.id,
                "code": d.code,
                "name": d.name,
                "description": d.description,
                "is_system": bool(d.is_system),
                "is_active": bool(d.is_active),
                "member_count": cnt,
            }
        )
    await db.commit()
    return {"departments": items}


@router.post("/departments", status_code=status.HTTP_201_CREATED)
async def create_department(
    request: Request,
    payload: DepartmentCreateRequest,
    current_user: User = Depends(require_any_permission("users.manage", "roles.manage", "company_settings.update")),
    _feature: User = Depends(require_feature("multi_branch")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cid = current_user.company_id
    code = normalize_code(payload.code or payload.name)
    dup = (await db.execute(select(Department).where(Department.company_id == cid, Department.code == code))).scalar_one_or_none()
    if dup:
        raise HTTPException(status_code=409, detail=f"Department '{code}' already exists.")
    dept = Department(
        company_id=cid,
        code=code,
        name=payload.name.strip(),
        description=payload.description,
        is_system=False,
        is_active=True,
    )
    db.add(dept)
    await db.flush()
    ip, ua = _client_meta(request)
    await write_audit_log(
        db,
        company_id=cid,
        actor_user=current_user,
        action="DEPARTMENT_CREATED",
        resource_type="DEPARTMENT",
        resource_id=str(dept.id),
        new_value={"code": code, "name": dept.name},
        ip_address=ip,
        user_agent=ua,
    )
    await db.commit()
    return {
        "id": dept.id,
        "code": dept.code,
        "name": dept.name,
        "description": dept.description,
        "is_system": False,
        "is_active": True,
        "member_count": 0,
    }


@router.patch("/departments/{dept_id}")
async def update_department(
    request: Request,
    dept_id: int,
    payload: DepartmentUpdateRequest,
    current_user: User = Depends(require_any_permission("users.manage", "roles.manage", "company_settings.update")),
    _feature: User = Depends(require_feature("multi_branch")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    dept = await db.get(Department, dept_id)
    if not dept or dept.company_id != current_user.company_id:
        raise HTTPException(status_code=404, detail="Department not found.")
    updates = payload.model_dump(exclude_unset=True)
    if "name" in updates and updates["name"]:
        dept.name = updates["name"].strip()
    if "description" in updates:
        dept.description = updates["description"]
    if "is_active" in updates and updates["is_active"] is not None:
        dept.is_active = bool(updates["is_active"])
    ip, ua = _client_meta(request)
    await write_audit_log(
        db,
        company_id=current_user.company_id,
        actor_user=current_user,
        action="DEPARTMENT_UPDATED",
        resource_type="DEPARTMENT",
        resource_id=str(dept.id),
        new_value=updates,
        ip_address=ip,
        user_agent=ua,
    )
    await db.commit()
    return {
        "id": dept.id,
        "code": dept.code,
        "name": dept.name,
        "description": dept.description,
        "is_system": bool(dept.is_system),
        "is_active": bool(dept.is_active),
    }


@router.delete("/departments/{dept_id}")
async def delete_department(
    request: Request,
    dept_id: int,
    current_user: User = Depends(require_any_permission("users.manage", "roles.manage")),
    _feature: User = Depends(require_feature("multi_branch")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cid = current_user.company_id
    dept = await db.get(Department, dept_id)
    if not dept or dept.company_id != cid:
        raise HTTPException(status_code=404, detail="Department not found.")
    if dept.is_system:
        raise HTTPException(status_code=400, detail="Default system departments cannot be deleted.")
    member_cnt = int(
        (await db.execute(select(func.count(User.id)).where(User.company_id == cid, User.department_id == dept.id))).scalar() or 0
    )
    if member_cnt > 0:
        raise HTTPException(status_code=400, detail="Reassign users before deleting this department.")
    await db.delete(dept)
    ip, ua = _client_meta(request)
    await write_audit_log(
        db,
        company_id=cid,
        actor_user=current_user,
        action="DEPARTMENT_DELETED",
        resource_type="DEPARTMENT",
        resource_id=str(dept_id),
        ip_address=ip,
        user_agent=ua,
    )
    await db.commit()
    return {"message": f"Department '{dept.name}' deleted."}


# ==============================================================================
# 6. Access & Security Audit Logs
# ==============================================================================
@router.get("/audit-logs")
async def list_iam_audit_logs(
    action: Optional[str] = Query(None),
    resource_type: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    current_user: User = Depends(require_any_permission("audit_logs.view", "audit_logs.export")),
    _feature: User = Depends(require_feature("team_management")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    from services.audit_service import query_audit_logs

    return await query_audit_logs(
        db,
        current_user.company_id,
        action=action,
        resource_type=resource_type,
        category=category,
        page=1,
        page_size=limit,
    )
