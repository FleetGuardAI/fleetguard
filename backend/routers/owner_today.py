"""
FleetGuard — Owner Today Action Feed API Router

Exposes the automation-first Today Action Feed aggregator and 1-tap approval
resolution endpoint, strictly guarded by authenticated RBAC + tenant RLS.
"""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status

from database import get_read_uow, get_uow
from infrastructure.uow import AbstractUnitOfWork
from models.user import User, UserRole
from schemas.owner_today import (
    ApprovalResolveRequest,
    ApprovalResolveResponse,
    TodayFeedResponse,
    TripSettlementSlipResponse,
)
from services.auth_service import require_permission
from services.owner_today_service import OwnerTodayService
from services.settlement_slip_service import (
    calculate_trip_settlement,
    format_whatsapp_settlement_slip,
)
from services.whatsapp_service import dispatch_settlement_slip_background


def _require_owner_today_role(
    current_user: User = Depends(require_permission("dashboard.view")),
) -> User:
    if (
        current_user.role == UserRole.DRIVER
        or getattr(current_user, "user_type", None) == "DRIVER"
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Drivers cannot access owner today-feed endpoints.",
        )
    if not current_user.company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not associated with a company.",
        )
    return current_user


router = APIRouter(
    prefix="/api/v1/owner",
    tags=["Owner Today Feed"],
    dependencies=[Depends(_require_owner_today_role)],
)


@router.get("/today-feed", response_model=TodayFeedResponse)
async def get_owner_today_feed(
    current_user: User = Depends(_require_owner_today_role),
    uow: AbstractUnitOfWork = Depends(get_read_uow),
) -> TodayFeedResponse:
    """Return the aggregated Today Action Feed for the authenticated owner's fleet."""
    service = OwnerTodayService(uow, company_id=current_user.company_id)
    return await service.get_today_feed()


@router.post("/approvals/{approval_id}/resolve", response_model=ApprovalResolveResponse)
async def resolve_owner_approval(
    approval_id: str,
    payload: ApprovalResolveRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(_require_owner_today_role),
    uow: AbstractUnitOfWork = Depends(get_uow),
) -> ApprovalResolveResponse:
    """Atomically resolve a Today Action Feed item (APPROVE, HOLD, or ACKNOWLEDGE)."""
    service = OwnerTodayService(uow, company_id=current_user.company_id)
    res = await service.resolve_action_detail(
        approval_id=approval_id,
        decision=payload.decision,
        reviewer_user_id=current_user.id,
    )
    if res.should_send_settlement_slip and res.trip_id is not None:
        background_tasks.add_task(
            dispatch_settlement_slip_background,
            company_id=current_user.company_id,
            trip_id=res.trip_id,
            approval_id=res.approval_id,
            owner_phone=(
                getattr(current_user, "mobile_number", None)
                or getattr(current_user, "phone_number", None)
            ),
        )
    return ApprovalResolveResponse(status="ok", id=res.approval_id, decision=payload.decision)


@router.get("/trips/{trip_id}/settlement-slip", response_model=TripSettlementSlipResponse)
async def get_trip_settlement_slip(
    trip_id: int,
    current_user: User = Depends(_require_owner_today_role),
    uow: AbstractUnitOfWork = Depends(get_read_uow),
) -> TripSettlementSlipResponse:
    """Return deterministic Trip Settlement breakdown + WhatsApp Hinglish/Hindi text."""
    session = getattr(uow, "session", None) or getattr(uow, "_session", None) or uow
    breakdown = await calculate_trip_settlement(
        session,
        current_user.company_id,
        trip_id,
    )
    whatsapp_text = format_whatsapp_settlement_slip(breakdown)
    return TripSettlementSlipResponse(
        breakdown=breakdown,
        whatsapp_text=whatsapp_text,
    )
