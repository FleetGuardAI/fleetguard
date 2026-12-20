"""
FleetGuard — Super Admin Security Audit Trail Router (SUPER_ADMIN Only)
"""

from __future__ import annotations

import csv
import io
from datetime import datetime, time, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models.admin_domain import AdminAuditLog, AdminRole, AdminUser
from services.admin_auth_service import require_super_admin
from services.admin_rbac import record_admin_audit

router = APIRouter(prefix="/api/v1/admin/audit-logs", tags=["Admin Audit Logs"])


def _parse_date_start(date_str: Optional[str]) -> Optional[datetime]:
    if not date_str or not date_str.strip():
        return None
    d = datetime.strptime(date_str.strip()[:10], "%Y-%m-%d").date()
    return datetime.combine(d, time.min).replace(tzinfo=timezone.utc)


def _parse_date_end(date_str: Optional[str]) -> Optional[datetime]:
    if not date_str or not date_str.strip():
        return None
    d = datetime.strptime(date_str.strip()[:10], "%Y-%m-%d").date()
    return datetime.combine(d, time.max).replace(tzinfo=timezone.utc)


def _build_audit_query(
    *,
    q: Optional[str],
    action: Optional[str],
    resource_type: Optional[str],
    status_filter: Optional[str],
    date_from: Optional[str],
    date_to: Optional[str],
):
    stmt = (
        select(AdminAuditLog, AdminUser, AdminRole)
        .outerjoin(AdminUser, AdminAuditLog.admin_id == AdminUser.id)
        .outerjoin(AdminRole, AdminUser.role_id == AdminRole.id)
        .order_by(AdminAuditLog.created_at.desc(), AdminAuditLog.id.desc())
    )

    if q and q.strip():
        like_q = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                AdminAuditLog.event_id.ilike(like_q),
                AdminAuditLog.action.ilike(like_q),
                AdminAuditLog.actor_name.ilike(like_q),
                AdminAuditLog.actor_email.ilike(like_q),
                AdminAuditLog.resource_id.ilike(like_q),
                AdminAuditLog.resource_type.ilike(like_q),
                AdminAuditLog.reason.ilike(like_q),
                AdminUser.full_name.ilike(like_q),
                AdminUser.email.ilike(like_q),
            )
        )
    if action and action.strip():
        stmt = stmt.where(AdminAuditLog.action == action.strip().upper())
    if resource_type and resource_type.strip():
        stmt = stmt.where(AdminAuditLog.resource_type == resource_type.strip().upper())
    if status_filter and status_filter.strip():
        stmt = stmt.where(AdminAuditLog.status == status_filter.strip().upper())

    dt_from = _parse_date_start(date_from)
    dt_to = _parse_date_end(date_to)
    if dt_from is not None:
        stmt = stmt.where(AdminAuditLog.created_at >= dt_from)
    if dt_to is not None:
        stmt = stmt.where(AdminAuditLog.created_at <= dt_to)

    return stmt


def _serialize_audit_row(log: AdminAuditLog, user: Optional[AdminUser], role: Optional[AdminRole]) -> dict[str, Any]:
    actor_name = getattr(log, "actor_name", None) or (user.full_name if user else "System")
    actor_email = getattr(log, "actor_email", None) or (user.email if user else None)
    actor_role = getattr(log, "actor_role", None) or (
        getattr(role.name, "value", str(role.name)) if role else None
    )
    return {
        "id": log.id,
        "event_id": getattr(log, "event_id", None) or f"evt-{log.id}",
        "admin_id": log.admin_id,
        "actor_name": actor_name,
        "actor_email": actor_email,
        "actor_role": actor_role,
        "action": log.action,
        "resource_type": log.resource_type,
        "resource_id": log.resource_id,
        "old_value": log.old_value,
        "new_value": log.new_value,
        "ip_address": log.ip_address,
        "user_agent": getattr(log, "user_agent", None),
        "status": getattr(log, "status", "SUCCESS"),
        "reason": log.reason,
        "created_at": log.created_at,
    }


@router.get("")
@router.get("/")
async def list_audit_logs(
    q: Optional[str] = Query(None, max_length=120),
    action: Optional[str] = Query(None, max_length=100),
    resource_type: Optional[str] = Query(None, max_length=80),
    status_filter: Optional[str] = Query(None, alias="status", pattern="^(SUCCESS|FAILURE|DENIED)$"),
    date_from: Optional[str] = Query(None, max_length=20),
    date_to: Optional[str] = Query(None, max_length=20),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    admin: AdminUser = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stmt = _build_audit_query(
        q=q,
        action=action,
        resource_type=resource_type,
        status_filter=status_filter,
        date_from=date_from,
        date_to=date_to,
    )

    total = int((await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar() or 0)
    rows = (await db.execute(stmt.offset(offset).limit(limit))).all()

    actions_facets = [
        r[0]
        for r in (
            await db.execute(select(AdminAuditLog.action).distinct().order_by(AdminAuditLog.action.asc()))
        ).all()
        if r[0]
    ]
    resource_facets = [
        r[0]
        for r in (
            await db.execute(
                select(AdminAuditLog.resource_type)
                .where(AdminAuditLog.resource_type.is_not(None))
                .distinct()
                .order_by(AdminAuditLog.resource_type.asc())
            )
        ).all()
        if r[0]
    ]

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [_serialize_audit_row(log, user, role) for log, user, role in rows],
        "facets": {
            "actions": actions_facets,
            "resource_types": resource_facets,
        },
    }


@router.get("/export")
async def export_audit_logs_csv(
    request: Request,
    q: Optional[str] = Query(None, max_length=120),
    action: Optional[str] = Query(None, max_length=100),
    resource_type: Optional[str] = Query(None, max_length=80),
    status_filter: Optional[str] = Query(None, alias="status", pattern="^(SUCCESS|FAILURE|DENIED)$"),
    date_from: Optional[str] = Query(None, max_length=20),
    date_to: Optional[str] = Query(None, max_length=20),
    admin: AdminUser = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    stmt = _build_audit_query(
        q=q,
        action=action,
        resource_type=resource_type,
        status_filter=status_filter,
        date_from=date_from,
        date_to=date_to,
    )
    rows = (await db.execute(stmt.limit(5000))).all()

    await record_admin_audit(
        db,
        action="AUDIT_LOGS_EXPORTED",
        admin=admin,
        resource_type="ADMIN_AUDIT_LOG",
        new_value={"exported_rows": len(rows)},
        request=request,
        commit=True,
    )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Event ID",
            "Timestamp (UTC)",
            "Actor Name",
            "Actor Email",
            "Actor Role",
            "Action",
            "Status",
            "Resource Type",
            "Resource ID",
            "IP Address",
            "Old Value",
            "New Value",
            "Reason",
        ]
    )
    for log, user, role in rows:
        item = _serialize_audit_row(log, user, role)
        writer.writerow(
            [
                item["event_id"],
                item["created_at"].isoformat() if item["created_at"] else "",
                item["actor_name"] or "",
                item["actor_email"] or "",
                item["actor_role"] or "",
                item["action"],
                item["status"],
                item["resource_type"] or "",
                item["resource_id"] or "",
                item["ip_address"] or "",
                item["old_value"] or "",
                item["new_value"] or "",
                item["reason"] or "",
            ]
        )

    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="vahan-admin-audit-logs.csv"'},
    )
