"""
FleetGuard — Comprehensive Defensive Security Audit Regression Suite
Covers OWASP API Top 10 / ASVS Controls Remediated Across Layers:
1. SSRF Prevention (utils.url_safety & Traccar integration guardrails)
2. Cryptographic & Key Management Fail-Closed Enforcement (credential_crypto)
3. Authentication Hardening:
   - MSG91 widget token verification failure blocking (no bypass to OTP fallback)
   - MSG91 widget token single-use replay prevention
   - Refresh token rotation & reuse detection
   - Admin authentication constant-time timing parity & timestamp-based user token revocation
4. Operational Event Ingestion & Validation Pipeline Security:
   - Rejection of client-submitted internal pipeline events & SYSTEM_GENERATED capture methods
   - Prevention of spoofing VALIDATION_SUCCEEDED into ProcessingConsumer
   - Cross-tenant payload.company_id spoofing immunity in ProcessingConsumer
   - Fail-closed RuleExecutor behavior on rule evaluation/applicability crashes
5. Access Control, Tenant Isolation (BOLA/IDOR) & BFLA:
   - Cross-tenant storage signed-URL rejection & path traversal blocking
   - Expense domain cross-tenant FK linking block & horizontal DRIVER IDOR block
   - Driver document verification tenant boundary protection
   - Role-based access control enforcement (blocking DRIVER access on admin/fleet routes)
6. Headers, Rate Limit Key Extraction & CSV Injection Neutralization
"""

