"""
FleetGuard — Authentication Router

Handles public tenant registration, dual-identifier login (email or mobile),
and retrieval of current user profile context.
"""

from typing import Optional
from fastapi import APIRouter, Body, Depends, status, HTTPException, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

import logging
from config import settings
from database import get_db
from utils.auth_cookies import (
    clear_auth_cookies,
    extract_bearer_or_cookie_token,
    is_web_client_request,
    set_auth_cookies,
    sync_csrf_response_header,
)
from utils.rate_limiter import limiter

logger = logging.getLogger(__name__)
from models.user import User, UserRole
from schemas import (
    CompanyOut,
    CompanyRegistrationRequest,
    ForgotPasswordRequest,
    ForgotPasswordResponse,
    GenericMessageResponse,
    LoginRequest,
    MeResponse,
    RegisterCompanyResponse,
    ResetPasswordRequest,
    TokenResponse,
    UserOut,
    CompanyUpdateRequest,
    OwnerQRLoginRequest,
    OwnerQRPairingResponse,
)
from services import (
    authenticate_user,
    create_forgot_password_request,
    create_token_for_user,
    get_current_user,
    register_company,
    reset_password_with_token,
    logout_user,
    request_otp,
    verify_otp,
    resend_otp,
    _oauth2_scheme,
    requires_role,
    require_permission,
    require_any_permission,
)

router = APIRouter(prefix="/api/v1/auth", tags=["Authentication"])


@router.post(
    "/register",
    response_model=RegisterCompanyResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new company and its admin user",
)
@limiter.limit("5/minute")
async def register(
    request: Request,
    response: Response,
    payload: CompanyRegistrationRequest,
    db: AsyncSession = Depends(get_db),
) -> RegisterCompanyResponse:
    """
    Register a new transport company.

    Atomically creates a new Company tenant and the first primary Admin user,
    hashes the password, generates a JWT access token, and returns the context.
    """
    if not getattr(settings, "ALLOW_PUBLIC_COMPANY_REGISTRATION", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Public company self-registration is disabled. Please explore plans and submit a subscription request to get provisioned by The Vahan team.",
        )
    result = await register_company(payload=payload, db=db)
    if is_web_client_request(request):
        set_auth_cookies(
            response,
            access_token=result.token.access_token,
            refresh_token=result.token.refresh_token,
            remember_me=True,
            request=request,
        )
        result.token = TokenResponse(token_type=result.token.token_type)
    return result


