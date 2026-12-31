"""
FleetGuard — Driver Mobile App API Router

Handles the complete driver mobile app flow:
- Fleet invite verification (QR code scan)
- OTP-based phone authentication
- Driver profile creation with document uploads
- Face verification (demo: simulated)
- Profile management
- FCM token registration
- Duty management

Security:
All endpoints (except OTP/invite verification) require a valid JWT token.
The `get_current_driver` dependency ensures the authenticated user is actually a driver
and retrieves their driver profile.
This prevents IDOR (Insecure Direct Object Reference) by not accepting `driver_id` from the client.
"""

import logging
import secrets
import json
import uuid
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any
from urllib.parse import urlparse, parse_qs

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, Header, status, Request
from pydantic import BaseModel, Field
from sqlalchemy import select, desc, update, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError
from schemas.document import DocumentResponse

from database import get_db
from models.user import User, UserRole
from models.driver_domain import Driver, DriverStatus, VerificationStatus, DutyStatus
from models.company import Company, CompanyStatus
from models.fleet_invite import FleetInvite
from models.driver_fleet_transfer import DriverFleetTransfer, TransferStatus
from models.notification import Notification, NotificationCategory
from config import settings
from services.otp_service import get_otp_provider
from services.file_upload_service import storage_service
from utils.security import hash_password, create_access_token, decode_access_token
from services.auth_service import get_current_user_allow_inactive, get_current_user
from utils.rate_limiter import limiter

logger = logging.getLogger("fleetguard.driver_mobile")

router = APIRouter(prefix="/api/v1/driver-app", tags=["Driver Mobile App"])


# ==========================================================================
# Request / Response Schemas
# ==========================================================================

class VerifyInviteRequest(BaseModel):
    invite_token: str = Field(..., description="Token from QR code scan")

class VerifyInviteResponse(BaseModel):
    valid: bool
    company_name: str = ""
    company_id: int = 0

class ResolveQrRequest(BaseModel):
    qr_data: str = Field(..., description="Raw QR code string or invite token")
    phone_number: Optional[str] = Field(None, description="Optional driver phone number")

class ResolveQrResponse(BaseModel):
    valid: bool
    action: str  # "LOGIN", "CONFIRM_SWITCH", "VERIFY_PHONE", "PENDING_DOCUMENTS", "PENDING_APPROVAL", "TRANSFER_PENDING", "BLOCKED", "INVALID"
    company_id: Optional[int] = None
    company_name: Optional[str] = None
    invite_token: Optional[str] = None
    is_same_fleet: bool = False
    is_fleet_mismatch: bool = False
    current_company_id: Optional[int] = None
    current_company_name: Optional[str] = None
    target_company_id: Optional[int] = None
    target_company_name: Optional[str] = None
    driver_status: Optional[str] = None
    verification_status: Optional[str] = None
    has_pending_transfer: bool = False
    message: Optional[str] = None

class CreateFleetTransferRequest(BaseModel):
    invite_token: str
    target_company_id: int

class FleetTransferResponse(BaseModel):
    id: int
    driver_id: int
    from_company_id: int
    from_company_name: str
    to_company_id: int
    to_company_name: str
    status: str
    created_at: datetime
    message: str

class SendOtpRequest(BaseModel):
    phone_number: str = Field(..., min_length=10)

class VerifyOtpRequest(BaseModel):
    phone_number: str
    req_id: Optional[str] = None
    otp_code: Optional[str] = None
    invite_token: Optional[str] = None
    msg91_token: Optional[str] = None

class RefreshTokenRequest(BaseModel):
    refresh_token: str

class VerifyOtpResponse(BaseModel):
    access_token: str
    refresh_token: Optional[str] = None
    expires_in: int = 3600
    token_type: str = "bearer"
    driver_id: Optional[int] = None
    is_new_driver: bool = True
    verification_status: Optional[str] = None
    driver_status: Optional[str] = None
    company_id: Optional[int] = None
    company_name: Optional[str] = None
    is_fleet_mismatch: bool = False
    current_company_id: Optional[int] = None
    current_company_name: Optional[str] = None
    target_company_id: Optional[int] = None
    target_company_name: Optional[str] = None
    has_pending_transfer: bool = False
    message: Optional[str] = None

class DriverProfileRequest(BaseModel):
    name: str = Field(..., min_length=2)
    age: Optional[int] = Field(None, ge=18, le=80)
    license_number: Optional[str] = None
    aadhaar_number: Optional[str] = None
    employee_id: Optional[str] = None
    dl_staged_upload_id: Optional[str] = None
    aadhaar_staged_upload_id: Optional[str] = None
    staged_upload_id: Optional[str] = None

class DriverProfileResponse(BaseModel):
    id: int
    name: str
    phone_number: str
    age: Optional[int] = None
    avatar_url: Optional[str] = None
    company_id: Optional[int] = None
    company_name: Optional[str] = None
    license_number: Optional[str] = None
    license_front_url: Optional[str] = None
    license_back_url: Optional[str] = None
    aadhaar_front_url: Optional[str] = None
    aadhaar_back_url: Optional[str] = None
    selfie_url: Optional[str] = None
    verification_status: Optional[str] = None
    face_verified: Optional[bool] = None
    duty_status: Optional[str] = None
    driver_score: Optional[float] = None
    status: str
    assigned_vehicle: Optional[str] = None
    pending_transfer: Optional[Dict[str, Any]] = None

    model_config = {"from_attributes": True}

class FaceVerifyResponse(BaseModel):
    verified: bool
    confidence: float
    message: str

class FcmTokenRequest(BaseModel):
    fcm_token: str


# ==========================================================================
# Dependencies
# ==========================================================================

async def get_onboarding_driver(
    current_user: User = Depends(get_current_user_allow_inactive),
    db: AsyncSession = Depends(get_db)
) -> Driver:
    """
    Get the authenticated driver profile for onboarding ONLY.
    Allows access even if user/driver is inactive.
    """
    result = await db.execute(
        select(Driver).where(Driver.user_id == current_user.id)
    )
    driver = result.scalar_one_or_none()

    if not driver:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Authenticated user is not registered as a driver"
        )
    return driver

async def get_current_driver(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
) -> Driver:
    """
    Get the authenticated driver profile for normal operations.
    Enforces that User is active AND Driver is active.
    """
    result = await db.execute(
        select(Driver).where(Driver.user_id == current_user.id)
    )
    driver = result.scalar_one_or_none()

    if not driver or driver.status != DriverStatus.ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Authenticated user is not an active driver"
        )
    return driver


# ==========================================================================
# Auth Endpoints
# ==========================================================================

def parse_qr_token(qr_data: str) -> str:
    """Extract token string from raw QR content (URL, URI, JSON, or plain token)."""
    raw = qr_data.strip()
    if raw.startswith("{") and raw.endswith("}"):
        try:
            data = json.loads(raw)
            if "token" in data:
                return data["token"]
            if "invite_token" in data:
                return data["invite_token"]
        except Exception:
            pass
    if "token=" in raw:
        parsed = urlparse(raw)
        qs = parse_qs(parsed.query)
        if "token" in qs and qs["token"]:
            return qs["token"][0]
    return raw


