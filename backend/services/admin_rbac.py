"""
FleetGuard — Super Admin Portal Two-Role RBAC & Audit Governance Service

Enforces strictly TWO administrative portal roles:
  1. SUPER_ADMIN : Full platform, security, user-management, subscription, and audit access.
  2. EMPLOYEE    : Scoped operational access (companies read, support, docs, password resets,
                   plan request triage, reports) with zero user-management, role-escalation,
                   audit-trail, or system-security privileges.
"""

from __future__ import annotations

import json
import uuid
from typing import Any, Iterable, Optional

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.admin_domain import (
    AdminAuditLog,
    AdminRole,
    AdminRolePermission,
    AdminRoleType,
    AdminUser,
    Permission,
)

# Authoritative permission definitions for the Admin Portal
ADMIN_PERMISSION_DEFINITIONS: dict[str, str] = {
    "dashboard.view": "View platform operational intelligence dashboard and KPIs",
    "companies.view": "View registered companies, users, vehicles, and subscription summaries",
    "companies.provision": "Create and provision new tenant companies",
    "companies.suspend": "Suspend or reactivate tenant companies",
    "subscriptions.view": "View subscription plans and company subscription usage",
    "subscriptions.manage": "Modify company plans, limits, expiry, and regenerate onboarding links",
    "plan_requests.manage": "Review, update, and sync incoming plan requests",
    "support.view": "View customer and driver support tickets",
    "support.reply": "Reply, assign, prioritize, and update support tickets",
    "documents.view": "View verification documents queue",
    "documents.verify": "Approve or reject verification documents",
    "password_resets.view": "View customer password reset requests",
    "password_resets.manage": "Approve, reject, or reissue customer password reset requests",
    "reports.view": "View and export platform operational reports",
    "admin_users.view": "View internal Super Admin & Employee portal accounts",
    "admin_users.create": "Create Super Admin and Employee portal accounts",
    "admin_users.update": "Edit admin profiles, assign roles, activate/deactivate, reset passwords",
    "roles.manage": "Manage administrative portal role assignments",
    "audit.view": "View complete platform security and administrative audit trail",
    "audit.export": "Export platform audit trail records",
    "settings.manage": "View and manage privileged platform & integration settings",
}

EMPLOYEE_PERMISSIONS: tuple[str, ...] = (
    "dashboard.view",
    "companies.view",
    "subscriptions.view",
    "plan_requests.manage",
    "support.view",
    "support.reply",
    "documents.view",
    "documents.verify",
    "password_resets.view",
    "password_resets.manage",
    "reports.view",
)

SUPER_ADMIN_PERMISSIONS: tuple[str, ...] = tuple(ADMIN_PERMISSION_DEFINITIONS.keys())

_SENSITIVE_KEY_TOKENS = (
    "password",
    "secret",
    "token",
    "hash",
    "private_key",
    "service_account",
    "authorization",
    "cookie",
)


def sanitize_audit_value(val: Any) -> Optional[str]:
    """Serialize structured audit metadata while stripping passwords, tokens, and secrets."""
    if val is None:
        return None
    if isinstance(val, str):
        return val[:4000]
    if isinstance(val, dict):
        cleaned: dict[str, Any] = {}
        for k, v in val.items():
            lk = str(k).lower()
            if any(tok in lk for tok in _SENSITIVE_KEY_TOKENS):
                cleaned[k] = "[REDACTED]"
            elif isinstance(v, dict):
                cleaned[k] = json.loads(sanitize_audit_value(v) or "{}")
            else:
                cleaned[k] = v
        return json.dumps(cleaned, default=str)[:4000]
    return json.dumps(val, default=str)[:4000]


def get_admin_role_name(admin: Optional[AdminUser]) -> str:
    if not admin or not getattr(admin, "role", None):
        return ""
    raw = getattr(admin.role, "name", "")
    return getattr(raw, "value", str(raw)).strip().upper()


def is_super_admin_user(admin: Optional[AdminUser]) -> bool:
    return get_admin_role_name(admin) == AdminRoleType.SUPER_ADMIN.value


