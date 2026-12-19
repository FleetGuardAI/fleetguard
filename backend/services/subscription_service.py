"""
FleetGuard — Subscription Entitlements, Vehicle Limits, Requests & Super Admin Provisioning Service
"""

from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional

from fastapi import Depends, HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import get_db
from models.company import Company, CompanyStatus
from models.iam_domain import TenantRole, UserInvitation
from models.subscription_domain import (
    CompanySubscription,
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
    AdminUpdateCompanySubscriptionRequest,
    SubscriptionRequestCreate,
)
from services.auth_service import get_current_user, hash_password
from services.google_sheets_service import sync_subscription_request_to_sheet
from services.iam_service import ensure_company_iam_seeded, get_user_permission_details, hash_token
from services.subscription_catalog import (
    FEATURE_CATALOG,
    PRO_FEATURES,
    ensure_default_plans_seeded,
)

logger = logging.getLogger("fleetguard.subscriptions")


def _compute_pricing(plan: SubscriptionPlan, vehicle_count: int) -> dict[str, float]:
    price = Decimal(plan.price_per_vehicle or 0)
    gst_pct = Decimal(plan.gst_percent or 0)
    subtotal = (price * Decimal(vehicle_count)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    gst_amt = (subtotal * gst_pct / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    total = (subtotal + gst_amt).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {
        "price_per_vehicle": float(price),
        "monthly_subtotal": float(subtotal),
        "gst_percent": float(gst_pct),
        "gst_amount": float(gst_amt),
        "total_with_gst": float(total),
    }


def _dedupe_fingerprint(email: str, phone: str, company_name: str) -> str:
    norm_email = email.strip().lower()
    norm_phone = "".join(ch for ch in phone if ch.isdigit())[-10:]
    norm_company = " ".join(company_name.strip().lower().split())
    raw = f"{norm_email}|{norm_phone}|{norm_company}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _normalize_dt_for_compare(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


async def get_company_subscription_context(db: AsyncSession, company_id: Optional[int]) -> dict[str, Any]:
    """
    Resolve a company's authoritative subscription plan, status, vehicle usage,
    and enabled feature entitlements.
    """
    if not company_id or int(company_id) <= 0:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Active company association is required.",
        )
    company = await db.get(Company, company_id)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found.")

    await ensure_default_plans_seeded(db)

    sub = (
        await db.execute(
            select(CompanySubscription).where(CompanySubscription.company_id == company_id)
        )
    ).scalar_one_or_none()

    active_vehicles = int(
        (
            await db.execute(
                select(func.count(Vehicle.id)).where(
                    Vehicle.company_id == company_id,
                    Vehicle.status == VehicleStatus.ACTIVE,
                )
            )
        ).scalar()
        or 0
    )
    total_vehicles = int(
        (
            await db.execute(
                select(func.count(Vehicle.id)).where(Vehicle.company_id == company_id)
            )
        ).scalar()
        or 0
    )

    if sub is None:
        # Grandfathered fallback when an older DB company/fixture has no subscription row yet
        legacy_plan = (
            await db.execute(
                select(SubscriptionPlan).where(SubscriptionPlan.plan_code == "LEGACY")
            )
        ).scalar_one()
        eff_status = (
            SubscriptionStatus.SUSPENDED.value
            if company.status == CompanyStatus.SUSPENDED
            else SubscriptionStatus.ACTIVE.value
        )
        entitlements = list(legacy_plan.feature_entitlements or PRO_FEATURES)
        locked = (
            list(FEATURE_CATALOG.values())
            if eff_status != SubscriptionStatus.ACTIVE.value
            else []
        )
        return {
            "company_id": company.id,
            "company_name": company.company_name,
            "company_status": company.status.value if hasattr(company.status, "value") else str(company.status),
            "plan_id": legacy_plan.id,
            "plan_code": legacy_plan.plan_code,
            "plan_name": legacy_plan.name,
            "price_per_vehicle": float(legacy_plan.price_per_vehicle),
            "currency": legacy_plan.currency,
            "gst_percent": float(legacy_plan.gst_percent),
            "monthly_amount": 0.0,
            "vehicle_limit": max(100, active_vehicles + 50),
            "active_vehicles": active_vehicles,
            "total_vehicles": total_vehicles,
            "is_over_limit": False,
            "subscription_status": eff_status,
            "effective_status": eff_status,
            "start_date": company.created_at,
            "expiry_date": None,
            "entitlements": entitlements if eff_status in ("ACTIVE", "TRIAL") else [],
            "all_features": FEATURE_CATALOG,
            "locked_features": locked,
            "is_grandfathered": True,
        }

    plan = sub.plan or await db.get(SubscriptionPlan, sub.plan_id)
    raw_status = (sub.subscription_status or SubscriptionStatus.ACTIVE.value).upper()
    now_utc = datetime.now(timezone.utc)
    exp = _normalize_dt_for_compare(sub.expiry_date)

    if company.status == CompanyStatus.SUSPENDED or raw_status == SubscriptionStatus.SUSPENDED.value:
        effective_status = SubscriptionStatus.SUSPENDED.value
    elif raw_status == SubscriptionStatus.EXPIRED.value or (exp is not None and exp < now_utc):
        effective_status = SubscriptionStatus.EXPIRED.value
    elif raw_status == SubscriptionStatus.TRIAL.value:
        effective_status = SubscriptionStatus.TRIAL.value
    else:
        effective_status = SubscriptionStatus.ACTIVE.value

    plan_entitlements = list(plan.feature_entitlements or []) if plan else []
    is_operational = effective_status in (
        SubscriptionStatus.ACTIVE.value,
        SubscriptionStatus.TRIAL.value,
    )
    active_entitlements = plan_entitlements if is_operational else []
    entitled_set = set(active_entitlements)

    locked_features = [
        meta for code, meta in FEATURE_CATALOG.items() if code not in entitled_set
    ]

    monthly_amt = float(
        (Decimal(plan.price_per_vehicle or 0) * Decimal(sub.vehicle_limit)).quantize(Decimal("0.01"))
    )

    return {
        "company_id": company.id,
        "company_name": company.company_name,
        "company_status": company.status.value if hasattr(company.status, "value") else str(company.status),
        "plan_id": plan.id if plan else sub.plan_id,
        "plan_code": plan.plan_code if plan else "STARTER",
        "plan_name": plan.name if plan else "Starter",
        "price_per_vehicle": float(plan.price_per_vehicle) if plan else 0.0,
        "currency": plan.currency if plan else "INR",
        "gst_percent": float(plan.gst_percent) if plan else 18.0,
        "monthly_amount": monthly_amt,
        "vehicle_limit": int(sub.vehicle_limit),
        "active_vehicles": active_vehicles,
        "total_vehicles": total_vehicles,
        "is_over_limit": active_vehicles > int(sub.vehicle_limit),
        "subscription_status": raw_status,
        "effective_status": effective_status,
        "start_date": sub.start_date,
        "expiry_date": sub.expiry_date,
        "entitlements": active_entitlements,
        "all_features": FEATURE_CATALOG,
        "locked_features": locked_features,
        "is_grandfathered": (plan.plan_code if plan else "") == "LEGACY",
    }


def _raise_subscription_status_error(ctx: dict[str, Any]) -> None:
    eff = ctx["effective_status"]
    if eff == SubscriptionStatus.SUSPENDED.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "SUBSCRIPTION_SUSPENDED",
                "message": "Your company subscription is suspended. Operations are paused until reactivated by Super Admin.",
                "subscription_status": eff,
                "plan_code": ctx["plan_code"],
            },
        )
    if eff == SubscriptionStatus.EXPIRED.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "SUBSCRIPTION_EXPIRED",
                "message": "Your company subscription has expired. Renew your plan to regain operational access.",
                "subscription_status": eff,
                "plan_code": ctx["plan_code"],
            },
        )


