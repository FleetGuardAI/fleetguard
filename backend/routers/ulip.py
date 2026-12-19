"""
FleetGuard — ULIP Compliance & FASTag Reconciliation Router

All endpoints are strictly locked to `_COPILOT_ROLES` and use tenant-bound UoW
so PostgreSQL RLS and `company_id` isolation remain enforced end-to-end.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, status

from database import get_uow
from infrastructure.uow import AbstractUnitOfWork
from models.user import User, UserRole
from schemas.ulip import (
    DriverVerifyRequest,
    FastagReconcileResponse,
    TollReconcileRequest,
    ULIPVerificationOut,
    VehicleVerifyRequest,
)
from services.auth_service import require_any_permission, requires_role
from services.subscription_service import require_feature
from services.ulip_service import ULIPService

_ULIP_ROLES = (
    UserRole.COMPANY_ADMIN,
    UserRole.FLEET_MANAGER,
    UserRole.DISPATCHER,
    UserRole.ACCOUNTANT,
    UserRole.ADMIN,
    UserRole.SUPER_ADMIN,
)

router = APIRouter(
    prefix="/api/v1/ulip",
    tags=["ULIP Compliance & Tolls"],
    dependencies=[
        Depends(
            require_any_permission(
                "dashboard.view",
                "vehicles.view",
                "drivers.view",
                "trips.view",
                "expenses.view",
                "maintenance.view",
            )
        ),
        Depends(require_feature("third_party_integrations")),
    ],
)


@router.post(
    "/vehicles/{vehicle_id}/verify",
    response_model=ULIPVerificationOut,
    summary="Verify Vehicle Compliance via ULIP VAHAN",
)
async def verify_vehicle_vahan(
    vehicle_id: int,
    payload: Optional[VehicleVerifyRequest] = Body(default=None),
    current_user: User = Depends(requires_role(*_ULIP_ROLES)),
    uow: AbstractUnitOfWork = Depends(get_uow),
) -> ULIPVerificationOut:
    if not current_user.company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not associated with a company.",
        )
    service = ULIPService(db=uow, company_id=current_user.company_id)
    return await service.verify_vehicle_vahan(
        vehicle_id=vehicle_id,
        actor_user_id=current_user.id,
        force_refresh=bool(payload.force_refresh) if payload else False,
    )


@router.post(
    "/drivers/{driver_id}/verify",
    response_model=ULIPVerificationOut,
    summary="Verify Driver License via ULIP SARATHI",
)
async def verify_driver_sarathi(
    driver_id: int,
    payload: DriverVerifyRequest,
    current_user: User = Depends(requires_role(*_ULIP_ROLES)),
    uow: AbstractUnitOfWork = Depends(get_uow),
) -> ULIPVerificationOut:
    if not current_user.company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not associated with a company.",
        )
    service = ULIPService(db=uow, company_id=current_user.company_id)
    return await service.verify_driver_sarathi(
        driver_id=driver_id,
        dl_number=payload.dl_number,
        dob=payload.dob,
        actor_user_id=current_user.id,
        force_refresh=payload.force_refresh,
    )


@router.post(
    "/vehicles/{vehicle_id}/reconcile-tolls",
    response_model=FastagReconcileResponse,
    summary="Reconcile FASTag Toll Crossings via ULIP",
)
async def reconcile_vehicle_fastag_tolls(
    vehicle_id: int,
    payload: Optional[TollReconcileRequest] = Body(default=None),
    current_user: User = Depends(requires_role(*_ULIP_ROLES)),
    uow: AbstractUnitOfWork = Depends(get_uow),
) -> FastagReconcileResponse:
    if not current_user.company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not associated with a company.",
        )
    service = ULIPService(db=uow, company_id=current_user.company_id)
    return await service.reconcile_fastag_tolls(
        vehicle_id=vehicle_id,
        lookback_hours=payload.lookback_hours if payload else 24,
        actor_user_id=current_user.id,
    )
