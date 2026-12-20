"""
FleetGuard — Super Admin Platform Intelligence Dashboard Router
All KPIs and charts aggregate directly from genuine PostgreSQL/database records.
"""

from __future__ import annotations

from collections import OrderedDict
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models.admin_domain import AdminAuditLog, AdminRole, AdminRoleType, AdminUser
from models.company import Company, CompanyStatus
from models.document import Document, DocumentVerificationStatus
from models.subscription_domain import (
    CompanySubscription,
    SubscriptionPlan,
    SubscriptionRequest,
    SubscriptionRequestStatus,
    SubscriptionStatus,
)
from models.support_domain import PasswordResetRequestAdmin, SupportTicket, TicketStatus
from models.trip_domain import Trip
from models.user import User
from models.vehicle_domain import Vehicle
from services.admin_auth_service import require_admin_permission
from services.admin_rbac import is_super_admin_user

router = APIRouter(prefix="/api/v1/admin/dashboard", tags=["Admin Dashboard"])

_RANGE_DAYS = {
    "7d": 7,
    "30d": 30,
    "90d": 90,
    "1y": 365,
}

_PRIVILEGED_AUDIT_PREFIXES = (
    "ADMIN_USER_",
    "ADMIN_ROLE_",
    "ADMIN_LOGIN",
    "ADMIN_LOGOUT",
    "ADMIN_INVITATION",
    "ADMIN_PASSWORD_RESET",
    "PERMISSION_DENIED",
    "AUDIT_LOGS_",
)


def _date_bucket_label(dt: datetime, use_monthly: bool) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m") if use_monthly else dt.strftime("%Y-%m-%d")


def _build_empty_buckets(start_dt: datetime, end_dt: datetime, use_monthly: bool) -> OrderedDict[str, int]:
    buckets: OrderedDict[str, int] = OrderedDict()
    cursor = start_dt
    while cursor <= end_dt:
        buckets[cursor.strftime("%Y-%m") if use_monthly else cursor.strftime("%Y-%m-%d")] = 0
        cursor = (cursor.replace(day=28) + timedelta(days=4)).replace(day=1) if use_monthly else (cursor + timedelta(days=1))
    return buckets