async def get_optional_driver(
    authorization: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db)
) -> Optional[Driver]:
    """Extract authenticated driver if a valid, unrevoked access Bearer token is provided."""
    if not authorization or not authorization.startswith("Bearer "):
        return None
    token = authorization.split(" ", 1)[1]
    try:
        from models.auth_session import AuthSession
        payload = decode_access_token(token)
        if payload.get("type") == "refresh":
            return None
        user_id = int(payload.get("sub", 0))
        token_jti = payload.get("jti")
        if not user_id or not token_jti:
            return None
        now = datetime.now(timezone.utc)
        sess_res = await db.execute(
            select(AuthSession).where(
                AuthSession.session_jti == token_jti,
                AuthSession.user_id == user_id,
                AuthSession.revoked_at.is_(None),
                AuthSession.expires_at > now,
            )
        )
        if sess_res.scalar_one_or_none() is None:
            return None
        result = await db.execute(select(Driver).where(Driver.user_id == user_id))
        return result.scalar_one_or_none()
    except Exception:
        return None


def _canonical_phone(phone: str) -> str:
    """Normalize 10/12-digit Indian phone numbers to canonical E.164 (+91XXXXXXXXXX)."""
    raw = str(phone or "").strip()
    digits = "".join(ch for ch in raw if ch.isdigit())
    if len(digits) == 10:
        return f"+91{digits}"
    if len(digits) == 12 and digits.startswith("91"):
        return f"+{digits}"
    if digits.startswith("0") and len(digits) == 11:
        return f"+91{digits[1:]}"
    return raw


async def find_driver_by_phone(phone: str, db: AsyncSession) -> Optional[Driver]:
    """Find a driver record by phone number supporting normalized variants."""
    raw = str(phone or "").strip()
    cleaned = "".join(ch for ch in raw if ch.isdigit())
    candidates = {raw, cleaned}
    if len(cleaned) >= 10:
        last10 = cleaned[-10:]
        candidates.update([last10, f"+91{last10}", f"91{last10}"])
    result = await db.execute(
        select(Driver).where(Driver.phone_number.in_(list(candidates)))
    )
    return result.scalars().first()


@router.post("/verify-invite", response_model=VerifyInviteResponse)
@limiter.limit("20/minute")
async def verify_invite(
    request: Request,
    payload: VerifyInviteRequest,
    db: AsyncSession = Depends(get_db),
) -> VerifyInviteResponse:
    """
    Verify a fleet invite token from QR code scan.
    Returns company info if the invite is valid.
    """
    token = parse_qr_token(payload.invite_token)
    result = await db.execute(
        select(FleetInvite).where(FleetInvite.invite_token == token)
    )
    invite = result.scalar_one_or_none()

    if invite is None or not invite.is_valid:
        return VerifyInviteResponse(valid=False)

    company = invite.company
    return VerifyInviteResponse(
        valid=True,
        company_name=company.company_name if company else "Unknown",
        company_id=invite.company_id,
    )


@router.post("/qr/resolve", response_model=ResolveQrResponse)
@limiter.limit("20/minute")
async def resolve_qr_code(
    request: Request,
    payload: ResolveQrRequest,
    db: AsyncSession = Depends(get_db),
    auth_driver: Optional[Driver] = Depends(get_optional_driver),
) -> ResolveQrResponse:
    """
    Validate and resolve a fleet QR credential.
    Identifies the fleet, checks validity, and determines driver assignment relation:
    - Same fleet & approved -> LOGIN
    - Different fleet -> CONFIRM_SWITCH (fleet mismatch)
    - Unauthenticated -> VERIFY_PHONE
    """
    token = parse_qr_token(payload.qr_data)
    result = await db.execute(
        select(FleetInvite).where(FleetInvite.invite_token == token)
    )
    invite = result.scalar_one_or_none()

    if invite is None or not invite.is_valid:
        return ResolveQrResponse(
            valid=False,
            action="INVALID",
            message="Invalid, expired, or revoked fleet QR code."
        )

    company = invite.company
    if company is None or company.status != CompanyStatus.ACTIVE:
        return ResolveQrResponse(
            valid=False,
            action="INVALID",
            message="The fleet associated with this QR code is inactive."
        )

    # Resolve driver strictly from authenticated session (never via unauthenticated phone guessing)
    driver = auth_driver

    # Case 1: Driver is authenticated
    if driver is not None:
        # Check if driver belongs to the scanned fleet
        if driver.company_id == invite.company_id:
            action = "LOGIN"
            if driver.verification_status == VerificationStatus.PENDING_DOCUMENTS:
                action = "PENDING_DOCUMENTS"
            elif driver.verification_status == VerificationStatus.PENDING_APPROVAL:
                action = "PENDING_APPROVAL"
            elif driver.status == DriverStatus.SUSPENDED:
                action = "BLOCKED"

            return ResolveQrResponse(
                valid=True,
                action=action,
                company_id=invite.company_id,
                company_name=company.company_name,
                invite_token=invite.invite_token,
                is_same_fleet=True,
                is_fleet_mismatch=False,
                current_company_id=driver.company_id,
                current_company_name=company.company_name,
                target_company_id=invite.company_id,
                target_company_name=company.company_name,
                driver_status=driver.status.value,
                verification_status=driver.verification_status.value if driver.verification_status else None,
                message="Driver already belongs to this fleet."
            )
        else:
            # Case 2: Driver belongs to a different fleet (Fleet Mismatch)
            transfer_res = await db.execute(
                select(DriverFleetTransfer)
                .where(
                    DriverFleetTransfer.driver_id == driver.id,
                    DriverFleetTransfer.to_company_id == invite.company_id,
                    DriverFleetTransfer.status == TransferStatus.PENDING_APPROVAL
                )
            )
            pending_transfer = transfer_res.scalars().first()

            current_comp = driver.company
            return ResolveQrResponse(
                valid=True,
                action="TRANSFER_PENDING" if pending_transfer else "CONFIRM_SWITCH",
                company_id=invite.company_id,
                company_name=company.company_name,
                invite_token=invite.invite_token,
                is_same_fleet=False,
                is_fleet_mismatch=True,
                current_company_id=driver.company_id,
                current_company_name=current_comp.company_name if current_comp else "Current Fleet",
                target_company_id=invite.company_id,
                target_company_name=company.company_name,
                driver_status=driver.status.value,
                verification_status=driver.verification_status.value if driver.verification_status else None,
                has_pending_transfer=bool(pending_transfer),
                message="Fleet switch detected. Confirmation required before transfer."
            )

    # Driver is not yet identified: prompt phone verification with fleet context
    return ResolveQrResponse(
        valid=True,
        action="VERIFY_PHONE",
        company_id=invite.company_id,
        company_name=company.company_name,
        invite_token=invite.invite_token,
        message="Fleet QR verified. Please verify mobile number to proceed."
    )