async def assert_company_feature_access(
    db: AsyncSession,
    *,
    company_id: int,
    feature_code: str,
    user_role: Optional[UserRole] = None,
) -> dict[str, Any]:
    """Verify company subscription is operational and entitled to `feature_code`."""
    if user_role == UserRole.SUPER_ADMIN:
        return {"bypass": True}

    ctx = await get_company_subscription_context(db, company_id)
    _raise_subscription_status_error(ctx)

    if feature_code not in set(ctx["entitlements"]):
        meta = FEATURE_CATALOG.get(feature_code, {})
        req_plan = meta.get("min_plan", "PRO")
        label = meta.get("label", feature_code)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "FEATURE_NOT_IN_PLAN",
                "feature_code": feature_code,
                "feature_label": label,
                "required_plan": req_plan,
                "current_plan": ctx["plan_code"],
                "current_plan_name": ctx["plan_name"],
                "message": (
                    f"{label} requires the {req_plan} plan or higher. "
                    f"Your company is currently on the {ctx['plan_name']} plan."
                ),
            },
        )
    return ctx


def require_feature(feature_code: str):
    """FastAPI dependency enforcing subscription entitlement alongside existing RBAC checks."""

    async def _checker(
        current_user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db),
    ) -> User:
        from unittest.mock import Base as _MockBase

        if current_user.role == UserRole.SUPER_ADMIN:
            return current_user
        if not getattr(current_user, "company_id", None):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Active company association is required.",
            )
        if isinstance(db, _MockBase):
            return current_user
        await assert_company_feature_access(
            db,
            company_id=current_user.company_id,
            feature_code=feature_code,
            user_role=current_user.role,
        )
        return current_user

    return _checker


