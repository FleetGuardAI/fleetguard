"""
Security Tests for HttpOnly Cookie & Double-Submit CSRF Authentication Migration.

Verifies:
1. Web login sets HttpOnly access/refresh cookies and readable fg_csrf_token cookie
   (omitting raw JWTs when X-Client-Type: web is sent; retaining JSON tokens for mobile/API).
2. Cookie-authenticated GET succeeds without Authorization header.
3. Cookie-authenticated mutating requests fail with 403 when X-CSRF-Token is missing or mismatched,
   and succeed when X-CSRF-Token matches fg_csrf_token.
4. Bearer-authenticated mobile/API requests still work without CSRF cookies.
5. Cookie refresh rotates cookies, and logout clears cookies and revokes the server session.
6. Admin auth cookie login / /me / CSRF-protected logout flow.
"""

import uuid
import pytest
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select

from main import app
from config import settings
from database import get_db
from models.auth_session import AuthSession
from models.company import Company, CompanyStatus
from models.user import User, UserRole
from models.admin_domain import AdminUser, AdminRole
from utils.security import hash_password


def _find_set_cookie_header(headers_list: list[str], cookie_name: str) -> str:
    prefix = f"{cookie_name}="
    for header in headers_list:
        if header.startswith(prefix):
            return header
    raise AssertionError(f"Missing Set-Cookie header for '{cookie_name}': {headers_list}")