@router.post("/send-otp")
@limiter.limit("3/10minute")
async def send_otp(request: Request, payload: SendOtpRequest, db: AsyncSession = Depends(get_db)):
    """
    Send OTP to driver's phone number.
    """
    canonical_phone = _canonical_phone(payload.phone_number)
    otp_provider = get_otp_provider()
    result = await otp_provider.request_otp(canonical_phone, db=db)
    if not result.success:
        raise HTTPException(502, "Failed to send verification code. Please check phone number or retry.")
    return {
        "message": result.message,
        "req_id": result.provider_reference,
        "phone_number": canonical_phone,
        "demo_otp": "123456" if getattr(settings, 'OTP_MOCK_MODE', False) else None
    }


@router.post("/resend-otp")
@limiter.limit("3/10minute")
async def resend_driver_otp(
    request: Request,
    req_id: str = Form(...),
    channel: str = Form("SMS"),
):
    otp_provider = get_otp_provider()
    result = await otp_provider.retry_otp(req_id, channel)
    if not result.success:
        raise HTTPException(400, result.message)
    return {"message": result.message, "req_id": result.provider_reference}


@router.post("/verify-otp", response_model=VerifyOtpResponse)
@limiter.limit("5/10minute")
async def verify_otp(
    request: Request,
    payload: VerifyOtpRequest,
    db: AsyncSession = Depends(get_db),
) -> VerifyOtpResponse:
    """
    Verify OTP and authenticate/register driver.
    - Enforces MSG91 token success + identity binding
    - Links or provisions User account even for fleet-created drivers
    - Issues short-lived access_token and 30-day refresh_token
    """
    canonical_phone = _canonical_phone(payload.phone_number)
    otp_provider = get_otp_provider()

    if payload.msg91_token:
        result = await otp_provider.verify_access_token(
            payload.msg91_token,
            expected_identifier=canonical_phone,
            db=db,
        )
        if not result.success:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=result.message or "Invalid or expired OTP access token."
            )
        if result.verified_identifier:
            from services.otp_service import normalize_identifier
            ver_norm = normalize_identifier(result.verified_identifier)
            req_norm = normalize_identifier(canonical_phone)
            if len(ver_norm) >= 10 and len(req_norm) >= 10 and ver_norm[-10:] != req_norm[-10:]:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="OTP token identity mismatch.",
                    headers={"WWW-Authenticate": "Bearer"},
                )
    else:
        if not payload.req_id or not payload.otp_code:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Missing req_id or otp_code.",
            )
        # FG-SEC-002: Pre-validate identity binding before verifying OTP code
        from services.otp_service import otp_tracker
        is_bound, _ = await otp_tracker.validate_binding(payload.req_id, canonical_phone, db=db)
        if not is_bound:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid or expired OTP."
            )
        result = await otp_provider.verify_otp(payload.req_id, payload.otp_code)
        if not result.success:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=result.message
            )
        # Atomically consume transaction after code is verified
        is_consumed, _ = await otp_tracker.consume_transaction(payload.req_id, canonical_phone, db=db)
        if not is_consumed:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid or expired OTP."
            )

    # Validate invite token if provided
    invite = None
    target_company_id = None
    target_company = None
    if payload.invite_token:
        token = parse_qr_token(payload.invite_token)
        invite_result = await db.execute(
            select(FleetInvite).where(FleetInvite.invite_token == token)
        )
        invite = invite_result.scalar_one_or_none()
        if invite is None or not invite.is_valid:
            raise HTTPException(400, "Invalid or expired invite")
        target_company_id = invite.company_id
        target_company = invite.company
        if target_company is None or target_company.status != CompanyStatus.ACTIVE:
            raise HTTPException(400, "The fleet associated with this QR code is inactive.")

    # Find driver by normalized phone number
    driver = await find_driver_by_phone(canonical_phone, db)

    is_new = driver is None

    if is_new and not target_company_id:
        raise HTTPException(
            status_code=404,
            detail="No driver profile found. Please scan a fleet QR code to join."
        )

    if is_new:
        # Create new user and driver under target_company_id
        disambiguated_phone = f"{canonical_phone}_d{target_company_id}"
        cleaned_digits = "".join(ch for ch in canonical_phone if ch.isdigit())
        phone_candidates = {canonical_phone, disambiguated_phone}
        if len(cleaned_digits) >= 10:
            last10 = cleaned_digits[-10:]
            phone_candidates.update([last10, f"91{last10}", f"+91{last10}"])

        user_result = await db.execute(
            select(User).where(User.mobile_number.in_(list(phone_candidates)))
        )
        existing_users = user_result.scalars().all()
        user_map = {u.mobile_number: u for u in existing_users}

        user = None
        if disambiguated_phone in user_map:
            user = user_map[disambiguated_phone]
        elif existing_users:
            primary_user = existing_users[0]
            if primary_user.company_id == target_company_id and primary_user.role == UserRole.DRIVER:
                user = primary_user
            else:
                user = User(
                    company_id=target_company_id,
                    full_name=canonical_phone,
                    mobile_number=disambiguated_phone,
                    password_hash=hash_password(secrets.token_urlsafe(24)),
                    role=UserRole.DRIVER,
                    is_active=False,
                )
                db.add(user)
                try:
                    async with db.begin_nested():
                        await db.flush()
                except IntegrityError:
                    user_result = await db.execute(
                        select(User).where(User.mobile_number == disambiguated_phone)
                    )
                    user = user_result.scalar_one()
        else:
            user = User(
                company_id=target_company_id,
                full_name=canonical_phone,
                mobile_number=canonical_phone,
                password_hash=hash_password(secrets.token_urlsafe(24)),
                role=UserRole.DRIVER,
                is_active=False,
            )
            db.add(user)
            try:
                async with db.begin_nested():
                    await db.flush()
            except IntegrityError:
                user_result = await db.execute(
                    select(User).where(User.mobile_number == canonical_phone)
                )
                user = user_result.scalar_one()

        driver = Driver(
            name=canonical_phone,
            phone_number=canonical_phone,
            company_id=target_company_id,
            user_id=user.id,
            status=DriverStatus.INACTIVE,
            verification_status=VerificationStatus.PENDING_DOCUMENTS,
            origin_type="driver_app",
        )
        db.add(driver)
        try:
            async with db.begin_nested():
                await db.flush()
        except IntegrityError:
            driver = await find_driver_by_phone(canonical_phone, db)

        if invite is not None:
            claimed = (
                await db.execute(
                    update(FleetInvite)
                    .where(
                        FleetInvite.id == invite.id,
                        FleetInvite.is_active == True,
                        or_(FleetInvite.max_uses.is_(None), FleetInvite.use_count < FleetInvite.max_uses),
                    )
                    .values(use_count=FleetInvite.use_count + 1)
                    .returning(FleetInvite.id)
                )
            ).scalar_one_or_none()
            if claimed is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Fleet invite QR code has reached its usage limit or was revoked.",
                )

        active_company_id = target_company_id
        is_mismatch = False
        target_comp_name = target_company.company_name if target_company else None
        current_comp_name = target_comp_name
        has_pending = False
    else:
        # Ensure existing fleet-created driver always has a linked User row
        if not driver.user_id:
            disambig = f"{canonical_phone}_d{driver.company_id or 0}"
            existing_user_res = await db.execute(
                select(User).where(
                    User.mobile_number.in_([canonical_phone, driver.phone_number, disambig]),
                    User.role == UserRole.DRIVER,
                )
            )
            linked_user = existing_user_res.scalars().first()
            if linked_user is None:
                linked_user = User(
                    company_id=driver.company_id,
                    full_name=driver.name or canonical_phone,
                    mobile_number=disambig if driver.company_id else canonical_phone,
                    password_hash=hash_password(secrets.token_urlsafe(24)),
                    role=UserRole.DRIVER,
                    is_active=(driver.status == DriverStatus.ACTIVE),
                )
                db.add(linked_user)
                try:
                    async with db.begin_nested():
                        await db.flush()
                except IntegrityError:
                    res_retry = await db.execute(select(User).where(User.mobile_number == disambig))
                    linked_user = res_retry.scalar_one()
            driver.user_id = linked_user.id
            await db.flush()

        # Existing driver
        active_company_id = driver.company_id
        current_comp_name = driver.company.company_name if driver.company else None
        target_comp_name = target_company.company_name if target_company else None

        # Check for fleet mismatch if invite was provided
        if target_company_id is not None and driver.company_id != target_company_id:
            is_mismatch = True

            # Check for existing pending transfer
            trans_res = await db.execute(
                select(DriverFleetTransfer).where(
                    DriverFleetTransfer.driver_id == driver.id,
                    DriverFleetTransfer.to_company_id == target_company_id,
                    DriverFleetTransfer.status == TransferStatus.PENDING_APPROVAL
                )
            )
            has_pending = trans_res.scalars().first() is not None
        else:
            is_mismatch = False
            has_pending = False
            if target_company_id is not None and invite is not None:
                claimed = (
                    await db.execute(
                        update(FleetInvite)
                        .where(
                            FleetInvite.id == invite.id,
                            FleetInvite.is_active == True,
                            or_(FleetInvite.max_uses.is_(None), FleetInvite.use_count < FleetInvite.max_uses),
                        )
                        .values(use_count=FleetInvite.use_count + 1)
                        .returning(FleetInvite.id)
                    )
                ).scalar_one_or_none()
                if claimed is None:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Fleet invite QR code has reached its usage limit or was revoked.",
                    )

    if driver.status == DriverStatus.SUSPENDED:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your driver account has been suspended by fleet administration.",
        )

    # Generate JWT access + refresh session for driver
    from datetime import timedelta
    from models.auth_session import AuthSession
    jti = secrets.token_urlsafe(24)
    session = AuthSession(
        user_id=driver.user_id,
        company_id=active_company_id or 0,
        session_jti=jti,
        remember_me=True,
        expires_at=datetime.now(tz=timezone.utc) + timedelta(days=settings.REMEMBER_ME_EXPIRE_DAYS),
    )
    db.add(session)

    if active_company_id:
        from services.audit_service import record_driver_audit_event
        await record_driver_audit_event(
            db,
            driver=driver,
            company_id_override=active_company_id,
            action="OTP_VERIFIED",
            category="AUTH_SECURITY",
            resource_type="USER_AUTH",
            resource_id=str(driver.id),
            new_value={"is_new_driver": is_new, "is_fleet_mismatch": is_mismatch},
        )

    token_claims = {
        "sub": str(driver.user_id),
        "company_id": active_company_id,
        "role": UserRole.DRIVER.value,
        "driver_id": driver.id,
        "jti": jti,
        "remember_me": True,
    }
    access_ttl_min = settings.ACCESS_TOKEN_EXPIRE_MINUTES
    token = create_access_token(
        data={**token_claims, "type": "access"},
        expires_delta=timedelta(minutes=access_ttl_min),
    )
    refresh_tok = create_access_token(
        data={**token_claims, "type": "refresh"},
        expires_delta=timedelta(days=settings.REMEMBER_ME_EXPIRE_DAYS),
    )

    await db.commit()

    return VerifyOtpResponse(
        access_token=token,
        refresh_token=refresh_tok,
        expires_in=access_ttl_min * 60,
        driver_id=driver.id,
        is_new_driver=is_new,
        verification_status=driver.verification_status.value if driver.verification_status else None,
        driver_status=driver.status.value,
        company_id=active_company_id,
        company_name=current_comp_name,
        is_fleet_mismatch=is_mismatch if not is_new else False,
        current_company_id=active_company_id,
        current_company_name=current_comp_name,
        target_company_id=target_company_id if is_mismatch else None,
        target_company_name=target_comp_name if is_mismatch else None,
        has_pending_transfer=has_pending,
    )


