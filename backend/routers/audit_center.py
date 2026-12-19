"""
FleetGuard — Enterprise Audit Logs, Security Monitoring, Investigation & Compliance Router

Routes (mounted under /api/v1/audit):
  GET  /logs                         Filterable, paginated audit trail
  GET  /kpis                         Real-time security & compliance KPI cards
  GET  /facets                       Distinct filter options from tenant audit data
  GET  /timeline                     Chronological timeline & live cursor streaming
  GET  /logs/{event_id}              Detailed event inspector & related investigation graph
  GET  /security/alerts              Rule-based security alerts backed by real audit logs
  PATCH /security/alerts/{alert_id}  Triage / investigate / resolve a security alert
  GET  /integrity                    Verify SHA-256 hash chain continuity
  GET  /policy                       Fetch retention & anomaly detection policy
  PUT  /policy                       Update retention & anomaly detection policy
  GET  /export/csv                   Audited, formula-safe CSV export
  GET  /export/pdf                   Audited, ReportLab compliance PDF export
"""

from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models.iam_domain import AuditRetentionPolicy, IamAuditLog, SecurityAlert
from models.user import User
from services.audit_service import (
    ALERT_STATUSES,
    build_audit_filters,
    generate_audit_csv_bytes,
    generate_audit_pdf_bytes,
    get_audit_facets,
    get_audit_kpis,
    investigate_audit_event,
    query_audit_logs,
    record_audit_event,
    serialize_audit_log,
    verify_chain_integrity,
)
from services.auth_service import require_any_permission, require_permission
from services.subscription_service import require_feature

router = APIRouter(
    prefix="/api/v1/audit",
    tags=["Audit & Security Center"],
    dependencies=[Depends(require_feature("team_management"))],
)


# ---------------------------------------------------------------------------
# Pydantic Schemas
# ---------------------------------------------------------------------------
class SecurityAlertUpdateRequest(BaseModel):
    status: str = Field(..., description="OPEN | INVESTIGATING | RESOLVED | DISMISSED")
    resolution_notes: Optional[str] = Field(None, max_length=1500)


class AuditPolicyUpdateRequest(BaseModel):
    hot_retention_days: int = Field(365, ge=30, le=3650)
    archive_retention_days: int = Field(2555, ge=90, le=3650)
    auto_archive_enabled: bool = True
    brute_force_threshold: int = Field(5, ge=2, le=50)
    forbidden_burst_threshold: int = Field(5, ge=2, le=50)
    window_minutes: int = Field(15, ge=1, le=240)


def _serialize_alert(a: SecurityAlert) -> dict[str, Any]:
    return {
        "id": a.id,
        "company_id": a.company_id,
        "rule_code": a.rule_code,
        "severity": a.severity,
        "status": a.status,
        "title": a.title,
        "description": a.description,
        "actor_user_id": a.actor_user_id,
        "actor_email": a.actor_email,
        "actor_name": a.actor_name or a.actor_email or "Unknown",
        "ip_address": a.ip_address,
        "source_app": a.source_app,
        "occurrence_count": a.occurrence_count,
        "related_event_ids": a.related_event_ids or [],
        "detection_metadata": a.detection_metadata or {},
        "first_seen_at": a.first_seen_at.isoformat() if a.first_seen_at else None,
        "last_seen_at": a.last_seen_at.isoformat() if a.last_seen_at else None,
        "reviewed_by": a.reviewed_by,
        "reviewed_at": a.reviewed_at.isoformat() if a.reviewed_at else None,
        "resolution_notes": a.resolution_notes,
        "created_at": a.created_at.isoformat() if a.created_at else None,
    }


def _serialize_policy(company_id: int, p: Optional[AuditRetentionPolicy]) -> dict[str, Any]:
    if not p:
        return {
            "company_id": company_id,
            "hot_retention_days": 365,
            "archive_retention_days": 2555,
            "auto_archive_enabled": True,
            "brute_force_threshold": 5,
            "forbidden_burst_threshold": 5,
            "window_minutes": 15,
            "last_archived_before": None,
            "last_integrity_check_at": None,
            "last_integrity_status": None,
            "updated_at": None,
        }
    return {
        "company_id": p.company_id,
        "hot_retention_days": p.hot_retention_days,
        "archive_retention_days": p.archive_retention_days,
        "auto_archive_enabled": p.auto_archive_enabled,
        "brute_force_threshold": p.brute_force_threshold,
        "forbidden_burst_threshold": p.forbidden_burst_threshold,
        "window_minutes": p.window_minutes,
        "last_archived_before": p.last_archived_before.isoformat() if p.last_archived_before else None,
        "last_integrity_check_at": p.last_integrity_check_at.isoformat() if p.last_integrity_check_at else None,
        "last_integrity_status": p.last_integrity_status,
        "updated_at": p.updated_at.isoformat() if p.updated_at else None,
    }