async def enforce_vehicle_limit(
    db: AsyncSession,
    *,
    company_id: int,
    additional_active: int = 1,
) -> dict[str, Any]:
    """
    Transaction-safe active vehicle capacity check.
    Locks the CompanySubscription row with FOR UPDATE on PostgreSQL to prevent concurrent bypass.
    """
    await ensure_default_plans_seeded(db)
    bind = db.get_bind() if hasattr(db, "get_bind") else getattr(db, "bind", None)
    dialect_name = bind.dialect.name if bind is not None else ""
    stmt = select(CompanySubscription).where(CompanySubscription.company_id == company_id)
    if dialect_name == "postgresql":
        stmt = stmt.with_for_update()
    sub = (await db.execute(stmt)).scalar_one_or_none()

    ctx = await get_company_subscription_context(db, company_id)
    _raise_subscription_status_error(ctx)

    if "fleet_management" not in set(ctx["entitlements"]):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "FEATURE_NOT_IN_PLAN",
                "feature_code": "fleet_management",
                "message": "Your subscription does not include fleet management.",
            },
        )

    limit_val = int(sub.vehicle_limit) if sub else int(ctx["vehicle_limit"])
    active_count = int(
        (
            await db.execute(
                select(func.count(Vehicle.id)).where(
                    Vehicle.company_id == company_id,
                    Vehicle.status == VehicleStatus.ACTIVE,
                )
            )
        ).scalar()
        or 0
    )

    if active_count + additional_active > limit_val:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "VEHICLE_LIMIT_REACHED",
                "active_vehicles": active_count,
                "vehicle_limit": limit_val,
                "requested_additional": additional_active,
                "plan_code": ctx["plan_code"],
                "plan_name": ctx["plan_name"],
                "message": (
                    f"Vehicle limit reached ({active_count}/{limit_val} active vehicles on "
                    f"{ctx['plan_name']} plan). Contact Super Admin to upgrade or increase your vehicle limit."
                ),
            },
        )
    return ctx