@router.post("/refresh-token")
@limiter.limit("30/minute")
async def refresh_driver_token(
    request: Request,
    payload: RefreshTokenRequest,
    db: AsyncSession = Depends(get_db),
):
    """Refresh an expired or expiring driver access token using a valid refresh token."""
    from services.auth_service import refresh_access_token
    token_resp = await refresh_access_token(payload.refresh_token, db)
    decoded = decode_access_token(token_resp.access_token) or {}
    sub = decoded.get("sub")
    driver_id = None
    if sub:
        drv = (await db.execute(select(Driver).where(Driver.user_id == int(sub)))).scalar_one_or_none()
        if drv:
            driver_id = drv.id
    await db.commit()
    return {
        "access_token": token_resp.access_token,
        "refresh_token": token_resp.refresh_token,
        "token_type": token_resp.token_type,
        "expires_in": settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        "driver_id": driver_id,
    }


@router.post("/fleet-transfer", response_model=FleetTransferResponse)
async def create_fleet_transfer(
    payload: CreateFleetTransferRequest,
    driver: Driver = Depends(get_onboarding_driver),
    db: AsyncSession = Depends(get_db),
) -> FleetTransferResponse:
    """
    Start a new fleet transfer request for an existing driver to switch fleets.
    - Validates target company and invite token.
    - Ensures no concurrent conflicting pending transfers.
    - Reuses existing verified documents for the target company.
    - Marks transfer as PENDING_APPROVAL without modifying current active assignment.
    """
    if driver.company_id == payload.target_company_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Driver is already assigned to this fleet."
        )

    # Validate invite token
    token = parse_qr_token(payload.invite_token)
    invite_result = await db.execute(
        select(FleetInvite).where(
            FleetInvite.invite_token == token,
            FleetInvite.company_id == payload.target_company_id
        )
    )
    invite = invite_result.scalar_one_or_none()
    if not invite or not invite.is_valid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired fleet invite QR code for target fleet."
        )

    # Validate target company
    target_comp = await db.get(Company, payload.target_company_id)
    if not target_comp or target_comp.status != CompanyStatus.ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Target fleet company is inactive or not found."
        )

    # Check for existing pending transfers
    existing_transfers_res = await db.execute(
        select(DriverFleetTransfer).where(
            DriverFleetTransfer.driver_id == driver.id,
            DriverFleetTransfer.status == TransferStatus.PENDING_APPROVAL
        )
    )
    existing_transfers = existing_transfers_res.scalars().all()
    for existing in existing_transfers:
        if existing.to_company_id == payload.target_company_id:
            from_comp_name = driver.company.company_name if driver.company else "Unknown"
            return FleetTransferResponse(
                id=existing.id,
                driver_id=driver.id,
                from_company_id=driver.company_id or 0,
                from_company_name=from_comp_name,
                to_company_id=target_comp.id,
                to_company_name=target_comp.company_name,
                status=existing.status.value,
                created_at=existing.created_at,
                message="Fleet transfer request is already pending approval."
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A transfer request to another fleet is already pending. Please cancel it before requesting a new transfer."
            )

    # Create transfer request
    transfer = DriverFleetTransfer(
        driver_id=driver.id,
        from_company_id=driver.company_id or 0,
        to_company_id=payload.target_company_id,
        invite_token=token,
        status=TransferStatus.PENDING_APPROVAL,
    )
    db.add(transfer)
    invite.use_count += 1

    # Reuse existing verified documents for target company by copying into target tenant namespace
    from models.document import Document, DocumentVerificationStatus
    from services.file_upload_service import storage_service
    doc_res = await db.execute(
        select(Document).where(
            Document.target_id == str(driver.id),
            Document.target_type == "DRIVER"
        ).order_by(Document.created_at.desc())
    )
    docs = doc_res.scalars().all()
    copied_cats = set()
    for doc in docs:
        if doc.category and doc.category not in copied_cats:
            copied_cats.add(doc.category)
            if doc.verification_status == DocumentVerificationStatus.APPROVED:
                new_storage_path = doc.storage_path
                if doc.storage_path and not storage_service._is_valid_storage_path(
                    doc.storage_path, expected_company_id=payload.target_company_id
                ):
                    copied_path = await storage_service.copy_to_company(
                        doc.storage_path, target_company_id=payload.target_company_id
                    )
                    if not copied_path:
                        continue
                    new_storage_path = copied_path
                reused_doc = Document(
                    company_id=payload.target_company_id,
                    target_id=str(driver.id),
                    target_type="DRIVER",
                    category=doc.category,
                    original_filename=doc.original_filename,
                    storage_path=new_storage_path,
                    mime_type=doc.mime_type,
                    status=doc.status,
                    verification_status=DocumentVerificationStatus.APPROVED,
                    expiry_date=doc.expiry_date,
                    is_non_expiring=doc.is_non_expiring,
                    non_expiring_justification=doc.non_expiring_justification,
                    document_metadata=doc.document_metadata,
                    uploaded_by=f"driver_transfer_{driver.id}",
                )
                db.add(reused_doc)

    # Notify target company admins
    notification = Notification(
        category=NotificationCategory.SYSTEM,
        title="Driver Fleet Transfer Request",
        description=f"Driver {driver.name} has requested to transfer into your fleet.",
        company_id=payload.target_company_id,
    )
    db.add(notification)

    await db.flush()
    from services.audit_service import record_driver_audit_event
    await record_driver_audit_event(
        db,
        driver=driver,
        company_id_override=payload.target_company_id,
        action="FLEET_TRANSFER_REQUESTED",
        category="FLEET_OPERATIONS",
        resource_type="FLEET_TRANSFER",
        resource_id=str(transfer.id),
        new_value={"from_company_id": transfer.from_company_id, "to_company_id": payload.target_company_id},
    )
    await db.commit()
    await db.refresh(transfer)

    from_comp_name = driver.company.company_name if driver.company else "Unknown"
    return FleetTransferResponse(
        id=transfer.id,
        driver_id=driver.id,
        from_company_id=transfer.from_company_id,
        from_company_name=from_comp_name,
        to_company_id=target_comp.id,
        to_company_name=target_comp.company_name,
        status=transfer.status.value,
        created_at=transfer.created_at,
        message="Fleet transfer request submitted successfully. Awaiting fleet manager approval."
    )