import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from database import get_db
from infrastructure.processing.consumer import ProcessingConsumer
from infrastructure.validation.executor import RuleExecutor
from infrastructure.validation.rule import BaseValidationRule
from main import app
from models.admin_domain import AdminRole, AdminRoleType, AdminUser
from models.auth_session import AuthSession
from models.company import Company, CompanyStatus
from models.document import Document, DocumentStorageStatus, DocumentVerificationStatus
from models.driver_domain import Driver, DriverStatus, VerificationStatus as DriverVerStatus
from models.expense_domain import Expense, ExpenseCategory, ExpenseStatus
from models.operational_event import CaptureMethod, EntityType, EventType, VerificationStatus
from models.ticket import Ticket, TicketStatus
from models.user import User, UserRole
from models.vehicle_domain import Vehicle
from routers.fuel import _sanitize_csv_cell
from schemas.evidence_package import EvidencePackage
from schemas.operational_event import OperationalEventResponse
from schemas.validation_sdk import RuleCategory, RuleResult, RuleSeverity, RuleStatus, ValidationContext
from services.admin_auth_service import (
    authenticate_admin,
    clear_admin_revocations_for_testing,
    create_access_token as create_admin_token,
    get_current_admin,
    revoke_all_admin_tokens_for_user,
)
from services.auth_service import _create_access_token, _create_refresh_token, refresh_access_token
from services.file_upload_service import storage_service
from services.otp_provider import OTPVerificationResult
from utils.credential_crypto import _get_fernet_key
from utils.rate_limiter import get_client_ip
from utils.security import hash_password
from utils.url_safety import validate_external_url


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def security_audit_fixture(db_session: AsyncSession):
    uid = uuid.uuid4().hex[:8]

    comp_a = Company(
        company_name=f"Audit Fleet A {uid}",
        owner_name="Owner A",
        mobile_number=f"+9191{uid[:8]}",
        email=f"a_{uid}@audit.test",
        status=CompanyStatus.ACTIVE,
    )
    comp_b = Company(
        company_name=f"Audit Fleet B {uid}",
        owner_name="Owner B",
        mobile_number=f"+9192{uid[:8]}",
        email=f"b_{uid}@audit.test",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add_all([comp_a, comp_b])
    await db_session.flush()

    admin_a = User(
        company_id=comp_a.id,
        full_name="Admin A",
        email=f"admin_a_{uid}@audit.test",
        mobile_number=f"+9193{uid[:8]}",
        password_hash=hash_password("StrongPass#123"),
        role=UserRole.COMPANY_ADMIN,
        is_active=True,
    )
    driver_user_a1 = User(
        company_id=comp_a.id,
        full_name="Driver A1",
        email=f"drv_a1_{uid}@audit.test",
        mobile_number=f"+9194{uid[:8]}",
        password_hash=hash_password("StrongPass#123"),
        role=UserRole.DRIVER,
        is_active=True,
    )
    driver_user_a2 = User(
        company_id=comp_a.id,
        full_name="Driver A2",
        email=f"drv_a2_{uid}@audit.test",
        mobile_number=f"+9195{uid[:8]}",
        password_hash=hash_password("StrongPass#123"),
        role=UserRole.DRIVER,
        is_active=True,
    )
    admin_b = User(
        company_id=comp_b.id,
        full_name="Admin B",
        email=f"admin_b_{uid}@audit.test",
        mobile_number=f"+9196{uid[:8]}",
        password_hash=hash_password("StrongPass#123"),
        role=UserRole.COMPANY_ADMIN,
        is_active=True,
    )
    db_session.add_all([admin_a, driver_user_a1, driver_user_a2, admin_b])
    await db_session.flush()

    drv_a1 = Driver(
        company_id=comp_a.id,
        user_id=driver_user_a1.id,
        name="Driver A1",
        phone_number=driver_user_a1.mobile_number,
        status=DriverStatus.ACTIVE,
    )
    drv_a2 = Driver(
        company_id=comp_a.id,
        user_id=driver_user_a2.id,
        name="Driver A2",
        phone_number=driver_user_a2.mobile_number,
        status=DriverStatus.ACTIVE,
    )
    drv_b = Driver(
        company_id=comp_b.id,
        name="Driver B",
        phone_number=f"+9197{uid[:8]}",
        status=DriverStatus.ACTIVE,
        verification_status=DriverVerStatus.PENDING_APPROVAL,
    )
    db_session.add_all([drv_a1, drv_a2, drv_b])
    await db_session.flush()

    veh_a = Vehicle(
        company_id=comp_a.id,
        registration_number=f"KA01{uid[:4].upper()}",
        current_odometer=1000.0,
    )
    veh_b = Vehicle(
        company_id=comp_b.id,
        registration_number=f"MH02{uid[:4].upper()}",
        current_odometer=2000.0,
    )
    db_session.add_all([veh_a, veh_b])
    await db_session.flush()

    exp_a2 = Expense(
        business_id=f"EXP-{uid[:6].upper()}A2",
        origin_id=f"test_{uid}_a2",
        company_id=comp_a.id,
        driver_id=drv_a2.id,
        vehicle_id=veh_a.id,
        category=ExpenseCategory.FUEL,
        title="Driver A2 Private Fuel",
        amount=1500.0,
        expense_date=datetime.now(timezone.utc),
        status=ExpenseStatus.PENDING,
    )
    exp_a1 = Expense(
        business_id=f"EXP-{uid[:6].upper()}A1",
        origin_id=f"test_{uid}_a1",
        company_id=comp_a.id,
        driver_id=drv_a1.id,
        vehicle_id=veh_a.id,
        category=ExpenseCategory.TOLL,
        title="Driver A1 Toll",
        amount=300.0,
        expense_date=datetime.now(timezone.utc),
        status=ExpenseStatus.PENDING,
    )
    ticket_a = Ticket(
        driver_id=drv_a1.id,
        vehicle_id=veh_a.id,
        issue_type="Fuel Receipt",
        description="Driver ticket",
        amount=500.0,
        status=TicketStatus.PENDING,
    )
    db_session.add_all([exp_a2, exp_a1, ticket_a])
    await db_session.commit()

    return {
        "uid": uid,
        "comp_a": comp_a,
        "comp_b": comp_b,
        "admin_a": admin_a,
        "driver_user_a1": driver_user_a1,
        "driver_user_a2": driver_user_a2,
        "admin_b": admin_b,
        "drv_a1": drv_a1,
        "drv_a2": drv_a2,
        "drv_b": drv_b,
        "veh_a": veh_a,
        "veh_b": veh_b,
        "exp_a1": exp_a1,
        "exp_a2": exp_a2,
        "ticket_a": ticket_a,
    }


async def _make_auth_header(db_session: AsyncSession, user: User) -> dict[str, str]:
    jti = f"jti-{uuid.uuid4().hex}"
    session = AuthSession(
        user_id=user.id,
        company_id=user.company_id,
        session_jti=jti,
        remember_me=False,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=2),
    )
    db_session.add(session)
    await db_session.commit()
    token = _create_access_token(user, jti=jti, remember_me=False)
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# 1. SSRF & Cryptography Fail-Closed Tests
# ---------------------------------------------------------------------------