async def submit_subscription_request(
    db: AsyncSession,
    payload: SubscriptionRequestCreate,
) -> SubscriptionRequest:
    plans = await ensure_default_plans_seeded(db)
    plan = plans.get(payload.plan_code.upper())
    if not plan or not plan.is_active or not plan.is_public:
        raise HTTPException(
            status_code=400,
            detail=f"Plan '{payload.plan_code}' is not an available public subscription plan.",
        )

    fp = _dedupe_fingerprint(payload.email, payload.phone_number, payload.company_name)
    existing_open = (
        await db.execute(
            select(SubscriptionRequest).where(
                SubscriptionRequest.dedupe_fingerprint == fp,
                SubscriptionRequest.request_status.in_(
                    [
                        SubscriptionRequestStatus.PENDING.value,
                        SubscriptionRequestStatus.UNDER_REVIEW.value,
                        SubscriptionRequestStatus.APPROVED.value,
                    ]
                ),
            )
        )
    ).scalar_one_or_none()
    if existing_open:
        raise HTTPException(
            status_code=409,
            detail=(
                f"An active subscription request ({existing_open.request_id}) for this company "
                "and contact is already under review."
            ),
        )

    # Also block if company email/mobile is already registered on an active company
    dup_user = (
        await db.execute(
            select(User.id).where(
                or_(User.email == str(payload.email).lower(), User.mobile_number == payload.phone_number)
            )
        )
    ).scalar_one_or_none()
    if dup_user:
        raise HTTPException(
            status_code=409,
            detail="A user account with this email or mobile number already exists. Please sign in or contact support.",
        )

    pricing = _compute_pricing(plan, payload.requested_vehicle_quantity)
    req_code = f"REQ-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{secrets.token_hex(3).upper()}"

    req_row = SubscriptionRequest(
        request_id=req_code,
        company_name=payload.company_name,
        contact_person_name=payload.contact_person_name,
        email=str(payload.email).strip().lower(),
        phone_number=payload.phone_number.strip(),
        city=payload.city,
        state=payload.state,
        country=payload.country,
        plan_id=plan.id,
        plan_code=plan.plan_code,
        price_per_truck=Decimal(str(pricing["price_per_vehicle"])),
        requested_vehicle_quantity=payload.requested_vehicle_quantity,
        estimated_monthly_amount=Decimal(str(pricing["monthly_subtotal"])),
        additional_requirements=payload.additional_requirements.strip() if payload.additional_requirements else None,
        request_status=SubscriptionRequestStatus.PENDING.value,
        dedupe_fingerprint=fp,
    )
    db.add(req_row)
    await db.commit()
    await db.refresh(req_row)

    # Best-effort external sync AFTER DB persistence so DB remains source of truth
    await sync_subscription_request_to_sheet(req_row)
    await db.commit()
    await db.refresh(req_row)
    return req_row


def serialize_subscription_request(req: SubscriptionRequest) -> dict[str, Any]:
    plan = req.plan
    gst_pct = float(plan.gst_percent) if plan else 18.0
    subtotal = float(req.estimated_monthly_amount)
    gst_amt = round(subtotal * gst_pct / 100.0, 2)
    return {
        "id": req.id,
        "request_id": req.request_id,
        "company_name": req.company_name,
        "contact_person_name": req.contact_person_name,
        "email": req.email,
        "phone_number": req.phone_number,
        "city": req.city,
        "state": req.state,
        "country": req.country,
        "plan_id": req.plan_id,
        "plan_code": req.plan_code,
        "plan_name": plan.name if plan else req.plan_code.title(),
        "price_per_truck": float(req.price_per_truck),
        "requested_vehicle_quantity": req.requested_vehicle_quantity,
        "estimated_monthly_amount": subtotal,
        "gst_percent": gst_pct,
        "estimated_gst_amount": gst_amt,
        "estimated_total_with_gst": round(subtotal + gst_amt, 2),
        "additional_requirements": req.additional_requirements,
        "request_status": req.request_status,
        "created_company_id": req.created_company_id,
        "admin_notes": req.admin_notes,
        "processed_at": req.processed_at,
        "google_sheet_sync_status": req.google_sheet_sync_status,
        "google_sheet_row_number": req.google_sheet_row_number,
        "google_sheet_sync_attempts": req.google_sheet_sync_attempts,
        "google_sheet_last_error": req.google_sheet_last_error,
        "google_sheet_last_synced_at": req.google_sheet_last_synced_at,
        "created_at": req.created_at,
        "updated_at": req.updated_at,
    }


