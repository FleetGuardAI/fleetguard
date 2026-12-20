from __future__ import annotations

import os
import tempfile
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from models.admin_domain import (
    AdminAuditLog,
    AdminInvitation,
    AdminRole,
    AdminRoleType,
    AdminUser,
)
from models.company import Company, CompanyStatus
from models.subscription_domain import SubscriptionPlan
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from services.admin_auth_service import create_access_token as create_admin_token
from services.admin_rbac import ensure_admin_roles_and_permissions_seeded
from services.auth_service import create_token_for_user, hash_password
from services.subscription_catalog import ensure_default_plans_seeded


async def _create_admin(
    db_session: AsyncSession,
    *,
    role_type: AdminRoleType,
    email: str,
    password: str = "StrongAdmin!123",
    full_name: str = "Admin Tester",
) -> AdminUser:
    roles = await ensure_admin_roles_and_permissions_seeded(db_session)
    admin = AdminUser(
        full_name=full_name,
        email=email.lower(),
        password_hash=hash_password(password),
        role_id=roles[role_type.value].id,
        is_active=True,
        account_status="ACTIVE",
    )
    db_session.add(admin)
    await db_session.flush()
    return admin


def _extract_token_from_url(url: str) -> str:
    parsed = urlparse(url)
    return parse_qs(parsed.query)["token"][0]


