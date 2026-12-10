import io
import uuid
from datetime import datetime, timedelta, timezone
import pytest
from models.auth_session import AuthSession
from models.company import Company
from models.driver_domain import Driver, DriverStatus
from models.trip_domain import Trip, TripStatus
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from services.iam_service import ensure_company_iam_seeded
from sqlalchemy import select
from models.iam_domain import TenantRole
from utils.security import create_access_token, hash_password


async def _seed_session_user(
    db_session,
    company_id: int,
    role: UserRole,
    user_type: str = "EMPLOYEE",
):
    user = User(
        company_id=company_id,
        full_name=f"{role.value} Test",
        mobile_number=f"+9194{uuid.uuid4().int % 100000000:08d}",
        email=f"{role.value.lower()}_{uuid.uuid4().hex[:6]}@ownerapp.test",
        password_hash=hash_password("Pass123!"),
        role=role,
        user_type=user_type,
        allowed_platforms=["DRIVER_APP"] if role == UserRole.DRIVER else ["OWNER_WEB", "OWNER_APP"],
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
async def test_owner_receipt_ocr_and_dashboard_rbac(client, db_session):
    comp = Company(company_name="Vahan Owner Test", owner_name="Owner", mobile_number="+919800000088")
    db_session.add(comp)
    await db_session.flush()

    owner, owner_headers = await _seed_session_user(db_session, comp.id, UserRole.COMPANY_ADMIN, user_type="OWNER")
    drv_user, drv_headers = await _seed_session_user(db_session, comp.id, UserRole.DRIVER, user_type="DRIVER")

    # Seed IAM roles & a Fleet Manager staff account (with explicit dashboard.view permission)
    await ensure_company_iam_seeded(comp.id, db_session)
    mgr_user, mgr_headers = await _seed_session_user(db_session, comp.id, UserRole.FLEET_MANAGER, user_type="EMPLOYEE")
    mgr_role = (
        await db_session.execute(
            select(TenantRole).where(
                TenantRole.company_id == comp.id,
                TenantRole.code == "FLEET_MANAGER",
            )
        )
    ).scalar_one()
    mgr_user.primary_role_id = mgr_role.id
    db_session.add(mgr_user)
    await db_session.commit()

    # 1. Owner App KPI endpoint works for Owner & Fleet Manager, strictly blocked for Driver
    res_owner = client.get("/api/v1/owner/dashboard/kpis", headers=owner_headers)
    assert res_owner.status_code == 200, res_owner.text

    res_mgr = client.get("/api/v1/owner/dashboard/kpis", headers=mgr_headers)
    assert res_mgr.status_code == 200, res_mgr.text

    res_drv = client.get("/api/v1/owner/dashboard/kpis", headers=drv_headers)
    assert res_drv.status_code == 403

    # 2. Owner-accessible Receipt OCR endpoint uploads & returns storage_path + signed_url
    from PIL import Image
    fake_img = io.BytesIO()
    Image.new("RGB", (24, 24), color="green").save(fake_img, format="JPEG")
    fake_img.seek(0)
    ocr_res = client.post(
        "/api/v1/expenses/receipt/ocr",
        headers=owner_headers,
        files={"file": ("fuel_receipt.jpg", fake_img, "image/jpeg")},
    )
    assert ocr_res.status_code == 200, ocr_res.text
    ocr_body = ocr_res.json()
    assert ocr_body["storage_path"]
    assert ocr_body["signed_url"]
    assert ocr_body["filename"] == "fuel_receipt.jpg"

    # 3. Owner Support Ticket round-trip (/api/v1/support/tickets)
    tkt_res = client.post(
        "/api/v1/support/tickets",
        headers=owner_headers,
        json={
            "title": "GPS Device offline on MH12",
            "description": "Teltonika IMEI stopped pinging after crossing toll.",
            "category": "TECHNICAL",
            "priority": "HIGH",
        },
    )
    assert tkt_res.status_code == 201, tkt_res.text
    tkt_id = tkt_res.json()["id"]

    reply_res = client.post(
        f"/api/v1/support/tickets/{tkt_id}/messages",
        headers=owner_headers,
        json={"content": "Checked SIM balance; requesting hardware diagnostic."},
    )
    assert reply_res.status_code == 201, reply_res.text

    list_res = client.get("/api/v1/support/tickets", headers=owner_headers)
    assert list_res.status_code == 200
    assert any(item["id"] == tkt_id for item in list_res.json())