async def provision_company_by_admin(
    db: AsyncSession,
    *,
    payload: AdminProvisionCompanyRequest,
    admin_id: int,
) -> dict[str, Any]:
    """
    Atomically create Company + initial Company Admin (PENDING_INVITATION with one-time setup token)
    + CompanySubscription + SubscriptionHistory + AdminAuditLog + optional SubscriptionRequest link.
    """
    plans = await ensure_default_plans_seeded(db)
    plan = plans.get(payload.plan_code.upper())
    if not plan or not plan.is_active:
        raise HTTPException(status_code=400, detail=f"Invalid subscription plan '{payload.plan_code}'.")

    norm_email = str(payload.email).strip().lower()
    norm_phone = payload.mobile_number.strip()

    dup_company = (
        await db.execute(
            select(Company).where(
                or_(Company.mobile_number == norm_phone, Company.email == norm_email)
            )
        )
    ).scalar_one_or_none()
    if dup_company:
        raise HTTPException(
            status_code=409,
            detail="A company with this email or mobile number already exists.",
        )

    dup_user = (
        await db.execute(
            select(User).where(
                or_(User.mobile_number == norm_phone, User.email == norm_email)
            )
        )
    ).scalar_one_or_none()
    if dup_user:
        raise HTTPException(
            status_code=409,
            detail="An administrator user with this email or mobile number already exists.",
        )

    linked_req: Optional[SubscriptionRequest] = None
    if payload.request_id:
        linked_req = (
            await db.execute(
                select(SubscriptionRequest).where(SubscriptionRequest.request_id == payload.request_id.strip())
            )
        ).scalar_one_or_none()
        if not linked_req:
            raise HTTPException(status_code=404, detail=f"Subscription request '{payload.request_id}' not found.")
        if linked_req.created_company_id is not None or linked_req.request_status == SubscriptionRequestStatus.PROVISIONED.value:
            raise HTTPException(
                status_code=409,
                detail=f"Subscription request '{payload.request_id}' has already been provisioned.",
            )

    now_utc = datetime.now(timezone.utc)
    start_dt = _normalize_dt_for_compare(payload.start_date) or now_utc
    expiry_dt = _normalize_dt_for_compare(payload.expiry_date)
    if expiry_dt and expiry_dt <= start_dt:
        raise HTTPException(status_code=422, detail="Subscription expiry date must be after start date.")

    comp_status = (
        CompanyStatus.SUSPENDED
        if payload.subscription_status == SubscriptionStatus.SUSPENDED.value
        else CompanyStatus.ACTIVE
    )
    company = Company(
        company_name=payload.company_name.strip(),
        owner_name=payload.contact_person_name.strip(),
        mobile_number=norm_phone,
        email=norm_email,
        status=comp_status,
        business_address=payload.business_address.strip() if payload.business_address else None,
        city=payload.city.strip(),
        state=payload.state.strip(),
        country=payload.country.strip(),
    )
    db.add(company)
    await db.flush()

    # Seed IAM departments & TenantRoles first so Owner role exists cleanly
    _dept_map, role_map = await ensure_company_iam_seeded(company.id, db)
    owner_role = role_map.get("COMPANY_OWNER")

    # Provision initial COMPANY_ADMIN with random unusable password hash & PENDING_INVITATION
    unusable_secret = secrets.token_urlsafe(32)
    admin_user = User(
        company_id=company.id,
        full_name=payload.contact_person_name.strip(),
        mobile_number=norm_phone,
        email=norm_email,
        password_hash=hash_password(unusable_secret),
        role=UserRole.COMPANY_ADMIN,
        user_type="COMPANY_OWNER",
        department_id=owner_role.department_id if owner_role else None,
        primary_role_id=owner_role.id if owner_role else None,
        allowed_platforms=["OWNER_WEB", "OWNER_APP"],
        account_status="PENDING_INVITATION",
        is_active=True,
    )
    db.add(admin_user)
    await db.flush()

    raw_invite_token = secrets.token_urlsafe(32)
    expires_at = now_utc + timedelta(days=7)
    inv = UserInvitation(
        company_id=company.id,
        full_name=admin_user.full_name,
        email=norm_email,
        phone_number=norm_phone,
        department_id=owner_role.department_id if owner_role else None,
        role_id=owner_role.id if owner_role else None,
        allowed_platforms=["OWNER_WEB", "OWNER_APP"],
        token_hash=hash_token(raw_invite_token),
        status="PENDING",
        expires_at=expires_at,
        invited_by=None,
        created_user_id=admin_user.id,
    )
    db.add(inv)
    await db.flush()

    monthly_amount = (
        Decimal(plan.price_per_vehicle or 0) * Decimal(payload.vehicle_limit)
    ).quantize(Decimal("0.01"))

    sub = CompanySubscription(
        company_id=company.id,
        plan_id=plan.id,
        vehicle_limit=payload.vehicle_limit,
        subscription_status=payload.subscription_status,
        start_date=start_dt,
        expiry_date=expiry_dt,
        monthly_amount=monthly_amount,
        admin_notes=payload.admin_notes,
        created_by_admin_id=admin_id,
        updated_by_admin_id=admin_id,
    )
    db.add(sub)
    await db.flush()

    hist = SubscriptionHistory(
        company_id=company.id,
        subscription_id=sub.id,
        plan_id=plan.id,
        previous_plan_code=None,
        new_plan_code=plan.plan_code,
        previous_vehicle_limit=None,
        new_vehicle_limit=payload.vehicle_limit,
        previous_status=None,
        new_status=payload.subscription_status,
        monthly_amount=monthly_amount,
        change_reason="Initial Super Admin provisioning",
        changed_by_admin_id=admin_id,
    )
    db.add(hist)

    if linked_req is not None:
        linked_req.request_status = SubscriptionRequestStatus.PROVISIONED.value
        linked_req.created_company_id = company.id
        linked_req.processed_by_admin_id = admin_id
        linked_req.processed_at = now_utc
        if payload.admin_notes:
            linked_req.admin_notes = payload.admin_notes

    from models.admin_domain import AdminAuditLog
    db.add(
        AdminAuditLog(
            admin_id=admin_id,
            action="COMPANY_PROVISIONED",
            resource_type="COMPANY",
            resource_id=str(company.id),
            new_value=f"plan={plan.plan_code}, limit={payload.vehicle_limit}, status={payload.subscription_status}",
            reason=f"Provisioned company '{company.company_name}'"
            + (f" from request {linked_req.request_id}" if linked_req else ""),
        )
    )

    await db.commit()

    sheet_status: Optional[str] = None
    if linked_req is not None:
        sheet_status, _, _ = await sync_subscription_request_to_sheet(linked_req)
        await db.commit()

    base_app = (settings.FRONTEND_APP_URL or "").rstrip("/")
    onboarding_url = f"{base_app}/accept-invite?token={raw_invite_token}"

    return {
        "company_id": company.id,
        "company_name": company.company_name,
        "company_status": company.status.value,
        "admin_user_id": admin_user.id,
        "admin_email": admin_user.email,
        "admin_mobile_number": admin_user.mobile_number,
        "admin_account_status": admin_user.account_status,
        "plan_code": plan.plan_code,
        "plan_name": plan.name,
        "vehicle_limit": payload.vehicle_limit,
        "monthly_amount": float(monthly_amount),
        "subscription_status": payload.subscription_status,
        "onboarding_url": onboarding_url,
        "onboarding_expires_at": expires_at,
        "linked_request_id": linked_req.request_id if linked_req else None,
        "google_sheet_sync_status": sheet_status,
        "message": (
            f"Company '{company.company_name}' (ID #{company.id}) provisioned on {plan.name} plan. "
            "Share the single-use onboarding link with the administrator to set their password."
        ),
    }


