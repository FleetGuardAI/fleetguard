"""
Enterprise System Users, RBAC Roles, Granular Permissions, Departments,
Secure Invitations, Account Lockout, Driver Isolation & Audit Logs Test Suite.
"""

import uuid
import pytest
from datetime import datetime, timedelta, timezone
from sqlalchemy import update

from models.company import Company, CompanyStatus
from models.driver_domain import Driver, DriverStatus, VerificationStatus
from models.iam_domain import Department, TenantRole, UserInvitation
from models.user import User, UserRole
from services.auth_service import hash_password


def _register_company(client, suffix: str):
    res = client.post(
        "/api/v1/auth/register",
        json={
            "company_name": f"Vahan Logistics {suffix}",
            "owner_name": f"Owner {suffix}",
            "mobile_number": f"+9198{abs(hash(suffix)) % 100000000:08d}",
            "email": f"owner_{suffix}@vahanfleet.test",
            "password": "OwnerPassword!123",
            "confirm_password": "OwnerPassword!123",
        },
    )
    assert res.status_code == 201, res.text
    data = res.json()
    token = data["token"]["access_token"]
    return {
        "company": data["company"],
        "user": data["user"],
        "token": token,
        "headers": {"Authorization": f"Bearer {token}"},
    }


@pytest.mark.asyncio
async def test_iam_owner_seeding_roles_departments_and_invitations_lifecycle(client, db_session):
    suf = uuid.uuid4().hex[:6]
    owner = _register_company(client, suf)
    headers = owner["headers"]

    # 1. /auth/me resolves tenant role & effective permission catalog
    me = client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200, me.text
    me_data = me.json()
    assert "users.manage" in me_data["permissions"]
    assert "payments.approve" in me_data["permissions"]
    assert "OWNER_WEB" in me_data["allowed_platforms"]

    # 2. Seeded departments (9 defaults) & roles (11 predefined) + custom dept/role creation
    depts_res = client.get("/api/v1/iam/departments", headers=headers)
    assert depts_res.status_code == 200
    assert len(depts_res.json()["departments"]) >= 9

    roles_res = client.get("/api/v1/iam/roles", headers=headers)
    assert roles_res.status_code == 200
    roles = roles_res.json()["roles"]
    assert len(roles) >= 11
    role_by_code = {r["code"]: r for r in roles}
    assert "ROUTE_DISPATCHER" in role_by_code
    assert "FINANCE_MANAGER" in role_by_code

    # 3. Create custom role & duplicate & delete
    custom_dept = client.post(
        "/api/v1/iam/departments",
        headers=headers,
        json={"name": f"Cold Chain Ops {suf}", "description": "Reefer fleet"},
    )
    assert custom_dept.status_code == 201, custom_dept.text
    dept_id = custom_dept.json()["id"]

    custom_role = client.post(
        "/api/v1/iam/roles",
        headers=headers,
        json={
            "name": f"Fuel Auditor {suf}",
            "department_id": dept_id,
            "permission_codes": ["dashboard.view", "fuel.view", "vehicles.view"],
        },
    )
    assert custom_role.status_code == 201, custom_role.text
    cr_id = custom_role.json()["id"]
    assert set(custom_role.json()["permissions"]) == {"dashboard.view", "fuel.view", "vehicles.view"}

    dup_role = client.post(f"/api/v1/iam/roles/{cr_id}/duplicate?name=Cloned+{suf}", headers=headers)
    assert dup_role.status_code == 201
    dup_id = dup_role.json()["id"]
    del_role = client.delete(f"/api/v1/iam/roles/{dup_id}", headers=headers)
    assert del_role.status_code == 200

    # 4. Invite Route Dispatcher via Email Link + Staff QR (DRIVER_APP filtered out)
    disp_role_id = role_by_code["ROUTE_DISPATCHER"]["id"]
    inv_res = client.post(
        "/api/v1/iam/invitations",
        headers=headers,
        json={
            "full_name": "Ramesh Dispatcher",
            "email": f"dispatcher_{suf}@vahanfleet.test",
            "phone_number": f"+9197{abs(hash(suf + 'd')) % 100000000:08d}",
            "role_id": disp_role_id,
            "allowed_platforms": ["OWNER_WEB", "DRIVER_APP"],
            "generate_qr": True,
        },
    )
    assert inv_res.status_code == 201, inv_res.text
    inv_data = inv_res.json()
    assert "DRIVER_APP" not in inv_data["allowed_platforms"]
    raw_token = inv_data["invite_token"]
    qr_token = inv_data["qr_token"]

    # Non-consuming preview
    prev_res = client.get(f"/api/v1/iam/invitations/preview?token={raw_token}")
    assert prev_res.status_code == 200
    assert prev_res.json()["valid"] is True

    # Accept invitation once
    acc_res = client.post(
        "/api/v1/iam/invitations/accept",
        json={"token": raw_token, "password": "DispatcherPass!123"},
    )
    assert acc_res.status_code == 200, acc_res.text
    disp_token = acc_res.json()["access_token"]
    disp_headers = {"Authorization": f"Bearer {disp_token}"}

    # Strict single-use enforcement: replay of email token OR qr token for already accepted invite fails 400
    replay_email = client.post(
        "/api/v1/iam/invitations/accept",
        json={"token": raw_token, "password": "DispatcherPass!123"},
    )
    assert replay_email.status_code == 400
    replay_qr = client.post(
        "/api/v1/iam/invitations/qr-verify",
        json={"qr_token": qr_token, "password": "DispatcherPass!123"},
    )
    assert replay_qr.status_code == 400

    # 5. RBAC Enforcement: Dispatcher can access trips, denied payments & IAM
    assert client.get("/api/v1/trips", headers=disp_headers).status_code == 200
    assert client.get("/api/v1/payments/analytics", headers=disp_headers).status_code == 403
    assert client.get("/api/v1/iam/users", headers=disp_headers).status_code == 403

    # 6. Staff QR onboarding workflow (fresh invitation)
    fin_role_id = role_by_code["FINANCE_MANAGER"]["id"]
    inv2_res = client.post(
        "/api/v1/iam/invitations",
        headers=headers,
        json={
            "full_name": "Meera Finance",
            "email": f"finance_{suf}@vahanfleet.test",
            "phone_number": f"+9196{abs(hash(suf + 'f')) % 100000000:08d}",
            "role_id": fin_role_id,
            "allowed_platforms": ["OWNER_WEB", "OWNER_APP"],
            "generate_qr": True,
        },
    )
    assert inv2_res.status_code == 201
    qr2 = inv2_res.json()["qr_token"]
    acc2 = client.post("/api/v1/iam/invitations/qr-verify", json={"qr_token": qr2, "password": "FinancePass!123"})
    assert acc2.status_code == 200, acc2.text
    fin_headers = {"Authorization": f"Bearer {acc2.json()['access_token']}"}
    assert client.get("/api/v1/payments/analytics", headers=fin_headers).status_code == 200
    assert client.post(
        "/api/v1/trips",
        headers=fin_headers,
        json={"origin": "A", "destination": "B"},
    ).status_code == 403