@pytest.mark.asyncio
async def test_web_cookie_login_get_csrf_and_logout(db_session):
    uid = uuid.uuid4().hex[:8]
    digits = f"{uuid.uuid4().int % 100000:05d}"
    email = f"cookie_owner_{uid}@fleetguard.test"
    password = "StrongPassword123!"

    company = Company(
        company_name=f"Cookie Fleet {uid}",
        owner_name="Cookie Owner",
        mobile_number=f"+9198200{digits}",
        email=email,
        status=CompanyStatus.ACTIVE,
    )
    db_session.add(company)
    await db_session.flush()

    user = User(
        company_id=company.id,
        full_name="Cookie Owner",
        mobile_number=f"+9198200{digits}",
        email=email,
        password_hash=hash_password(password),
        role=UserRole.COMPANY_ADMIN,
        is_active=True,
    )
    db_session.add(user)
    await db_session.commit()
    company_id = company.id
    user_id = user.id

    app.dependency_overrides[get_db] = lambda: db_session
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Web login sets HttpOnly access/refresh cookies + non-HttpOnly fg_csrf_token
            login_res = await client.post(
                "/api/v1/auth/login",
                json={"email": email, "password": password, "remember_me": True},
                headers={"X-Client-Type": "web"},
            )
            assert login_res.status_code == 200
            login_body = login_res.json()
            assert login_body["access_token"] is None
            assert login_body["refresh_token"] is None
            assert login_body["token_type"] == "bearer"

            set_cookies = login_res.headers.get_list("set-cookie")
            access_cookie_hdr = _find_set_cookie_header(set_cookies, settings.AUTH_COOKIE_NAME)
            refresh_cookie_hdr = _find_set_cookie_header(set_cookies, settings.REFRESH_COOKIE_NAME)
            csrf_cookie_hdr = _find_set_cookie_header(set_cookies, settings.CSRF_COOKIE_NAME)

            assert "httponly" in access_cookie_hdr.lower()
            assert "path=/" in access_cookie_hdr.lower()
            assert "httponly" in refresh_cookie_hdr.lower()
            assert "path=/api/v1/auth/refresh" in refresh_cookie_hdr.lower()
            assert "httponly" not in csrf_cookie_hdr.lower()

            csrf_token = client.cookies.get(settings.CSRF_COOKIE_NAME)
            assert csrf_token

            # 2. Cookie-authenticated GET succeeds without Authorization header
            me_res = await client.get("/api/v1/auth/me")
            assert me_res.status_code == 200
            assert me_res.json()["user"]["id"] == user_id
            assert me_res.json()["company"]["id"] == company_id

            # 3a. Cookie-authenticated PATCH without X-CSRF-Token fails with 403
            no_csrf_res = await client.patch(
                "/api/v1/auth/company",
                json={"company_name": f"CSRF Blocked {uid}"},
            )
            assert no_csrf_res.status_code == 403

            # 3b. Cookie-authenticated PATCH with mismatched X-CSRF-Token fails with 403
            bad_csrf_res = await client.patch(
                "/api/v1/auth/company",
                json={"company_name": f"CSRF Mismatch {uid}"},
                headers={"X-CSRF-Token": "wrong-csrf-value"},
            )
            assert bad_csrf_res.status_code == 403

            # 3c. Cookie-authenticated PATCH with matching X-CSRF-Token succeeds
            updated_name = f"Cookie Fleet Updated {uid}"
            good_csrf_res = await client.patch(
                "/api/v1/auth/company",
                json={"company_name": updated_name},
                headers={"X-CSRF-Token": csrf_token},
            )
            assert good_csrf_res.status_code == 200
            assert good_csrf_res.json()["company"]["company_name"] == updated_name

            # 4. Cookie-authenticated silent refresh rotates cookies and CSRF token
            refresh_res = await client.post(
                "/api/v1/auth/refresh",
                json={},
                headers={"X-CSRF-Token": csrf_token, "X-Client-Type": "web"},
            )
            assert refresh_res.status_code == 200
            assert refresh_res.json()["access_token"] is None
            rotated_csrf = client.cookies.get(settings.CSRF_COOKIE_NAME)
            assert rotated_csrf

            # 5. Logout without CSRF fails with 403; logout with CSRF clears cookies and revokes session
            logout_fail = await client.post("/api/v1/auth/logout")
            assert logout_fail.status_code == 403

            logout_ok = await client.post(
                "/api/v1/auth/logout",
                headers={"X-CSRF-Token": rotated_csrf},
            )
            assert logout_ok.status_code == 200

            logout_cookies = logout_ok.headers.get_list("set-cookie")
            for cname in (
                settings.AUTH_COOKIE_NAME,
                settings.REFRESH_COOKIE_NAME,
                settings.CSRF_COOKIE_NAME,
            ):
                hdr = _find_set_cookie_header(logout_cookies, cname)
                assert "max-age=0" in hdr.lower() or "expires=" in hdr.lower()

            me_after_logout = await client.get("/api/v1/auth/me")
            assert me_after_logout.status_code == 401

        sessions = (
            await db_session.execute(select(AuthSession).where(AuthSession.user_id == user_id))
        ).scalars().all()
        assert sessions
        assert all(s.revoked_at is not None for s in sessions)
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_bearer_mobile_api_clients_work_without_csrf(db_session):
    uid = uuid.uuid4().hex[:8]
    digits = f"{uuid.uuid4().int % 100000:05d}"
    email = f"mobile_api_{uid}@fleetguard.test"
    password = "MobilePassword123!"

    company = Company(
        company_name=f"Bearer Fleet {uid}",
        owner_name="Bearer Owner",
        mobile_number=f"+9198201{digits}",
        email=email,
        status=CompanyStatus.ACTIVE,
    )
    db_session.add(company)
    await db_session.flush()

    user = User(
        company_id=company.id,
        full_name="Bearer Owner",
        mobile_number=f"+9198201{digits}",
        email=email,
        password_hash=hash_password(password),
        role=UserRole.COMPANY_ADMIN,
        is_active=True,
    )
    db_session.add(user)
    await db_session.commit()

    app.dependency_overrides[get_db] = lambda: db_session
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # Mobile/API login without X-Client-Type: web still returns raw JWTs in JSON
            login_res = await client.post(
                "/api/v1/auth/login",
                json={"email": email, "password": password, "remember_me": False},
            )
            assert login_res.status_code == 200
            tokens = login_res.json()
            assert tokens["access_token"]
            assert tokens["refresh_token"]

            # Clear cookies to simulate stateless Bearer-only mobile/API client
            client.cookies.clear()
            auth_headers = {"Authorization": f"Bearer {tokens['access_token']}"}

            # Bearer GET & Bearer PATCH work without CSRF cookie or X-CSRF-Token header
            me_res = await client.get("/api/v1/auth/me", headers=auth_headers)
            assert me_res.status_code == 200

            patch_res = await client.patch(
                "/api/v1/auth/company",
                json={"company_name": f"Bearer Updated {uid}"},
                headers=auth_headers,
            )
            assert patch_res.status_code == 200
            assert patch_res.json()["company"]["company_name"] == f"Bearer Updated {uid}"
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_admin_cookie_auth_and_csrf_protection(db_session):
    uid = uuid.uuid4().hex[:8]
    admin_email = f"super_{uid}@fleetguard.com"
    password = "AdminSecretPassword123!"

    role = (
        await db_session.execute(select(AdminRole).where(AdminRole.name == "SUPER_ADMIN"))
    ).scalar_one_or_none()
    if role is None:
        role = AdminRole(name="SUPER_ADMIN", description="Super Admin")
        db_session.add(role)
        await db_session.flush()

    admin = AdminUser(
        full_name="Super Admin Cookie",
        email=admin_email,
        password_hash=hash_password(password),
        role_id=role.id,
        is_active=True,
    )
    db_session.add(admin)
    await db_session.commit()

    app.dependency_overrides[get_db] = lambda: db_session
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            login_res = await client.post(
                "/api/v1/admin/auth/login",
                json={"email": admin_email, "password": password},
                headers={"X-Client-Type": "web"},
            )
            assert login_res.status_code == 200
            assert login_res.json()["access_token"] is None

            csrf_token = client.cookies.get(settings.CSRF_COOKIE_NAME)
            assert csrf_token

            me_res = await client.get("/api/v1/admin/auth/me")
            assert me_res.status_code == 200
            assert me_res.json()["email"] == admin_email

            # Missing CSRF header rejected on admin logout
            logout_no_csrf = await client.post("/api/v1/admin/auth/logout")
            assert logout_no_csrf.status_code == 403

            logout_ok = await client.post(
                "/api/v1/admin/auth/logout",
                headers={"X-CSRF-Token": csrf_token},
            )
            assert logout_ok.status_code == 200

            me_after = await client.get("/api/v1/admin/auth/me")
            assert me_after.status_code == 401
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_cookie_policy_supports_debug_http_and_cross_origin_https(monkeypatch):
    from starlette.requests import Request
    from utils.auth_cookies import resolve_cookie_policy

    def _make_request(*, scheme: str = "http", headers: list[tuple[bytes, bytes]] | None = None) -> Request:
        return Request(
            {
                "type": "http",
                "method": "POST",
                "path": "/api/v1/auth/login",
                "scheme": scheme,
                "headers": headers or [],
            }
        )

    # Localhost plain HTTP stays Secure=False, SameSite=lax even if COOKIE_SECURE is True
    monkeypatch.setattr(settings, "COOKIE_SECURE", True)
    monkeypatch.setattr(settings, "COOKIE_SAMESITE", "lax")
    local_req = _make_request(
        scheme="http",
        headers=[
            (b"host", b"localhost:8000"),
            (b"origin", b"http://localhost:5174"),
        ],
    )
    assert resolve_cookie_policy(local_req) == (False, "lax")

    # Cross-origin HTTPS (Vercel -> Render) automatically upgrades SameSite=lax -> none with Secure=True
    cross_https_req = _make_request(
        scheme="http",
        headers=[
            (b"host", b"fleetguard-hpip.onrender.com"),
            (b"origin", b"https://fleetguard-delta.vercel.app"),
            (b"x-forwarded-proto", b"https"),
        ],
    )
    assert resolve_cookie_policy(cross_https_req) == (True, "none")

    # Same-origin HTTPS keeps SameSite=lax with Secure=True
    same_https_req = _make_request(
        scheme="https",
        headers=[
            (b"host", b"fleetguard-delta.vercel.app"),
            (b"origin", b"https://fleetguard-delta.vercel.app"),
        ],
    )
    assert resolve_cookie_policy(same_https_req) == (True, "lax")


