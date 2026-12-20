from __future__ import annotations

import os
import tempfile
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from models.admin_domain import AdminRole, AdminRoleType, AdminUser
from models.company import Company, CompanyStatus
from models.subscription_domain import (
    CompanySubscription,
    GoogleSheetSyncStatus,
    SubscriptionPlan,
    SubscriptionRequest,
    SubscriptionRequestStatus,
    SubscriptionStatus,
)
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from services.admin_auth_service import create_access_token as create_admin_token
from services.auth_service import create_token_for_user, hash_password
from services.iam_service import ensure_company_iam_seeded
from services.subscription_catalog import ensure_default_plans_seeded
from utils.security import create_access_token


async def _seed_super_admin_headers(db_session: AsyncSession, role_type: AdminRoleType = AdminRoleType.SUPER_ADMIN) -> tuple[AdminUser, dict[str, str]]:
    role = (
        await db_session.execute(select(AdminRole).where(AdminRole.name == role_type))
    ).scalar_one_or_none()
    if role is None:
        role = AdminRole(name=role_type, description=f"{role_type.value} role")
        db_session.add(role)
        await db_session.flush()

    email = f"{role_type.value.lower()}_{datetime.now(timezone.utc).timestamp()}@vahan.test"
    admin = AdminUser(
        email=email,
        full_name=f"Test {role_type.value}",
        password_hash=hash_password("AdminPass!123"),
        role_id=role.id,
        is_active=True,
    )
    db_session.add(admin)
    await db_session.flush()

    token = create_admin_token(data={"admin_id": str(admin.id), "role": role_type.value})
    return admin, {"Authorization": f"Bearer {token}"}


async def _create_tenant_with_plan(
    db_session: AsyncSession,
    *,
    name: str,
    plan_code: str,
    vehicle_limit: int = 10,
    sub_status: str = "ACTIVE",
    expiry_date: datetime | None = None,
    user_role: UserRole = UserRole.COMPANY_ADMIN,
    tenant_role_code: str = "COMPANY_OWNER",
) -> tuple[Company, User, dict[str, str]]:
    plans = await ensure_default_plans_seeded(db_session)
    plan = plans[plan_code]
    suffix = str(int(datetime.now(timezone.utc).timestamp() * 1_000_000))[-8:]
    comp = Company(
        company_name=name,
        owner_name=f"Owner {name}",
        mobile_number=f"98{suffix}",
        email=f"owner_{suffix}@fleet.test",
        status=CompanyStatus.SUSPENDED if sub_status == "SUSPENDED" else CompanyStatus.ACTIVE,
        city="Pune",
        state="Maharashtra",
        country="India",
    )
    db_session.add(comp)
    await db_session.flush()

    dept_map, role_map = await ensure_company_iam_seeded(comp.id, db_session)
    trole = role_map[tenant_role_code]
    user = User(
        company_id=comp.id,
        full_name=f"User {name}",
        mobile_number=f"97{suffix}",
        email=f"user_{suffix}@fleet.test",
        password_hash=hash_password("StrongPass!123"),
        role=user_role,
        user_type="COMPANY_OWNER" if tenant_role_code == "COMPANY_OWNER" else "DASHBOARD_USER",
        department_id=trole.department_id,
        primary_role_id=trole.id,
        allowed_platforms=["OWNER_WEB", "OWNER_APP"],
        account_status="ACTIVE",
        is_active=True,
    )
    db_session.add(user)
    await db_session.flush()

    sub = CompanySubscription(
        company_id=comp.id,
        plan_id=plan.id,
        vehicle_limit=vehicle_limit,
        subscription_status=sub_status,
        start_date=datetime.now(timezone.utc) - timedelta(days=1),
        expiry_date=expiry_date,
        monthly_amount=Decimal(plan.price_per_vehicle) * Decimal(vehicle_limit),
    )
    db_session.add(sub)
    await db_session.flush()

    tok = await create_token_for_user(
        user,
        db=db_session,
        remember_me=True,
        platform="OWNER_WEB",
    )
    return comp, user, {"Authorization": f"Bearer {tok.access_token}"}