# ---------------------------------------------------------------------------
# Audit Directory, KPIs, Facets, Timeline & Investigation
# ---------------------------------------------------------------------------
@router.get("/logs")
async def list_audit_events(
    search: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    action: Optional[str] = Query(None),
    actor_user_id: Optional[int] = Query(None),
    actor_identity_type: Optional[str] = Query(None),
    source_app: Optional[str] = Query(None),
    resource_type: Optional[str] = Query(None),
    resource_id: Optional[str] = Query(None),
    result: Optional[str] = Query(None),
    severity: Optional[str] = Query(None),
    department: Optional[str] = Query(None),
    role: Optional[str] = Query(None),
    date_preset: Optional[str] = Query(None, description="today | 24h | 7d | 30d | custom"),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=200),
    current_user: User = Depends(require_any_permission("audit_logs.view", "audit_logs.export")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await query_audit_logs(
        db,
        current_user.company_id,
        search=search,
        category=category,
        action=action,
        actor_user_id=actor_user_id,
        actor_identity_type=actor_identity_type,
        source_app=source_app,
        resource_type=resource_type,
        resource_id=resource_id,
        result=result,
        severity=severity,
        department=department,
        role=role,
        date_preset=date_preset,
        date_from=date_from,
        date_to=date_to,
        page=page,
        page_size=page_size,
    )


@router.get("/kpis")
async def get_audit_center_kpis(
    current_user: User = Depends(require_any_permission("audit_logs.view", "audit_logs.export")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await get_audit_kpis(db, current_user.company_id)


@router.get("/facets")
async def get_audit_filter_facets(
    current_user: User = Depends(require_any_permission("audit_logs.view", "audit_logs.export")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await get_audit_facets(db, current_user.company_id)


@router.get("/timeline")
async def get_audit_live_timeline(
    after_id: Optional[int] = Query(None, description="Return events newer than this ID for live polling"),
    category: Optional[str] = Query(None),
    source_app: Optional[str] = Query(None),
    result: Optional[str] = Query(None),
    limit: int = Query(60, ge=1, le=200),
    current_user: User = Depends(require_any_permission("audit_logs.view", "audit_logs.export")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    filters = build_audit_filters(
        current_user.company_id,
        category=category,
        source_app=source_app,
        result=result,
    )
    if after_id is not None:
        filters.append(IamAuditLog.id > after_id)

    rows = (
        await db.execute(
            select(IamAuditLog)
            .where(*filters)
            .order_by(IamAuditLog.created_at.desc(), IamAuditLog.id.desc())
            .limit(limit)
        )
    ).scalars().all()

    items = [serialize_audit_log(r) for r in rows]
    latest_id = max((r["id"] for r in items), default=after_id or 0)
    return {
        "events": items,
        "latest_id": latest_id,
        "count": len(items),
    }


@router.get("/logs/{event_id}")
async def get_audit_event_investigation(
    event_id: int,
    current_user: User = Depends(require_any_permission("audit_logs.view", "audit_logs.export")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    detail = await investigate_audit_event(db, current_user.company_id, event_id)
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Audit log event not found for your company.",
        )
    return detail


# ---------------------------------------------------------------------------
# Security Monitoring & Triage
# ---------------------------------------------------------------------------
@router.get("/security/alerts")
async def list_security_alerts(
    status_filter: Optional[str] = Query(None, alias="status"),
    severity: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=200),
    current_user: User = Depends(require_any_permission("audit_logs.view", "audit_logs.export")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    conds: list[Any] = [SecurityAlert.company_id == current_user.company_id]
    if status_filter:
        conds.append(SecurityAlert.status == status_filter.strip().upper())
    if severity:
        conds.append(SecurityAlert.severity == severity.strip().upper())

    alerts = (
        await db.execute(
            select(SecurityAlert)
            .where(*conds)
            .order_by(SecurityAlert.last_seen_at.desc(), SecurityAlert.id.desc())
            .limit(limit)
        )
    ).scalars().all()
    return {
        "alerts": [_serialize_alert(a) for a in alerts],
        "total": len(alerts),
    }


@router.patch("/security/alerts/{alert_id}")
async def update_security_alert_status(
    alert_id: int,
    payload: SecurityAlertUpdateRequest,
    current_user: User = Depends(require_any_permission("users.manage_status", "company_settings.update")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    new_status = payload.status.strip().upper()
    if new_status not in ALERT_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid alert status '{payload.status}'. Must be one of: {', '.join(ALERT_STATUSES)}",
        )

    alert = (
        await db.execute(
            select(SecurityAlert).where(
                SecurityAlert.id == alert_id,
                SecurityAlert.company_id == current_user.company_id,
            )
        )
    ).scalar_one_or_none()
    if alert is None:
        raise HTTPException(status_code=404, detail="Security alert not found.")

    prev_status = alert.status
    alert.status = new_status
    alert.resolution_notes = payload.resolution_notes
    alert.reviewed_by = current_user.id
    alert.reviewed_at = datetime.now(timezone.utc)

    await record_audit_event(
        db,
        company_id=current_user.company_id,
        actor_user=current_user,
        action="SECURITY_ALERT_STATUS_UPDATED",
        category="AUTH_SECURITY",
        resource_type="SECURITY_ALERT",
        resource_id=str(alert.id),
        resource_name=alert.title,
        previous_value={"status": prev_status},
        new_value={"status": new_status, "resolution_notes": payload.resolution_notes},
    )
    await db.commit()
    await db.refresh(alert)
    return {"alert": _serialize_alert(alert)}


# ---------------------------------------------------------------------------
# Hash Chain Integrity & Retention Policy
# ---------------------------------------------------------------------------
@router.get("/integrity")
async def check_audit_chain_integrity(
    limit: int = Query(1000, ge=1, le=5000),
    current_user: User = Depends(require_any_permission("audit_logs.view", "audit_logs.export")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    report = await verify_chain_integrity(db, current_user.company_id, limit=limit)

    policy = (
        await db.execute(
            select(AuditRetentionPolicy).where(AuditRetentionPolicy.company_id == current_user.company_id)
        )
    ).scalar_one_or_none()
    now = datetime.now(timezone.utc)
    if policy is None:
        policy = AuditRetentionPolicy(
            company_id=current_user.company_id,
            last_integrity_check_at=now,
            last_integrity_status=report["status"],
            updated_by=current_user.id,
        )
        db.add(policy)
    else:
        policy.last_integrity_check_at = now
        policy.last_integrity_status = report["status"]

    await record_audit_event(
        db,
        company_id=current_user.company_id,
        actor_user=current_user,
        action="AUDIT_INTEGRITY_VERIFIED",
        category="AUTH_SECURITY",
        resource_type="AUDIT_CHAIN",
        resource_id=str(current_user.company_id),
        new_value={
            "status": report["status"],
            "checked_count": report["checked_count"],
            "broken_count": len(report["broken_links"]),
        },
        emit_ws=False,
    )
    await db.commit()
    return report


@router.get("/policy")
async def get_audit_retention_policy(
    current_user: User = Depends(require_any_permission("audit_logs.view", "audit_logs.export")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    policy = (
        await db.execute(
            select(AuditRetentionPolicy).where(AuditRetentionPolicy.company_id == current_user.company_id)
        )
    ).scalar_one_or_none()
    return {"policy": _serialize_policy(current_user.company_id, policy)}


@router.put("/policy")
async def update_audit_retention_policy(
    payload: AuditPolicyUpdateRequest,
    current_user: User = Depends(require_permission("company_settings.update")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if payload.archive_retention_days < payload.hot_retention_days:
        raise HTTPException(
            status_code=422,
            detail="Archive retention days must be greater than or equal to hot retention days.",
        )

    policy = (
        await db.execute(
            select(AuditRetentionPolicy).where(AuditRetentionPolicy.company_id == current_user.company_id)
        )
    ).scalar_one_or_none()
    prev_val = _serialize_policy(current_user.company_id, policy) if policy else None

    if policy is None:
        policy = AuditRetentionPolicy(company_id=current_user.company_id)
        db.add(policy)

    policy.hot_retention_days = payload.hot_retention_days
    policy.archive_retention_days = payload.archive_retention_days
    policy.auto_archive_enabled = payload.auto_archive_enabled
    policy.brute_force_threshold = payload.brute_force_threshold
    policy.forbidden_burst_threshold = payload.forbidden_burst_threshold
    policy.window_minutes = payload.window_minutes
    policy.updated_by = current_user.id

    await record_audit_event(
        db,
        company_id=current_user.company_id,
        actor_user=current_user,
        action="AUDIT_POLICY_UPDATED",
        category="COMPANY_SETTINGS",
        resource_type="AUDIT_POLICY",
        resource_id=str(current_user.company_id),
        previous_value=prev_val,
        new_value=payload.model_dump(),
    )
    await db.commit()
    await db.refresh(policy)
    return {"policy": _serialize_policy(current_user.company_id, policy)}


# ---------------------------------------------------------------------------
# Audited Server-Side Exports (CSV & PDF)
# ---------------------------------------------------------------------------
@router.get("/export/csv")
async def export_audit_csv(
    search: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    action: Optional[str] = Query(None),
    actor_user_id: Optional[int] = Query(None),
    actor_identity_type: Optional[str] = Query(None),
    source_app: Optional[str] = Query(None),
    resource_type: Optional[str] = Query(None),
    result: Optional[str] = Query(None),
    date_preset: Optional[str] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    tz_offset_minutes: int = Query(330, ge=-720, le=840),
    current_user: User = Depends(require_permission("audit_logs.export")),
    db: AsyncSession = Depends(get_db),
) -> Response:
    filters = build_audit_filters(
        current_user.company_id,
        search=search,
        category=category,
        action=action,
        actor_user_id=actor_user_id,
        actor_identity_type=actor_identity_type,
        source_app=source_app,
        resource_type=resource_type,
        result=result,
        date_preset=date_preset,
        date_from=date_from,
        date_to=date_to,
    )
    rows = (
        await db.execute(
            select(IamAuditLog)
            .where(*filters)
            .order_by(IamAuditLog.created_at.desc(), IamAuditLog.id.desc())
            .limit(5000)
        )
    ).scalars().all()
    serialized = [serialize_audit_log(r) for r in rows]

    await record_audit_event(
        db,
        company_id=current_user.company_id,
        actor_user=current_user,
        action="AUDIT_LOGS_EXPORTED",
        category="COMPANY_SETTINGS",
        resource_type="AUDIT_EXPORT",
        resource_name="CSV Audit Export",
        new_value={
            "format": "CSV",
            "row_count": len(serialized),
            "filters": {k: v for k, v in {
                "search": search,
                "category": category,
                "source_app": source_app,
                "resource_type": resource_type,
                "result": result,
                "date_preset": date_preset,
                "date_from": date_from,
                "date_to": date_to,
            }.items() if v},
        },
        emit_ws=False,
    )
    await db.commit()

    csv_bytes = generate_audit_csv_bytes(serialized, tz_offset_minutes=tz_offset_minutes)
    today_tag = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="vahan_audit_logs_{today_tag}.csv"',
            "X-Total-Count": str(len(serialized)),
        },
    )


@router.get("/export/pdf")
async def export_audit_pdf(
    search: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    action: Optional[str] = Query(None),
    actor_user_id: Optional[int] = Query(None),
    actor_identity_type: Optional[str] = Query(None),
    source_app: Optional[str] = Query(None),
    resource_type: Optional[str] = Query(None),
    result: Optional[str] = Query(None),
    date_preset: Optional[str] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    tz_offset_minutes: int = Query(330, ge=-720, le=840),
    current_user: User = Depends(require_permission("audit_logs.export")),
    db: AsyncSession = Depends(get_db),
) -> Response:
    applied_filters = {
        k: v
        for k, v in {
            "search": search,
            "category": category,
            "action": action,
            "actor_identity_type": actor_identity_type,
            "source_app": source_app,
            "resource_type": resource_type,
            "result": result,
            "date_preset": date_preset,
            "date_from": date_from,
            "date_to": date_to,
        }.items()
        if v
    }
    filters = build_audit_filters(
        current_user.company_id,
        search=search,
        category=category,
        action=action,
        actor_user_id=actor_user_id,
        actor_identity_type=actor_identity_type,
        source_app=source_app,
        resource_type=resource_type,
        result=result,
        date_preset=date_preset,
        date_from=date_from,
        date_to=date_to,
    )
    rows = (
        await db.execute(
            select(IamAuditLog)
            .where(*filters)
            .order_by(IamAuditLog.created_at.desc(), IamAuditLog.id.desc())
            .limit(500)
        )
    ).scalars().all()
    serialized = [serialize_audit_log(r) for r in rows]

    company_name = getattr(getattr(current_user, "company", None), "company_name", None) or f"Company #{current_user.company_id}"
    exported_by = current_user.full_name or current_user.email or current_user.mobile_number or f"User #{current_user.id}"

    await record_audit_event(
        db,
        company_id=current_user.company_id,
        actor_user=current_user,
        action="AUDIT_LOGS_EXPORTED",
        category="COMPANY_SETTINGS",
        resource_type="AUDIT_EXPORT",
        resource_name="PDF Audit Compliance Report",
        new_value={
            "format": "PDF",
            "row_count": len(serialized),
            "filters": applied_filters,
        },
        emit_ws=False,
    )
    await db.commit()

    pdf_bytes = generate_audit_pdf_bytes(
        serialized,
        company_name=company_name,
        exported_by=exported_by,
        applied_filters=applied_filters,
        tz_offset_minutes=tz_offset_minutes,
    )
    today_tag = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="vahan_audit_report_{today_tag}.pdf"',
            "X-Total-Count": str(len(serialized)),
        },
    )
