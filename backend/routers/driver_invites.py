"""
FleetGuard — Driver Invites & Mobile Onboarding Router

Exposes:
- Owner endpoints (`/api/v1/drivers/invites`) scoped by authenticated `company_id`
- Driver mobile onboarding endpoints (`/api/v1/driver-mobile/invites/{invite_code}`)
"""

from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models.user import User, UserRole
from services.auth_service import require_any_permission, require_permission
from services.driver_invite_service import (
    accept_driver_invite,
    create_driver_invite,
    list_active_driver_invites,
    lookup_driver_invite_for_onboarding,
    revoke_driver_invite,
)
from utils.rate_limiter import limiter

router = APIRouter(prefix="/api/v1", tags=["Driver Invites"])


def _require_owner_org(user: User) -> int:
    if (
        user.role == UserRole.DRIVER
        or getattr(user, "user_type", None) == "DRIVER"
        or not user.company_id
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Active fleet owner or manager account required.",
        )
    return int(user.company_id)


class CreateDriverInviteRequest(BaseModel):
    vehicle_id: Optional[int] = None
    max_uses: int = Field(default=1, ge=1, le=50)
    expires_in_hours: int = Field(default=24, ge=1, le=168)


class DriverInviteOut(BaseModel):
    invite_id: str
    org_id: int
    invite_code: str
    qr_payload: str
    share_url: str
    whatsapp_text: str
    vehicle_id: Optional[int] = None
    vehicle_registration: Optional[str] = None
    max_uses: int
    uses_count: int
    expires_at: datetime
    revoked_at: Optional[datetime] = None
    created_at: datetime


class PublicInviteLookupOut(BaseModel):
    valid: bool
    invite_code: str
    org_name: str
    expires_at: datetime
    vehicle_assigned: bool = False


class AcceptDriverInviteRequest(BaseModel):
    phone_number: Optional[str] = None
    req_id: Optional[str] = None
    otp_code: Optional[str] = None
    msg91_token: Optional[str] = None
    name: Optional[str] = None


class AcceptDriverInviteOut(BaseModel):
    access_token: str
    refresh_token: Optional[str] = None
    token_type: str = "bearer"
    expires_in: int
    driver_id: int
    org_id: int
    org_name: str
    company_id: int
    company_name: str
    driver_status: str
    verification_status: str
    onboarding_state: str
    vehicle_id: Optional[int] = None
    is_new_driver: bool


@router.post(
    "/drivers/invites",
    response_model=DriverInviteOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_owner_driver_invite(
    payload: Optional[CreateDriverInviteRequest] = Body(default=None),
    current_user: User = Depends(require_any_permission("drivers.create", "drivers.update")),
    db: AsyncSession = Depends(get_db),
) -> DriverInviteOut:
    """Create a short-code + QR fleet driver invite scoped to the owner's org."""
    org_id = _require_owner_org(current_user)
    req = payload or CreateDriverInviteRequest()
    data = await create_driver_invite(
        db,
        org_id=org_id,
        created_by_user_id=current_user.id,
        vehicle_id=req.vehicle_id,
        max_uses=req.max_uses,
        expires_in_hours=req.expires_in_hours,
    )
    await db.commit()
    return DriverInviteOut(**data)


@router.get("/drivers/invites", response_model=List[DriverInviteOut])
async def list_owner_driver_invites(
    current_user: User = Depends(require_permission("drivers.view")),
    db: AsyncSession = Depends(get_db),
) -> List[DriverInviteOut]:
    """List active (non-expired, non-revoked) driver invites for the owner's org."""
    org_id = _require_owner_org(current_user)
    rows = await list_active_driver_invites(db, org_id=org_id)
    return [DriverInviteOut(**r) for r in rows]


@router.delete("/drivers/invites/{invite_id}")
async def delete_owner_driver_invite(
    invite_id: str,
    current_user: User = Depends(require_any_permission("drivers.create", "drivers.update")),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Revoke an existing driver invite belonging to the owner's org."""
    org_id = _require_owner_org(current_user)
    res = await revoke_driver_invite(db, org_id=org_id, invite_id=invite_id)
    await db.commit()
    return res


@router.get(
    "/driver-mobile/invites/{invite_code}",
    response_model=PublicInviteLookupOut,
)
@limiter.limit("20/minute")
async def get_public_driver_invite(
    request: Request,
    invite_code: str,
    db: AsyncSession = Depends(get_db),
) -> PublicInviteLookupOut:
    """
    Validate an invite code without leaking sensitive org data.
    Returns 404 if missing or 410 if expired/revoked/exhausted.
    """
    invite, company = await lookup_driver_invite_for_onboarding(db, invite_code)
    return PublicInviteLookupOut(
        valid=True,
        invite_code=invite.invite_code,
        org_name=company.company_name,
        expires_at=invite.expires_at,
        vehicle_assigned=invite.vehicle_id is not None,
    )


@router.post(
    "/driver-mobile/invites/{invite_code}/accept",
    response_model=AcceptDriverInviteOut,
)
@limiter.limit("10/minute")
async def accept_public_driver_invite(
    request: Request,
    invite_code: str,
    payload: Optional[AcceptDriverInviteRequest] = Body(default=None),
    authorization: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db),
) -> AcceptDriverInviteOut:
    """
    Accept a fleet invite with verified phone OTP (or authenticated onboarding session),
    atomically increment uses_count, bind driver to org_id with PENDING_DOCUMENTS,
    and return driver onboarding session tokens.
    """
    req = payload or AcceptDriverInviteRequest()
    res = await accept_driver_invite(
        db,
        invite_code=invite_code,
        authorization=authorization,
        phone_number=req.phone_number,
        req_id=req.req_id,
        otp_code=req.otp_code,
        msg91_token=req.msg91_token,
        name=req.name,
    )
    await db.commit()
    return AcceptDriverInviteOut(**res)