def test_public_plans_catalog_and_pricing_calculator(client):
    res = client.get("/api/v1/subscriptions/plans")
    assert res.status_code == 200, res.text
    body = res.json()

    plans = body["plans"]
    assert [p["plan_code"] for p in plans] == ["STARTER", "GROWTH", "PRO"]
    assert plans[0]["price_per_vehicle"] == 299.0
    assert plans[1]["price_per_vehicle"] == 599.0
    assert plans[1]["badge"] == "Most Popular"
    assert plans[2]["price_per_vehicle"] == 899.0

    # Strict audit guarantee: zero WhatsApp anywhere in plans or comparison matrix
    serialized = str(body).lower()
    assert "whatsapp" not in serialized

    est = client.post("/api/v1/subscriptions/estimate", json={"plan_code": "GROWTH", "vehicle_count": 20})
    assert est.status_code == 200
    est_data = est.json()
    assert est_data["monthly_subtotal"] == 11980.0
    assert est_data["gst_percent"] == 18.0
    assert est_data["gst_amount"] == 2156.4
    assert est_data["total_with_gst"] == 14136.4

    # Repeated GET /plans never creates duplicate plan rows
    res2 = client.get("/api/v1/subscriptions/plans")
    assert res2.status_code == 200
    assert [p["plan_code"] for p in res2.json()["plans"]] == ["STARTER", "GROWTH", "PRO"]


def test_public_self_registration_disabled_when_flag_false(client, monkeypatch):
    monkeypatch.setattr(settings, "ALLOW_PUBLIC_COMPANY_REGISTRATION", False)
    res = client.post(
        "/api/v1/auth/register",
        json={
            "company_name": "Blocked Corp",
            "owner_name": "Test Owner",
            "mobile_number": "9998887771",
            "email": "blocked@corp.test",
            "password": "Password@123",
            "confirm_password": "Password@123",
        },
    )
    assert res.status_code == 403
    assert "disabled" in res.json()["detail"].lower()


