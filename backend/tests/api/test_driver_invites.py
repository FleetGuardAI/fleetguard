"""
Tests for Driver Invite Onboarding & Approval Flow:
1. Owner invite creation (QR payload, WhatsApp Hinglish text, optional vehicle pre-assignment).
2. Active invite listing and revocation (`GET`/`DELETE /api/v1/drivers/invites`).
3. Cross-org RLS/tenant isolation (Org B cannot see, revoke, or attach vehicles to Org A invites).
4. Public lookup (`GET /api/v1/driver-mobile/invites/{invite_code}`): 200 valid, 404 unknown, 410 expired/revoked/exhausted.
5. Atomic OTP-bound accept (`POST /api/v1/driver-mobile/invites/{invite_code}/accept`), idempotent re-attempts while PENDING_KYC,
   duplicate rejection once past PENDING_KYC, and deprecated manual endpoint backwards compatibility.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from models.auth_session import AuthSession
from models.company import Company, CompanyStatus
from models.driver_domain import Driver, DriverStatus, VerificationStatus
from models.driver_invite import DriverInvite
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from utils.security import create_access_token, hash_password


async def _seed_org(db_session, *, label: str):
    now = datetime.now(timezone.utc)
    uid = uuid.uuid4().hex[:6]
    digits = f"{uuid.uuid4().int % 100000:05d}"

    comp = Company(
        company_name=f"{label} Logistics {uid}",
        owner_name=f"Owner {label}",
        mobile_number=f"+9191{digits}{uid[:3].replace('a', '1').replace('b', '2').replace('c', '3').replace('d', '4').replace('e', '5').replace('f', '6')}"[:13],
        email=f"org_{label.lower()}_{uid}@invite.test",
        status=CompanyStatus.ACTIVE,
    )
    # Guarantee digits-only E.164 mobile_number
    comp.mobile_number = f"+9191{uuid.uuid4().int % 100000000:08d}"
    db_session.add(comp)
    await db_session.flush()

    owner = User(
        company_id=comp.id,
        full_name=f"Owner {label}",
        mobile_number=f"+9192{uuid.uuid4().int % 100000000:08d}",
        email=f"owner_{label.lower()}_{uid}@invite.test",
        password_hash=hash_password("Pass123!"),
        role=UserRole.COMPANY_ADMIN,
        user_type="OWNER",
        allowed_platforms=["OWNER_WEB", "OWNER_APP"],
        is_active=True,
    )
    db_session.add(owner)
    await db_session.flush()

    jti = f"jti_{uuid.uuid4().hex}"
    db_session.add(
        AuthSession(
            user_id=owner.id,
            company_id=comp.id,
            session_jti=jti,
            expires_at=now + timedelta(hours=2),
        )
    )
    vehicle = Vehicle(
        company_id=comp.id,
        registration_number=f"HR55{uid[:2].upper()}{uuid.uuid4().int % 9000 + 1000}",
        make="Tata",
        model="Prima",
        status=VehicleStatus.ACTIVE,
    )
    db_session.add(vehicle)
    await db_session.commit()

    token = create_access_token(
        data={
            "sub": str(owner.id),
            "company_id": comp.id,
            "role": UserRole.COMPANY_ADMIN.value,
            "jti": jti,
        }
    )
    return {
        "company": comp,
        "owner": owner,
        "vehicle": vehicle,
        "headers": {"Authorization": f"Bearer {token}"},
    }


@pytest.mark.asyncio
async def test_owner_invite_lifecycle_and_cross_org_isolation(client, db_session):
    org_a = await _seed_org(db_session, label="Alpha")
    org_b = await _seed_org(db_session, label="Beta")

    # 1. Create invite in Org A with pre-assigned vehicle
    res = client.post(
        "/api/v1/drivers/invites",
        headers=org_a["headers"],
        json={"vehicle_id": org_a["vehicle"].id, "max_uses": 2, "expires_in_hours": 24},
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert len(body["invite_code"]) == 8
    assert body["invite_code"].isupper()
    assert body["qr_payload"] == f"fleetguard://join?code={body['invite_code']}"
    assert body["invite_code"] in body["share_url"]
    assert body["invite_code"] in body["whatsapp_text"]
    assert org_a["company"].company_name in body["whatsapp_text"]
    assert body["vehicle_id"] == org_a["vehicle"].id

    # 2. Cross-org vehicle pre-assignment must fail with 404
    bad_veh_res = client.post(
        "/api/v1/drivers/invites",
        headers=org_b["headers"],
        json={"vehicle_id": org_a["vehicle"].id},
    )
    assert bad_veh_res.status_code == 404

    # 3. Listing invites is strictly scoped to Org A (Org B sees empty)
    list_a = client.get("/api/v1/drivers/invites", headers=org_a["headers"])
    assert list_a.status_code == 200
    assert any(x["invite_id"] == body["invite_id"] for x in list_a.json())

    list_b = client.get("/api/v1/drivers/invites", headers=org_b["headers"])
    assert list_b.status_code == 200
    assert all(x["invite_id"] != body["invite_id"] for x in list_b.json())

    # 4. Org B cannot revoke Org A's invite
    del_b = client.delete(
        f"/api/v1/drivers/invites/{body['invite_id']}",
        headers=org_b["headers"],
    )
    assert del_b.status_code == 404

    # 5. Org A revokes invite -> public lookup returns 410 Gone
    del_a = client.delete(
        f"/api/v1/drivers/invites/{body['invite_id']}",
        headers=org_a["headers"],
    )
    assert del_a.status_code == 200
    assert del_a.json()["status"] == "revoked"

    lookup_revoked = client.get(f"/api/v1/driver-mobile/invites/{body['invite_code']}")
    assert lookup_revoked.status_code == 410


@pytest.mark.asyncio
async def test_public_lookup_expiry_and_invalid_codes(client, db_session):
    org_a = await _seed_org(db_session, label="Lookup")

    # Unknown code -> 404
    missing = client.get("/api/v1/driver-mobile/invites/ZZZZ9999")
    assert missing.status_code == 404

    # Create valid invite
    res = client.post("/api/v1/drivers/invites", headers=org_a["headers"])
    assert res.status_code == 201
    code = res.json()["invite_code"]
    invite_id = uuid.UUID(res.json()["invite_id"])

    # Valid lookup returns org_name without leaking org_id
    ok = client.get(f"/api/v1/driver-mobile/invites/{code.lower()}")
    assert ok.status_code == 200, ok.text
    ok_body = ok.json()
    assert ok_body["valid"] is True
    assert ok_body["org_name"] == org_a["company"].company_name
    assert ok_body["invite_code"] == code
    assert "org_id" not in ok_body

    # Expire invite -> 410 Gone
    inv = await db_session.get(DriverInvite, invite_id)
    inv.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    await db_session.commit()

    expired = client.get(f"/api/v1/driver-mobile/invites/{code}")
    assert expired.status_code == 410


@pytest.mark.asyncio
async def test_accept_invite_idempotency_and_duplicate_guards(client, db_session):
    org_a = await _seed_org(db_session, label="AcceptA")
    org_b = await _seed_org(db_session, label="AcceptB")

    create_res = client.post(
        "/api/v1/drivers/invites",
        headers=org_a["headers"],
        json={"vehicle_id": org_a["vehicle"].id, "max_uses": 1},
    )
    assert create_res.status_code == 201
    code_a = create_res.json()["invite_code"]
    invite_a_id = uuid.UUID(create_res.json()["invite_id"])

    create_b = client.post("/api/v1/drivers/invites", headers=org_b["headers"])
    assert create_b.status_code == 201
    code_b = create_b.json()["invite_code"]

    driver_phone = f"+9198{uuid.uuid4().int % 100000000:08d}"

    # 1. Request OTP & accept invite
    otp_res = client.post("/api/v1/driver-app/send-otp", json={"phone_number": driver_phone})
    assert otp_res.status_code == 200, otp_res.text
    req_id = otp_res.json()["req_id"]

    accept_res = client.post(
        f"/api/v1/driver-mobile/invites/{code_a}/accept",
        json={
            "phone_number": driver_phone,
            "req_id": req_id,
            "otp_code": "123456",
            "name": "Ramesh Kumar",
        },
    )
    assert accept_res.status_code == 200, accept_res.text
    acc = accept_res.json()
    assert acc["org_id"] == org_a["company"].id
    assert acc["org_name"] == org_a["company"].company_name
    assert acc["driver_status"] == "INACTIVE"
    assert acc["verification_status"] == "PENDING_DOCUMENTS"
    assert acc["onboarding_state"] == "PENDING_KYC"
    assert acc["is_new_driver"] is True
    assert acc["access_token"]

    # Verify onboarding JWT can access driver profile endpoint
    prof_res = client.get(
        "/api/v1/driver-app/profile",
        headers={"Authorization": f"Bearer {acc['access_token']}"},
    )
    assert prof_res.status_code == 200, prof_res.text
    assert prof_res.json()["company_id"] == org_a["company"].id

    # Verify uses_count incremented once
    inv_row = await db_session.get(DriverInvite, invite_a_id)
    await db_session.refresh(inv_row)
    assert inv_row.uses_count == 1

    # 2. Idempotent re-attempt for same (org_id, phone) while still PENDING_KYC
    otp_res_2 = client.post("/api/v1/driver-app/send-otp", json={"phone_number": driver_phone})
    req_id_2 = otp_res_2.json()["req_id"]
    reaccept_res = client.post(
        f"/api/v1/driver-mobile/invites/{code_a}/accept",
        json={
            "phone_number": driver_phone,
            "req_id": req_id_2,
            "otp_code": "123456",
        },
    )
    assert reaccept_res.status_code == 200, reaccept_res.text
    assert reaccept_res.json()["is_new_driver"] is False
    assert reaccept_res.json()["driver_id"] == acc["driver_id"]

    # No duplicate driver row and uses_count stays 1
    count_drivers = (
        await db_session.execute(
            select(func.count(Driver.id)).where(Driver.phone_number == driver_phone)
        )
    ).scalar_one()
    assert count_drivers == 1
    await db_session.refresh(inv_row)
    assert inv_row.uses_count == 1

    # 3. Same driver cannot join a different org via invite (must transfer)
    otp_res_3 = client.post("/api/v1/driver-app/send-otp", json={"phone_number": driver_phone})
    req_id_3 = otp_res_3.json()["req_id"]
    cross_accept = client.post(
        f"/api/v1/driver-mobile/invites/{code_b}/accept",
        json={
            "phone_number": driver_phone,
            "req_id": req_id_3,
            "otp_code": "123456",
        },
    )
    assert cross_accept.status_code == 409

    # 4. Once driver moves past PENDING_DOCUMENTS (to PENDING_APPROVAL), re-accept is 409
    drv = await db_session.get(Driver, acc["driver_id"])
    drv.verification_status = VerificationStatus.PENDING_APPROVAL
    await db_session.commit()

    dup_res = client.post(
        f"/api/v1/driver-mobile/invites/{code_a}/accept",
        headers={"Authorization": f"Bearer {acc['access_token']}"},
    )
    assert dup_res.status_code == 409

    # 5. Deprecated manual driver creation endpoint still works for backwards compatibility
    manual_phone = f"+9199{uuid.uuid4().int % 100000000:08d}"
    manual_res = client.post(
        "/api/v1/drivers",
        headers=org_a["headers"],
        json={"name": "Legacy Driver", "phone_number": manual_phone},
    )
    assert manual_res.status_code == 201, manual_res.text
