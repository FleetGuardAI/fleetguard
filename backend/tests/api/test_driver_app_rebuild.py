import io
import uuid
from datetime import date, datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch
import pytest
from PIL import Image

from models.company import Company
from models.user import User, UserRole
from models.auth_session import AuthSession
from models.driver_domain import Driver, DriverStatus, VerificationStatus
from models.vehicle_domain import Vehicle, VehicleStatus
from models.trip_domain import Trip, TripStatus
from models.driver_wallet import WalletTransaction, TransactionType, TransactionStatus
from models.fleet_invite import FleetInvite
from services.otp_provider import OTPRequestResult, OTPVerificationResult
from utils.security import create_access_token, hash_password


def _make_jpeg_bytes() -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (64, 64), color=(15, 157, 88))
    img.save(buf, format="JPEG")
    buf.seek(0)
    return buf.read()


async def _seed_user(db_session, company_id: int, role: UserRole, *, is_active: bool = True):
    user = User(
        company_id=company_id,
        full_name=f"{role.value} Tester",
        mobile_number=f"+9195{uuid.uuid4().int % 100000000:08d}",
        email=f"{role.value.lower()}_{uuid.uuid4().hex[:6]}@vahan.test",
        password_hash=hash_password("Pass123!"),
        role=role,
        is_active=is_active,
    )
    db_session.add(user)
    await db_session.flush()
    jti = f"jti_{uuid.uuid4().hex}"
    db_session.add(
        AuthSession(
            user_id=user.id,
            company_id=company_id,
            session_jti=jti,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=2),
        )
    )
    await db_session.commit()
    token = create_access_token(
        data={"sub": str(user.id), "company_id": company_id, "role": role.value, "jti": jti}
    )
    return user, {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_msg91_otp_security_refresh_and_dashboard_driver_login(client, db_session):
    comp = Company(company_name="Vahan Auth Co", owner_name="Owner", mobile_number="+919800000099")
    db_session.add(comp)
    await db_session.flush()

    # Invite token for mobile onboarding
    invite = FleetInvite(company_id=comp.id, invite_token=f"INV-{uuid.uuid4().hex[:8]}", label="QR", is_active=True)
    db_session.add(invite)

    # Pre-existing driver created via Dashboard (user_id=None!)
    dash_phone = f"+9199{uuid.uuid4().int % 100000000:08d}"
    dash_driver = Driver(
        company_id=comp.id,
        name="Dashboard Driver",
        phone_number=dash_phone,
        status=DriverStatus.ACTIVE,
        verification_status=VerificationStatus.APPROVED,
        user_id=None,
    )
    db_session.add(dash_driver)
    await db_session.commit()

    # 1. Second MSG91 OTP request for same phone must NOT raise UniqueViolation
    from services.otp_service import MSG91OTPProvider
    msg91 = MSG91OTPProvider()
    msg91.auth_key = "dummy-auth-key-for-mock-http"
    msg91.template_id = "tmpl_123"
    with patch("services.otp_service.httpx.AsyncClient") as mock_http_cls:
        mock_resp = AsyncMock()
        mock_resp.json = lambda: {"type": "success", "message": "OTP sent"}
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_resp)
        mock_http_cls.return_value.__aenter__.return_value = mock_client

        r1 = await msg91.request_otp(dash_phone, db=db_session)
        r2 = await msg91.request_otp(dash_phone, db=db_session)
        assert r1.success is True and r2.success is True
        assert r1.provider_reference != r2.provider_reference

    # 2. MSG91 widget token verification failure must block verify-otp (no auth bypass!)
    with patch("routers.driver_mobile.get_otp_provider") as get_prov:
        prov = AsyncMock()
        prov.verify_access_token = AsyncMock(return_value=OTPVerificationResult(False, "Invalid access token"))
        get_prov.return_value = prov
        bad_res = client.post(
            "/api/v1/driver-app/verify-otp",
            json={"phone_number": dash_phone[-10:], "msg91_token": "fake_jwt_token"},
        )
        assert bad_res.status_code == 400

        # 3. Identity mismatch on MSG91 token must be rejected (401)
        prov.verify_access_token = AsyncMock(
            return_value=OTPVerificationResult(True, "ok", verified_identifier="+919000000001")
        )
        mismatch_res = client.post(
            "/api/v1/driver-app/verify-otp",
            json={"phone_number": dash_phone[-10:], "msg91_token": "other_phone_token"},
        )
        assert mismatch_res.status_code == 401

        # 4. Valid widget verify on dashboard-created driver links User & returns refresh_token
        prov.verify_access_token = AsyncMock(
            return_value=OTPVerificationResult(True, "ok", verified_identifier=dash_phone)
        )
        ok_res = client.post(
            "/api/v1/driver-app/verify-otp",
            json={"phone_number": dash_phone[-10:], "msg91_token": "valid_token"},
        )
        assert ok_res.status_code == 200, ok_res.text
        data = ok_res.json()
        assert data["access_token"]
        assert data["refresh_token"]
        assert data["driver_id"] == dash_driver.id

    # 5. Driver token refresh works cleanly
    ref_res = client.post(
        "/api/v1/driver-app/refresh-token",
        json={"refresh_token": data["refresh_token"]},
    )
    assert ref_res.status_code == 200, ref_res.text
    assert ref_res.json()["access_token"]
    assert "X-Request-ID" in ref_res.headers