def test_ssrf_blocks_loopback_metadata_private_and_non_http_schemes():
    blocked = [
        "http://127.0.0.1:8082",
        "http://localhost/api/server",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5:8082",
        "http://192.168.1.10",
        "http://[::1]:8080",
        "file:///etc/passwd",
        "ftp://traccar.example.com",
        "http://user:pass@traccar.example.com",
    ]
    for url in blocked:
        with pytest.raises(ValueError):
            validate_external_url(url)

    with patch("utils.url_safety.socket.getaddrinfo") as mock_dns:
        mock_dns.return_value = [
            (2, 1, 6, "", ("93.184.216.34", 443)),
        ]
        assert validate_external_url("https://traccar.example.com:8082/") == "https://traccar.example.com:8082"

    with patch("utils.url_safety.socket.getaddrinfo") as mock_dns:
        mock_dns.return_value = [
            (2, 1, 6, "", ("169.254.169.254", 80)),
        ]
        with pytest.raises(ValueError, match="restricted network range"):
            validate_external_url("https://rebind.attacker.example")


def test_credential_crypto_fails_closed_when_keys_missing_or_short(monkeypatch):
    from utils import credential_crypto

    monkeypatch.setattr(credential_crypto.settings, "FIELD_ENCRYPTION_KEY", "", raising=False)
    monkeypatch.setattr(credential_crypto.settings, "SECRET_KEY", "short")
    with pytest.raises(RuntimeError):
        _get_fernet_key()


# ---------------------------------------------------------------------------
# 2. Authentication, MSG91 Token Bypass/Replay, Refresh Rotation & Admin Auth
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_msg91_failed_token_never_bypasses_to_otp_fallback(db_session: AsyncSession):
    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        failed_result = OTPVerificationResult(success=False, message="MSG91 signature rejected")
        mock_provider = MagicMock()
        mock_provider.verify_access_token = AsyncMock(return_value=failed_result)

        with patch("routers.driver_mobile.get_otp_provider", return_value=mock_provider):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.post(
                    "/api/v1/driver-app/verify-otp",
                    json={
                        "phone_number": "9998887776",
                        "req_id": "invalid-or-empty",
                        "otp_code": "123456",
                        "msg91_token": "forged-jwt-token",
                    },
                )
        assert resp.status_code == 400
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_msg91_widget_token_replay_is_rejected(db_session: AsyncSession, monkeypatch):
    from config import settings
    from services.otp_service import MSG91OTPProvider

    monkeypatch.setattr(settings, "MSG91_AUTH_KEY", "dummy-auth-key")
    provider = MSG91OTPProvider()
    fake_payload = {"type": "success", "message": "919876543210"}

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = fake_payload

    mock_http = AsyncMock()
    mock_http.post = AsyncMock(return_value=mock_response)
    mock_http.__aenter__ = AsyncMock(return_value=mock_http)
    mock_http.__aexit__ = AsyncMock(return_value=False)

    with patch("httpx.AsyncClient", return_value=mock_http):
        first = await provider.verify_access_token("widget-tok-abc", expected_identifier="9876543210", db=db_session)
        assert first.success is True

        # Replay of the exact same widget token must fail
        second = await provider.verify_access_token("widget-tok-abc", expected_identifier="9876543210", db=db_session)
        assert second.success is False
        assert "already been used" in second.message.lower()

        # Token bound to a different phone number must fail identity binding
        third = await provider.verify_access_token("widget-tok-other", expected_identifier="9111111111", db=db_session)
        assert third.success is False