@pytest.mark.asyncio
async def test_two_roles_login_and_rbac_enforcement(client, db_session):
    sa = await _create_admin(db_session, role_type=AdminRoleType.SUPER_ADMIN, email="sa_rbac@vahan.in", full_name="Primary SA")
    emp = await _create_admin(db_session, role_type=AdminRoleType.EMPLOYEE, email="emp_rbac@vahan.in", full_name="Ops Employee")

    # Seed real companies & vehicles
    plans = await ensure_default_plans_seeded(db_session)
    assert plans["STARTER"].price_per_vehicle == 299
    for idx in range(3):
        c = Company(
            company_name=f"RBAC Fleet {idx}",
            owner_name=f"Owner {idx}",
            mobile_number=f"987000100{idx}",
            email=f"owner{idx}@rbacfleet.com",
            status=CompanyStatus.ACTIVE if idx < 2 else CompanyStatus.SUSPENDED,
            city="Pune",
            state="Maharashtra",
            country="India",
        )
        db_session.add(c)
        await db_session.flush()
        db_session.add(
            Vehicle(
                company_id=c.id,
                registration_number=f"MH12RB{1000 + idx}",
                tank_capacity=300.0,
                status=VehicleStatus.ACTIVE,
            )
        )
    await db_session.commit()

    # 1. Super Admin login + /me returns SUPER_ADMIN & privileged permissions
    sa_login = client.post("/api/v1/admin/auth/login", json={"email": "sa_rbac@vahan.in", "password": "StrongAdmin!123"})
    assert sa_login.status_code == 200, sa_login.text
    sa_token = sa_login.json()["access_token"]
    sa_headers = {"Authorization": f"Bearer {sa_token}"}

    sa_me = client.get("/api/v1/admin/auth/me", headers=sa_headers)
    assert sa_me.status_code == 200
    assert sa_me.json()["role"]["name"] == "SUPER_ADMIN"
    assert "audit.view" in sa_me.json()["permissions"]
    assert "admin_users.create" in sa_me.json()["permissions"]

    # 2. Employee login + /me returns EMPLOYEE & scoped permissions only
    emp_login = client.post("/api/v1/admin/auth/login", json={"email": "emp_rbac@vahan.in", "password": "StrongAdmin!123"})
    assert emp_login.status_code == 200
    emp_token = emp_login.json()["access_token"]
    emp_headers = {"Authorization": f"Bearer {emp_token}"}

    emp_me = client.get("/api/v1/admin/auth/me", headers=emp_headers)
    assert emp_me.status_code == 200
    assert emp_me.json()["role"]["name"] == "EMPLOYEE"
    emp_perms = set(emp_me.json()["permissions"])
    assert "companies.view" in emp_perms
    assert "dashboard.view" in emp_perms
    assert "reports.view" in emp_perms
    assert "audit.view" not in emp_perms
    assert "admin_users.create" not in emp_perms
    assert "settings.manage" not in emp_perms

    # 3. Employee allowed endpoints work
    assert client.get("/api/v1/admin/dashboard/metrics?range=30d", headers=emp_headers).status_code == 200
    comp_res = client.get("/api/v1/admin/companies?limit=2&offset=0", headers=emp_headers)
    assert comp_res.status_code == 200
    comp_body = comp_res.json()
    assert comp_body["total"] >= 3
    assert len(comp_body["items"]) == 2
    assert comp_body["summary"]["total_companies"] >= 3
    assert client.get("/api/v1/admin/reports/overview", headers=emp_headers).status_code == 200

    # 4. Employee MUST receive 403 on all privileged endpoints
    assert client.get("/api/v1/admin/admin-users", headers=emp_headers).status_code == 403
    assert client.post(
        "/api/v1/admin/admin-users",
        headers=emp_headers,
        json={"full_name": "Illegal User", "email": "illegal@vahan.in", "role": "SUPER_ADMIN"},
    ).status_code == 403
    assert client.patch(
        f"/api/v1/admin/admin-users/{emp.id}",
        headers=emp_headers,
        json={"role": "SUPER_ADMIN"},
    ).status_code == 403
    assert client.get("/api/v1/admin/audit-logs", headers=emp_headers).status_code == 403
    assert client.get("/api/v1/admin/audit-logs/export", headers=emp_headers).status_code == 403
    assert client.get("/api/v1/admin/system-settings/integrations", headers=emp_headers).status_code == 403
    assert client.get("/api/v1/admin/users", headers=emp_headers).status_code == 403

    # 5. Super Admin CAN access audit trail (including login & PERMISSION_DENIED events logged above!)
    audit_res = client.get("/api/v1/admin/audit-logs?limit=50", headers=sa_headers)
    assert audit_res.status_code == 200
    audit_items = audit_res.json()["items"]
    actions = {a["action"] for a in audit_items}
    assert "ADMIN_LOGIN_SUCCESS" in actions
    assert "PERMISSION_DENIED" in actions

    export_res = client.get("/api/v1/admin/audit-logs/export", headers=sa_headers)
    assert export_res.status_code == 200
    assert "Event ID" in export_res.text

    # 6. Normal company owner user token CANNOT access any admin endpoint (401/403)
    comp = Company(
        company_name="Tenant Isolation Co",
        owner_name="Tenant Owner",
        mobile_number="9871112233",
        email="tenant@isolation.com",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add(comp)
    await db_session.flush()
    comp_user = User(
        company_id=comp.id,
        full_name="Tenant Owner",
        mobile_number="9871112233",
        email="tenant@isolation.com",
        password_hash=hash_password("TenantPass123!"),
        role=UserRole.COMPANY_ADMIN,
        is_active=True,
    )
    db_session.add(comp_user)
    await db_session.commit()
    tenant_tok = await create_token_for_user(comp_user, db_session)
    tenant_headers = {"Authorization": f"Bearer {tenant_tok.access_token}"}
    assert client.get("/api/v1/admin/companies", headers=tenant_headers).status_code in (401, 403)
    assert client.get("/api/v1/admin/admin-users", headers=tenant_headers).status_code in (401, 403)


@pytest.mark.asyncio
async def test_admin_user_creation_invitation_protection_and_reset(client, db_session):
    sa = await _create_admin(db_session, role_type=AdminRoleType.SUPER_ADMIN, email="creator_sa@vahan.in", full_name="Creator SA")
    await db_session.commit()

    sa_token = create_admin_token(data={"admin_id": str(sa.id), "role": "SUPER_ADMIN"})
    sa_headers = {"Authorization": f"Bearer {sa_token}"}

    # 1. Last active SUPER_ADMIN cannot deactivate or demote themselves
    self_deact = client.patch(f"/api/v1/admin/admin-users/{sa.id}", headers=sa_headers, json={"is_active": False})
    assert self_deact.status_code == 400
    self_demote = client.patch(f"/api/v1/admin/admin-users/{sa.id}", headers=sa_headers, json={"role": "EMPLOYEE"})
    assert self_demote.status_code == 400

    # 2. Create EMPLOYEE via invitation flow (no plaintext/default password)
    create_emp = client.post(
        "/api/v1/admin/admin-users",
        headers=sa_headers,
        json={
            "full_name": "Ops Staff One",
            "email": "ops1@vahan.in",
            "phone": "+919800112233",
            "role": "EMPLOYEE",
            "notes": "Support & verification team",
        },
    )
    assert create_emp.status_code == 201, create_emp.text
    emp_payload = create_emp.json()
    assert emp_payload["user"]["account_status"] == "PENDING_ACTIVATION"
    assert emp_payload["user"]["is_active"] is False
    assert emp_payload["delivery_status"] == "NOT_CONFIGURED"
    invite_token = _extract_token_from_url(emp_payload["activation_url"])

    # Duplicate email rejected (case-insensitive)
    dup = client.post(
        "/api/v1/admin/admin-users",
        headers=sa_headers,
        json={"full_name": "Dup", "email": "OPS1@vahan.in", "role": "EMPLOYEE"},
    )
    assert dup.status_code == 409

    # Pending user cannot log in before accepting invite
    pending_login = client.post("/api/v1/admin/auth/login", json={"email": "ops1@vahan.in", "password": "anything"})
    assert pending_login.status_code in (401, 403)

    # Validate & accept invitation
    val_res = client.get(f"/api/v1/admin/auth/accept-invite?token={invite_token}")
    assert val_res.status_code == 200
    assert val_res.json()["role"] == "EMPLOYEE"

    acc_res = client.post(
        "/api/v1/admin/auth/accept-invite",
        json={
            "token": invite_token,
            "password": "EmpPassword!99",
            "confirm_password": "EmpPassword!99",
        },
    )
    assert acc_res.status_code == 200

    # Single-use guarantee: reusing invite token returns 410 GONE
    reuse_res = client.post(
        "/api/v1/admin/auth/accept-invite",
        json={
            "token": invite_token,
            "password": "EmpPassword!99",
            "confirm_password": "EmpPassword!99",
        },
    )
    assert reuse_res.status_code == 410

    # Newly activated Employee can now log in!
    login_ok = client.post("/api/v1/admin/auth/login", json={"email": "ops1@vahan.in", "password": "EmpPassword!99"})
    assert login_ok.status_code == 200
    emp_id = emp_payload["user"]["id"]

    # 3. Create second SUPER_ADMIN & test last-SUPER_ADMIN protection + password reset
    create_sa2 = client.post(
        "/api/v1/admin/admin-users",
        headers=sa_headers,
        json={"full_name": "Second SA", "email": "sa2@vahan.in", "role": "SUPER_ADMIN"},
    )
    assert create_sa2.status_code == 201
    sa2_token = _extract_token_from_url(create_sa2.json()["activation_url"])
    assert (
        client.post(
            "/api/v1/admin/auth/accept-invite",
            json={"token": sa2_token, "password": "Sa2Password!99", "confirm_password": "Sa2Password!99"},
        ).status_code
        == 200
    )
    sa2_id = create_sa2.json()["user"]["id"]

    # Deactivate SA2 succeeds because primary SA is still active
    deact_sa2 = client.patch(f"/api/v1/admin/admin-users/{sa2_id}", headers=sa_headers, json={"is_active": False})
    assert deact_sa2.status_code == 200
    assert deact_sa2.json()["user"]["is_active"] is False

    # Now primary SA is the ONLY active SUPER_ADMIN; SA2 cannot deactivate SA even with an old token (SA2 token revoked too!)
    sa2_headers = {"Authorization": f"Bearer {create_admin_token({'admin_id': str(sa2_id), 'role': 'SUPER_ADMIN'})}"}
    # Make sure old SA2 token issued before deactivation was revoked
    assert client.get("/api/v1/admin/admin-users", headers=sa2_headers).status_code in (401, 403)

    # Initiate password reset for Employee & verify expired invitation rejection
    reset_res = client.post(f"/api/v1/admin/admin-users/{emp_id}/initiate-password-reset", headers=sa_headers)
    assert reset_res.status_code == 200
    reset_token = _extract_token_from_url(reset_res.json()["reset_url"])

    # Simulate expiry directly in DB -> must return 410 GONE
    inv_row = (
        await db_session.execute(
            select(AdminInvitation)
            .where(AdminInvitation.admin_user_id == emp_id, AdminInvitation.used_at.is_(None))
            .order_by(AdminInvitation.id.desc())
        )
    ).scalars().first()
    inv_row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    await db_session.commit()

    assert client.get(f"/api/v1/admin/auth/accept-invite?token={reset_token}").status_code == 410


def test_alembic_migration_f6a7b8c9d0e1_remaps_legacy_roles_safely():
    import importlib.util
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    mig_path = os.path.join(
        backend_dir,
        "migrations",
        "versions",
        "20261221_0100_f6a7b8c9d0e1_super_admin_two_roles_rbac_audit_and_invitations.py",
    )
    spec = importlib.util.spec_from_file_location("mig_f6a7b8c9d0e1", mig_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "mig_admin_rbac.sqlite")
        eng = create_engine(f"sqlite:///{db_path}")
        with eng.begin() as conn:
            conn.execute(text("CREATE TABLE admin_roles (id INTEGER PRIMARY KEY, name VARCHAR(50) UNIQUE NOT NULL, description VARCHAR(255))"))
            conn.execute(text("CREATE TABLE admin_permissions (id INTEGER PRIMARY KEY, name VARCHAR(100) UNIQUE NOT NULL, description VARCHAR(255))"))
            conn.execute(text("CREATE TABLE admin_role_permissions (role_id INTEGER, permission_id INTEGER, PRIMARY KEY (role_id, permission_id))"))
            conn.execute(
                text(
                    "CREATE TABLE admin_users ("
                    "id INTEGER PRIMARY KEY, full_name VARCHAR(255), email VARCHAR(255) UNIQUE, "
                    "phone VARCHAR(20), password_hash VARCHAR(255), role_id INTEGER, is_active BOOLEAN, "
                    "tokens_valid_after DATETIME, created_at DATETIME DEFAULT CURRENT_TIMESTAMP, "
                    "updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, last_login DATETIME, created_by INTEGER)"
                )
            )
            conn.execute(
                text(
                    "CREATE TABLE admin_audit_logs ("
                    "id INTEGER PRIMARY KEY, admin_id INTEGER, action VARCHAR(255), "
                    "resource_type VARCHAR(100), resource_id VARCHAR(100), old_value TEXT, "
                    "new_value TEXT, ip_address VARCHAR(50), reason TEXT, created_at DATETIME DEFAULT CURRENT_TIMESTAMP)"
                )
            )
            conn.execute(text("INSERT INTO admin_roles (id, name) VALUES (1, 'SUPER_ADMIN'), (2, 'ADMIN'), (3, 'SUPPORT_AGENT')"))
            conn.execute(text("INSERT INTO admin_users (id, full_name, email, password_hash, role_id, is_active) VALUES (10, 'Root SA', 'root@vahan.in', 'h', 1, 1), (11, 'Agent', 'agent@vahan.in', 'h', 3, 1)"))
            conn.execute(text("INSERT INTO admin_audit_logs (id, admin_id, action) VALUES (1, 10, 'LEGACY_ACTION')"))

        with eng.begin() as conn:
            ctx = MigrationContext.configure(conn)
            with Operations.context(ctx):
                mod.op = Operations(ctx)
                mod.upgrade()

        with eng.begin() as conn:
            roles = [r[0] for r in conn.execute(text("SELECT name FROM admin_roles ORDER BY name")).fetchall()]
            assert roles == ["EMPLOYEE", "SUPER_ADMIN"]
            agent_role = conn.execute(
                text("SELECT ar.name FROM admin_users au JOIN admin_roles ar ON ar.id = au.role_id WHERE au.id = 11")
            ).scalar()
            sa_role = conn.execute(
                text("SELECT ar.name FROM admin_users au JOIN admin_roles ar ON ar.id = au.role_id WHERE au.id = 10")
            ).scalar()
            assert agent_role == "EMPLOYEE"  # Never promoted to SUPER_ADMIN
            assert sa_role == "SUPER_ADMIN"
            ev_id = conn.execute(text("SELECT event_id FROM admin_audit_logs WHERE id = 1")).scalar()
            assert ev_id
        eng.dispose()
