"""
FleetGuard — Fleet Invite Router (Dashboard API)

Allows fleet managers / admins to generate and manage QR code invites for driver onboarding.
"""

import secrets
import logging
from datetime import datetime, timezone, timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models.user import User, UserRole
from models.fleet_invite import FleetInvite
from services.auth_service import require_any_permission, require_permission
from services.iam_service import write_audit_log

logger = logging.getLogger("fleetguard.fleet_invite")

router = APIRouter(prefix="/api/v1/fleet", tags=["Fleet Invites"])
_INVITE_ADMIN_ROLES = (
    UserRole.COMPANY_ADMIN,
    UserRole.FLEET_MANAGER,
    UserRole.ADMIN,
    UserRole.SUPER_ADMIN,
)


class CreateInviteRequest(BaseModel):
    label: Optional[str] = "Fleet Join Invite"
    max_uses: Optional[int] = Field(default=1, ge=1, le=50)
    expires_in_days: Optional[int] = Field(default=7, ge=1, le=90)


class FleetInviteResponse(BaseModel):
    id: int
    company_id: int
    invite_token: str
    label: Optional[str]
    is_active: bool
    max_uses: Optional[int]
    use_count: int
    created_at: datetime
    expires_at: Optional[datetime]
    qr_data: str

    model_config = {"from_attributes": True}


@router.post("/invite", response_model=FleetInviteResponse, status_code=status.HTTP_201_CREATED)
async def create_fleet_invite(
    request: Request,
    payload: CreateInviteRequest,
    current_user: User = Depends(require_any_permission("drivers.create", "drivers.update")),
    db: AsyncSession = Depends(get_db),
):
    """
    Generate a new fleet invite token with QR code data.
    """
    if not current_user.company_id:
        raise HTTPException(status_code=403, detail="User is not associated with a company")
    token = f"fg_invite_{secrets.token_urlsafe(32)}"
    effective_max_uses = payload.max_uses if payload.max_uses is not None else 1
    expires_at = (
        datetime.now(timezone.utc) + timedelta(days=payload.expires_in_days)
        if payload.expires_in_days
        else datetime.now(timezone.utc) + timedelta(days=7)
    )

    invite = FleetInvite(
        company_id=current_user.company_id,
        invite_token=token,
        label=payload.label,
        is_active=True,
        max_uses=effective_max_uses,
        use_count=0,
        expires_at=expires_at,
    )

    db.add(invite)
    await db.flush()
    await write_audit_log(
        db,
        company_id=current_user.company_id,
        actor_user=current_user,
        action="DRIVER_INVITE_QR_CREATED",
        resource_type="FLEET_INVITE",
        resource_id=str(invite.id),
        new_value={"max_uses": effective_max_uses, "label": payload.label},
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    await db.commit()
    await db.refresh(invite)

    qr_data = f"fleetguard://invite?token={token}&company={current_user.company_id}"

    return FleetInviteResponse(
        id=invite.id,
        company_id=invite.company_id,
        invite_token=invite.invite_token,
        label=invite.label,
        is_active=invite.is_active,
        max_uses=invite.max_uses,
        use_count=invite.use_count,
        created_at=invite.created_at,
        expires_at=invite.expires_at,
        qr_data=qr_data,
    )


@router.get("/invites", response_model=List[FleetInviteResponse])
async def list_fleet_invites(
    current_user: User = Depends(require_permission("drivers.view")),
    db: AsyncSession = Depends(get_db),
):
    """List all invite QR codes for the active company."""
    result = await db.execute(
        select(FleetInvite)
        .where(FleetInvite.company_id == current_user.company_id)
        .order_by(FleetInvite.created_at.desc())
    )
    invites = result.scalars().all()

    return [
        FleetInviteResponse(
            id=inv.id,
            company_id=inv.company_id,
            invite_token=inv.invite_token,
            label=inv.label,
            is_active=inv.is_active,
            max_uses=inv.max_uses,
            use_count=inv.use_count,
            created_at=inv.created_at,
            expires_at=inv.expires_at,
            qr_data=f"fleetguard://invite?token={inv.invite_token}&company={inv.company_id}",
        )
        for inv in invites
    ]


@router.post("/invites/{invite_id}/revoke", status_code=status.HTTP_200_OK)
async def revoke_fleet_invite(
    request: Request,
    invite_id: int,
    current_user: User = Depends(require_any_permission("drivers.create", "drivers.update")),
    db: AsyncSession = Depends(get_db),
):
    """Revoke an active driver onboarding invite QR code."""
    invite = await db.get(FleetInvite, invite_id)
    if not invite or invite.company_id != current_user.company_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fleet invite not found.")

    invite.is_active = False
    await write_audit_log(
        db,
        company_id=current_user.company_id,
        actor_user=current_user,
        action="DRIVER_INVITE_QR_REVOKED",
        resource_type="FLEET_INVITE",
        resource_id=str(invite.id),
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    await db.commit()
    return {"message": "Fleet invite QR revoked.", "invite_id": invite.id, "is_active": False}