@pytest.mark.asyncio
async def test_refresh_token_rotation_blocks_reuse(db_session: AsyncSession, security_audit_fixture):
    user = security_audit_fixture["admin_a"]
    jti_1 = uuid.uuid4().hex
    session = AuthSession(
        user_id=user.id,
        company_id=user.company_id,
        session_jti=jti_1,
        remember_me=False,
        expires_at=datetime.now(timezone.utc) + timedelta(days=7),
    )
    db_session.add(session)
    await db_session.commit()

    rt_1 = _create_refresh_token(user, jti=jti_1, remember_me=False)
    rotated = await refresh_access_token(rt_1, db=db_session)
    assert rotated.refresh_token != rt_1

    # Replaying old refresh token rt_1 after rotation must fail with 401
    with pytest.raises(HTTPException) as exc_info:
        await refresh_access_token(rt_1, db=db_session)
    assert exc_info.value.status_code == 401


@pytest.mark.asyncio
async def test_admin_auth_timing_and_timestamp_revocation(db_session: AsyncSession):
    clear_admin_revocations_for_testing()
    role = AdminRole(name=AdminRoleType.SUPER_ADMIN, description="SA")
    db_session.add(role)
    await db_session.flush()

    admin = AdminUser(
        email=f"secadmin_{uuid.uuid4().hex[:6]}@audit.test",
        full_name="Sec Admin",
        password_hash=hash_password("ValidAdmin#123"),
        role_id=role.id,
        is_active=False,
    )
    db_session.add(admin)
    await db_session.commit()

    # Inactive admin + WRONG password must return 401 (no inactive account enumeration)
    with pytest.raises(HTTPException) as wrong_pw_exc:
        await authenticate_admin(admin.email, "WrongPass!", db_session)
    assert wrong_pw_exc.value.status_code == 401

    # Inactive admin + CORRECT password returns 403
    with pytest.raises(HTTPException) as inactive_exc:
        await authenticate_admin(admin.email, "ValidAdmin#123", db_session)
    assert inactive_exc.value.status_code == 403

    admin.is_active = True
    await db_session.commit()

    old_tok = create_admin_token({"sub": admin.email, "admin_id": admin.id, "iat": int(datetime.now(timezone.utc).timestamp()) - 30})
    revoke_all_admin_tokens_for_user(admin.id)

    with pytest.raises(HTTPException) as revoked_exc:
        await get_current_admin(token=old_tok, db=db_session)
    assert revoked_exc.value.status_code == 401

    # Token issued AFTER user revocation remains usable
    new_tok = create_admin_token({"sub": admin.email, "admin_id": admin.id, "iat": int(datetime.now(timezone.utc).timestamp()) + 5})
    authed = await get_current_admin(token=new_tok, db=db_session)
    assert authed.id == admin.id
    clear_admin_revocations_for_testing()


# ---------------------------------------------------------------------------
# 3. Event Ingestion, Processing Consumer & Validation Engine Fail-Closed
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_operational_events_blocks_internal_pipeline_spoofing(db_session: AsyncSession, security_audit_fixture):
    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        admin_a = security_audit_fixture["admin_a"]
        drv_user = security_audit_fixture["driver_user_a1"]

        admin_headers = await _make_auth_header(db_session, admin_a)
        drv_headers = await _make_auth_header(db_session, drv_user)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Internal VALIDATION_SUCCEEDED blocked over REST
            r1 = await client.post(
                "/api/v1/events",
                headers=admin_headers,
                json={
                    "event_type": "VALIDATION_SUCCEEDED",
                    "entity_type": "EXPENSE",
                    "entity_id": "1",
                    "occurred_at": datetime.now(timezone.utc).isoformat(),
                    "capture_method": "MANUAL_ENTRY",
                    "payload": {"company_id": 999},
                },
            )
            assert r1.status_code == 403

            # 2. SYSTEM_GENERATED capture method blocked over REST
            r2 = await client.post(
                "/api/v1/events",
                headers=admin_headers,
                json={
                    "event_type": "FUEL_FILLED",
                    "entity_type": "VEHICLE",
                    "entity_id": "1",
                    "occurred_at": datetime.now(timezone.utc).isoformat(),
                    "capture_method": "SYSTEM_GENERATED",
                    "payload": {},
                },
            )
            assert r2.status_code == 403

            # 3. DRIVER blocked from emitting administrative event types
            r3 = await client.post(
                "/api/v1/events",
                headers=drv_headers,
                json={
                    "event_type": "EXPENSE_APPROVED",
                    "entity_type": "EXPENSE",
                    "entity_id": "1",
                    "occurred_at": datetime.now(timezone.utc).isoformat(),
                    "capture_method": "MANUAL_ENTRY",
                    "payload": {},
                },
            )
            assert r3.status_code == 403
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_processing_consumer_rejects_untrusted_validation_succeeded():
    mock_svc = MagicMock()
    mock_svc.process = AsyncMock()
    consumer = ProcessingConsumer(processing_service=mock_svc)
    now = datetime.now(timezone.utc)
    spoofed = OperationalEventResponse(
        id=uuid.uuid4(),
        company_id=1,
        event_type=EventType.VALIDATION_SUCCEEDED,
        entity_type=EntityType.EXPENSE,
        entity_id="99",
        occurred_at=now,
        recorded_at=now,
        created_at=now,
        updated_at=now,
        capture_method=CaptureMethod.MANUAL_ENTRY,
        verification_status=VerificationStatus.VERIFIED,
        created_by="user:42",
        payload={"target_event_id": str(uuid.uuid4())},
        event_metadata=None,
        notes=None,
    )
    await consumer.handle(spoofed)
    mock_svc.process.assert_not_awaited()