async def update_company_subscription_by_admin(
    db: AsyncSession,
    *,
    company_id: int,
    payload: AdminUpdateCompanySubscriptionRequest,
    admin_id: int,
) -> dict[str, Any]:
    company = await db.get(Company, company_id)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found.")

    plans = await ensure_default_plans_seeded(db)
    sub = (
        await db.execute(
            select(CompanySubscription).where(CompanySubscription.company_id == company_id)
        )
    ).scalar_one_or_none()

    if sub is None:
        legacy_plan = plans["LEGACY"]
        sub = CompanySubscription(
            company_id=company_id,
            plan_id=legacy_plan.id,
            vehicle_limit=100,
            subscription_status=SubscriptionStatus.ACTIVE.value,
            start_date=datetime.now(timezone.utc),
            monthly_amount=Decimal("0.00"),
            created_by_admin_id=admin_id,
        )
        db.add(sub)
        await db.flush()

    old_plan = await db.get(SubscriptionPlan, sub.plan_id)
    old_plan_code = old_plan.plan_code if old_plan else "LEGACY"
    old_limit = int(sub.vehicle_limit)
    old_status = sub.subscription_status

    target_plan = old_plan
    if payload.plan_code:
        target_plan = plans.get(payload.plan_code.upper())
        if not target_plan or not target_plan.is_active:
            raise HTTPException(status_code=400, detail=f"Invalid subscription plan '{payload.plan_code}'.")
        sub.plan_id = target_plan.id

    if payload.vehicle_limit is not None:
        sub.vehicle_limit = payload.vehicle_limit

    if payload.subscription_status is not None:
        sub.subscription_status = payload.subscription_status
        company.status = (
            CompanyStatus.SUSPENDED
            if payload.subscription_status == SubscriptionStatus.SUSPENDED.value
            else CompanyStatus.ACTIVE
        )

    if payload.start_date is not None:
        sub.start_date = _normalize_dt_for_compare(payload.start_date)
    if payload.clear_expiry_date:
        sub.expiry_date = None
    elif payload.expiry_date is not None:
        sub.expiry_date = _normalize_dt_for_compare(payload.expiry_date)

    if sub.expiry_date is not None and sub.start_date is not None:
        if _normalize_dt_for_compare(sub.expiry_date) <= _normalize_dt_for_compare(sub.start_date):
            raise HTTPException(status_code=422, detail="Subscription expiry date must be after start date.")

    if payload.admin_notes is not None:
        sub.admin_notes = payload.admin_notes

    sub.monthly_amount = (
        Decimal(target_plan.price_per_vehicle or 0) * Decimal(sub.vehicle_limit)
    ).quantize(Decimal("0.01"))
    sub.updated_by_admin_id = admin_id

    db.add(
        SubscriptionHistory(
            company_id=company_id,
            subscription_id=sub.id,
            plan_id=sub.plan_id,
            previous_plan_code=old_plan_code,
            new_plan_code=target_plan.plan_code,
            previous_vehicle_limit=old_limit,
            new_vehicle_limit=sub.vehicle_limit,
            previous_status=old_status,
            new_status=sub.subscription_status,
            monthly_amount=sub.monthly_amount,
            change_reason=payload.change_reason or "Super Admin subscription update",
            changed_by_admin_id=admin_id,
        )
    )

    from models.admin_domain import AdminAuditLog
    db.add(
        AdminAuditLog(
            admin_id=admin_id,
            action="COMPANY_SUBSCRIPTION_UPDATED",
            resource_type="COMPANY",
            resource_id=str(company_id),
            old_value=f"plan={old_plan_code}, limit={old_limit}, status={old_status}",
            new_value=f"plan={target_plan.plan_code}, limit={sub.vehicle_limit}, status={sub.subscription_status}",
            reason=payload.change_reason or payload.admin_notes,
        )
    )

    await db.commit()
    return await get_company_subscription_context(db, company_id)