@pytest.mark.asyncio
async def test_permission_overrides_deny_wins_escalation_lockout_and_session_revocation(client, db_session):
    suf = uuid.uuid4().hex[:6]
    owner = _register_company(client, suf)
    headers = owner["headers"]
    roles = {r["code"]: r for r in client.get("/api/v1/iam/roles", headers=headers).json()["roles"]}

    # Invite an Operations Manager (has users/roles? no, give HR Manager so we test escalation on roles/users)
    inv_hr = client.post(
        "/api/v1/iam/invitations",
        headers=headers,
        json={
            "full_name": "Kiran HR",
            "email": f"hr_{suf}@vahanfleet.test",
            "phone_number": f"+9195{abs(hash(suf + 'h')) % 100000000:08d}",
            "role_id": roles["HR_MANAGER"]["id"],
            "allowed_platforms": ["OWNER_WEB"],
        },
    )
    assert inv_hr.status_code == 201
    hr_acc = client.post(
        "/api/v1/iam/invitations/accept",
        json={"token": inv_hr.json()["invite_token"], "password": "HrPassword!123"},
    )
    assert hr_acc.status_code == 200
    hr_headers = {"Authorization": f"Bearer {hr_acc.json()['access_token']}"}
    hr_user_id = client.get("/api/v1/auth/me", headers=hr_headers).json()["user"]["id"]

    # Privilege escalation prevention: HR_MANAGER has users.update, but NOT payments.approve
    esc_grant = client.put(
        f"/api/v1/iam/users/{owner['user']['id']}/permissions",
        headers=hr_headers,
        json={"overrides": [{"permission_code": "payments.approve", "effect": "GRANT"}]},
    )
    assert esc_grant.status_code == 403

    # HR_MANAGER also cannot assign COMPANY_OWNER role (hierarchy >= actor)
    esc_role = client.post(
        f"/api/v1/iam/users/{hr_user_id}/assign-role",
        headers=hr_headers,
        json={"role_id": roles["COMPANY_OWNER"]["id"]},
    )
    assert esc_role.status_code == 403

    # Owner grants payments.view -> succeeds -> then adds explicit DENY -> DENY overrides GRANT
    assert client.get("/api/v1/payments/analytics", headers=hr_headers).status_code == 403
    g1 = client.put(
        f"/api/v1/iam/users/{hr_user_id}/permissions",
        headers=headers,
        json={"overrides": [{"permission_code": "payments.view", "effect": "GRANT"}]},
    )
    assert g1.status_code == 200
    assert client.get("/api/v1/payments/analytics", headers=hr_headers).status_code == 200

    d1 = client.put(
        f"/api/v1/iam/users/{hr_user_id}/permissions",
        headers=headers,
        json={"overrides": [{"permission_code": "payments.view", "effect": "DENY"}]},
    )
    assert d1.status_code == 200
    assert "payments.view" in d1.json()["permissions"]["denies"]
    assert "payments.view" not in d1.json()["permissions"]["effective"]
    assert client.get("/api/v1/payments/analytics", headers=hr_headers).status_code == 403

    # Also test DENY overrides role-inherited permission (HR_MANAGER inherits drivers.view)
    assert client.get("/api/v1/drivers", headers=hr_headers).status_code == 200
    d2 = client.put(
        f"/api/v1/iam/users/{hr_user_id}/permissions",
        headers=headers,
        json={"overrides": [{"permission_code": "drivers.view", "effect": "DENY"}]},
    )
    assert d2.status_code == 200
    assert client.get("/api/v1/drivers", headers=hr_headers).status_code == 403

    # Last owner & self-suspension protection
    self_suspend = client.post(
        f"/api/v1/iam/users/{owner['user']['id']}/status",
        headers=headers,
        json={"account_status": "SUSPENDED"},
    )
    assert self_suspend.status_code == 400

    # Immediate session revocation + suspension blocks previously valid JWT immediately
    rev = client.post(f"/api/v1/iam/users/{hr_user_id}/revoke-sessions", headers=headers)
    assert rev.status_code == 200
    assert client.get("/api/v1/auth/me", headers=hr_headers).status_code == 401

    # Account Lockout after 5 bad password attempts
    for _ in range(5):
        bad = client.post(
            "/api/v1/auth/login",
            json={"email": f"hr_{suf}@vahanfleet.test", "password": "WrongPassword!9"},
        )
        assert bad.status_code in (401, 403)
    locked = client.post(
        "/api/v1/auth/login",
        json={"email": f"hr_{suf}@vahanfleet.test", "password": "HrPassword!123"},
    )
    assert locked.status_code == 403
    assert "locked" in locked.json()["detail"].lower()

    # Audit logs recorded the mutations
    logs = client.get("/api/v1/iam/audit-logs", headers=headers)
    assert logs.status_code == 200
    actions = {l["action"] for l in logs.json()["logs"]}
    assert "USER_INVITED" in actions
    assert "USER_PERMISSION_OVERRIDES_UPDATED" in actions
    assert "USER_SESSIONS_REVOKED" in actions
    assert "ACCOUNT_LOCKED" in actions