@router.post("/fleet-transfer/{transfer_id}/cancel")
async def cancel_fleet_transfer(
    transfer_id: int,
    driver: Driver = Depends(get_onboarding_driver),
    db: AsyncSession = Depends(get_db),
):
    """
    Cancel an existing pending fleet transfer request.
    Preserves current fleet assignment completely.
    """
    result = await db.execute(
        select(DriverFleetTransfer).where(
            DriverFleetTransfer.id == transfer_id,
            DriverFleetTransfer.driver_id == driver.id,
        )
    )
    transfer = result.scalar_one_or_none()
    if not transfer:
        raise HTTPException(status_code=404, detail="Fleet transfer request not found.")

    if transfer.status != TransferStatus.PENDING_APPROVAL:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot cancel transfer in '{transfer.status.value}' state."
        )

    transfer.status = TransferStatus.CANCELLED
    await db.commit()

    return {"message": "Fleet transfer request cancelled successfully."}


# ==========================================================================
# Profile Endpoints
# ==========================================================================

from sqlalchemy.exc import IntegrityError

@router.post("/register", response_model=DriverProfileResponse)
async def register_driver_profile(
    payload: DriverProfileRequest,
    driver: Driver = Depends(get_onboarding_driver),
    db: AsyncSession = Depends(get_db),
):
    """
    Complete driver profile registration after OTP verification.
    Updates driver name, license, aadhaar, and sets status to PENDING_DOCUMENTS.
    """
    driver.name = payload.name
    if payload.age:
        driver.age = payload.age
    if payload.license_number:
        driver.license_number = payload.license_number
    if payload.aadhaar_number:
        driver.aadhaar_number = payload.aadhaar_number
    if payload.employee_id:
        driver.employee_id = payload.employee_id

    # Update linked user name
    if driver.user_id:
        user = await db.get(User, driver.user_id)
        if user:
            user.full_name = payload.name

    if driver.verification_status in (None, VerificationStatus.REJECTED):
        driver.verification_status = VerificationStatus.PENDING_DOCUMENTS

    from services.document_link_service import promote_staged_upload
    if payload.dl_staged_upload_id:
        await promote_staged_upload(
            db,
            org_id=driver.company_id,
            upload_id=payload.dl_staged_upload_id,
            entity_type="DRIVER",
            entity_id=driver.id,
            doc_type="DL",
            uploaded_by=f"driver_{driver.id}",
            document_number=payload.license_number,
        )
    if payload.aadhaar_staged_upload_id:
        await promote_staged_upload(
            db,
            org_id=driver.company_id,
            upload_id=payload.aadhaar_staged_upload_id,
            entity_type="DRIVER",
            entity_id=driver.id,
            doc_type="AADHAAR",
            uploaded_by=f"driver_{driver.id}",
            document_number=payload.aadhaar_number,
        )
    if payload.staged_upload_id and not payload.dl_staged_upload_id:
        await promote_staged_upload(
            db,
            org_id=driver.company_id,
            upload_id=payload.staged_upload_id,
            entity_type="DRIVER",
            entity_id=driver.id,
            doc_type="DL",
            uploaded_by=f"driver_{driver.id}",
            document_number=payload.license_number,
        )

    from services.audit_service import record_driver_audit_event
    await record_driver_audit_event(
        db,
        driver=driver,
        action="DRIVER_SELF_REGISTERED",
        category="FLEET_OPERATIONS",
        resource_type="DRIVER",
        resource_id=str(driver.id),
        new_value={"name": driver.name, "verification_status": driver.verification_status.value if driver.verification_status else None},
    )
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The provided License Number or Aadhaar Number is already registered."
        )

    await db.refresh(driver)

    response = _driver_to_response(driver)
    response.assigned_vehicle = await _get_assigned_vehicle(driver.id, db)
    return response