@pytest.mark.asyncio
async def test_rule_executor_fails_closed_on_crash():
    class CrashingRule(BaseValidationRule):
        name = "CrashingRule"
        category = RuleCategory.FRAUD
        priority = 1

        def applies_to(self, context: ValidationContext) -> bool:
            return True

        async def evaluate(self, context: ValidationContext) -> RuleResult:
            raise RuntimeError("Unexpected DB failure")

    now = datetime.now(timezone.utc)
    event = OperationalEventResponse(
        id=uuid.uuid4(),
        company_id=1,
        event_type=EventType.FUEL_FILLED,
        entity_type=EntityType.VEHICLE,
        entity_id="1",
        occurred_at=now,
        recorded_at=now,
        created_at=now,
        updated_at=now,
        capture_method=CaptureMethod.MANUAL_ENTRY,
        verification_status=VerificationStatus.PENDING,
        created_by="user:1",
        payload={},
    )
    ctx = ValidationContext(
        event=event,
        evidence_package=EvidencePackage(event_id=event.id, collection_status="COMPLETED"),
    )
    results = await RuleExecutor().execute_all([CrashingRule()], ctx)
    assert len(results) == 1
    assert results[0].status == RuleStatus.ERROR
    assert results[0].severity == RuleSeverity.WARNING


# ---------------------------------------------------------------------------
# 4. Tenant Isolation, Signed Storage, BOLA, IDOR & BFLA
# ---------------------------------------------------------------------------

def test_signed_url_blocks_cross_tenant_and_path_traversal():
    assert storage_service.create_signed_url("company_2/secret.pdf", expected_company_id=1) is None
    assert storage_service.create_signed_url("../../etc/passwd", expected_company_id=1) is None
    assert storage_service.create_signed_url("https://evil.example/a.pdf", expected_company_id=1) is None
    assert storage_service.create_signed_url("company_1/receipts/abc.png", expected_company_id=1) is not None


