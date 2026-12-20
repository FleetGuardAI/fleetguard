"""
FleetGuard — Super Admin Platform Operational Reports Router
Aggregates genuine cross-tenant SaaS & fleet counts with CSV export (accessible to SUPER_ADMIN and authorized EMPLOYEE).
"""

from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models.admin_domain import AdminUser
from models.company import Company, CompanyStatus
from models.subscription_domain import (
    CompanySubscription,
    SubscriptionPlan,
    SubscriptionRequest,
    SubscriptionStatus,
)
from models.support_domain import SupportTicket
from models.trip_domain import Trip
from models.user import User
from models.vehicle_domain import Vehicle, VehicleStatus
from services.admin_auth_service import require_admin_permission

router = APIRouter(prefix="/api/v1/admin/reports", tags=["Admin Platform Reports"])


@router.get("/overview")
async def get_platform_reports_overview(
    days: int = Query(30, ge=7, le=365),
    admin: AdminUser = Depends(require_admin_permission("reports.view")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    now_utc = datetime.now(timezone.utc)
    cutoff = now_utc - timedelta(days=days)

    total_companies = int((await db.execute(select(func.count(Company.id)))).scalar() or 0)
    new_companies_period = int(
        (await db.execute(select(func.count(Company.id)).where(Company.created_at >= cutoff))).scalar() or 0
    )
    active_companies = int(
        (await db.execute(select(func.count(Company.id)).where(Company.status == CompanyStatus.ACTIVE))).scalar() or 0
    )
    suspended_companies = int(
        (await db.execute(select(func.count(Company.id)).where(Company.status == CompanyStatus.SUSPENDED))).scalar() or 0
    )

    total_users = int((await db.execute(select(func.count(User.id)))).scalar() or 0)
    total_vehicles = int((await db.execute(select(func.count(Vehicle.id)))).scalar() or 0)
    active_vehicles = int(
        (await db.execute(select(func.count(Vehicle.id)).where(Vehicle.status == VehicleStatus.ACTIVE))).scalar() or 0
    )
    total_trips = int((await db.execute(select(func.count(Trip.id)))).scalar() or 0)
    trip_ts = func.coalesce(Trip.actual_start_time, Trip.planned_start_time)
    trips_period = int(
        (await db.execute(select(func.count(Trip.id)).where(trip_ts >= cutoff))).scalar() or 0
    )

    # Plan breakdown with active subscription counts & revenue
    plans = (
        await db.execute(
            select(SubscriptionPlan).order_by(SubscriptionPlan.display_order.asc(), SubscriptionPlan.id.asc())
        )
    ).scalars().all()
    subs = (await db.execute(select(CompanySubscription))).scalars().all()
    subs_by_pid: dict[int, list[CompanySubscription]] = {}
    for s in subs:
        subs_by_pid.setdefault(s.plan_id, []).append(s)

    plan_breakdown = []
    total_mrr = Decimal("0.00")
    for p in plans:
        p_subs = subs_by_pid.get(p.id, [])
        active_cnt = 0
        seats_total = 0
        plan_mrr = Decimal("0.00")
        for s in p_subs:
            st = (s.subscription_status or "ACTIVE").upper()
            if st in (SubscriptionStatus.ACTIVE.value, SubscriptionStatus.TRIAL.value):
                active_cnt += 1
                seats_total += int(s.vehicle_limit or 0)
                plan_mrr += Decimal(p.price_per_vehicle or 0) * Decimal(s.vehicle_limit or 0)
        total_mrr += plan_mrr
        plan_breakdown.append(
            {
                "plan_code": p.plan_code,
                "plan_name": p.name,
                "price_per_vehicle": float(p.price_per_vehicle),
                "total_companies": len(p_subs),
                "active_companies": active_cnt,
                "allocated_vehicle_seats": seats_total,
                "estimated_mrr": float(plan_mrr.quantize(Decimal("0.01"))),
            }
        )

    req_rows = (
        await db.execute(
            select(SubscriptionRequest.request_status, func.count(SubscriptionRequest.id)).group_by(
                SubscriptionRequest.request_status
            )
        )
    ).all()
    request_funnel = {str(st): int(cnt) for st, cnt in req_rows}

    ticket_rows = (
        await db.execute(select(SupportTicket.status, func.count(SupportTicket.id)).group_by(SupportTicket.status))
    ).all()
    support_summary = {getattr(st, "value", str(st)): int(cnt) for st, cnt in ticket_rows}

    # Top active fleet companies by vehicle count (genuine DB aggregation)
    top_fleet_rows = (
        await db.execute(
            select(
                Company.id,
                Company.company_name,
                Company.city,
                Company.state,
                Company.status,
                func.count(Vehicle.id).label("vehicle_count"),
            )
            .outerjoin(Vehicle, Vehicle.company_id == Company.id)
            .group_by(Company.id)
            .order_by(func.count(Vehicle.id).desc(), Company.id.desc())
            .limit(15)
        )
    ).all()

    return {
        "window_days": days,
        "summary": {
            "total_companies": total_companies,
            "new_companies_in_window": new_companies_period,
            "active_companies": active_companies,
            "suspended_companies": suspended_companies,
            "total_users": total_users,
            "total_vehicles": total_vehicles,
            "active_vehicles": active_vehicles,
            "total_trips": total_trips,
            "trips_in_window": trips_period,
            "estimated_total_mrr": float(total_mrr.quantize(Decimal("0.01"))),
        },
        "plan_breakdown": plan_breakdown,
        "request_funnel": request_funnel,
        "support_summary": support_summary,
        "top_fleets": [
            {
                "company_id": r[0],
                "company_name": r[1],
                "city": r[2],
                "state": r[3],
                "status": getattr(r[4], "value", str(r[4])),
                "vehicle_count": int(r[5] or 0),
            }
            for r in top_fleet_rows
        ],
    }


@router.get("/export")
async def export_companies_summary_csv(
    admin: AdminUser = Depends(require_admin_permission("reports.view")),
    db: AsyncSession = Depends(get_db),
):
    rows = (
        await db.execute(
            select(
                Company.id,
                Company.company_name,
                Company.owner_name,
                Company.email,
                Company.mobile_number,
                Company.city,
                Company.state,
                Company.status,
                Company.created_at,
                SubscriptionPlan.plan_code,
                CompanySubscription.vehicle_limit,
                CompanySubscription.subscription_status,
            )
            .outerjoin(CompanySubscription, CompanySubscription.company_id == Company.id)
            .outerjoin(SubscriptionPlan, CompanySubscription.plan_id == SubscriptionPlan.id)
            .order_by(Company.id.asc())
        )
    ).all()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Company ID",
            "Company Name",
            "Owner",
            "Email",
            "Phone",
            "City",
            "State",
            "Company Status",
            "Plan",
            "Vehicle Limit",
            "Subscription Status",
            "Registered At (UTC)",
        ]
    )
    for r in rows:
        writer.writerow(
            [
                r[0],
                r[1],
                r[2],
                r[3] or "",
                r[4],
                r[5] or "",
                r[6] or "",
                getattr(r[7], "value", str(r[7])),
                r[9] or "LEGACY",
                r[10] if r[10] is not None else "",
                r[11] or "ACTIVE",
                r[8].isoformat() if r[8] else "",
            ]
        )
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="vahan-platform-companies-report.csv"'},
    )