@router.post("/upload-document")
async def upload_document(
    document_type: str = Form(..., description="license_front, license_back, aadhaar_front, aadhaar_back, selfie, signature, pod_photo, invoice, receipt"),
    file: Optional[UploadFile] = File(None),
    staged_upload_id: Optional[str] = Form(None),
    expiry_date: Optional[str] = Form(None),
    is_non_expiring: bool = Form(False),
    non_expiring_justification: Optional[str] = Form(None),
    document_number: Optional[str] = Form(None),
    trip_id: Optional[int] = Form(None, description="Required for trip/POD artifacts (signature, pod_photo, invoice, receipt, trip selfie)"),
    driver: Driver = Depends(get_onboarding_driver),
    db: AsyncSession = Depends(get_db),
):
    """
    Upload a driver KYC document or trip-specific delivery/POD artifact.
    Strictly separates permanent driver KYC records (target_type='DRIVER') from
    trip artifacts (target_type='TRIP' or 'TRIP_PENDING').
    """
    try:
        logger.info(f"[UPLOAD DEBUG] doc upload type={document_type} driver={driver.id} trip_id={trip_id}")

        kyc_types = ["license_front", "license_back", "aadhaar_front", "aadhaar_back", "selfie"]
        pod_types = ["signature", "pod_photo", "invoice", "receipt"]
        valid_types = kyc_types + pod_types
        if document_type not in valid_types:
            raise HTTPException(400, f"Invalid document type. Must be one of: {valid_types}")

        is_trip_artifact = (document_type in pod_types) or (document_type == "selfie" and trip_id is not None)
        if is_trip_artifact:
            from models.trip_domain import Trip
            from models.document import Document, DocumentStorageStatus, DocumentVerificationStatus
            from services.document_taxonomy import resolve_storage_folder, resolve_trip_group

            cat_map = {
                "signature": "RECEIVER_SIGNATURE",
                "pod_photo": "DELIVERY_PHOTO",
                "invoice": "INVOICE",
                "receipt": "RECEIPT",
                "selfie": "TRIP_SELFIE",
            }
            canon_cat = cat_map.get(document_type, document_type.upper())

            validated_trip_id: Optional[int] = None
            if trip_id is not None:
                trip = await db.get(Trip, trip_id)
                if not trip or trip.company_id != driver.company_id or trip.driver_id != driver.id:
                    raise HTTPException(403, "Cannot upload trip artifact for an unassigned or invalid trip.")
                validated_trip_id = trip.id

            folder = (
                resolve_storage_folder("TRIP", str(validated_trip_id), canon_cat)
                if validated_trip_id is not None
                else f"trips/staging_driver_{driver.id}"
            )

            import os
            ext = os.path.splitext(file.filename or "")[1].lower() or ".png"
            if ext == ".jpeg":
                ext = ".jpg"
            storage_filename = f"{uuid.uuid4().hex}{ext}"
            storage_path, file_size, sha256_hex = await storage_service.upload_file_with_metadata(
                file=file,
                folder=folder,
                filename=storage_filename,
                company_id=driver.company_id,
            )
            signed_url = await storage_service.create_signed_url_async(
                storage_path, expected_company_id=driver.company_id
            ) or storage_path

            doc_record = Document(
                id=uuid.uuid4(),
                original_filename=file.filename or f"{canon_cat.lower()}{ext}",
                mime_type=file.content_type or ("image/jpeg" if ext == ".jpg" else "image/png"),
                storage_path=storage_path,
                status=DocumentStorageStatus.AVAILABLE,
                verification_status=DocumentVerificationStatus.APPROVED,
                uploaded_by=f"driver_{driver.id}",
                company_id=driver.company_id,
                name=f"{canon_cat.replace('_', ' ').title()}",
                category=canon_cat,
                is_non_expiring=True,
                non_expiring_justification="Trip delivery/POD operational evidence",
                target_id=str(validated_trip_id) if validated_trip_id is not None else None,
                target_type="TRIP" if validated_trip_id is not None else "TRIP_PENDING",
                trip_id=validated_trip_id,
                driver_id=driver.id,
                document_group=resolve_trip_group(canon_cat),
                file_size=file_size,
                checksum_sha256=sha256_hex,
                is_current=True,
                is_generated=False,
                needs_manual_review=False,
                document_status=(
                    ("CAPTURED" if "SIGNATURE" in canon_cat or canon_cat == "TRIP_SELFIE" else "UPLOADED")
                    if validated_trip_id is not None
                    else "PENDING_TRIP_LINK"
                ),
            )
            db.add(doc_record)
            await db.commit()

            logger.info(f"[TRIP ARTIFACT UPLOAD] {canon_cat} stored -> {storage_path} (trip={validated_trip_id})")
            return {
                "message": f"{document_type} uploaded successfully",
                "url": signed_url,
                "raw_path": storage_path,
                "document_id": str(doc_record.id),
                "trip_id": validated_trip_id,
                "verification_status": driver.verification_status.value if driver.verification_status else None,
                "extracted_fields": None,
            }

        if staged_upload_id and file is None:
            from services.document_link_service import promote_staged_upload
            from services.document_expiry_service import parse_date_safe, validate_expiry_or_raise

            norm_exp_staged: Optional[str] = None
            if document_type in ("license_front", "license_back"):
                norm_exp_staged, _ = validate_expiry_or_raise(
                    expiry_date=expiry_date,
                    is_non_expiring=False,
                    user_role=UserRole.DRIVER,
                )
            elif expiry_date:
                norm_exp_staged, _ = validate_expiry_or_raise(expiry_date=expiry_date, is_non_expiring=False)

            doc_row = await promote_staged_upload(
                db,
                org_id=driver.company_id,
                upload_id=staged_upload_id,
                entity_type="DRIVER",
                entity_id=driver.id,
                doc_type=document_type,
                uploaded_by=f"driver_{driver.id}",
                expiry_date=norm_exp_staged,
                document_number=document_number,
            )
            if document_type in ("license_front", "license_back") and norm_exp_staged:
                parsed_lic = parse_date_safe(norm_exp_staged)
                if parsed_lic:
                    driver.license_valid_until = parsed_lic
            if document_number and document_type in ("license_front", "license_back") and not driver.license_number:
                driver.license_number = document_number
            elif document_number and document_type in ("aadhaar_front", "aadhaar_back") and not driver.aadhaar_number:
                driver.aadhaar_number = document_number

            from models.document import Document, DocumentVerificationStatus
            all_docs_result = await db.execute(
                select(Document)
                .where(Document.target_id == str(driver.id))
                .where(Document.target_type == "DRIVER")
                .where(Document.company_id == driver.company_id)
                .order_by(desc(Document.created_at))
            )
            all_docs = all_docs_result.scalars().all()
            latest_by_category = {}
            for d in all_docs:
                if d.category and d.category not in latest_by_category:
                    latest_by_category[d.category] = d
            required_categories = ["license_front", "license_back", "aadhaar_front", "aadhaar_back", "selfie"]
            has_all_required = all(latest_by_category.get(cat) is not None for cat in required_categories)
            any_latest_rejected = any(
                latest_by_category.get(cat) is not None
                and latest_by_category[cat].verification_status == DocumentVerificationStatus.REJECTED
                for cat in required_categories
            )
            if has_all_required:
                driver.verification_status = VerificationStatus.PENDING_APPROVAL
            elif any_latest_rejected:
                driver.verification_status = VerificationStatus.REJECTED
            else:
                driver.verification_status = VerificationStatus.PENDING_DOCUMENTS

            await db.commit()
            await db.refresh(driver)
            signed_url = storage_service.create_signed_url(
                doc_row.storage_path, expected_company_id=driver.company_id
            ) or doc_row.storage_path
            return {
                "message": f"{document_type} uploaded successfully",
                "url": signed_url,
                "verification_status": driver.verification_status.value if driver.verification_status else None,
                "extracted_fields": doc_row.document_metadata,
            }

        if file is None:
            raise HTTPException(status_code=400, detail="Either file or staged_upload_id is required.")

        from services.unified_pipeline_service import UnifiedPipelineService
        from services.document_expiry_service import parse_date_safe, validate_expiry_or_raise
        from models.operational_event import EntityType

        norm_exp: Optional[str] = None
        final_non_expiring = bool(is_non_expiring)
        final_justification = non_expiring_justification

        if document_type in ("selfie", "aadhaar_front", "aadhaar_back"):
            if not expiry_date:
                final_non_expiring = True
                final_justification = final_justification or (
                    "Driver verification selfie" if document_type == "selfie" else "Permanent national identity KYC record"
                )
            else:
                norm_exp, _ = validate_expiry_or_raise(expiry_date=expiry_date, is_non_expiring=False)
        elif document_type in ("license_front", "license_back"):
            # Enforce mandatory expiry_date on driving license uploads (accepting non-expiring only via admin)
            norm_exp, _ = validate_expiry_or_raise(
                expiry_date=expiry_date,
                is_non_expiring=False,
                user_role=UserRole.DRIVER,
            )

        pipeline = UnifiedPipelineService(db)

        url, extracted_fields = await pipeline.process_document(
            file=file,
            document_type=document_type,
            entity_type=EntityType.DRIVER,
            entity_id=str(driver.id),
            uploaded_by=f"driver_{driver.id}",
            company_id=driver.company_id,
            category=document_type,
            expiry_date=norm_exp,
            is_non_expiring=final_non_expiring,
            non_expiring_justification=final_justification,
            document_number=document_number,
        )

        if document_type in kyc_types:
            setattr(driver, f"{document_type}_url", url)
            if document_type in ("license_front", "license_back") and norm_exp:
                parsed_lic = parse_date_safe(norm_exp)
                if parsed_lic:
                    driver.license_valid_until = parsed_lic
            if document_number and document_type in ("license_front", "license_back") and not driver.license_number:
                driver.license_number = document_number
            elif document_number and document_type in ("aadhaar_front", "aadhaar_back") and not driver.aadhaar_number:
                driver.aadhaar_number = document_number

            # Check driver verification status by looking at the latest document in each category
            from models.document import Document, DocumentVerificationStatus

            all_docs_result = await db.execute(
                select(Document)
                .where(Document.target_id == str(driver.id))
                .where(Document.target_type == "DRIVER")
                .where(Document.company_id == driver.company_id)
                .order_by(desc(Document.created_at))
            )
            all_docs = all_docs_result.scalars().all()

            latest_by_category = {}
            for d in all_docs:
                if d.category and d.category not in latest_by_category:
                    latest_by_category[d.category] = d

            required_categories = ["license_front", "license_back", "aadhaar_front", "aadhaar_back", "selfie"]

            all_required_approved = True
            any_latest_rejected = False
            has_all_required = True

            for cat in required_categories:
                latest_doc = latest_by_category.get(cat)
                if not latest_doc:
                    has_all_required = False
                    all_required_approved = False
                    continue
                if latest_doc.verification_status != DocumentVerificationStatus.APPROVED:
                    all_required_approved = False
                if latest_doc.verification_status == DocumentVerificationStatus.REJECTED:
                    any_latest_rejected = True

            if has_all_required and all_required_approved:
                driver.verification_status = VerificationStatus.PENDING_APPROVAL
            elif any_latest_rejected:
                driver.verification_status = VerificationStatus.REJECTED
            elif has_all_required:
                driver.verification_status = VerificationStatus.PENDING_APPROVAL
            else:
                driver.verification_status = VerificationStatus.PENDING_DOCUMENTS

            await db.commit()
            await db.refresh(driver)
            logger.info("[UPLOAD DEBUG] database insert/update completed")

        signed_url = storage_service.create_signed_url(url, expected_company_id=driver.company_id) or url

        result = {
            "message": f"{document_type} uploaded successfully",
            "url": signed_url,
            "verification_status": driver.verification_status.value if driver.verification_status else None,
            "extracted_fields": extracted_fields
        }
        logger.info("[UPLOAD DEBUG] RESPONSE SUCCESS")
        return result

    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"[UPLOAD DEBUG] EXCEPTION\nexception class: {e.__class__.__name__}\nexception message: {str(e)}")
        raise HTTPException(500, "Failed to upload and process document")