@router.post(
    "/login",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Authenticate a user and return a JWT access token",
)
@limiter.limit("5/minute")
async def login(
    request: Request,
    response: Response,
    payload: LoginRequest,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """
    Log in using email OR mobile number.

    The router resolves the provided identifier and delegates verification to the
    auth service. Sets HttpOnly + CSRF cookies and returns TokenResponse for API clients.
    """
    # Guaranteed by schemas/auth.py validation that at least one is present
    login_identifier = payload.email if payload.email is not None else payload.mobile_number
    ip_address = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")

    user = await authenticate_user(
        login_identifier=login_identifier,
        password=payload.password,
        db=db,
        platform=payload.platform,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    token_res = await create_token_for_user(
        user=user,
        db=db,
        remember_me=payload.remember_me,
        platform=payload.platform or "OWNER_WEB",
        ip_address=ip_address,
        user_agent=user_agent,
    )
    set_auth_cookies(
        response,
        access_token=token_res.access_token,
        refresh_token=token_res.refresh_token,
        remember_me=payload.remember_me,
        request=request,
    )
    if is_web_client_request(request):
        return TokenResponse(token_type=token_res.token_type)
    return token_res



from schemas.auth import RefreshRequest

@router.post(
    "/refresh",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Refresh an expired access token",
)
@limiter.limit("30/minute")
async def refresh_token_endpoint(
    request: Request,
    response: Response,
    payload: Optional[RefreshRequest] = Body(default=None),
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    from services.auth_service import refresh_access_token
    from utils.security import decode_access_token

    from fastapi.responses import JSONResponse

    raw_refresh = (
        payload.refresh_token.strip()
        if payload and payload.refresh_token and payload.refresh_token.strip()
        else None
    ) or request.cookies.get(settings.REFRESH_COOKIE_NAME)

    if not raw_refresh:
        err_res = JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={"detail": "Could not validate credentials."},
            headers={"WWW-Authenticate": "Bearer"},
        )
        clear_auth_cookies(err_res, request=request)
        return err_res

    try:
        token_res = await refresh_access_token(raw_refresh, db=db)
    except HTTPException as exc:
        if exc.status_code == status.HTTP_401_UNAUTHORIZED:
            err_res = JSONResponse(
                status_code=status.HTTP_401_UNAUTHORIZED,
                content={"detail": exc.detail},
                headers={"WWW-Authenticate": "Bearer"},
            )
            clear_auth_cookies(err_res, request=request)
            return err_res
        raise
    remember_me = False
    try:
        decoded = decode_access_token(token_res.access_token)
        remember_me = bool(decoded.get("remember_me", False))
    except Exception:
        remember_me = False

    set_auth_cookies(
        response,
        access_token=token_res.access_token,
        refresh_token=token_res.refresh_token,
        remember_me=remember_me,
        request=request,
    )
    if is_web_client_request(request):
        return TokenResponse(token_type=token_res.token_type)
    return token_res


@router.post(
    "/forgot-password/request",
    response_model=ForgotPasswordResponse,
    status_code=status.HTTP_200_OK,
    summary="Start forgot-password flow",
)
@limiter.limit("5/10minute")
async def forgot_password_request(
    request: Request,
    payload: ForgotPasswordRequest,
    db: AsyncSession = Depends(get_db),
) -> ForgotPasswordResponse:
    """Generate one-time password reset token for an account identifier."""
    return await create_forgot_password_request(payload=payload, db=db)


@router.post(
    "/forgot-password/reset",
    response_model=GenericMessageResponse,
    status_code=status.HTTP_200_OK,
    summary="Reset password using one-time token",
)
@limiter.limit("5/10minute")
async def forgot_password_reset(
    request: Request,
    payload: ResetPasswordRequest,
    db: AsyncSession = Depends(get_db),
) -> GenericMessageResponse:
    """Finalize password reset and revoke active sessions for the account."""
    return await reset_password_with_token(payload=payload, db=db)


async def _build_me_response(current_user: User, db: AsyncSession) -> MeResponse:
    from models.iam_domain import Department
    from services.iam_service import get_user_permission_details
    from services.auth_service import _user_to_out

    perm_details = await get_user_permission_details(current_user, db)
    dept_name = None
    if getattr(current_user, "department_id", None):
        dept = await db.get(Department, current_user.department_id)
        if dept:
            dept_name = dept.name

    user_out = _user_to_out(
        current_user,
        department_name=dept_name,
        role_name=perm_details.get("role_name"),
    )
    await db.commit()
    return MeResponse(
        user=user_out,
        company=CompanyOut.model_validate(current_user.company),
        role=current_user.role,
        user_type=user_out.user_type,
        department_id=user_out.department_id,
        department_name=dept_name,
        primary_role_id=user_out.primary_role_id,
        role_name=perm_details.get("role_name"),
        allowed_platforms=user_out.allowed_platforms,
        account_status=user_out.account_status,
        permissions=perm_details.get("effective", []),
    )


@router.get(
    "/me",
    response_model=MeResponse,
    status_code=status.HTTP_200_OK,
    summary="Get details of the currently logged-in user",
)
async def get_me(
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MeResponse:
    """
    Retrieve profile details, role, effective permissions, and company details for the active session.

    Requires a valid Bearer JWT token in the Authorization header or HttpOnly session cookie.
    """
    me_res = await _build_me_response(current_user, db)
    sync_csrf_response_header(request, response)
    return me_res


@router.patch(
    "/company",
    response_model=MeResponse,
    status_code=status.HTTP_200_OK,
    summary="Update details of the company for the active session",
)
async def update_company(
    request: Request,
    payload: CompanyUpdateRequest,
    current_user: User = Depends(require_permission("company_settings.update")),
    db: AsyncSession = Depends(get_db),
) -> MeResponse:
    """
    Update company registration details.
    Restricted to COMPANY_ADMIN.
    Updates both the company record and the admin user profile to maintain integrity.
    """
    company = current_user.company

    update_data = payload.model_dump(exclude_unset=True)

    # Update company record
    if "company_name" in update_data:
        company.company_name = update_data["company_name"]
    if "owner_name" in update_data:
        company.owner_name = update_data["owner_name"]
        current_user.full_name = update_data["owner_name"]
    if "mobile_number" in update_data:
        company.mobile_number = update_data["mobile_number"]
        current_user.mobile_number = update_data["mobile_number"]
    if "email" in update_data:
        company.email = update_data["email"] or None
        current_user.email = update_data["email"] or None

    await db.flush()
    await db.refresh(company)
    await db.refresh(current_user)
    from services.iam_service import write_audit_log
    await write_audit_log(
        db,
        company_id=current_user.company_id,
        actor_user=current_user,
        action="COMPANY_SETTINGS_UPDATED",
        resource_type="COMPANY",
        resource_id=str(company.id),
        new_value={k: str(v) for k, v in update_data.items()},
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )

    return await _build_me_response(current_user, db)


from models.auth_session import AuthSession
from schemas.auth import ActiveSessionsResponse
from sqlalchemy import update

@router.get(
    "/sessions",
    response_model=ActiveSessionsResponse,
    status_code=status.HTTP_200_OK,
    summary="Get active sessions for the current user",
)
async def get_active_sessions(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from sqlalchemy import select
    from services.auth_service import _utcnow
    now = _utcnow()
    result = await db.execute(
        select(AuthSession).where(
            AuthSession.user_id == current_user.id,
            AuthSession.revoked_at.is_(None),
            AuthSession.expires_at > now,
        )
    )
    return ActiveSessionsResponse(sessions=list(result.scalars().all()))


@router.delete(
    "/sessions/{session_id}",
    response_model=GenericMessageResponse,
    status_code=status.HTTP_200_OK,
    summary="Revoke a specific session",
)
async def revoke_session(
    session_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from services.auth_service import _utcnow
    now = _utcnow()
    result = await db.execute(
        update(AuthSession)
        .where(
            AuthSession.id == session_id,
            AuthSession.user_id == current_user.id,
            AuthSession.revoked_at.is_(None)
        )
        .values(revoked_at=now)
    )
    await db.commit()
    
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="Session not found or already revoked")

    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=current_user.company_id,
        actor_user=current_user,
        action="SESSION_REVOKED",
        category="AUTH_SECURITY",
        resource_type="SESSION",
        resource_id=str(session_id),
        target_user_id=current_user.id,
    )
    await db.commit()

    return GenericMessageResponse(message="Session revoked successfully")


@router.post(
    "/logout",
    response_model=GenericMessageResponse,
    status_code=status.HTTP_200_OK,
    summary="Log out the current session",
)
async def logout(
    request: Request,
    response: Response,
    token: Optional[str] = Depends(_oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> GenericMessageResponse:
    """
    Revoke the current user's session and clear HttpOnly auth & CSRF cookies.
    """
    resolved_token = extract_bearer_or_cookie_token(request, token, settings.AUTH_COOKIE_NAME)
    if resolved_token:
        await logout_user(resolved_token, db)
        await db.commit()
    clear_auth_cookies(response, request=request)
    return GenericMessageResponse(message="Successfully logged out.")


@router.post(
    "/owner-qr/generate",
    response_model=OwnerQRPairingResponse,
    status_code=status.HTTP_200_OK,
    summary="Generate a short-lived QR token for Owner App login",
)
async def generate_owner_qr(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> OwnerQRPairingResponse:
    """
    Generate a pairing token for the Owner App.
    Only COMPANY_ADMIN can generate this.
    """
    from models.user import UserRole
    if current_user.role not in (UserRole.COMPANY_ADMIN, UserRole.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Company Admin can generate Owner App QR codes."
        )
    
    from services.auth_service import generate_owner_qr_token
    return await generate_owner_qr_token(current_user, db)


@router.post(
    "/owner-qr/verify",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Verify QR token and return access token for Owner App",
)
@limiter.limit("10/10minute")
async def verify_owner_qr(
    request: Request,
    payload: OwnerQRLoginRequest,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """
    Verify the scanned QR token. If valid, create AuthSession and return JWT.
    """
    from services.auth_service import verify_owner_qr_token
    return await verify_owner_qr_token(payload.pairing_token, db)

from schemas.auth import OTPRequest, OTPRequestResponse, OTPVerifyRequest, OTPResendRequest

@router.post(
    "/request-otp",
    response_model=OTPRequestResponse,
    status_code=status.HTTP_200_OK,
    summary="Request an OTP for login via SMS",
)
@limiter.limit("3/10minute")
async def request_otp_endpoint(
    request: Request,
    payload: OTPRequest,
    db: AsyncSession = Depends(get_db),
) -> OTPRequestResponse:
    """Request an OTP to be sent to the user's mobile or email."""
    return await request_otp(identifier=payload.identifier, db=db)


@router.post(
    "/verify-otp",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Verify an OTP and return a JWT access token",
)
@limiter.limit("5/10minute")
async def verify_otp_endpoint(
    request: Request,
    response: Response,
    payload: OTPVerifyRequest,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Verify OTP and return a session token."""
    logger.info(f"[AUTH DEBUG] verify-otp request received")
    logger.info(f"[AUTH DEBUG] identifier present: {bool(payload.identifier)}")
    logger.info(f"[AUTH DEBUG] msg91 token present: {bool(payload.msg91_token)}")
    if payload.msg91_token:
        logger.info(f"[AUTH DEBUG] msg91 token length: {len(payload.msg91_token)}")
        logger.info(f"[AUTH DEBUG] verifying MSG91 access token")
    
    token_res = await verify_otp(
        identifier=payload.identifier,
        req_id=payload.req_id,
        code=payload.code,
        msg91_token=payload.msg91_token,
        db=db,
    )
    set_auth_cookies(
        response,
        access_token=token_res.access_token,
        refresh_token=token_res.refresh_token,
        remember_me=True,
        request=request,
    )
    if is_web_client_request(request):
        return TokenResponse(token_type=token_res.token_type)
    return token_res


@router.post(
    "/resend-otp",
    response_model=OTPRequestResponse,
    status_code=status.HTTP_200_OK,
    summary="Resend an OTP",
)
@limiter.limit("3/10minute")
async def resend_otp_endpoint(
    request: Request,
    payload: OTPResendRequest,
    db: AsyncSession = Depends(get_db),
) -> OTPRequestResponse:
    """Resend the OTP if it hasn't expired."""
    return await resend_otp(req_id=payload.req_id, channel=payload.channel, db=db)


from pydantic import BaseModel as _AuthBaseModel


class _FCMTokenRequest(_AuthBaseModel):
    fcm_token: str


@router.post("/fcm-token", status_code=status.HTTP_200_OK)
@router.put("/fcm-token", status_code=status.HTTP_200_OK)
async def register_user_fcm_token(
    payload: _FCMTokenRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Register or refresh the authenticated user's (and linked driver's) FCM device token."""
    current_user.fcm_token = payload.fcm_token.strip()
    from models.driver_domain import Driver
    from sqlalchemy import select
    drv_res = await db.execute(select(Driver).where(Driver.user_id == current_user.id))
    drv = drv_res.scalar_one_or_none()
    if drv:
        drv.fcm_token = payload.fcm_token.strip()
    await db.commit()
    return {"status": "ok", "message": "FCM token registered"}





