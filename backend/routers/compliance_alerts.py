"""
FleetGuard — Vehicle Compliance Alerts & One-Tap Renewal Router

Exposes tenant-scoped (`org_id`) endpoints for:
- `POST /api/v1/vehicles/{vehicle_id}/compliance/renew`
- `POST /api/v1/compliance-alerts/{alert_id}/snooze`
- `GET /api/v1/compliance-alerts`
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database import bind_session_tenant, get_db
from models.compliance_alert import ComplianceAlert
from models.user import User, UserRole
from models.vehicle_domain import Vehicle
from services.auth_service import get_current_user, require_permission
from services.compliance_alert_service import (
    ComplianceAlertService,
    normalize_doc_type,
)
from services.owner_today_service import invalidate_today_feed_cache

router = APIRouter(prefix="/api/v1", tags=["Compliance Alerts"])


def _ensure_org_non_driver(user: User) -> int:
    if user.role == UserRole.DRIVER or getattr(user, "user_type", None) == "DRIVER":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Drivers cannot manage fleet compliance alerts.",
        )
    if not user.company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not associated with a company.",
        )
    return int(user.company_id)


class ComplianceRenewRequest(BaseModel):
    doc_type: str = Field(..., description="INSURANCE | FITNESS | PUC | PERMIT")
    new_expiry_date: date = Field(..., description="New expiry date in YYYY-MM-DD format")
    staged_upload_id: Optional[str] = Field(
        default=None,
        description="Optional staged_uploads UUID to link permanently",
    )

    @field_validator("doc_type")
    @classmethod
    def _validate_doc_type(cls, v: str) -> str:
        return normalize_doc_type(v)


class ComplianceSnoozeRequest(BaseModel):
    days: int = Field(default=3, ge=1, le=30)


@router.get("/compliance-alerts")
async def list_compliance_alerts(
    include_resolved: bool = Query(False),
    current_user: User = Depends(require_permission("dashboard.view")),
    db: AsyncSession = Depends(get_db),
) -> List[Dict[str, Any]]:
    org_id = _ensure_org_non_driver(current_user)
    await bind_session_tenant(db, org_id)

    stmt = (
        select(ComplianceAlert, Vehicle.registration_number)
        .join(Vehicle, Vehicle.id == ComplianceAlert.vehicle_id)
        .where(ComplianceAlert.org_id == org_id)
    )
    if not include_resolved:
        stmt = stmt.where(ComplianceAlert.status != "RESOLVED")
    stmt = stmt.order_by(ComplianceAlert.days_remaining.asc(), ComplianceAlert.created_at.desc())

    rows = (await db.execute(stmt)).all()
    return [
        {
            "id": str(alert.id),
            "vehicle_id": alert.vehicle_id,
            "registration_number": reg,
            "doc_type": alert.doc_type,
            "expiry_date": alert.expiry_date.isoformat(),
            "status": alert.status,
            "severity": alert.severity,
            "days_remaining": alert.days_remaining,
            "message": alert.message,
            "snoozed_until": alert.snoozed_until.isoformat() if alert.snoozed_until else None,
            "resolved_at": alert.resolved_at.isoformat() if alert.resolved_at else None,
        }
        for alert, reg in rows
    ]


@router.post("/vehicles/{vehicle_id}/compliance/renew")
async def renew_vehicle_compliance(
    vehicle_id: int,
    payload: ComplianceRenewRequest,
    current_user: User = Depends(require_permission("vehicles.update")),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    org_id = _ensure_org_non_driver(current_user)
    result = await ComplianceAlertService(db).renew_vehicle_compliance(
        vehicle_id=vehicle_id,
        org_id=org_id,
        user_id=current_user.id,
        doc_type=payload.doc_type,
        new_expiry_date=payload.new_expiry_date,
        staged_upload_id=payload.staged_upload_id,
    )
    await invalidate_today_feed_cache(org_id)
    return result


@router.post("/compliance-alerts/{alert_id}/snooze")
async def snooze_compliance_alert(
    alert_id: str,
    payload: Optional[ComplianceSnoozeRequest] = Body(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    org_id = _ensure_org_non_driver(current_user)
    days = payload.days if payload is not None else 3
    result = await ComplianceAlertService(db).snooze_compliance_alert(
        alert_id=alert_id,
        org_id=org_id,
        days=days,
    )
    await invalidate_today_feed_cache(org_id)
    return result