@router.get("/documents", response_model=list[DocumentResponse])
async def get_my_documents(
    driver: Driver = Depends(get_onboarding_driver),
    db: AsyncSession = Depends(get_db),
):
    """
    Get the latest documents for each category for the current driver.
    Provides document status and rejection reasons if any.
    """
    from models.document import Document
    from services.file_upload_service import storage_service
    from services.document_taxonomy import is_trip_specific_category

    result = await db.execute(
        select(Document)
        .where(
            Document.target_id == str(driver.id),
            Document.target_type == "DRIVER",
            Document.trip_id.is_(None),
            Document.needs_manual_review == False,
            Document.is_current == True,
        )
        .order_by(desc(Document.created_at))
    )
    all_docs = [
        d for d in result.scalars().all()
        if not is_trip_specific_category(d.category)
    ]

    # Only return the latest document per category
    latest_by_category = {}
    for d in all_docs:
        if d.category and d.category not in latest_by_category:
            latest_by_category[d.category] = d

    from services.document_service import enrich_document_response
    results = []
    for doc in latest_by_category.values():
        signed_url = storage_service.create_signed_url(
            doc.storage_path, expected_company_id=doc.company_id or driver.company_id
        )
        results.append(enrich_document_response(doc, signed_url))

    return results



@router.post("/face-verify", response_model=FaceVerifyResponse)
async def face_verify(
    driver: Driver = Depends(get_onboarding_driver),
    db: AsyncSession = Depends(get_db),
):
    """
    Selfie-to-license face verification.

    Demo: simulates verification with 95% confidence.
    Production: integrate with face comparison AI (AWS Rekognition, etc.)
    """
    if not driver.selfie_url or not driver.license_front_url:
        raise HTTPException(400, "Selfie and license front must be uploaded first")

    # Demo: simulate face verification
    driver.face_verified = True
    await db.commit()

    logger.info(f"[DEMO] Face verification passed for driver {driver.id}")

    return FaceVerifyResponse(
        verified=True,
        confidence=0.95,
        message="Face verification successful",
    )


