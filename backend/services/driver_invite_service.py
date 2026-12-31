"""
FleetGuard — Driver Invite Service

Handles creation, listing, revocation, public validation, and atomic OTP-bound
acceptance of short-code / QR driver onboarding invites with PostgreSQL RLS
tenant context binding.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import HTTPException, status
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import bind_session_tenant
from models.auth_session import AuthSession
from models.company import Company, CompanyStatus
from models.driver_domain import Driver, DriverStatus, VerificationStatus
from models.driver_invite import DriverInvite
from models.notification import Notification, NotificationCategory
from models.user import User, UserRole
from models.vehicle_domain import Vehicle
from services.otp_service import get_otp_provider, normalize_identifier, otp_tracker
from utils.security import create_access_token, decode_access_token, hash_password

_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_CODE_LENGTH = 8
_APP_JOIN_BASE_URL = "https://thevahan.app/join"


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def normalize_invite_code(raw: str) -> str:
    """Extract and normalize an 8-char uppercase alphanumeric invite code."""
    text_val = (raw or "").strip()
    if "code=" in text_val:
        from urllib.parse import parse_qs, urlparse

        parsed = urlparse(text_val)
        qs = parse_qs(parsed.query)
        if qs.get("code"):
            text_val = qs["code"][0]
    cleaned = "".join(ch for ch in text_val.upper() if ch.isalnum())
    return cleaned


def compute_invite_token_hash(org_id: int, invite_code: str) -> str:
    """Compute HMAC-SHA256 digest binding the invite code to its org_id."""
    secret = (settings.SECRET_KEY or "fleetguard-dev-secret").encode("utf-8")
    msg = f"{int(org_id)}:{invite_code.strip().upper()}".encode("utf-8")
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()


def verify_invite_token_hash(invite: DriverInvite) -> bool:
    expected = compute_invite_token_hash(invite.org_id, invite.invite_code)
    return hmac.compare_digest(expected, str(invite.token_hash or ""))


def canonical_phone(phone: str) -> str:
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


def build_qr_payload(invite_code: str) -> str:
    return f"fleetguard://join?code={invite_code}"


def build_share_url(invite_code: str) -> str:
    return f"{_APP_JOIN_BASE_URL}?code={invite_code}"


def build_whatsapp_text(
    *,
    company_name: str,
    invite_code: str,
    share_url: str,
    vehicle_registration: Optional[str] = None,
) -> str:
    veh_part = f" (Gaadi: {vehicle_registration})" if vehicle_registration else ""
    return (
        f"Namaste! *{company_name}* fleet join karne ke liye The Vahan Driver app "
        f"kholein aur \"Join a Fleet\" par jaakar code *{invite_code}* daalein ya QR scan karein{veh_part}.\n"
        f"Join link: {share_url}\n"
        "(Yeh invite 24 ghante tak valid hai.)"
    )


def serialize_owner_invite(
    invite: DriverInvite,
    *,
    company_name: str,
    vehicle_registration: Optional[str] = None,
) -> dict[str, Any]:
    qr_payload = build_qr_payload(invite.invite_code)
    share_url = build_share_url(invite.invite_code)
    return {
        "invite_id": str(invite.id),
        "org_id": invite.org_id,
        "invite_code": invite.invite_code,
        "qr_payload": qr_payload,
        "share_url": share_url,
        "whatsapp_text": build_whatsapp_text(
            company_name=company_name,
            invite_code=invite.invite_code,
            share_url=share_url,
            vehicle_registration=vehicle_registration,
        ),
        "vehicle_id": invite.vehicle_id,
        "vehicle_registration": vehicle_registration,
        "max_uses": invite.max_uses,
        "uses_count": invite.uses_count,
        "expires_at": _as_utc(invite.expires_at),
        "revoked_at": _as_utc(invite.revoked_at),
        "created_at": _as_utc(invite.created_at),
    }


async def generate_unique_invite_code(db: AsyncSession) -> str:
    """Generate a collision-free 8-character uppercase alphanumeric code."""
    for _ in range(12):
        code = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(_CODE_LENGTH))
        existing = (
            await db.execute(
                select(DriverInvite.id).where(DriverInvite.invite_code == code)
            )
        ).scalar_one_or_none()
        if existing is None:
            return code
    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Could not allocate a unique driver invite code.",
    )


async def create_driver_invite(
    db: AsyncSession,
    *,
    org_id: int,
    created_by_user_id: int,
    vehicle_id: Optional[int] = None,
    max_uses: int = 1,
    expires_in_hours: int = 24,
) -> dict[str, Any]:
    await bind_session_tenant(db, org_id)

    company = await db.get(Company, org_id)
    if company is None or company.status != CompanyStatus.ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Active fleet company is required to generate invites.",
        )

    vehicle_reg: Optional[str] = None
    if vehicle_id is not None:
        vehicle = (
            await db.execute(
                select(Vehicle).where(
                    Vehicle.id == vehicle_id,
                    Vehicle.company_id == org_id,
                )
            )
        ).scalar_one_or_none()
        if vehicle is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Pre-assigned vehicle not found in your fleet.",
            )
        vehicle_reg = vehicle.registration_number

    invite_code = await generate_unique_invite_code(db)
    token_hash = compute_invite_token_hash(org_id, invite_code)
    now = _utcnow()
    expires_at = now + timedelta(hours=expires_in_hours)

    invite = DriverInvite(
        id=uuid.uuid4(),
        org_id=org_id,
        created_by_user_id=created_by_user_id,
        invite_code=invite_code,
        token_hash=token_hash,
        vehicle_id=vehicle_id,
        max_uses=max_uses,
        uses_count=0,
        expires_at=expires_at,
        created_at=now,
    )
    db.add(invite)
    await db.flush()
    await db.refresh(invite)

    return serialize_owner_invite(
        invite,
        company_name=company.company_name,
        vehicle_registration=vehicle_reg,
    )


async def list_active_driver_invites(
    db: AsyncSession,
    *,
    org_id: int,
) -> list[dict[str, Any]]:
    await bind_session_tenant(db, org_id)
    company = await db.get(Company, org_id)
    company_name = company.company_name if company else "Your Fleet"
    now = _utcnow()

    result = await db.execute(
        select(DriverInvite)
        .where(
            DriverInvite.org_id == org_id,
            DriverInvite.revoked_at.is_(None),
            DriverInvite.expires_at > now,
            DriverInvite.uses_count < DriverInvite.max_uses,
        )
        .order_by(DriverInvite.created_at.desc())
    )
    invites = result.scalars().all()
    items: list[dict[str, Any]] = []
    for inv in invites:
        veh_reg = inv.vehicle.registration_number if inv.vehicle is not None else None
        items.append(
            serialize_owner_invite(
                inv,
                company_name=company_name,
                vehicle_registration=veh_reg,
            )
        )
    return items


async def revoke_driver_invite(
    db: AsyncSession,
    *,
    org_id: int,
    invite_id: str,
) -> dict[str, Any]:
    await bind_session_tenant(db, org_id)
    try:
        invite_uuid = uuid.UUID(str(invite_id).strip())
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Driver invite not found.",
        )

    invite = (
        await db.execute(
            select(DriverInvite).where(
                DriverInvite.id == invite_uuid,
                DriverInvite.org_id == org_id,
            )
        )
    ).scalar_one_or_none()
    if invite is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Driver invite not found.",
        )

    if invite.revoked_at is None:
        invite.revoked_at = _utcnow()
        await db.flush()

    return {
        "status": "revoked",
        "invite_id": str(invite.id),
        "revoked_at": _as_utc(invite.revoked_at),
    }


async def _bind_public_invite_tenant(db: AsyncSession, invite_code: str) -> None:
    """
    On PostgreSQL with forced RLS, resolve org_id via SECURITY DEFINER helper
    and bind app.current_company_id so subsequent tenant queries succeed cleanly.
    """
    bind = db.get_bind() if hasattr(db, "get_bind") else None
    dialect_name = getattr(getattr(bind, "dialect", None), "name", None)
    if dialect_name != "postgresql":
        return
    org_id = (
        await db.execute(
            text("SELECT resolve_driver_invite_org_id(:code)"),
            {"code": invite_code},
        )
    ).scalar_one_or_none()
    if org_id is not None:
        await bind_session_tenant(db, int(org_id))


async def lookup_driver_invite_for_onboarding(
    db: AsyncSession,
    raw_code: str,
    *,
    allow_exhausted_for_idempotent_check: bool = False,
) -> tuple[DriverInvite, Company]:
    code = normalize_invite_code(raw_code)
    if len(code) < 4:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invalid fleet invite code.",
        )

    await _bind_public_invite_tenant(db, code)

    invite = (
        await db.execute(
            select(DriverInvite).where(DriverInvite.invite_code == code)
        )
    ).scalar_one_or_none()
    if invite is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Fleet invite code not found.",
        )

    if not verify_invite_token_hash(invite):
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Fleet invite signature is invalid.",
        )

    if invite.revoked_at is not None:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Fleet invite code has been revoked.",
        )

    if invite.is_expired:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Fleet invite code has expired.",
        )

    if not allow_exhausted_for_idempotent_check and invite.uses_count >= invite.max_uses:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Fleet invite code has already reached its usage limit.",
        )

    company = await db.get(Company, invite.org_id)
    if company is None or company.status != CompanyStatus.ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="The fleet associated with this invite is inactive.",
        )

    return invite, company


async def _verify_phone_identity(
    db: AsyncSession,
    *,
    authorization: Optional[str],
    phone_number: Optional[str],
    req_id: Optional[str],
    otp_code: Optional[str],
    msg91_token: Optional[str],
) -> tuple[str, Optional[Driver]]:
    """
    Resolve and verify the driver's phone identity either from a valid Bearer
    session token or from OTP verification (`msg91_token` or `req_id`+`otp_code`).
    """
    if authorization and authorization.startswith("Bearer "):
        token = authorization.split(" ", 1)[1].strip()
        try:
            payload = decode_access_token(token)
            if payload.get("type") != "refresh":
                user_id = int(payload.get("sub", 0))
                jti = payload.get("jti")
                if user_id and jti:
                    now = _utcnow()
                    sess = (
                        await db.execute(
                            select(AuthSession).where(
                                AuthSession.session_jti == jti,
                                AuthSession.user_id == user_id,
                                AuthSession.revoked_at.is_(None),
                                AuthSession.expires_at > now,
                            )
                        )
                    ).scalar_one_or_none()
                    if sess is not None:
                        drv = (
                            await db.execute(
                                select(Driver).where(Driver.user_id == user_id)
                            )
                        ).scalar_one_or_none()
                        if drv is not None:
                            return canonical_phone(drv.phone_number), drv
        except Exception:
            pass

    if not phone_number or not phone_number.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Phone number is required.",
        )

    canon = canonical_phone(phone_number)
    otp_provider = get_otp_provider()

    if msg91_token:
        res = await otp_provider.verify_access_token(
            msg91_token,
            expected_identifier=canon,
            db=db,
        )
        if not res.success:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=res.message or "Invalid or expired OTP access token.",
            )
        if res.verified_identifier:
            ver_norm = normalize_identifier(res.verified_identifier)
            req_norm = normalize_identifier(canon)
            if len(ver_norm) >= 10 and len(req_norm) >= 10 and ver_norm[-10:] != req_norm[-10:]:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="OTP token identity mismatch.",
                    headers={"WWW-Authenticate": "Bearer"},
                )
        return canon, None

    if not req_id or not otp_code:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Phone OTP verification (req_id and otp_code, or msg91_token) is required.",
        )

    is_bound, _ = await otp_tracker.validate_binding(req_id, canon, db=db)
    if not is_bound:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired OTP.",
        )

    otp_res = await otp_provider.verify_otp(req_id, otp_code)
    if not otp_res.success:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=otp_res.message,
        )

    consumed, _ = await otp_tracker.consume_transaction(req_id, canon, db=db)
    if not consumed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired OTP.",
        )

    return canon, None


async def _ensure_driver_user(
    db: AsyncSession,
    *,
    org_id: int,
    canon_phone: str,
    full_name: str,
    is_active: bool,
) -> User:
    disambiguated_phone = f"{canon_phone}_d{org_id}"
    cleaned_digits = "".join(ch for ch in canon_phone if ch.isdigit())
    phone_candidates = {canon_phone, disambiguated_phone}
    if len(cleaned_digits) >= 10:
        last10 = cleaned_digits[-10:]
        phone_candidates.update([last10, f"91{last10}", f"+91{last10}"])

    existing_users = (
        await db.execute(
            select(User).where(User.mobile_number.in_(list(phone_candidates)))
        )
    ).scalars().all()
    user_map = {u.mobile_number: u for u in existing_users}

    if disambiguated_phone in user_map:
        return user_map[disambiguated_phone]
    if existing_users:
        primary = existing_users[0]
        if primary.company_id == org_id and primary.role == UserRole.DRIVER:
            return primary
        new_user = User(
            company_id=org_id,
            full_name=full_name,
            mobile_number=disambiguated_phone,
            password_hash=hash_password(secrets.token_urlsafe(24)),
            role=UserRole.DRIVER,
            is_active=is_active,
        )
        db.add(new_user)
        try:
            async with db.begin_nested():
                await db.flush()
        except IntegrityError:
            new_user = (
                await db.execute(
                    select(User).where(User.mobile_number == disambiguated_phone)
                )
            ).scalar_one()
        return new_user

    new_user = User(
        company_id=org_id,
        full_name=full_name,
        mobile_number=canon_phone,
        password_hash=hash_password(secrets.token_urlsafe(24)),
        role=UserRole.DRIVER,
        is_active=is_active,
    )
    db.add(new_user)
    try:
        async with db.begin_nested():
            await db.flush()
    except IntegrityError:
        new_user = (
            await db.execute(
                select(User).where(User.mobile_number == canon_phone)
            )
        ).scalar_one()
    return new_user


async def _issue_driver_session_payload(
    db: AsyncSession,
    *,
    driver: Driver,
    org_id: int,
    org_name: str,
    vehicle_id: Optional[int],
    is_new_driver: bool,
) -> dict[str, Any]:
    jti = secrets.token_urlsafe(24)
    now = _utcnow()
    session = AuthSession(
        user_id=driver.user_id,
        company_id=org_id,
        session_jti=jti,
        remember_me=True,
        expires_at=now + timedelta(days=settings.REMEMBER_ME_EXPIRE_DAYS),
    )
    db.add(session)

    claims = {
        "sub": str(driver.user_id),
        "company_id": org_id,
        "role": UserRole.DRIVER.value,
        "driver_id": driver.id,
        "jti": jti,
        "remember_me": True,
    }
    access_ttl_min = settings.ACCESS_TOKEN_EXPIRE_MINUTES
    access_token = create_access_token(
        data={**claims, "type": "access"},
        expires_delta=timedelta(minutes=access_ttl_min),
    )
    refresh_token = create_access_token(
        data={**claims, "type": "refresh"},
        expires_delta=timedelta(days=settings.REMEMBER_ME_EXPIRE_DAYS),
    )
    ver_status = (
        driver.verification_status.value
        if driver.verification_status
        else VerificationStatus.PENDING_DOCUMENTS.value
    )
    onboarding_state = (
        "PENDING_KYC"
        if ver_status in (VerificationStatus.PENDING_DOCUMENTS.value, VerificationStatus.REJECTED.value)
        else ver_status
    )

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "expires_in": access_ttl_min * 60,
        "driver_id": driver.id,
        "org_id": org_id,
        "org_name": org_name,
        "company_id": org_id,
        "company_name": org_name,
        "driver_status": driver.status.value,
        "verification_status": ver_status,
        "onboarding_state": onboarding_state,
        "vehicle_id": vehicle_id,
        "is_new_driver": is_new_driver,
    }


async def accept_driver_invite(
    db: AsyncSession,
    *,
    invite_code: str,
    authorization: Optional[str] = None,
    phone_number: Optional[str] = None,
    req_id: Optional[str] = None,
    otp_code: Optional[str] = None,
    msg91_token: Optional[str] = None,
    name: Optional[str] = None,
) -> dict[str, Any]:
    invite, company = await lookup_driver_invite_for_onboarding(
        db,
        invite_code,
        allow_exhausted_for_idempotent_check=True,
    )
    await bind_session_tenant(db, invite.org_id)

    canon_phone, auth_driver = await _verify_phone_identity(
        db,
        authorization=authorization,
        phone_number=phone_number,
        req_id=req_id,
        otp_code=otp_code,
        msg91_token=msg91_token,
    )

    driver = auth_driver or await find_driver_by_phone(canon_phone, db)

    if driver is not None:
        if driver.company_id is not None and driver.company_id != invite.org_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This phone number is already registered with another fleet. Please use fleet transfer.",
            )

        if driver.status == DriverStatus.SUSPENDED:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your driver account has been suspended by fleet administration.",
            )

        if driver.company_id == invite.org_id:
            if driver.verification_status in (
                None,
                VerificationStatus.PENDING_DOCUMENTS,
                VerificationStatus.REJECTED,
            ):
                # Idempotent re-attempt while still pending KYC
                if driver.verification_status is None:
                    driver.verification_status = VerificationStatus.PENDING_DOCUMENTS
                if name and name.strip() and (not driver.name or driver.name == canon_phone):
                    driver.name = name.strip()
                if not driver.user_id:
                    linked_user = await _ensure_driver_user(
                        db,
                        org_id=invite.org_id,
                        canon_phone=canon_phone,
                        full_name=driver.name or canon_phone,
                        is_active=(driver.status == DriverStatus.ACTIVE),
                    )
                    driver.user_id = linked_user.id
                await db.flush()
                return await _issue_driver_session_payload(
                    db,
                    driver=driver,
                    org_id=invite.org_id,
                    org_name=company.company_name,
                    vehicle_id=invite.vehicle_id,
                    is_new_driver=False,
                )

            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Driver is already registered with this fleet.",
            )

    # New driver (or unbound driver): must claim an available invite slot atomically
    now = _utcnow()
    claimed = (
        await db.execute(
            update(DriverInvite)
            .where(
                DriverInvite.id == invite.id,
                DriverInvite.revoked_at.is_(None),
                DriverInvite.expires_at > now,
                DriverInvite.uses_count < DriverInvite.max_uses,
            )
            .values(uses_count=DriverInvite.uses_count + 1)
            .execution_options(synchronize_session=False)
            .returning(DriverInvite.id)
        )
    ).scalar_one_or_none()
    if claimed is None:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Fleet invite code has expired, been revoked, or reached its usage limit.",
        )

    display_name = (name or "").strip() or canon_phone
    if driver is None:
        user = await _ensure_driver_user(
            db,
            org_id=invite.org_id,
            canon_phone=canon_phone,
            full_name=display_name,
            is_active=False,
        )
        driver = Driver(
            name=display_name,
            phone_number=canon_phone,
            company_id=invite.org_id,
            user_id=user.id,
            status=DriverStatus.INACTIVE,
            verification_status=VerificationStatus.PENDING_DOCUMENTS,
            origin_type="driver_invite",
            origin_id=str(invite.id),
        )
        db.add(driver)
        try:
            async with db.begin_nested():
                await db.flush()
        except IntegrityError:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This phone number is already registered with another fleet. Please use fleet transfer.",
            )
    else:
        driver.company_id = invite.org_id
        driver.status = DriverStatus.INACTIVE
        driver.verification_status = VerificationStatus.PENDING_DOCUMENTS
        driver.origin_type = "driver_invite"
        driver.origin_id = str(invite.id)
        if not driver.user_id:
            user = await _ensure_driver_user(
                db,
                org_id=invite.org_id,
                canon_phone=canon_phone,
                full_name=driver.name or display_name,
                is_active=False,
            )
            driver.user_id = user.id
        await db.flush()

    if invite.vehicle_id is not None:
        vehicle = (
            await db.execute(
                select(Vehicle).where(
                    Vehicle.id == invite.vehicle_id,
                    Vehicle.company_id == invite.org_id,
                )
            )
        ).scalar_one_or_none()
        if vehicle is not None and vehicle.assigned_driver_id is None:
            vehicle.assigned_driver_id = driver.id

    db.add(
        Notification(
            category=NotificationCategory.SYSTEM,
            title="New Driver Joined via Invite",
            description=f"Driver {driver.name} ({canon_phone}) joined via fleet invite and is pending KYC.",
            company_id=invite.org_id,
        )
    )
    await db.flush()

    return await _issue_driver_session_payload(
        db,
        driver=driver,
        org_id=invite.org_id,
        org_name=company.company_name,
        vehicle_id=invite.vehicle_id,
        is_new_driver=True,
    )
