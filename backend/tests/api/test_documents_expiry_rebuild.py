import io
import uuid
from datetime import date, datetime, timedelta, timezone
import pytest
from PIL import Image
from models.company import Company
from models.user import User, UserRole
from models.auth_session import AuthSession
from models.vehicle_domain import Vehicle, VehicleStatus
from models.driver_domain import Driver, DriverStatus
from utils.security import create_access_token, hash_password


def _make_test_jpeg_bytes() -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (64, 64), color=(240, 240, 240))
    img.save(buf, format="JPEG")
    buf.seek(0)
    return buf.read()


async def _seed_user(db_session, company_id: int, role: UserRole):
    user = User(
        company_id=company_id,
        full_name=f"{role.value} DocUser",
        mobile_number=f"+9196{uuid.uuid4().int % 100000000:08d}",
        email=f"{role.value.lower()}_{uuid.uuid4().hex[:6]}@doc.com",
        password_hash=hash_password("Pass123!"),
        role=role,
        is_active=True,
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
async def test_mandatory_expiry_enforcement_and_tracking(client, db_session):
    comp = Company(company_name="Compliance Docs Ltd", owner_name="Owner", mobile_number="+919800000010")
    db_session.add(comp)
    await db_session.flush()

    owner, owner_headers = await _seed_user(db_session, comp.id, UserRole.COMPANY_ADMIN)
    drv_user, drv_headers = await _seed_user(db_session, comp.id, UserRole.DRIVER)

    drv = Driver(
        company_id=comp.id,
        user_id=drv_user.id,
        name="Suresh Kumar",
        phone_number=drv_user.mobile_number,
        status=DriverStatus.ACTIVE,
        license_valid_until=date.today() + timedelta(days=10),
    )
    veh = Vehicle(
        company_id=comp.id,
        registration_number="DL01XY4455",
        make="Eicher",
        model="Pro 3015",
        year=2023,
        status=VehicleStatus.ACTIVE,
        assigned_driver_id=None,
        insurance_url="doc/ins.jpg",
        insurance_expiry=date.today() - timedelta(days=5),  # EXPIRED!
        puc_expiry=date.today() + timedelta(days=90),
    )
    db_session.add_all([drv, veh])
    await db_session.flush()
    veh.assigned_driver_id = drv.id
    await db_session.commit()
    await db_session.refresh(veh)

    img_bytes = _make_test_jpeg_bytes()

    # 1. Missing expiry_date must fail with HTTP 422
    fail_res = client.post(
        "/api/v1/documents",
        headers=owner_headers,
        files={"file": ("policy.jpg", io.BytesIO(img_bytes), "image/jpeg")},
        data={"name": "Vehicle Insurance", "category": "INSURANCE", "target_type": "VEHICLE", "target_id": str(veh.id)},
    )
    assert fail_res.status_code == 422, fail_res.text

    # 2. Driver attempting non-expiring override -> HTTP 403
    drv_override = client.post(
        "/api/v1/documents",
        headers=drv_headers,
        files={"file": ("id.jpg", io.BytesIO(img_bytes), "image/jpeg")},
        data={
            "name": "Aadhaar Card",
            "category": "AADHAAR",
            "target_type": "DRIVER",
            "target_id": str(drv.id),
            "is_non_expiring": "true",
            "non_expiring_justification": "Permanent Aadhaar card",
        },
    )
    assert drv_override.status_code == 403

    # 3. Admin non-expiring override WITHOUT justification -> HTTP 422
    no_just = client.post(
        "/api/v1/documents",
        headers=owner_headers,
        files={"file": ("rc.jpg", io.BytesIO(img_bytes), "image/jpeg")},
        data={"name": "Permanent RC", "category": "RC", "is_non_expiring": "true"},
    )
    assert no_just.status_code == 422

    # 4. Admin non-expiring WITH justification -> HTTP 201 NON_EXPIRING
    ok_non_exp = client.post(
        "/api/v1/documents",
        headers=owner_headers,
        files={"file": ("aadhaar.jpg", io.BytesIO(img_bytes), "image/jpeg")},
        data={
            "name": "Driver Aadhaar Card",
            "category": "AADHAAR",
            "target_type": "DRIVER",
            "target_id": str(drv.id),
            "is_non_expiring": "true",
            "non_expiring_justification": "Government Aadhaar identity has no fixed expiration.",
            "document_number": "XXXX-1234-5678",
        },
    )
    assert ok_non_exp.status_code == 201, ok_non_exp.text
    aadhaar_id = ok_non_exp.json()["id"]
    assert ok_non_exp.json()["expiry_status"] == "NON_EXPIRING"

    # Driver can read their own document with uppercase target_type="DRIVER" (bug fix!)
    get_drv_doc = client.get(f"/api/v1/documents/{aadhaar_id}", headers=drv_headers)
    assert get_drv_doc.status_code == 200, get_drv_doc.text

    # 5. Upload expiring document (due in 7 days -> EXPIRING_SOON)
    soon_exp = (date.today() + timedelta(days=7)).isoformat()
    ok_exp = client.post(
        "/api/v1/documents",
        headers=owner_headers,
        files={"file": ("fitness.jpg", io.BytesIO(img_bytes), "image/jpeg")},
        data={
            "name": "Fitness Certificate",
            "category": "FITNESS",
            "target_type": "VEHICLE",
            "target_id": str(veh.id),
            "expiry_date": soon_exp,
            "document_number": "FIT-9921",
            "issuing_authority": "RTO Delhi",
        },
    )
    assert ok_exp.status_code == 201, ok_exp.text
    assert ok_exp.json()["expiry_status"] == "EXPIRING_SOON"
    assert ok_exp.json()["days_remaining"] == 7

    # 6. Expiry summary + Sweep sends deduplicated alerts
    summary = client.get("/api/v1/documents/expiry/summary", headers=owner_headers).json()
    assert summary["expiring_soon"] >= 1
    assert summary["expired"] >= 1

    sweep1 = client.post("/api/v1/documents/expiry/sweep", headers=owner_headers).json()
    assert sweep1["alerts_sent"] >= 2
    sweep2 = client.post("/api/v1/documents/expiry/sweep", headers=owner_headers).json()
    assert sweep2["alerts_sent"] == 0  # Deduplicated!

    # 7. Driver vehicle detail reflects real EXPIRED insurance instead of hardcoded VALID
    vdetail = client.get("/api/v1/driver-app/vehicle", headers=drv_headers)
    assert vdetail.status_code == 200, vdetail.text
    assert vdetail.json()["insurance_status"] == "EXPIRED"
    assert vdetail.json()["fitness_status"] == "EXPIRING_SOON"