@pytest.mark.asyncio
async def test_strict_driver_isolation_and_cross_tenant_boundaries(client, db_session):
    suf = uuid.uuid4().hex[:6]
    owner_a = _register_company(client, f"a_{suf}")
    owner_b = _register_company(client, f"b_{suf}")

    # Create a driver in Company A directly with known credentials
    drv_phone = f"+9194{abs(hash(suf)) % 100000000:08d}"
    drv_user = User(
        company_id=owner_a["company"]["id"],
        full_name="Vikram Driver",
        mobile_number=drv_phone,
        email=f"driver_{suf}@vahanfleet.test",
        password_hash=hash_password("DriverPass!123"),
        role=UserRole.DRIVER,
        user_type="DRIVER",
        allowed_platforms=["DRIVER_APP"],
        account_status="ACTIVE",
        is_active=True,
    )
    db_session.add(drv_user)
    await db_session.flush()
    drv_profile = Driver(
        company_id=owner_a["company"]["id"],
        user_id=drv_user.id,
        name="Vikram Driver",
        phone_number=drv_phone,
        status=DriverStatus.ACTIVE,
        verification_status=VerificationStatus.APPROVED,
    )
    db_session.add(drv_profile)
    await db_session.commit()

    # 1. Driver MUST NOT log in to web/owner auth
    drv_login = client.post(
        "/api/v1/auth/login",
        json={"mobile_number": drv_phone, "password": "DriverPass!123", "platform": "OWNER_WEB"},
    )
    assert drv_login.status_code == 403

    # 2. Mint a real Driver JWT with live AuthSession (as driver-app OTP flow does) & verify 403 across ALL dashboard APIs
    from services.auth_service import create_token_for_user
    drv_tok_resp = await create_token_for_user(drv_user, db_session, platform="DRIVER_APP")
    drv_jwt = drv_tok_resp.access_token
    drv_headers = {"Authorization": f"Bearer {drv_jwt}"}

    blocked_endpoints = [
        ("GET", "/api/v1/iam/summary"),
        ("GET", "/api/v1/iam/users"),
        ("GET", "/api/v1/dashboard/kpis"),
        ("GET", "/api/v1/dashboard/operations-engine"),
        ("GET", "/api/v1/vehicles"),
        ("GET", "/api/v1/drivers"),
        ("POST", "/api/v1/fleet/invite"),
        ("GET", "/api/v1/payments/analytics"),
        ("GET", "/api/v1/maintenance/analytics"),
        ("GET", "/api/v1/intelligence/fleet-health"),
        ("GET", "/api/v1/trips"),
        ("GET", "/api/v1/events"),
        ("GET", "/api/v1/owner/dashboard/kpis"),
    ]
    for method, url in blocked_endpoints:
        if method == "GET":
            resp = client.get(url, headers=drv_headers)
        else:
            resp = client.post(url, headers=drv_headers, json={})
        assert resp.status_code == 403, f"Driver leaked into {method} {url}: {resp.status_code} {resp.text}"

    # 3. Fleet drivers must NEVER appear in System Users Directory, only counted in KPI separately
    users_list = client.get("/api/v1/iam/users", headers=owner_a["headers"]).json()["users"]
    assert all(u["id"] != drv_user.id and u["user_type"] != "DRIVER" for u in users_list)
    summary = client.get("/api/v1/iam/summary", headers=owner_a["headers"]).json()
    assert summary["fleet_drivers_count"] >= 1

    # 4. Cross-tenant isolation: Company B owner cannot read/modify Company A's users or roles
    a_user_id = owner_a["user"]["id"]
    assert client.get(f"/api/v1/iam/users/{a_user_id}", headers=owner_b["headers"]).status_code == 404
    assert (
        client.post(
            f"/api/v1/iam/users/{a_user_id}/status",
            headers=owner_b["headers"],
            json={"account_status": "SUSPENDED"},
        ).status_code
        == 404
    )