@router.get("/metrics")
async def get_dashboard_metrics(
    date_range: str = Query("30d", alias="range", pattern="^(7d|30d|90d|1y)$"),
    admin: AdminUser = Depends(require_admin_permission("dashboard.view")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    now_utc = datetime.now(timezone.utc)
    days = _RANGE_DAYS.get(date_range, 30)
    use_monthly = days >= 180
    range_start = datetime.combine((now_utc - timedelta(days=days - 1)).date(), time.min).replace(tzinfo=timezone.utc)
    today_start = datetime.combine(date.today(), time.min).replace(tzinfo=timezone.utc)

    # --- Company KPIs ---
    comp_status_rows = (
        await db.execute(select(Company.status, func.count(Company.id)).group_by(Company.status))
    ).all()
    comp_by_status = {
        (getattr(st, "value", str(st))).upper(): int(cnt) for st, cnt in comp_status_rows
    }
    total_companies = sum(comp_by_status.values())
    active_companies = comp_by_status.get(CompanyStatus.ACTIVE.value, 0)
    suspended_companies = comp_by_status.get(CompanyStatus.SUSPENDED.value, 0)
    pending_companies = comp_by_status.get(CompanyStatus.PENDING.value, 0)

    # --- Platform Entity Counts ---
    total_users = int((await db.execute(select(func.count(User.id)))).scalar() or 0)
    total_vehicles = int((await db.execute(select(func.count(Vehicle.id)))).scalar() or 0)
    total_trips = int((await db.execute(select(func.count(Trip.id)))).scalar() or 0)

    # --- Subscriptions & Plan Distribution ---
    sub_rows = (
        await db.execute(
            select(CompanySubscription, SubscriptionPlan)
            .join(SubscriptionPlan, CompanySubscription.plan_id == SubscriptionPlan.id)
        )
    ).all()
    plan_dist_map: dict[str, dict[str, Any]] = {}
    active_subscriptions = 0
    suspended_subscriptions = 0
    expired_subscriptions = 0
    total_active_mrr = Decimal("0.00")

    for sub, plan in sub_rows:
        st = (sub.subscription_status or "ACTIVE").upper()
        exp = sub.expiry_date
        if exp is not None and exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if st == SubscriptionStatus.SUSPENDED.value:
            suspended_subscriptions += 1
        elif st == SubscriptionStatus.EXPIRED.value or (exp is not None and exp < now_utc):
            expired_subscriptions += 1
        else:
            active_subscriptions += 1
            total_active_mrr += Decimal(plan.price_per_vehicle or 0) * Decimal(sub.vehicle_limit or 0)

        pcode = plan.plan_code
        if pcode not in plan_dist_map:
            plan_dist_map[pcode] = {"plan_code": pcode, "plan_name": plan.name, "count": 0}
        plan_dist_map[pcode]["count"] += 1

    pending_plan_requests = int(
        (
            await db.execute(
                select(func.count(SubscriptionRequest.id)).where(
                    SubscriptionRequest.request_status.in_(
                        [
                            SubscriptionRequestStatus.PENDING.value,
                            SubscriptionRequestStatus.UNDER_REVIEW.value,
                        ]
                    )
                )
            )
        ).scalar()
        or 0
    )

    # --- Support & Verification Operations KPIs ---
    open_tickets = int(
        (
            await db.execute(
                select(func.count(SupportTicket.id)).where(
                    SupportTicket.status.in_(
                        [
                            TicketStatus.OPEN,
                            TicketStatus.IN_PROGRESS,
                            TicketStatus.WAITING_FOR_USER,
                            TicketStatus.REOPENED,
                        ]
                    )
                )
            )
        ).scalar()
        or 0
    )
    pending_docs = int(
        (
            await db.execute(
                select(func.count(Document.id)).where(
                    Document.verification_status == DocumentVerificationStatus.PENDING
                )
            )
        ).scalar()
        or 0
    )
    resolved_today = int(
        (
            await db.execute(
                select(func.count(SupportTicket.id)).where(
                    SupportTicket.status.in_([TicketStatus.RESOLVED, TicketStatus.CLOSED]),
                    or_(
                        SupportTicket.resolved_at >= today_start,
                        SupportTicket.closed_at >= today_start,
                    ),
                )
            )
        ).scalar()
        or 0
    )
    active_portal_staff = int(
        (
            await db.execute(
                select(func.count(AdminUser.id))
                .join(AdminRole)
                .where(
                    AdminUser.is_active == True,  # noqa: E712
                    AdminRole.name.in_([AdminRoleType.SUPER_ADMIN, AdminRoleType.EMPLOYEE]),
                )
            )
        ).scalar()
        or 0
    )
    pending_password_resets = int(
        (
            await db.execute(
                select(func.count(PasswordResetRequestAdmin.id)).where(
                    PasswordResetRequestAdmin.status == "PENDING"
                )
            )
        ).scalar()
        or 0
    )

    # --- Genuine Time-Series Charts ---
    comp_dates = (
        await db.execute(select(Company.created_at).where(Company.created_at >= range_start))
    ).scalars().all()
    user_dates = (
        await db.execute(select(User.created_at).where(User.created_at >= range_start))
    ).scalars().all()
    trip_ts = func.coalesce(Trip.actual_start_time, Trip.planned_start_time)
    trip_dates = (
        await db.execute(select(trip_ts).where(trip_ts >= range_start))
    ).scalars().all()

    reg_buckets = _build_empty_buckets(range_start, now_utc, use_monthly)
    user_buckets = _build_empty_buckets(range_start, now_utc, use_monthly)
    trip_buckets = _build_empty_buckets(range_start, now_utc, use_monthly)

    for dt in comp_dates:
        if dt:
            lbl = _date_bucket_label(dt, use_monthly)
            if lbl in reg_buckets:
                reg_buckets[lbl] += 1
    for dt in user_dates:
        if dt:
            lbl = _date_bucket_label(dt, use_monthly)
            if lbl in user_buckets:
                user_buckets[lbl] += 1
    for dt in trip_dates:
        if dt:
            lbl = _date_bucket_label(dt, use_monthly)
            if lbl in trip_buckets:
                trip_buckets[lbl] += 1

    return {
        "range": date_range,
        "platform": {
            "total_companies": total_companies,
            "active_companies": active_companies,
            "suspended_companies": suspended_companies,
            "pending_companies": pending_companies,
            "total_users": total_users,
            "total_vehicles": total_vehicles,
            "total_trips": total_trips,
            "active_subscriptions": active_subscriptions,
            "suspended_subscriptions": suspended_subscriptions,
            "expired_subscriptions": expired_subscriptions,
            "pending_plan_requests": pending_plan_requests,
            "total_active_mrr": float(total_active_mrr.quantize(Decimal("0.01"))),
        },
        "charts": {
            "company_registrations": [
                {"label": k, "count": v} for k, v in reg_buckets.items()
            ],
            "company_status_breakdown": [
                {"label": "Active", "count": active_companies},
                {"label": "Pending", "count": pending_companies},
                {"label": "Suspended", "count": suspended_companies},
            ],
            "subscription_distribution": sorted(
                plan_dist_map.values(), key=lambda x: x["count"], reverse=True
            ),
            "user_and_trip_trends": [
                {
                    "label": lbl,
                    "users": user_buckets.get(lbl, 0),
                    "trips": trip_buckets.get(lbl, 0),
                }
                for lbl in user_buckets.keys()
            ],
        },
        # Preserve top-level support operations keys for backward compatibility
        "open_tickets": open_tickets,
        "pending_verifications": pending_docs,
        "resolved_today": resolved_today,
        "active_agents": active_portal_staff,
        "pending_password_resets": pending_password_resets,
    }


@router.get("/recent-activity")
async def get_recent_activity(
    admin: AdminUser = Depends(require_admin_permission("dashboard.view")),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    is_sa = is_super_admin_user(admin)
    result = await db.execute(
        select(AdminAuditLog, AdminUser)
        .outerjoin(AdminUser, AdminAuditLog.admin_id == AdminUser.id)
        .order_by(AdminAuditLog.created_at.desc(), AdminAuditLog.id.desc())
        .limit(40 if not is_sa else 15)
    )
    rows = result.all()

    activities: list[dict[str, Any]] = []
    for log, user in rows:
        if not is_sa and log.action.startswith(_PRIVILEGED_AUDIT_PREFIXES):
            continue
        activities.append(
            {
                "id": log.id,
                "event_id": getattr(log, "event_id", None) or f"evt-{log.id}",
                "action": log.action,
                "status": getattr(log, "status", "SUCCESS"),
                "resource_type": log.resource_type,
                "resource_id": log.resource_id,
                "timestamp": log.created_at,
                "actor_name": getattr(log, "actor_name", None) or (user.full_name if user else "System"),
                "actor_email": (
                    (getattr(log, "actor_email", None) or (user.email if user else None))
                    if is_sa
                    else None
                ),
            }
        )
        if len(activities) >= 15:
            break

    return activities