@pytest.mark.asyncio
async def test_subscription_request_db_persistence_google_sheets_sync_and_retry(client, db_session, monkeypatch):
    # Track mocked Google Sheets calls without hitting external network
    calls: list[dict] = []

    async def fake_sync(req_row: SubscriptionRequest):
        calls.append({"request_id": req_row.request_id, "status": req_row.request_status, "row": req_row.google_sheet_row_number})
        if len(calls) == 1:
            # First call simulates transient outage -> DB request MUST still succeed!
            req_row.google_sheet_sync_attempts += 1
            req_row.google_sheet_sync_status = GoogleSheetSyncStatus.FAILED.value
            req_row.google_sheet_last_error = "Simulated temporary Sheets 503"
            return (req_row.google_sheet_sync_status, None, req_row.google_sheet_last_error)
        # Retry updates/appends idempotently with same row number
        req_row.google_sheet_sync_attempts += 1
        req_row.google_sheet_sync_status = GoogleSheetSyncStatus.SYNCED.value
        req_row.google_sheet_row_number = req_row.google_sheet_row_number or 2
        req_row.google_sheet_last_error = None
        req_row.google_sheet_last_synced_at = datetime.now(timezone.utc)
        return (req_row.google_sheet_sync_status, req_row.google_sheet_row_number, None)

    import services.subscription_service as sub_svc
    import routers.admin_subscriptions as admin_sub_router

    monkeypatch.setattr(sub_svc, "sync_subscription_request_to_sheet", fake_sync)
    monkeypatch.setattr(admin_sub_router, "sync_subscription_request_to_sheet", fake_sync)

    payload = {
        "plan_code": "PRO",
        "company_name": "Deccan Freight Lines",
        "contact_person_name": "Arjun Mehta",
        "email": "arjun@deccanfreight.in",
        "phone_number": "+91 98200 11223",
        "city": "Bengaluru",
        "state": "Karnataka",
        "country": "India",
        "requested_vehicle_quantity": 50,
        "additional_requirements": "Need multi-branch setup for 3 hubs",
    }

    res = client.post("/api/v1/subscriptions/requests", json=payload)
    assert res.status_code == 201, res.text
    created = res.json()
    assert created["request_id"].startswith("REQ-")
    assert created["estimated_monthly_amount"] == 44950.0
    assert created["request_status"] == "PENDING"
    assert created["google_sheet_sync_status"] == "FAILED"
    assert created["created_company_id"] is None

    # Verify NO company or user was auto-created
    comp = (await db_session.execute(select(Company).where(Company.company_name == "Deccan Freight Lines"))).scalar_one_or_none()
    assert comp is None

    # Duplicate submission with same fingerprint must return 409
    dup = client.post("/api/v1/subscriptions/requests", json=payload)
    assert dup.status_code == 409

    # Super Admin retries sync -> idempotent row 2 without duplicate rows
    _, admin_headers = await _seed_super_admin_headers(db_session, AdminRoleType.SUPER_ADMIN)
    retry_res = client.post(f"/api/v1/admin/plan-requests/{created['request_id']}/sync-sheet", headers=admin_headers)
    assert retry_res.status_code == 200
    assert retry_res.json()["google_sheet_sync_status"] == "SYNCED"
    assert retry_res.json()["google_sheet_row_number"] == 2
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_super_admin_provisioning_and_invitation_activation_lifecycle(client, db_session, monkeypatch):
    synced_statuses: list[tuple[str, str, int | None]] = []

    async def fake_sync(req_row: SubscriptionRequest):
        req_row.google_sheet_sync_status = GoogleSheetSyncStatus.SYNCED.value
        req_row.google_sheet_row_number = req_row.google_sheet_row_number or 5
        synced_statuses.append((req_row.request_id, req_row.request_status, req_row.created_company_id))
        return (req_row.google_sheet_sync_status, req_row.google_sheet_row_number, None)

    import services.subscription_service as sub_svc
    monkeypatch.setattr(sub_svc, "sync_subscription_request_to_sheet", fake_sync)

    # EMPLOYEE cannot provision or mutate companies (403); SUPER_ADMIN can
    _, agent_headers = await _seed_super_admin_headers(db_session, AdminRoleType.EMPLOYEE)
    denied = client.post(
        "/api/v1/admin/companies",
        headers=agent_headers,
        json={
            "company_name": "Blocked Employee Co",
            "contact_person_name": "Employee Attempt",
            "email": "empblocked@fleet.test",
            "mobile_number": "9811112233",
            "city": "Pune",
            "state": "Maharashtra",
            "country": "India",
            "plan_code": "STARTER",
            "vehicle_limit": 5,
        },
    )
    assert denied.status_code == 403

    # Submit customer request
    req_res = client.post(
        "/api/v1/subscriptions/requests",
        json={
            "plan_code": "GROWTH",
            "company_name": "Kaveri Carriers",
            "contact_person_name": "Suresh Nair",
            "email": "suresh@kaveri.in",
            "phone_number": "9876501234",
            "city": "Chennai",
            "state": "Tamil Nadu",
            "country": "India",
            "requested_vehicle_quantity": 20,
        },
    )
    assert req_res.status_code == 201
    req_id = req_res.json()["request_id"]

    # Super Admin provisions company from request with custom limit 25
    _, super_headers = await _seed_super_admin_headers(db_session, AdminRoleType.SUPER_ADMIN)
    prov = client.post(
        "/api/v1/admin/companies",
        headers=super_headers,
        json={
            "company_name": "Kaveri Carriers",
            "contact_person_name": "Suresh Nair",
            "email": "suresh@kaveri.in",
            "mobile_number": "9876501234",
            "business_address": "NH-48 Logistics Park",
            "city": "Chennai",
            "state": "Tamil Nadu",
            "country": "India",
            "plan_code": "GROWTH",
            "vehicle_limit": 25,
            "subscription_status": "ACTIVE",
            "request_id": req_id,
        },
    )
    assert prov.status_code == 201, prov.text
    pdata = prov.json()
    assert pdata["plan_code"] == "GROWTH"
    assert pdata["vehicle_limit"] == 25
    assert pdata["monthly_amount"] == 14975.0
    assert pdata["admin_account_status"] == "PENDING_INVITATION"
    assert "?token=" in pdata["onboarding_url"]
    assert ("PROVISIONED" in [s[1] for s in synced_statuses])

    # Before accepting invitation, direct password login is blocked
    raw_token = pdata["onboarding_url"].split("token=")[-1]
    pre_login = client.post("/api/v1/auth/login", json={"email": "suresh@kaveri.in", "password": "NewPassword!99"})
    assert pre_login.status_code == 401

    # Preview and accept onboarding invitation
    prev = client.get(f"/api/v1/iam/invitations/preview?token={raw_token}")
    assert prev.status_code == 200
    assert prev.json()["company_name"] == "Kaveri Carriers"

    acc = client.post(
        "/api/v1/iam/invitations/accept",
        json={"token": raw_token, "password": "NewPassword!99"},
    )
    assert acc.status_code == 200, acc.text
    owner_token = acc.json()["access_token"]
    assert owner_token

    # Activated company admin fetches /api/v1/subscriptions/me
    me = client.get("/api/v1/subscriptions/me", headers={"Authorization": f"Bearer {owner_token}"})
    assert me.status_code == 200
    med = me.json()
    assert med["company_id"] == pdata["company_id"]
    assert med["plan_code"] == "GROWTH"
    assert med["vehicle_limit"] == 25
    assert "gps_tracking" in med["entitlements"]
    assert "custom_reports" not in med["entitlements"]


