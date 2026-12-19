"""
FleetGuard — Public Subscription Catalog, Plan Request Submission & Tenant Context Router
"""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models.subscription_domain import SubscriptionPlan
from models.user import User
from schemas.subscription import (
    MySubscriptionResponse,
    PlansCatalogResponse,
    PricingEstimateRequest,
    PricingEstimateResponse,
    SubscriptionRequestCreate,
    SubscriptionRequestOut,
)
from services.auth_service import get_current_user
from services.iam_service import get_user_permission_details
from services.subscription_catalog import (
    FEATURE_CATALOG,
    ensure_default_plans_seeded,
    get_comparison_matrix,
    serialize_plan,
)
from services.subscription_service import (
    _compute_pricing,
    get_company_subscription_context,
    serialize_subscription_request,
    submit_subscription_request,
)
from utils.rate_limiter import limiter

router = APIRouter(prefix="/api/v1/subscriptions", tags=["Subscriptions"])


@router.get("/plans", response_model=PlansCatalogResponse)
async def list_public_subscription_plans(
    db: AsyncSession = Depends(get_db),
) -> PlansCatalogResponse:
    """
    Return the centralized public subscription plans catalog (Starter, Growth, Pro),
    pricing per vehicle, GST percentage, and audited feature comparison matrix.
    Read-only when plans already exist in PostgreSQL; seeds defaults idempotently only if empty.
    """
    any_plan = (await db.execute(select(SubscriptionPlan.id).limit(1))).scalar_one_or_none()
    if any_plan is None:
        try:
            await ensure_default_plans_seeded(db)
            await db.commit()
        except IntegrityError:
            await db.rollback()

    rows = (
        await db.execute(
            select(SubscriptionPlan)
            .where(
                SubscriptionPlan.is_active == True,  # noqa: E712
                SubscriptionPlan.is_public == True,  # noqa: E712
            )
            .order_by(SubscriptionPlan.display_order.asc(), SubscriptionPlan.id.asc())
        )
    ).scalars().all()

    return PlansCatalogResponse(
        plans=[serialize_plan(p) for p in rows],
        comparison_sections=get_comparison_matrix(),
        feature_catalog=FEATURE_CATALOG,
    )


@router.post("/estimate", response_model=PricingEstimateResponse)
async def estimate_subscription_pricing(
    payload: PricingEstimateRequest,
    db: AsyncSession = Depends(get_db),
) -> PricingEstimateResponse:
    """Calculate monthly subscription subtotal and GST from centralized plan pricing."""
    plans = await ensure_default_plans_seeded(db)
    await db.commit()

    plan = plans.get(payload.plan_code.strip().upper())
    if not plan or not plan.is_active or not plan.is_public:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Plan '{payload.plan_code}' was not found.",
        )

    pricing = _compute_pricing(plan, payload.vehicle_count)
    return PricingEstimateResponse(
        plan_code=plan.plan_code,
        plan_name=plan.name,
        price_per_vehicle=pricing["price_per_vehicle"],
        vehicle_count=payload.vehicle_count,
        monthly_subtotal=pricing["monthly_subtotal"],
        gst_percent=pricing["gst_percent"],
        gst_amount=pricing["gst_amount"],
        total_with_gst=pricing["total_with_gst"],
        currency=plan.currency or "INR",
    )


@router.post("/requests", response_model=SubscriptionRequestOut, status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
async def create_subscription_request(
    request: Request,
    payload: SubscriptionRequestCreate,
    db: AsyncSession = Depends(get_db),
) -> SubscriptionRequestOut:
    """
    Submit a customer subscription / company onboarding request.
    Persists to PostgreSQL first and syncs best-effort to Google Sheets.
    Never creates a company or user automatically.
    """
    req_row = await submit_subscription_request(db, payload)
    return SubscriptionRequestOut(**serialize_subscription_request(req_row))


@router.get("/me", response_model=MySubscriptionResponse)
async def get_my_subscription_context(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MySubscriptionResponse:
    """
    Return the authenticated user's company subscription, vehicle limit usage,
    enabled feature entitlements, locked features, and RBAC permission details.
    """
    ctx = await get_company_subscription_context(db, current_user.company_id)
    perm_details = await get_user_permission_details(current_user, db)
    await db.commit()

    return MySubscriptionResponse(
        **ctx,
        role=current_user.role.value if hasattr(current_user.role, "value") else str(current_user.role),
        role_name=perm_details.get("role_name"),
        permissions=sorted(list(perm_details.get("permissions", []))),
    )
