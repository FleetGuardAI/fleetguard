from typing import Optional
from fastapi import APIRouter, Depends, status, HTTPException, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import timedelta

from config import settings
from database import get_db
from schemas.admin_domain import AdminLogin, Token, AdminUserResponse
from services.admin_auth_service import (
    authenticate_admin,
    create_access_token,
    ACCESS_TOKEN_EXPIRE_MINUTES,
    get_current_admin,
    revoke_admin_token_db,
    oauth2_scheme,
)
from models.admin_domain import AdminUser
from utils.auth_cookies import (
    clear_auth_cookies,
    extract_bearer_or_cookie_token,
    is_web_client_request,
    set_auth_cookies,
    sync_csrf_response_header,
)
from utils.rate_limiter import limiter

router = APIRouter(prefix="/api/v1/admin/auth", tags=["Admin Auth"])

@router.post("/login", response_model=Token, summary="Admin Login")
@limiter.limit("5/minute")
async def login(
    request: Request,
    response: Response,
    payload: AdminLogin,
    db: AsyncSession = Depends(get_db)
):
    import logging
    logger = logging.getLogger("fleetguard")
    admin = await authenticate_admin(payload.email, payload.password, db)
    logger.info(f"Admin authenticated: {admin.id}, role_id={admin.role_id}")
    
    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    
    role_value = "UNKNOWN"
    if admin.role is None:
        logger.error("admin.role is None!")
    else:
        role_value = getattr(admin.role.name, 'value', str(admin.role.name))
        
    logger.info(f"Creating token with role: {role_value}")
    access_token = create_access_token(
        data={"admin_id": str(admin.id), "role": role_value},
        expires_delta=access_token_expires
    )
    set_auth_cookies(response, access_token=access_token, remember_me=False, request=request)
    logger.info("Token created successfully")
    if is_web_client_request(request):
        return {"access_token": None, "token_type": "bearer"}
    return {"access_token": access_token, "token_type": "bearer"}

@router.get("/me", response_model=AdminUserResponse, summary="Get Current Admin")
async def get_me(
    request: Request,
    response: Response,
    current_admin: AdminUser = Depends(get_current_admin),
):
    sync_csrf_response_header(request, response)
    return current_admin

@router.post("/logout", summary="Admin Logout")
async def logout(
    request: Request,
    response: Response,
    token: Optional[str] = Depends(oauth2_scheme),
    current_admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    resolved_token = extract_bearer_or_cookie_token(request, token, settings.AUTH_COOKIE_NAME)
    if resolved_token:
        await revoke_admin_token_db(resolved_token, db=db, admin_id=current_admin.id)
    clear_auth_cookies(response, request=request)
    return {"message": "Admin session revoked successfully"}