@pytest.mark.asyncio
async def test_subscription_feature_gating_and_rbac_double_enforcement(client, db_session):
    _, _, starter_headers = await _create_tenant_with_plan(
        db_session, name="Starter Fleet", plan_code="STARTER", vehicle_limit=5
    )
    _, _, growth_headers = await _create_tenant_with_plan(
        db_session, name="Growth Fleet", plan_code="GROWTH", vehicle_limit=15
    )
    _, _, pro_owner_headers = await _create_tenant_with_plan(
        db_session, name="Pro Fleet", plan_code="PRO", vehicle_limit=30
    )
    _, _, pro_dispatcher_headers = await _create_tenant_with_plan(
        db_session,
        name="Pro Dispatcher Fleet",
        plan_code="PRO",
        vehicle_limit=30,
        user_role=UserRole.DISPATCHER,
        tenant_role_code="ROUTE_DISPATCHER",
    )

    # Starter gets basic vehicles & basic overview analytics, blocked on GPS/Maintenance/Financial/Pro
    assert client.get("/api/v1/vehicles", headers=starter_headers).status_code == 200
    assert client.get("/api/v1/analytics/overview", headers=starter_headers).status_code == 200
    gps_blocked = client.get("/api/v1/tracking/fleet/live", headers=starter_headers)
    assert gps_blocked.status_code == 403
    assert gps_blocked.json()["detail"]["code"] == "FEATURE_NOT_IN_PLAN"
    assert gps_blocked.json()["detail"]["required_plan"] == "GROWTH"

    maint_blocked = client.get("/api/v1/analytics/maintenance", headers=starter_headers)
    assert maint_blocked.status_code == 403
    assert maint_blocked.json()["detail"]["feature_code"] == "maintenance_management"

    # Growth gets GPS tracking & IAM team roles & financial reports, blocked on Pro custom_reports / multi_branch / intelligence
    assert client.get("/api/v1/tracking/fleet/live", headers=growth_headers).status_code == 200
    assert client.get("/api/v1/iam/roles", headers=growth_headers).status_code == 200
    assert client.get("/api/v1/analytics/financial", headers=growth_headers).status_code == 200

    dept_blocked = client.get("/api/v1/iam/departments", headers=growth_headers)
    assert dept_blocked.status_code == 403
    assert dept_blocked.json()["detail"]["code"] == "FEATURE_NOT_IN_PLAN"
    assert dept_blocked.json()["detail"]["required_plan"] == "PRO"

    sched_blocked = client.get("/api/v1/analytics/schedules", headers=growth_headers)
    assert sched_blocked.status_code == 403

    intel_blocked = client.get("/api/v1/intelligence/fleet-health", headers=growth_headers)
    assert intel_blocked.status_code == 403

    # Pro Owner gets Pro features
    assert client.get("/api/v1/iam/departments", headers=pro_owner_headers).status_code == 200
    assert client.get("/api/v1/analytics/schedules", headers=pro_owner_headers).status_code == 200

    # RBAC still enforced even on PRO plan: Dispatcher lacks roles.manage/users.manage -> 403
    rbac_blocked = client.post(
        "/api/v1/iam/roles",
        headers=pro_dispatcher_headers,
        json={"name": "Unauthorized Role", "permission_codes": ["vehicles.view"]},
    )
    assert rbac_blocked.status_code == 403