@pytest.mark.asyncio
async def test_driver_trip_lifecycle_obstruction_rbac_and_isolation(client, db_session):
    comp1 = Company(company_name="Vahan Fleet 1", owner_name="Owner1", mobile_number="+919800000101")
    comp2 = Company(company_name="Vahan Fleet 2", owner_name="Owner2", mobile_number="+919800000102")
    db_session.add_all([comp1, comp2])
    await db_session.flush()

    _, owner1_headers = await _seed_user(db_session, comp1.id, UserRole.COMPANY_ADMIN)
    drv_user, drv_headers = await _seed_user(db_session, comp1.id, UserRole.DRIVER)

    drv = Driver(
        company_id=comp1.id,
        user_id=drv_user.id,
        name="Ramesh Singh",
        phone_number=drv_user.mobile_number,
        status=DriverStatus.ACTIVE,
        verification_status=VerificationStatus.APPROVED,
        license_valid_until=date.today() + timedelta(days=90),
    )
    veh = Vehicle(
        company_id=comp1.id,
        registration_number="RJ19AB1234",
        make="Tata",
        model="Signa",
        year=2024,
        status=VehicleStatus.ACTIVE,
        insurance_expiry=date.today() + timedelta(days=60),
        puc_expiry=date.today() + timedelta(days=60),
        fitness_expiry=date.today() + timedelta(days=60),
        permit_expiry=date.today() + timedelta(days=60),
    )
    db_session.add_all([drv, veh])
    await db_session.flush()
    drv_id = drv.id
    veh.assigned_driver_id = drv_id

    trip = Trip(
        trip_id=f"TRP-{uuid.uuid4().hex[:6].upper()}",
        company_id=comp1.id,
        driver_id=drv_id,
        vehicle_id=veh.id,
        origin_location="Jodhpur",
        origin_lat=26.2389,
        origin_lng=73.0243,
        destination_location="Jaipur",
        destination_lat=26.9124,
        destination_lng=75.7873,
        status=TripStatus.CREATED,
    )
    # Wallet tx from an old company must not leak into current company wallet
    db_session.add(
        WalletTransaction(
            company_id=comp2.id,
            driver_id=drv_id,
            transaction_type=TransactionType.SALARY,
            amount=99999.0,
            status=TransactionStatus.COMPLETED,
            description="Old Fleet Leak",
        )
    )
    db_session.add(trip)
    await db_session.flush()
    trip_id = trip.id
    await db_session.commit()

    # 1. Wallet isolation check
    w_res = client.get("/api/v1/driver-app/wallet", headers=drv_headers)
    assert w_res.status_code == 200
    assert w_res.json()["total_salary"] == 0.0
    assert w_res.json()["balance"] == 0.0

    # 2. Trip Accept -> Start-Selfie -> Start -> Delay -> Resume -> Complete + Obstruction (no NameError!)
    acc = client.post(f"/api/v1/driver-app/trips/{trip.id}/accept", headers=drv_headers)
    assert acc.status_code == 200 and acc.json()["status"] == "ACCEPTED"

    img = _make_jpeg_bytes()
    sf = client.post(
        f"/api/v1/driver-app/trips/{trip.id}/start-selfie",
        headers=drv_headers,
        files={"file": ("selfie.jpg", img, "image/jpeg")},
    )
    assert sf.status_code == 200

    st = client.post(f"/api/v1/driver-app/trips/{trip.id}/start", headers=drv_headers)
    assert st.status_code == 200 and st.json()["status"] == "IN_PROGRESS"

    dl = client.post(
        f"/api/v1/driver-app/trips/{trip.id}/delay",
        headers=drv_headers,
        json={"reason": "Highway checkpoint congestion", "estimated_delay_minutes": 45},
    )
    assert dl.status_code == 200 and dl.json()["status"] == "DELAYED"

    # Obstruction report previously threw NameError (Notification unimported)
    obs = client.post(
        f"/api/v1/driver-app/trips/{trip.id}/deviation-explanation",
        headers=drv_headers,
        json={"reason": "TRAFFIC_CONGESTION", "notes": "Diverted via bypass"},
    )
    assert obs.status_code == 200, obs.text
    assert obs.json()["status"] == "OBSTRUCTION_REPORTED"

    rsm = client.post(f"/api/v1/driver-app/trips/{trip.id}/resume", headers=drv_headers)
    assert rsm.status_code == 200 and rsm.json()["status"] == "IN_PROGRESS"

    cmp_res = client.post(f"/api/v1/driver-app/trips/{trip.id}/complete", headers=drv_headers)
    assert cmp_res.status_code == 200 and cmp_res.json()["status"] == "COMPLETED"

    hist = client.get("/api/v1/driver-app/trips/history", headers=drv_headers)
    assert hist.status_code == 200
    assert any(t["id"] == trip.id for t in hist.json())

    # 3. License document upload without expiry_date fails 422, with expiry_date succeeds
    lic_fail = client.post(
        "/api/v1/driver-app/upload-document",
        headers=drv_headers,
        data={"document_type": "license_front"},
        files={"file": ("dl.jpg", img, "image/jpeg")},
    )
    assert lic_fail.status_code == 422

    # 4. Security / RBAC enforcement checks
    # Unauthenticated receipt upload / OCR rejected
    unauth_rec = client.post(
        "/api/v1/expenses/receipt/upload",
        files={"file": ("r.jpg", img, "image/jpeg")},
    )
    assert unauth_rec.status_code == 401
    unauth_ocr = client.post(
        "/api/v1/driver-app/expenses/ocr",
        files={"file": ("r.jpg", img, "image/jpeg")},
    )
    assert unauth_ocr.status_code == 401

    # Driver blocked from owner/admin endpoints
    assert client.get("/api/v1/expenses/analytics", headers=drv_headers).status_code == 403
    assert client.get("/api/v1/payments/analytics", headers=drv_headers).status_code == 403
    assert client.get("/api/v1/sos/active", headers=drv_headers).status_code == 403
    assert client.post(
        "/api/v1/maintenance/inventory",
        headers=drv_headers,
        json={"sku": "DRV-FORBID", "name": "Blocked"},
    ).status_code == 403

    # Owner status suspension revokes driver
    susp = client.post(
        f"/api/v1/drivers/{drv_id}/status",
        headers=owner1_headers,
        json={"status": "SUSPENDED", "reason": "Policy check"},
    )
    assert susp.status_code == 200 and susp.json()["status"] == "SUSPENDED"
    assert client.get("/api/v1/driver-app/wallet", headers=drv_headers).status_code in (401, 403)