def test_settings_debug_disables_cookie_secure_without_env_override(monkeypatch):
    from config import Settings

    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("TESTING", raising=False)
    monkeypatch.delenv("COOKIE_SECURE", raising=False)
    monkeypatch.delenv("DEBUG", raising=False)

    dev_settings = Settings(
        _env_file=None,
        DATABASE_URL="sqlite+aiosqlite:///./test_db.sqlite",
        SECRET_KEY="test-secret-key",
        DEBUG=True,
    )
    assert dev_settings.COOKIE_SECURE is False


@pytest.mark.asyncio
async def test_stale_refresh_cookie_without_csrf_returns_401_and_clears_cookies(db_session):
    app.dependency_overrides[get_db] = lambda: db_session
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # Simulate cross-origin SPA reload holding an invalid/expired refresh cookie without X-CSRF-Token
            client.cookies.set(settings.REFRESH_COOKIE_NAME, "stale-invalid-refresh-jwt")
            client.cookies.set(settings.CSRF_COOKIE_NAME, "stale-csrf-value")

            res = await client.post(
                "/api/v1/auth/refresh",
                json={},
                headers={"X-Client-Type": "web"},
            )
            assert res.status_code == 401
            set_cookies = res.headers.get_list("set-cookie")
            for cname in (
                settings.AUTH_COOKIE_NAME,
                settings.REFRESH_COOKIE_NAME,
                settings.CSRF_COOKIE_NAME,
            ):
                hdr = _find_set_cookie_header(set_cookies, cname)
                assert "max-age=0" in hdr.lower() or "expires=" in hdr.lower()
    finally:
        app.dependency_overrides.pop(get_db, None)