@pytest.mark.asyncio
async def test_vehicle_limit_enforcement_manual_bulk_reactivation_and_downgrade(client, db_session):
    _, super_headers = await _seed_super_admin_headers(db_session, AdminRoleType.SUPER_ADMIN)
    comp, _, headers = await _create_tenant_with_plan(
        db_session, name="Limit Test Fleet", plan_code="STARTER", vehicle_limit=2
    )

    # Create 2 active vehicles -> succeeds
    v1 = client.post("/api/v1/vehicles", headers=headers, json={"license_plate": "MH12AA1001", "make": "Tata"})
    v2 = client.post("/api/v1/vehicles", headers=headers, json={"license_plate": "MH12AA1002", "make": "Ashok Leyland"})
    assert v1.status_code == 201
    assert v2.status_code == 201

    # 3rd vehicle -> blocked with structured VEHICLE_LIMIT_REACHED (2/2)
    v3 = client.post("/api/v1/vehicles", headers=headers, json={"license_plate": "MH12AA1003", "make": "BharatBenz"})
    assert v3.status_code == 403
    assert v3.json()["detail"]["code"] == "VEHICLE_LIMIT_REACHED"
    assert v3.json()["detail"]["active_vehicles"] == 2
    assert v3.json()["detail"]["vehicle_limit"] == 2

    # Downgrade vehicle_limit to 1 -> existing 2 vehicles remain, is_over_limit=True
    down = client.patch(
        f"/api/v1/admin/companies/{comp.id}/subscription",
        headers=super_headers,
        json={"vehicle_limit": 1, "change_reason": "Downsized fleet"},
    )
    assert down.status_code == 200
    assert down.json()["is_over_limit"] is True
    assert len(client.get("/api/v1/vehicles", headers=headers).json()) == 2

    # Deactivate v2 -> active count becomes 1 (equals limit 1)
    deact = client.patch(f"/api/v1/vehicles/{v2.json()['id']}/status", headers=headers, json={"status": "INACTIVE"})
    assert deact.status_code == 200

    # Bulk import 2 vehicles (would make 3 > 1) -> rejected atomically
    bulk = client.post(
        "/api/v1/vehicles/bulk-import",
        headers=headers,
        json={
            "vehicles": [
                {"license_plate": "MH12BB2001", "make": "Tata"},
                {"license_plate": "MH12BB2002", "make": "Eicher"},
            ]
        },
    )
    assert bulk.status_code == 403
    assert bulk.json()["detail"]["code"] == "VEHICLE_LIMIT_REACHED"

    # Reactivating v2 while at 1/1 -> blocked
    react_fail = client.patch(f"/api/v1/vehicles/{v2.json()['id']}/status", headers=headers, json={"status": "ACTIVE"})
    assert react_fail.status_code == 403

    # Super Admin increases limit to 5 -> bulk import 2 succeeds!
    up = client.patch(
        f"/api/v1/admin/companies/{comp.id}/subscription",
        headers=super_headers,
        json={"vehicle_limit": 5, "change_reason": "Expanded capacity"},
    )
    assert up.status_code == 200
    bulk_ok = client.post(
        "/api/v1/vehicles/bulk-import",
        headers=headers,
        json={
            "vehicles": [
                {"license_plate": "MH12BB2001", "make": "Tata"},
                {"license_plate": "MH12BB2002", "make": "Eicher"},
            ]
        },
    )
    assert bulk_ok.status_code == 201
    assert bulk_ok.json()["imported_count"] == 2