@pytest.mark.asyncio
async def test_expense_and_document_tenant_isolation_and_bfla(db_session: AsyncSession, security_audit_fixture):
    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        admin_a = security_audit_fixture["admin_a"]
        drv_user_a1 = security_audit_fixture["driver_user_a1"]
        exp_a1 = security_audit_fixture["exp_a1"]
        exp_a2 = security_audit_fixture["exp_a2"]
        veh_b = security_audit_fixture["veh_b"]
        drv_b = security_audit_fixture["drv_b"]
        ticket_a = security_audit_fixture["ticket_a"]

        # Create a Company A document mistakenly pointing target_id to Company B driver_id (legacy / forged edge)
        cross_doc = Document(
            id=uuid.uuid4(),
            original_filename="lic.jpg",
            mime_type="image/jpeg",
            storage_path="company_1/docs/lic.jpg",
            status=DocumentStorageStatus.AVAILABLE,
            verification_status=DocumentVerificationStatus.PENDING,
            uploaded_by=str(admin_a.id),
            company_id=admin_a.company_id,
            category="license_front",
            target_id=str(drv_b.id),
            target_type="DRIVER",
        )
        db_session.add(cross_doc)
        await db_session.commit()

        admin_headers = await _make_auth_header(db_session, admin_a)
        drv_headers = await _make_auth_header(db_session, drv_user_a1)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Cross-tenant vehicle FK injection in PATCH /api/v1/expenses/{id} blocked
            r_fk = await client.patch(
                f"/api/v1/expenses/{exp_a1.id}",
                headers=admin_headers,
                json={"vehicle_id": veh_b.id},
            )
            assert r_fk.status_code == 400

            # 2. Horizontal DRIVER IDOR blocked on another driver's expense in the same company
            r_idor = await client.get(
                f"/api/v1/expenses/{exp_a2.id}",
                headers=drv_headers,
            )
            assert r_idor.status_code == 403

            # 3. Document verify cannot mutate cross-tenant Driver.verification_status
            r_doc = await client.post(
                f"/api/v1/documents/{cross_doc.id}/verify",
                headers=admin_headers,
                json={"status": "APPROVED"},
            )
            assert r_doc.status_code == 200
            await db_session.refresh(drv_b)
            assert drv_b.verification_status == DriverVerStatus.PENDING_APPROVAL

            # 4. BFLA checks: DRIVER role rejected (403) across privileged routes
            bfla_checks = [
                ("GET", "/api/v1/fuel/dashboard", None),
                ("GET", "/api/v1/fuel/reports/export", None),
                ("POST", f"/api/tickets/{ticket_a.id}/action", {"action": "approve"}),
                ("POST", "/api/v1/fleet/invite", {"label": "Rogue Invite"}),
                ("GET", "/api/v1/sos/active", None),
                ("GET", "/api/v1/owner/dashboard/kpis", None),
                ("POST", "/api/v1/vehicles", {"registration_number": "XX00YY1234"}),
            ]
            for method, path, body in bfla_checks:
                res = await client.request(method, path, headers=drv_headers, json=body)
                assert res.status_code == 403, f"Expected 403 for DRIVER on {method} {path}, got {res.status_code}"
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 5. CSV Injection, Rate Limiter IP Spoofing & Security Headers
# ---------------------------------------------------------------------------

def test_csv_formula_injection_sanitized():
    assert _sanitize_csv_cell("=cmd|' /C calc'!A0") == "'=cmd|' /C calc'!A0"
    assert _sanitize_csv_cell("+SUM(A1:A2)") == "'+SUM(A1:A2)"
    assert _sanitize_csv_cell("-1+1") == "'-1+1"
    assert _sanitize_csv_cell("@SUM(1,2)") == "'@SUM(1,2)"
    assert _sanitize_csv_cell(" \t=1") == "' \t=1"
    assert _sanitize_csv_cell("IndianOil Station") == "IndianOil Station"
    assert _sanitize_csv_cell(42.5) == 42.5


def test_rate_limiter_uses_rightmost_proxy_hop():
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/v1/auth/login",
        "headers": [(b"x-forwarded-for", b"1.2.3.4, 203.0.113.9")],
        "client": ("10.0.0.1", 12345),
    }
    assert get_client_ip(Request(scope)) == "203.0.113.9"

    bad_scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/v1/auth/login",
        "headers": [(b"x-forwarded-for", b"1.2.3.4, not-an-ip")],
        "client": ("10.0.0.1", 12345),
    }
    assert get_client_ip(Request(bad_scope)) == "10.0.0.1"


@pytest.mark.asyncio
async def test_security_headers_csp_and_xss_hardened():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.get("/")
    assert res.status_code == 200
    assert res.headers.get("X-XSS-Protection") == "0"
    csp = res.headers.get("Content-Security-Policy", "")
    assert "script-src 'self';" in csp
    assert "'unsafe-inline'" not in csp.split("script-src")[1].split(";")[0]
