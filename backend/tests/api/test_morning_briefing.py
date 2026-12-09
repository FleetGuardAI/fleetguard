"""
Tests for Proactive Morning Briefing & INR-Impact Exception Triage endpoint
(GET /api/v1/copilot/morning-briefing) and MorningBriefingService.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
import pytest_asyncio

from models.auth_session import AuthSession
from models.company import Company, CompanyStatus
from models.expense_domain import Expense, ExpenseCategory, ExpenseStatus
from models.maintenance_domain import (
    MaintenanceCategory,
    MaintenancePriority,
    MaintenanceRecord,
    MaintenanceStatus,
)
from models.operational_event import (
    CaptureMethod,
    EntityType,
    EventType,
    OperationalEvent,
    VerificationStatus,
)
from models.trip_domain import Trip, TripStatus
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from utils.security import create_access_token, hash_password


def _auth_header(user: User, session_jti: str) -> dict[str, str]:
    token = create_access_token(
        data={
            "sub": str(user.id),
            "company_id": user.company_id,
            "role": user.role.value,
            "jti": session_jti,
        }
    )
    return {"Authorization": f"Bearer {token}"}


@pytest_asyncio.fixture
async def briefing_fixture(db_session):
    now = datetime.now(timezone.utc)
    today = date.today()
    suffix = uuid.uuid4().hex[:6]

    company_a = Company(
        company_name=f"Briefing Alpha {suffix}",
        owner_name="Alpha Owner",
        mobile_number=f"9510{suffix}",
        email=f"brief-a-{suffix}@test.local",
        status=CompanyStatus.ACTIVE,
    )
    company_b = Company(
        company_name=f"Briefing Beta {suffix}",
        owner_name="Beta Owner",
        mobile_number=f"9520{suffix}",
        email=f"brief-b-{suffix}@test.local",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add_all([company_a, company_b])
    await db_session.flush()

    manager_a = User(
        company_id=company_a.id,
        full_name="Alpha Manager",
        mobile_number=f"9610{suffix}",
        email=f"mgr-a-{suffix}@test.local",
        password_hash=hash_password("Pass!1234"),
        role=UserRole.FLEET_MANAGER,
        is_active=True,
    )
    driver_a = User(
        company_id=company_a.id,
        full_name="Alpha Driver",
        mobile_number=f"9611{suffix}",
        email=f"drv-a-{suffix}@test.local",
        password_hash=hash_password("Pass!1234"),
        role=UserRole.DRIVER,
        is_active=True,
    )
    manager_b = User(
        company_id=company_b.id,
        full_name="Beta Manager",
        mobile_number=f"9620{suffix}",
        email=f"mgr-b-{suffix}@test.local",
        password_hash=hash_password("Pass!1234"),
        role=UserRole.FLEET_MANAGER,
        is_active=True,
    )
    db_session.add_all([manager_a, driver_a, manager_b])
    await db_session.flush()

    jti_map = {
        "manager_a": f"jti-mgr-a-{suffix}",
        "driver_a": f"jti-drv-a-{suffix}",
        "manager_b": f"jti-mgr-b-{suffix}",
    }
    for key, u in (("manager_a", manager_a), ("driver_a", driver_a), ("manager_b", manager_b)):
        db_session.add(
            AuthSession(
                user_id=u.id,
                company_id=u.company_id,
                session_jti=jti_map[key],
                expires_at=now + timedelta(hours=2),
            )
        )
    await db_session.flush()

    # Tenant A vehicle with overdue maintenance + expiring insurance (3d) & fitness (1d)
    vehicle_a = Vehicle(
        registration_number=f"UP-16-MB-{suffix[:4].upper()}",
        make="Tata",
        model="Signa 4825",
        status=VehicleStatus.ACTIVE,
        company_id=company_a.id,
        current_odometer=120000.0,
        last_service_odometer=100000.0,
        maintenance_interval_km=10000.0,
        maintenance_status="OVERDUE",
        insurance_expiry=today + timedelta(days=3),
        fitness_expiry=today + timedelta(days=1),
    )
    # Tenant B vehicle with huge spike & expired permit
    vehicle_b = Vehicle(
        registration_number=f"MH-12-BETA-{suffix[:4].upper()}",
        make="Volvo",
        model="FMX",
        status=VehicleStatus.ACTIVE,
        company_id=company_b.id,
        current_odometer=95000.0,
        last_service_odometer=70000.0,
        maintenance_interval_km=10000.0,
        maintenance_status="OVERDUE",
        permit_expiry=today - timedelta(days=2),
    )
    db_session.add_all([vehicle_a, vehicle_b])
    await db_session.flush()

    # Tenant A fuel events & 7-day surge: Rs 30,000 vs Rs 10,000 prior (+200%, delta Rs 20,000)
    fuel_ev = OperationalEvent(
        id=uuid.uuid4(),
        company_id=company_a.id,
        event_type=EventType.FUEL_FILLED,
        entity_type=EntityType.VEHICLE,
        entity_id=str(vehicle_a.id),
        occurred_at=now - timedelta(days=2),
        capture_method=CaptureMethod.MANUAL_ENTRY,
        verification_status=VerificationStatus.VERIFIED,
        created_by=str(manager_a.id),
        payload={"amount": 30000.0},
    )
    maint_ev = OperationalEvent(
        id=uuid.uuid4(),
        company_id=company_a.id,
        event_type=EventType.MAINTENANCE_SCHEDULED,
        entity_type=EntityType.MAINTENANCE,
        entity_id=f"MNT-MB-{suffix}",
        occurred_at=now - timedelta(days=3),
        capture_method=CaptureMethod.MANUAL_ENTRY,
        verification_status=VerificationStatus.VERIFIED,
        created_by=str(manager_a.id),
        payload={"cost": 18500.0},
    )
    db_session.add_all([fuel_ev, maint_ev])
    await db_session.flush()

    exp_a_curr = Expense(
        company_id=company_a.id,
        business_id=f"EXP-MB-CURR-{suffix}",
        vehicle_id=vehicle_a.id,
        category=ExpenseCategory.FUEL,
        amount=30000.0,
        approved_amount=30000.0,
        status=ExpenseStatus.APPROVED,
        expense_date=now - timedelta(days=2),
        fuel_liters=310.0,
        origin_type="verified_event",
        origin_id=str(fuel_ev.id),
        operational_event_id=fuel_ev.id,
    )
    exp_a_prior = Expense(
        company_id=company_a.id,
        business_id=f"EXP-MB-PRIOR-{suffix}",
        vehicle_id=vehicle_a.id,
        category=ExpenseCategory.FUEL,
        amount=10000.0,
        approved_amount=10000.0,
        status=ExpenseStatus.APPROVED,
        expense_date=now - timedelta(days=10),
        fuel_liters=105.0,
        origin_type="manual",
        origin_id="prior-7d",
    )
    db_session.add_all([exp_a_curr, exp_a_prior])

    maint_a = MaintenanceRecord(
        business_id=f"MNT-MB-{suffix}",
        company_id=company_a.id,
        vehicle_id=vehicle_a.id,
        status=MaintenanceStatus.SCHEDULED,
        category=MaintenanceCategory.PREVENTIVE,
        service_type="Major Engine Service",
        priority=MaintenancePriority.CRITICAL.value,
        scheduled_date=now - timedelta(days=3),
        cost=18500.0,
        origin_type="verified_event",
        origin_id=str(maint_ev.id),
    )
    db_session.add(maint_a)

    trip_a = Trip(
        trip_id=f"TRP-MB-{suffix}",
        company_id=company_a.id,
        vehicle_id=vehicle_a.id,
        status=TripStatus.IN_PROGRESS,
        origin_location="Delhi",
        destination_location="Pune",
        planned_distance=1400.0,
        planned_start_time=now - timedelta(hours=20),
        actual_start_time=now - timedelta(hours=20),
        planned_end_time=now - timedelta(hours=5),
        origin_type="verified_event",
    )
    db_session.add(trip_a)
    await db_session.flush()

    trip_ev = OperationalEvent(
        id=uuid.uuid4(),
        company_id=company_a.id,
        event_type=EventType.TRIP_STARTED,
        entity_type=EntityType.TRIP,
        entity_id=str(trip_a.id),
        occurred_at=now - timedelta(hours=20),
        capture_method=CaptureMethod.MANUAL_ENTRY,
        verification_status=VerificationStatus.VERIFIED,
        created_by=str(manager_a.id),
        payload={"trip_id": trip_a.trip_id},
    )
    db_session.add(trip_ev)
    await db_session.flush()
    trip_a.origin_id = str(trip_ev.id)

    # Tenant B fuel surge (Rs 95,000) to verify zero cross-tenant bleed
    fuel_ev_b = OperationalEvent(
        id=uuid.uuid4(),
        company_id=company_b.id,
        event_type=EventType.FUEL_FILLED,
        entity_type=EntityType.VEHICLE,
        entity_id=str(vehicle_b.id),
        occurred_at=now - timedelta(days=1),
        capture_method=CaptureMethod.MANUAL_ENTRY,
        verification_status=VerificationStatus.VERIFIED,
        created_by=str(manager_b.id),
        payload={"amount": 95000.0},
    )
    db_session.add(fuel_ev_b)
    await db_session.flush()

    exp_b_curr = Expense(
        company_id=company_b.id,
        business_id=f"EXP-MB-BETA-{suffix}",
        vehicle_id=vehicle_b.id,
        category=ExpenseCategory.FUEL,
        amount=95000.0,
        approved_amount=95000.0,
        status=ExpenseStatus.APPROVED,
        expense_date=now - timedelta(days=1),
        fuel_liters=990.0,
        origin_type="verified_event",
        origin_id=str(fuel_ev_b.id),
        operational_event_id=fuel_ev_b.id,
    )
    exp_b_prior = Expense(
        company_id=company_b.id,
        business_id=f"EXP-MB-BETA-PRIOR-{suffix}",
        vehicle_id=vehicle_b.id,
        category=ExpenseCategory.FUEL,
        amount=10000.0,
        approved_amount=10000.0,
        status=ExpenseStatus.APPROVED,
        expense_date=now - timedelta(days=10),
        fuel_liters=105.0,
        origin_type="manual",
        origin_id="prior-7d-b",
    )
    db_session.add_all([exp_b_curr, exp_b_prior])
    await db_session.flush()

    return {
        "company_a": company_a,
        "company_b": company_b,
        "manager_a": manager_a,
        "driver_a": driver_a,
        "manager_b": manager_b,
        "vehicle_a": vehicle_a,
        "vehicle_b": vehicle_b,
        "fuel_ev": fuel_ev,
        "maint_ev": maint_ev,
        "trip_ev": trip_ev,
        "headers_manager_a": _auth_header(manager_a, jti_map["manager_a"]),
        "headers_driver_a": _auth_header(driver_a, jti_map["driver_a"]),
        "headers_manager_b": _auth_header(manager_b, jti_map["manager_b"]),
    }


def test_morning_briefing_ranks_and_caps_by_limit(client, briefing_fixture):
    res = client.get(
        "/api/v1/copilot/morning-briefing?limit=3",
        headers=briefing_fixture["headers_manager_a"],
    )
    assert res.status_code == 200, res.text
    data = res.json()

    assert data["total_exceptions"] >= 4
    assert len(data["items"]) == 3
    assert data["total_estimated_inr_at_risk"] >= 38500.0  # 20,000 fuel delta + 18,500 maint
    assert "38,500" in data["headline"]
    assert data["generated_at"]

    scores = [item["urgency_score"] for item in data["items"]]
    assert scores == sorted(scores, reverse=True)

    for item in data["items"]:
        assert item["suggested_copilot_prompt"]
        assert item["action_handoff"].startswith("/dashboard/")


def test_morning_briefing_preserves_verified_citations(client, briefing_fixture):
    res = client.get(
        "/api/v1/copilot/morning-briefing?limit=10",
        headers=briefing_fixture["headers_manager_a"],
    )
    assert res.status_code == 200, res.text
    data = res.json()

    domains = {item["domain"] for item in data["items"]}
    assert {"fuel", "maintenance", "trip", "document"}.issubset(domains)

    items_by_domain = {}
    for item in data["items"]:
        items_by_domain.setdefault(item["domain"], []).append(item)

    fuel_cits = items_by_domain["fuel"][0]["citations"]
    assert len(fuel_cits) >= 1
    assert any(c["event_id"] == str(briefing_fixture["fuel_ev"].id) for c in fuel_cits)
    assert all(c["verification_status"] == "VERIFIED" for c in fuel_cits)

    maint_cits = items_by_domain["maintenance"][0]["citations"]
    assert len(maint_cits) >= 1
    assert any(c["event_id"] == str(briefing_fixture["maint_ev"].id) for c in maint_cits)

    trip_cits = items_by_domain["trip"][0]["citations"]
    assert len(trip_cits) >= 1
    assert any(c["event_id"] == str(briefing_fixture["trip_ev"].id) for c in trip_cits)

    doc_items = items_by_domain["document"]
    assert any("Fitness" in d["title"] or "Insurance" in d["title"] for d in doc_items)
    assert all(d["estimated_inr_impact"] is None for d in doc_items)


def test_morning_briefing_tenant_isolation_and_rbac(client, briefing_fixture):
    # Driver role must be blocked with 403
    driver_res = client.get(
        "/api/v1/copilot/morning-briefing",
        headers=briefing_fixture["headers_driver_a"],
    )
    assert driver_res.status_code == 403

    # Tenant A briefing must never contain Tenant B vehicle or Rs 95,000 spike
    res_a = client.get(
        "/api/v1/copilot/morning-briefing?limit=10",
        headers=briefing_fixture["headers_manager_a"],
    )
    assert res_a.status_code == 200
    body_text = res_a.text
    assert briefing_fixture["vehicle_b"].registration_number not in body_text
    assert "95,000" not in body_text
    assert "95000" not in body_text

    # Tenant B gets its own isolated briefing with its own fuel surge (85k delta) and expired permit
    res_b = client.get(
        "/api/v1/copilot/morning-briefing?limit=10",
        headers=briefing_fixture["headers_manager_b"],
    )
    assert res_b.status_code == 200
    data_b = res_b.json()
    assert data_b["total_estimated_inr_at_risk"] >= 85000.0
    assert briefing_fixture["vehicle_a"].registration_number not in res_b.text