@pytest.mark.asyncio
async def test_suspended_expired_and_cross_tenant_isolation(client, db_session):
    comp_a, _, headers_a = await _create_tenant_with_plan(
        db_session, name="Suspended Fleet", plan_code="PRO", sub_status="SUSPENDED"
    )
    comp_b, _, headers_b = await _create_tenant_with_plan(
        db_session,
        name="Expired Fleet",
        plan_code="GROWTH",
        sub_status="ACTIVE",
        expiry_date=datetime.now(timezone.utc) - timedelta(days=2),
    )

    # Suspended tenant gets effective_status=SUSPENDED on /subscriptions/me and 403 on operational APIs
    me_a = client.get("/api/v1/subscriptions/me", headers=headers_a)
    assert me_a.status_code == 200
    assert me_a.json()["effective_status"] == "SUSPENDED"
    assert client.get("/api/v1/vehicles", headers=headers_a).status_code == 403

    # Expired tenant gets effective_status=EXPIRED and 403 on operational APIs
    me_b = client.get("/api/v1/subscriptions/me", headers=headers_b)
    assert me_b.status_code == 200
    assert me_b.json()["effective_status"] == "EXPIRED"
    assert client.get("/api/v1/vehicles", headers=headers_b).status_code == 403

    # Company token CANNOT access Super Admin provisioning endpoints
    assert client.get("/api/v1/admin/companies", headers=headers_a).status_code in (401, 403)
    assert client.get(f"/api/v1/admin/companies/{comp_b.id}", headers=headers_a).status_code in (401, 403)


def test_alembic_migration_e5f6a7b8c9d0_upgrades_and_grandfathers_legacy_companies():
    """Verify migration e5f6a7b8c9d0 creates all 4 tables, seeds plans, and grandfathers existing companies."""
    import importlib.util
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import inspect, text

    backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    mig_path = os.path.join(
        backend_dir,
        "migrations",
        "versions",
        "20261219_1000_e5f6a7b8c9d0_add_subscription_plans_and_company_provisioning.py",
    )
    spec = importlib.util.spec_from_file_location("mig_e5f6a7b8c9d0", mig_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "mig_test.sqlite")
        eng = create_engine(f"sqlite:///{db_path}")
        with eng.begin() as conn:
            # Minimal pre-e5f6a7b8c9d0 schema for companies, admin_users, vehicles
            conn.execute(text("""
                CREATE TABLE companies (
                    id INTEGER PRIMARY KEY,
                    company_name VARCHAR(255) NOT NULL,
                    owner_name VARCHAR(255) NOT NULL,
                    mobile_number VARCHAR(20) NOT NULL,
                    email VARCHAR(255),
                    status VARCHAR(32) DEFAULT 'ACTIVE',
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """))
            conn.execute(text("CREATE TABLE admin_users (id INTEGER PRIMARY KEY)"))
            conn.execute(text("""
                CREATE TABLE vehicles (
                    id INTEGER PRIMARY KEY,
                    company_id INTEGER NOT NULL,
                    status VARCHAR(32) NOT NULL DEFAULT 'ACTIVE'
                )
            """))
            conn.execute(
                text(
                    "INSERT INTO companies (id, company_name, owner_name, mobile_number, email, status) "
                    "VALUES (901, 'Legacy Carrier', 'Legacy Owner', '9911002200', 'legacy@carrier.in', 'ACTIVE')"
                )
            )

        with eng.begin() as conn:
            ctx = MigrationContext.configure(conn)
            with Operations.context(ctx):
                mod.op = Operations(ctx)
                mod.upgrade()

        insp = inspect(eng)
        tables = set(insp.get_table_names())
        assert {"subscription_plans", "company_subscriptions", "subscription_history", "subscription_requests"}.issubset(tables)

        with eng.begin() as conn:
            sub_row = conn.execute(
                text(
                    "SELECT sp.plan_code, cs.subscription_status FROM company_subscriptions cs "
                    "JOIN subscription_plans sp ON sp.id = cs.plan_id WHERE cs.company_id = 901"
                )
            ).fetchone()
            assert sub_row is not None
            assert sub_row[0] == "LEGACY"
            assert sub_row[1] == "ACTIVE"
        eng.dispose()