@router.get("/profile", response_model=DriverProfileResponse)
async def get_driver_profile(
    driver: Driver = Depends(get_onboarding_driver),
    db: AsyncSession = Depends(get_db),
):
    """Get driver profile with approval status and pending transfer."""
    response = _driver_to_response(driver)
    response.assigned_vehicle = await _get_assigned_vehicle(driver.id, db)
    response.pending_transfer = await _get_pending_transfer(driver.id, db)
    return response


@router.get("/me", response_model=DriverProfileResponse)
async def get_driver_me(
    driver: Driver = Depends(get_onboarding_driver),
    db: AsyncSession = Depends(get_db),
):
    """Authoritative driver profile endpoint including fleet and pending transfer."""
    response = _driver_to_response(driver)
    response.assigned_vehicle = await _get_assigned_vehicle(driver.id, db)
    response.pending_transfer = await _get_pending_transfer(driver.id, db)
    return response


@router.patch("/profile", response_model=DriverProfileResponse)
async def update_driver_profile(
    payload: DriverProfileRequest,
    driver: Driver = Depends(get_onboarding_driver),
    db: AsyncSession = Depends(get_db),
):
    """Update driver profile details."""
    if payload.name:
        driver.name = payload.name
    if payload.license_number:
        driver.license_number = payload.license_number

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The provided License Number is already registered."
        )

    await db.refresh(driver)
    response = _driver_to_response(driver)
    response.assigned_vehicle = await _get_assigned_vehicle(driver.id, db)
    return response


@router.put("/fcm-token")
async def update_fcm_token(
    payload: FcmTokenRequest,
    driver: Driver = Depends(get_onboarding_driver),
    db: AsyncSession = Depends(get_db),
):
    """Update driver's FCM push notification token."""
    driver.fcm_token = payload.fcm_token
    await db.commit()
    return {"message": "FCM token updated"}


# ==========================================================================
# Duty Management
# ==========================================================================

@router.post("/duty/start")
async def start_duty(
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
):
    """Start driver's duty shift."""
    driver.duty_status = DutyStatus.ON_DUTY
    from services.audit_service import record_driver_audit_event
    await record_driver_audit_event(
        db, driver=driver, action="DRIVER_DUTY_CHANGED", category="FLEET_OPERATIONS",
        resource_type="DRIVER", resource_id=str(driver.id), new_value={"duty_status": "ON_DUTY"},
    )
    await db.commit()

    logger.info(f"Driver {driver.id} started duty")
    return {"message": "Duty started", "duty_status": "ON_DUTY"}


@router.post("/duty/end")
async def end_duty(
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
):
    """End driver's duty shift."""
    driver.duty_status = DutyStatus.OFF_DUTY
    from services.audit_service import record_driver_audit_event
    await record_driver_audit_event(
        db, driver=driver, action="DRIVER_DUTY_CHANGED", category="FLEET_OPERATIONS",
        resource_type="DRIVER", resource_id=str(driver.id), new_value={"duty_status": "OFF_DUTY"},
    )
    await db.commit()

    logger.info(f"Driver {driver.id} ended duty")
    return {"message": "Duty ended", "duty_status": "OFF_DUTY"}


@router.post("/duty/break")
async def start_break(
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
):
    """Start a break during duty."""
    driver.duty_status = DutyStatus.ON_BREAK
    await db.commit()

    return {"message": "Break started", "duty_status": "ON_BREAK"}


@router.post("/duty/resume")
async def resume_duty(
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
):
    """Resume duty after break."""
    driver.duty_status = DutyStatus.ON_DUTY
    await db.commit()

    return {"message": "Duty resumed", "duty_status": "ON_DUTY"}


# ==========================================================================
# Helpers
# ==========================================================================

def _driver_to_response(driver: Driver) -> DriverProfileResponse:
    """Convert Driver ORM to response schema, resolving signed URLs."""
    from services.file_upload_service import storage_service

    return DriverProfileResponse(
        id=driver.id,
        name=driver.name,
        phone_number=driver.phone_number,
        age=driver.age,
        avatar_url=storage_service.create_signed_url(
            driver.avatar_url or driver.selfie_url, expected_company_id=driver.company_id
        ),
        company_id=driver.company_id,
        company_name=driver.company.company_name if driver.company else None,
        license_number=driver.license_number,
        license_front_url=storage_service.create_signed_url(
            driver.license_front_url, expected_company_id=driver.company_id
        ),
        license_back_url=storage_service.create_signed_url(
            driver.license_back_url, expected_company_id=driver.company_id
        ),
        aadhaar_front_url=storage_service.create_signed_url(
            driver.aadhaar_front_url, expected_company_id=driver.company_id
        ),
        aadhaar_back_url=storage_service.create_signed_url(
            driver.aadhaar_back_url, expected_company_id=driver.company_id
        ),
        selfie_url=storage_service.create_signed_url(
            driver.selfie_url, expected_company_id=driver.company_id
        ),
        verification_status=driver.verification_status.value if driver.verification_status else None,
        face_verified=driver.face_verified,
        duty_status=driver.duty_status.value if driver.duty_status else None,
        driver_score=driver.driver_score,
        status=driver.status.value,
        assigned_vehicle=None, # Populated below if vehicle is passed or queried
    )

async def _get_assigned_vehicle(driver_id: int, db: AsyncSession) -> Optional[str]:
    """Helper to get registration number of currently assigned vehicle."""
    from sqlalchemy import select
    from models.vehicle_domain import Vehicle
    result = await db.execute(
        select(Vehicle).where(Vehicle.assigned_driver_id == driver_id).limit(1)
    )
    vehicle = result.scalar_one_or_none()
    return vehicle.registration_number if vehicle else None


async def _get_pending_transfer(driver_id: int, db: AsyncSession) -> Optional[Dict[str, Any]]:
    """Helper to get any pending fleet transfer for this driver."""
    result = await db.execute(
        select(DriverFleetTransfer)
        .where(
            DriverFleetTransfer.driver_id == driver_id,
            DriverFleetTransfer.status == TransferStatus.PENDING_APPROVAL
        )
        .order_by(DriverFleetTransfer.created_at.desc())
        .limit(1)
    )
    transfer = result.scalar_one_or_none()
    if not transfer:
        return None
    return {
        "id": transfer.id,
        "from_company_id": transfer.from_company_id,
        "from_company_name": transfer.from_company.company_name if transfer.from_company else "Unknown",
        "to_company_id": transfer.to_company_id,
        "to_company_name": transfer.to_company.company_name if transfer.to_company else "Unknown",
        "status": transfer.status.value,
        "created_at": transfer.created_at.isoformat() if transfer.created_at else None,
    }