async def ensure_admin_roles_and_permissions_seeded(db: AsyncSession) -> dict[str, AdminRole]:
    """
    Ensure strictly SUPER_ADMIN and EMPLOYEE roles exist in `admin_roles`,
    migrate any legacy role references safely to EMPLOYEE, and keep EMPLOYEE permissions synced.
    """
    roles = (await db.execute(select(AdminRole))).scalars().all()
    by_name: dict[str, AdminRole] = {
        (getattr(r.name, "value", str(r.name))).upper(): r for r in roles
    }

    if AdminRoleType.SUPER_ADMIN.value not in by_name:
        r_sa = AdminRole(
            name=AdminRoleType.SUPER_ADMIN,
            description="Full platform administration, security, user management, and audit access",
        )
        db.add(r_sa)
        await db.flush()
        by_name[AdminRoleType.SUPER_ADMIN.value] = r_sa

    if AdminRoleType.EMPLOYEE.value not in by_name:
        r_emp = AdminRole(
            name=AdminRoleType.EMPLOYEE,
            description="Scoped operational team member (no user management, audit trail, or security settings)",
        )
        db.add(r_emp)
        await db.flush()
        by_name[AdminRoleType.EMPLOYEE.value] = r_emp

    emp_role = by_name[AdminRoleType.EMPLOYEE.value]

    # Safely remap any deprecated legacy roles onto EMPLOYEE (never promote to SUPER_ADMIN)
    deprecated_roles = [
        r for name, r in list(by_name.items())
        if name not in (AdminRoleType.SUPER_ADMIN.value, AdminRoleType.EMPLOYEE.value)
    ]
    if deprecated_roles:
        dep_ids = [r.id for r in deprecated_roles]
        legacy_admins = (
            await db.execute(select(AdminUser).where(AdminUser.role_id.in_(dep_ids)))
        ).scalars().all()
        for adm in legacy_admins:
            adm.role_id = emp_role.id
        await db.flush()
        for r in deprecated_roles:
            await db.delete(r)
        await db.flush()

    # Seed permissions catalog
    existing_perms = (await db.execute(select(Permission))).scalars().all()
    perm_by_name = {p.name: p for p in existing_perms}
    for pname, pdesc in ADMIN_PERMISSION_DEFINITIONS.items():
        if pname not in perm_by_name:
            perm = Permission(name=pname, description=pdesc)
            db.add(perm)
            await db.flush()
            perm_by_name[pname] = perm

    # Sync EMPLOYEE role permissions
    existing_links = (
        await db.execute(
            select(AdminRolePermission.permission_id).where(AdminRolePermission.role_id == emp_role.id)
        )
    ).scalars().all()
    existing_pid_set = set(existing_links)
    desired_pid_set = {perm_by_name[p].id for p in EMPLOYEE_PERMISSIONS}

    for pid in desired_pid_set - existing_pid_set:
        db.add(AdminRolePermission(role_id=emp_role.id, permission_id=pid))

    await db.flush()
    return {
        AdminRoleType.SUPER_ADMIN.value: by_name[AdminRoleType.SUPER_ADMIN.value],
        AdminRoleType.EMPLOYEE.value: emp_role,
    }


async def get_effective_admin_permissions(admin: AdminUser, db: AsyncSession) -> list[str]:
    if is_super_admin_user(admin):
        return sorted(SUPER_ADMIN_PERMISSIONS)

    res = await db.execute(
        select(Permission.name)
        .join(AdminRolePermission, AdminRolePermission.permission_id == Permission.id)
        .where(AdminRolePermission.role_id == admin.role_id)
    )
    db_perms = sorted(set(res.scalars().all()))
    if db_perms:
        return db_perms

    # Fallback default operational policy for EMPLOYEE if permissions table hasn't been seeded in a unit test
    if get_admin_role_name(admin) == AdminRoleType.EMPLOYEE.value:
        return sorted(EMPLOYEE_PERMISSIONS)
    return []


def _extract_client_ip(request: Optional[Request]) -> Optional[str]:
    if request is None:
        return None
    fwd = request.headers.get("X-Forwarded-For")
    if fwd:
        return fwd.split(",")[0].strip()[:50]
    if request.client and request.client.host:
        return str(request.client.host)[:50]
    return None


def _extract_user_agent(request: Optional[Request]) -> Optional[str]:
    if request is None:
        return None
    ua = request.headers.get("User-Agent")
    return ua.strip()[:512] if ua else None


async def record_admin_audit(
    db: AsyncSession,
    *,
    action: str,
    admin: Optional[AdminUser] = None,
    admin_id: Optional[int] = None,
    actor_name: Optional[str] = None,
    actor_email: Optional[str] = None,
    actor_role: Optional[str] = None,
    resource_type: Optional[str] = None,
    resource_id: Optional[str] = None,
    old_value: Any = None,
    new_value: Any = None,
    reason: Optional[str] = None,
    status: str = "SUCCESS",
    request: Optional[Request] = None,
    commit: bool = False,
) -> AdminAuditLog:
    resolved_id = admin.id if admin is not None else admin_id
    resolved_name = actor_name or (admin.full_name if admin is not None else None)
    resolved_email = actor_email or (admin.email if admin is not None else None)
    resolved_role = actor_role or (get_admin_role_name(admin) if admin is not None else None)

    entry = AdminAuditLog(
        event_id=uuid.uuid4().hex,
        admin_id=resolved_id,
        actor_name=resolved_name,
        actor_email=resolved_email,
        actor_role=resolved_role,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None,
        old_value=sanitize_audit_value(old_value),
        new_value=sanitize_audit_value(new_value),
        ip_address=_extract_client_ip(request),
        user_agent=_extract_user_agent(request),
        status=(status or "SUCCESS").upper(),
        reason=reason,
    )
    db.add(entry)
    await db.flush()
    if commit:
        await db.commit()
    return entry
