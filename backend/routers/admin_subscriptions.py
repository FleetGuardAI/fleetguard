"""
FleetGuard — Super Admin Subscription Plans, Plan Requests, Company Provisioning & Integration Router
"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import get_db
from models.admin_domain import AdminAuditLog, AdminRole, AdminUser
from models.company import Company, CompanyStatus
from models.iam_domain import TenantRole, UserInvitation
from models.subscription_domain import (
    CompanySubscription,
    GoogleSheetSyncStatus,
    SubscriptionHistory,
    SubscriptionPlan,
    SubscriptionRequest,
    SubscriptionRequestStatus,
    SubscriptionStatus,
)
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from schemas.subscription import (
    AdminProvisionCompanyRequest,
    AdminProvisionCompanyResponse,
    AdminUpdateCompanySubscriptionRequest,
    SubscriptionRequestOut,
    SubscriptionRequestStatusUpdate,
)
from services.admin_auth_service import require_admin_permission
from services.google_sheets_service import (
    SHEET_HEADERS,
    is_google_sheets_configured,
    sync_subscription_request_to_sheet,
)
from services.iam_service import hash_token
from services.subscription_catalog import (
    FEATURE_CATALOG,
    ensure_default_plans_seeded,
    serialize_plan,
)
from services.subscription_service import (
    get_company_subscription_context,
    provision_company_by_admin,
    serialize_subscription_request,
    update_company_subscription_by_admin,
)

router = APIRouter(prefix="/api/v1/admin", tags=["Admin Subscriptions & Provisioning"])


@router.get("/subscription-plans")
async def list_admin_subscription_plans(
    admin: AdminUser = Depends(require_admin_permission("subscriptions.manage")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    await ensure_default_plans_seeded(db)
    await db.commit()

    plans = (
        await db.execute(
            select(SubscriptionPlan).order_by(
                SubscriptionPlan.display_order.asc(), SubscriptionPlan.id.asc()
            )
        )
    ).scalars().all()

    sub_counts_rows = (
        await db.execute(
            select(
                CompanySubscription.plan_id,
                func.count(CompanySubscription.id),
            ).group_by(CompanySubscription.plan_id)
        )
    ).all()
    count_by_plan = {int(pid): int(cnt) for pid, cnt in sub_counts_rows}

    return {
        "plans": [
            {**serialize_plan(p), "company_count": count_by_plan.get(p.id, 0)}
            for p in plans
        ],
        "feature_catalog": FEATURE_CATALOG,
    }


@router.get("/plan-requests")
async def list_plan_requests(
    q: Optional[str] = Query(None, max_length=120),
    plan_code: Optional[str] = Query(None, max_length=40),
    request_status: Optional[str] = Query(None, alias="status", max_length=40),
    sort_by: str = Query("created_at", pattern="^(created_at|estimated_monthly_amount|requested_vehicle_quantity|company_name)$"),
    sort_dir: str = Query("desc", pattern="^(asc|desc)$"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    admin: AdminUser = Depends(require_admin_permission("subscriptions.manage")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    await ensure_default_plans_seeded(db)
    await db.commit()

    stmt = select(SubscriptionRequest)
    if q and q.strip():
        like_q = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                SubscriptionRequest.request_id.ilike(like_q),
                SubscriptionRequest.company_name.ilike(like_q),
                SubscriptionRequest.contact_person_name.ilike(like_q),
                SubscriptionRequest.email.ilike(like_q),
                SubscriptionRequest.phone_number.ilike(like_q),
                SubscriptionRequest.city.ilike(like_q),
            )
        )
    if plan_code and plan_code.strip():
        stmt = stmt.where(SubscriptionRequest.plan_code == plan_code.strip().upper())
    if request_status and request_status.strip():
        stmt = stmt.where(SubscriptionRequest.request_status == request_status.strip().upper())

    sort_col_map = {
        "created_at": SubscriptionRequest.created_at,
        "estimated_monthly_amount": SubscriptionRequest.estimated_monthly_amount,
        "requested_vehicle_quantity": SubscriptionRequest.requested_vehicle_quantity,
        "company_name": SubscriptionRequest.company_name,
    }
    col = sort_col_map.get(sort_by, SubscriptionRequest.created_at)
    stmt = stmt.order_by(col.asc() if sort_dir == "asc" else col.desc())

    total = int(
        (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar() or 0
    )
    rows = (await db.execute(stmt.offset(offset).limit(limit))).scalars().all()

    return {
        "total": total,
        "items": [serialize_subscription_request(r) for r in rows],
    }


@router.get("/plan-requests/{request_id}", response_model=SubscriptionRequestOut)
async def get_plan_request_detail(
    request_id: str,
    admin: AdminUser = Depends(require_admin_permission("subscriptions.manage")),
    db: AsyncSession = Depends(get_db),
) -> SubscriptionRequestOut:
    req_row = (
        await db.execute(
            select(SubscriptionRequest).where(SubscriptionRequest.request_id == request_id.strip())
        )
    ).scalar_one_or_none()
    if not req_row:
        raise HTTPException(status_code=404, detail="Subscription request not found.")
    return SubscriptionRequestOut(**serialize_subscription_request(req_row))


@router.patch("/plan-requests/{request_id}", response_model=SubscriptionRequestOut)
async def update_plan_request_status(
    request_id: str,
    payload: SubscriptionRequestStatusUpdate,
    admin: AdminUser = Depends(require_admin_permission("subscriptions.manage")),
    db: AsyncSession = Depends(get_db),
) -> SubscriptionRequestOut:
    req_row = (
        await db.execute(
            select(SubscriptionRequest).where(SubscriptionRequest.request_id == request_id.strip())
        )
    ).scalar_one_or_none()
    if not req_row:
        raise HTTPException(status_code=404, detail="Subscription request not found.")

    if (
        req_row.created_company_id is not None
        and payload.request_status != SubscriptionRequestStatus.PROVISIONED.value
    ):
        raise HTTPException(
            status_code=400,
            detail="A provisioned request cannot be reverted to a pre-provisioning status.",
        )

    old_status = req_row.request_status
    req_row.request_status = payload.request_status
    if payload.admin_notes is not None:
        req_row.admin_notes = payload.admin_notes.strip() or None
    req_row.processed_by_admin_id = admin.id
    req_row.processed_at = datetime.now(timezone.utc)

    db.add(
        AdminAuditLog(
            admin_id=admin.id,
            action="PLAN_REQUEST_STATUS_UPDATED",
            resource_type="SUBSCRIPTION_REQUEST",
            resource_id=req_row.request_id,
            old_value=old_status,
            new_value=req_row.request_status,
            reason=payload.admin_notes,
        )
    )
    await db.commit()
    await db.refresh(req_row)

    await sync_subscription_request_to_sheet(req_row)
    await db.commit()
    await db.refresh(req_row)
    return SubscriptionRequestOut(**serialize_subscription_request(req_row))


@router.post("/plan-requests/{request_id}/sync-sheet", response_model=SubscriptionRequestOut)
async def retry_plan_request_sheet_sync(
    request_id: str,
    admin: AdminUser = Depends(require_admin_permission("subscriptions.manage")),
    db: AsyncSession = Depends(get_db),
) -> SubscriptionRequestOut:
    req_row = (
        await db.execute(
            select(SubscriptionRequest).where(SubscriptionRequest.request_id == request_id.strip())
        )
    ).scalar_one_or_none()
    if not req_row:
        raise HTTPException(status_code=404, detail="Subscription request not found.")

    await sync_subscription_request_to_sheet(req_row)
    await db.commit()
    await db.refresh(req_row)
    return SubscriptionRequestOut(**serialize_subscription_request(req_row))


@router.get("/companies")
async def list_admin_companies(
    q: Optional[str] = Query(None, max_length=120),
    plan_code: Optional[str] = Query(None, max_length=40),
    subscription_status: Optional[str] = Query(None, max_length=40),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    admin: AdminUser = Depends(require_admin_permission("subscriptions.manage")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    plans = await ensure_default_plans_seeded(db)
    await db.commit()

    stmt = select(Company).order_by(Company.id.desc())
    if q and q.strip():
        like_q = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Company.company_name.ilike(like_q),
                Company.owner_name.ilike(like_q),
                Company.email.ilike(like_q),
                Company.mobile_number.ilike(like_q),
                Company.city.ilike(like_q),
            )
        )

    companies = (await db.execute(stmt)).scalars().all()
    if not companies:
        return {"total": 0, "items": []}

    company_ids = [c.id for c in companies]
    subs = (
        await db.execute(
            select(CompanySubscription).where(CompanySubscription.company_id.in_(company_ids))
        )
    ).scalars().all()
    sub_by_cid = {s.company_id: s for s in subs}

    active_rows = (
        await db.execute(
            select(Vehicle.company_id, func.count(Vehicle.id))
            .where(
                Vehicle.company_id.in_(company_ids),
                Vehicle.status == VehicleStatus.ACTIVE,
            )
            .group_by(Vehicle.company_id)
        )
    ).all()
    active_by_cid = {int(cid): int(cnt) for cid, cnt in active_rows}

    total_rows = (
        await db.execute(
            select(Vehicle.company_id, func.count(Vehicle.id))
            .where(Vehicle.company_id.in_(company_ids))
            .group_by(Vehicle.company_id)
        )
    ).all()
    total_by_cid = {int(cid): int(cnt) for cid, cnt in total_rows}

    admin_rows = (
        await db.execute(
            select(User)
            .where(
                User.company_id.in_(company_ids),
                User.role.in_([UserRole.COMPANY_ADMIN, UserRole.ADMIN]),
            )
            .order_by(User.id.asc())
        )
    ).scalars().all()
    primary_user_by_cid: dict[int, User] = {}
    for u in admin_rows:
        primary_user_by_cid.setdefault(u.company_id, u)

    legacy_plan = plans["LEGACY"]
    plan_by_id = {p.id: p for p in plans.values()}
    now_utc = datetime.now(timezone.utc)

    items: list[dict[str, Any]] = []
    for c in companies:
        sub = sub_by_cid.get(c.id)
        plan = plan_by_id.get(sub.plan_id) if sub else legacy_plan
        p_code = plan.plan_code if plan else "LEGACY"
        p_name = plan.name if plan else "Legacy Enterprise"
        v_limit = int(sub.vehicle_limit) if sub else 100
        active_v = active_by_cid.get(c.id, 0)
        total_v = total_by_cid.get(c.id, 0)

        if sub is None:
            eff_status = (
                SubscriptionStatus.SUSPENDED.value
                if c.status == CompanyStatus.SUSPENDED
                else SubscriptionStatus.ACTIVE.value
            )
        else:
            raw_status = (sub.subscription_status or SubscriptionStatus.ACTIVE.value).upper()
            exp = sub.expiry_date
            if exp is not None and exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if c.status == CompanyStatus.SUSPENDED or raw_status == SubscriptionStatus.SUSPENDED.value:
                eff_status = SubscriptionStatus.SUSPENDED.value
            elif raw_status == SubscriptionStatus.EXPIRED.value or (exp is not None and exp < now_utc):
                eff_status = SubscriptionStatus.EXPIRED.value
            else:
                eff_status = raw_status

        if plan_code and p_code != plan_code.strip().upper():
            continue
        if subscription_status and eff_status != subscription_status.strip().upper():
            continue

        monthly_amt = (
            float((Decimal(plan.price_per_vehicle or 0) * Decimal(v_limit)).quantize(Decimal("0.01")))
            if sub
            else 0.0
        )
        owner_u = primary_user_by_cid.get(c.id)

        items.append(
            {
                "company_id": c.id,
                "company_name": c.company_name,
                "owner_name": c.owner_name,
                "email": c.email,
                "mobile_number": c.mobile_number,
                "city": c.city,
                "state": c.state,
                "country": c.country,
                "company_status": c.status.value if hasattr(c.status, "value") else str(c.status),
                "plan_code": p_code,
                "plan_name": p_name,
                "price_per_vehicle": float(plan.price_per_vehicle) if plan else 0.0,
                "vehicle_limit": v_limit,
                "active_vehicles": active_v,
                "total_vehicles": total_v,
                "is_over_limit": active_v > v_limit,
                "monthly_amount": monthly_amt,
                "subscription_status": eff_status,
                "start_date": sub.start_date if sub else c.created_at,
                "expiry_date": sub.expiry_date if sub else None,
                "admin_user_id": owner_u.id if owner_u else None,
                "admin_account_status": owner_u.account_status if owner_u else None,
                "created_at": c.created_at,
            }
        )

    total_filtered = len(items)
    sliced = items[offset : offset + limit]
    return {"total": total_filtered, "items": sliced}


@router.get("/companies/{company_id}")
async def get_admin_company_detail(
    company_id: int,
    admin: AdminUser = Depends(require_admin_permission("subscriptions.manage")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    company = await db.get(Company, company_id)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found.")

    ctx = await get_company_subscription_context(db, company_id)
    sub_row = (
        await db.execute(
            select(CompanySubscription).where(CompanySubscription.company_id == company_id)
        )
    ).scalar_one_or_none()
    await db.commit()

    history_rows = (
        await db.execute(
            select(SubscriptionHistory)
            .where(SubscriptionHistory.company_id == company_id)
            .order_by(SubscriptionHistory.created_at.desc())
            .limit(50)
        )
    ).scalars().all()

    company_users = (
        await db.execute(
            select(User)
            .where(User.company_id == company_id)
            .order_by(User.id.asc())
            .limit(100)
        )
    ).scalars().all()

    return {
        "company": {
            "id": company.id,
            "company_name": company.company_name,
            "owner_name": company.owner_name,
            "email": company.email,
            "mobile_number": company.mobile_number,
            "business_address": company.business_address,
            "city": company.city,
            "state": company.state,
            "country": company.country,
            "status": company.status.value if hasattr(company.status, "value") else str(company.status),
            "created_at": company.created_at,
        },
        "subscription": {
            **ctx,
            "admin_notes": sub_row.admin_notes if sub_row else None,
        },
        "history": [
            {
                "id": h.id,
                "previous_plan_code": h.previous_plan_code,
                "new_plan_code": h.new_plan_code,
                "previous_vehicle_limit": h.previous_vehicle_limit,
                "new_vehicle_limit": h.new_vehicle_limit,
                "previous_status": h.previous_status,
                "new_status": h.new_status,
                "monthly_amount": float(h.monthly_amount),
                "change_reason": h.change_reason,
                "changed_by_admin_id": h.changed_by_admin_id,
                "created_at": h.created_at,
            }
            for h in history_rows
        ],
        "users": [
            {
                "id": u.id,
                "full_name": u.full_name,
                "email": u.email,
                "mobile_number": u.mobile_number,
                "role": u.role.value if hasattr(u.role, "value") else str(u.role),
                "account_status": u.account_status,
                "is_active": u.is_active,
                "last_login": u.last_login,
                "created_at": u.created_at,
            }
            for u in company_users
        ],
    }


@router.post("/companies", response_model=AdminProvisionCompanyResponse, status_code=status.HTTP_201_CREATED)
async def create_company_by_super_admin(
    payload: AdminProvisionCompanyRequest,
    admin: AdminUser = Depends(require_admin_permission("subscriptions.manage")),
    db: AsyncSession = Depends(get_db),
) -> AdminProvisionCompanyResponse:
    result = await provision_company_by_admin(db, payload=payload, admin_id=admin.id)
    return AdminProvisionCompanyResponse(**result)


@router.patch("/companies/{company_id}/subscription")
async def update_admin_company_subscription(
    company_id: int,
    payload: AdminUpdateCompanySubscriptionRequest,
    admin: AdminUser = Depends(require_admin_permission("subscriptions.manage")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await update_company_subscription_by_admin(
        db,
        company_id=company_id,
        payload=payload,
        admin_id=admin.id,
    )


@router.post("/companies/{company_id}/regenerate-onboarding-link")
async def regenerate_company_onboarding_link(
    company_id: int,
    admin: AdminUser = Depends(require_admin_permission("subscriptions.manage")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    company = await db.get(Company, company_id)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found.")

    owner_user = (
        await db.execute(
            select(User)
            .where(
                User.company_id == company_id,
                User.role.in_([UserRole.COMPANY_ADMIN, UserRole.ADMIN]),
            )
            .order_by(User.id.asc())
        )
    ).scalars().first()
    if not owner_user:
        raise HTTPException(status_code=404, detail="Company administrator user not found.")

    # Revoke prior unaccepted invitations for this email/company so only latest token works
    prior_invs = (
        await db.execute(
            select(UserInvitation).where(
                UserInvitation.company_id == company_id,
                UserInvitation.status == "PENDING",
                or_(
                    UserInvitation.created_user_id == owner_user.id,
                    UserInvitation.email == (owner_user.email or "").lower(),
                ),
            )
        )
    ).scalars().all()
    for prev in prior_invs:
        prev.status = "REVOKED"

    owner_role = (
        await db.execute(
            select(TenantRole).where(
                TenantRole.company_id == company_id,
                TenantRole.code == "COMPANY_OWNER",
            )
        )
    ).scalar_one_or_none()

    raw_token = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + timedelta(days=7)
    new_inv = UserInvitation(
        company_id=company_id,
        full_name=owner_user.full_name or company.owner_name,
        email=(owner_user.email or company.email or "").lower(),
        phone_number=owner_user.mobile_number,
        department_id=owner_user.department_id or (owner_role.department_id if owner_role else None),
        role_id=owner_user.primary_role_id or (owner_role.id if owner_role else None),
        allowed_platforms=list(owner_user.allowed_platforms or ["OWNER_WEB", "OWNER_APP"]),
        token_hash=hash_token(raw_token),
        status="PENDING",
        expires_at=expires_at,
        invited_by=None,
        created_user_id=owner_user.id,
    )
    db.add(new_inv)
    db.add(
        AdminAuditLog(
            admin_id=admin.id,
            action="COMPANY_ONBOARDING_LINK_REGENERATED",
            resource_type="COMPANY",
            resource_id=str(company_id),
            new_value=f"user_id={owner_user.id}",
        )
    )
    await db.commit()

    base_url = (settings.FRONTEND_APP_URL or "").rstrip("/")
    onboarding_url = f"{base_url}/accept-invite?token={raw_token}" if base_url else f"/accept-invite?token={raw_token}"
    return {
        "company_id": company_id,
        "admin_user_id": owner_user.id,
        "admin_email": owner_user.email,
        "onboarding_url": onboarding_url,
        "onboarding_expires_at": expires_at,
    }


@router.get("/system-settings/integrations")
async def get_admin_integration_settings(
    admin: AdminUser = Depends(require_admin_permission("subscriptions.manage")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    raw_sid = (settings.GOOGLE_SHEETS_SPREADSHEET_ID or "").strip()
    masked_sid = f"{raw_sid[:6]}...{raw_sid[-4:]}" if len(raw_sid) > 12 else (raw_sid or None)

    sync_rows = (
        await db.execute(
            select(
                SubscriptionRequest.google_sheet_sync_status,
                func.count(SubscriptionRequest.id),
            ).group_by(SubscriptionRequest.google_sheet_sync_status)
        )
    ).all()
    sync_counts = {str(st): int(cnt) for st, cnt in sync_rows}

    return {
        "allow_public_company_registration": bool(settings.ALLOW_PUBLIC_COMPANY_REGISTRATION),
        "frontend_app_url": settings.FRONTEND_APP_URL,
        "google_sheets": {
            "enabled": bool(settings.GOOGLE_SHEETS_ENABLED),
            "configured": is_google_sheets_configured(),
            "spreadsheet_id_masked": masked_sid,
            "worksheet_name": settings.GOOGLE_SHEETS_WORKSHEET_NAME,
            "has_service_account_json": bool((settings.GOOGLE_SHEETS_SERVICE_ACCOUNT_JSON or "").strip()),
            "has_service_account_file": bool((settings.GOOGLE_SHEETS_SERVICE_ACCOUNT_FILE or "").strip()),
            "columns": SHEET_HEADERS,
            "sync_counts": {
                "SYNCED": sync_counts.get(GoogleSheetSyncStatus.SYNCED.value, 0),
                "FAILED": sync_counts.get(GoogleSheetSyncStatus.FAILED.value, 0),
                "PENDING": sync_counts.get(GoogleSheetSyncStatus.PENDING.value, 0),
                "DISABLED": sync_counts.get(GoogleSheetSyncStatus.DISABLED.value, 0),
            },
        },
    }


@router.get("/users")
async def list_admin_portal_and_company_users(
    admin: AdminUser = Depends(require_admin_permission("subscriptions.manage")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    admin_rows = (
        await db.execute(
            select(AdminUser, AdminRole)
            .join(AdminRole, AdminUser.role_id == AdminRole.id)
            .order_by(AdminUser.id.asc())
        )
    ).all()

    company_admins = (
        await db.execute(
            select(User, Company.company_name)
            .join(Company, User.company_id == Company.id)
            .where(User.role.in_([UserRole.COMPANY_ADMIN, UserRole.ADMIN]))
            .order_by(User.id.desc())
            .limit(200)
        )
    ).all()

    return {
        "admin_users": [
            {
                "id": a.id,
                "email": a.email,
                "full_name": a.full_name,
                "role": getattr(r.name, "value", str(r.name)),
                "is_active": a.is_active,
                "last_login": a.last_login,
                "created_at": a.created_at,
            }
            for a, r in admin_rows
        ],
        "company_admins": [
            {
                "id": u.id,
                "company_id": u.company_id,
                "company_name": cname,
                "full_name": u.full_name,
                "email": u.email,
                "mobile_number": u.mobile_number,
                "role": u.role.value if hasattr(u.role, "value") else str(u.role),
                "account_status": u.account_status,
                "is_active": u.is_active,
                "last_login": u.last_login,
            }
            for u, cname in company_admins
        ],
    }
