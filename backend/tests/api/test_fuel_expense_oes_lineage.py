"""
Tests for Pass 1 fuel & expense lineage into OperationalEvent Store (operational_events).
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infrastructure.intelligence.fuel_domain.handler import FuelIntelligenceHandler
from infrastructure.uow import RepositoryRegistry
from models.auth_session import AuthSession
from models.company import Company, CompanyStatus
from models.driver_domain import Driver, DriverStatus
from models.expense_domain import Expense, ExpenseCategory, ExpenseStatus
from models.fuel_domain import FuelState, FuelTransaction
from models.operational_event import (
    CaptureMethod,
    EntityType,
    EventType,
    OperationalEvent,
    VerificationStatus as OESVerificationStatus,
)
from models.trip_domain import Trip, TripStatus
from models.tyre_domain import Tyre, TyreStatus
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from services.expense_service import ExpenseService
from services.tyre_service import TyreService
from utils.security import create_access_token, hash_password


def _make_auth_headers(user: User, db_session: AsyncSession) -> dict[str, str]:
    jti = uuid.uuid4().hex
    now = datetime.now(timezone.utc)
    db_session.add(
        AuthSession(
            session_jti=jti,
            user_id=user.id,
            company_id=user.company_id,
            remember_me=False,
            expires_at=now + timedelta(days=1),
        )
    )
    token = create_access_token(
        {
            "sub": str(user.id),
            "jti": jti,
            "company_id": user.company_id,
            "role": user.role.value,
            "type": "access",
        }
    )
    return {"Authorization": f"Bearer {token}"}


class _TestSessionUoW:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repositories = RepositoryRegistry(session)


async def _seed_tenant_actors(db_session: AsyncSession):
    uid = uuid.uuid4().hex[:6]
    comp = Company(
        company_name=f"Lineage Co {uid}",
        owner_name="Owner",
        mobile_number=f"+9198{uid[:6]}01",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add(comp)
    await db_session.flush()

    manager = User(
        company_id=comp.id,
        full_name="Fleet Manager",
        mobile_number=f"+9191{uid[:6]}02",
        password_hash=hash_password("password"),
        role=UserRole.FLEET_MANAGER,
        is_active=True,
    )
    driver_user = User(
        company_id=comp.id,
        full_name="Driver User",
        mobile_number=f"+9192{uid[:6]}03",
        password_hash=hash_password("password"),
        role=UserRole.DRIVER,
        is_active=True,
    )
    db_session.add_all([manager, driver_user])
    await db_session.flush()

    driver = Driver(
        company_id=comp.id,
        user_id=driver_user.id,
        name="Driver One",
        phone_number=driver_user.mobile_number,
        status=DriverStatus.ACTIVE,
    )
    vehicle = Vehicle(
        company_id=comp.id,
        registration_number=f"MH12{uid[:6].upper()}",
        make="Tata",
        model="Prima",
        tank_capacity=400.0,
        status=VehicleStatus.ACTIVE,
    )
    db_session.add_all([driver, vehicle])
    await db_session.flush()

    manager_headers = _make_auth_headers(manager, db_session)
    driver_headers = _make_auth_headers(driver_user, db_session)
    await db_session.flush()

    return comp, manager, driver_user, driver, vehicle, manager_headers, driver_headers


@pytest.mark.asyncio
async def test_post_fuel_transaction_emits_and_links_operational_event(
    client: TestClient, db_session: AsyncSession
):
    """POST /api/v1/fuel/transactions emits FUEL_FILLED and links Expense, FuelTransaction, and FuelState."""
    comp, manager, _, driver, vehicle, manager_headers, _ = await _seed_tenant_actors(db_session)

    res = client.post(
        "/api/v1/fuel/transactions",
        headers=manager_headers,
        json={
            "vehicle_id": vehicle.id,
            "driver_id": driver.id,
            "quantity_liters": 120.0,
            "price_per_liter": 95.0,
            "fuel_type": "DIESEL",
            "station": "HP Pump Pune",
            "odometer": 51200.0,
            "description": "Highway diesel fill",
        },
    )
    assert res.status_code == 201, res.text
    tx_id = res.json()["id"]

    fuel_tx = await db_session.get(FuelTransaction, tx_id)
    assert fuel_tx is not None
    assert fuel_tx.operational_event_id is not None

    expense = await db_session.get(Expense, fuel_tx.expense_id)
    assert expense is not None
    assert expense.operational_event_id == fuel_tx.operational_event_id
    assert expense.origin_type == "manual_fuel_entry"
    assert expense.origin_id == str(manager.id)

    op_event = await db_session.get(OperationalEvent, fuel_tx.operational_event_id)
    assert op_event is not None
    assert op_event.company_id == comp.id
    assert op_event.event_type == EventType.FUEL_FILLED
    assert op_event.entity_type == EntityType.VEHICLE
    assert op_event.entity_id == str(vehicle.id)
    assert op_event.verification_status == OESVerificationStatus.VERIFIED
    assert op_event.capture_method == CaptureMethod.MANUAL_ENTRY

    fs_stmt = select(FuelState).where(FuelState.vehicle_id == vehicle.id)
    fuel_state = (await db_session.execute(fs_stmt)).scalar_one_or_none()
    assert fuel_state is not None
    assert fuel_state.last_operational_event_id == str(op_event.id)


@pytest.mark.asyncio
async def test_expense_claim_submit_and_approve_fuel_links_operational_events(
    client: TestClient, db_session: AsyncSession
):
    """POST /api/v1/expenses and POST /api/v1/expenses/{id}/approve link OperationalEvents across Expense, FuelTransaction, and FuelState."""
    comp, _, _, driver, vehicle, manager_headers, driver_headers = await _seed_tenant_actors(db_session)

    create_res = client.post(
        "/api/v1/expenses",
        headers=driver_headers,
        json={
            "category": "FUEL",
            "amount": 4750.0,
            "fuel_liters": 50.0,
            "price_per_liter": 95.0,
            "vehicle_id": vehicle.id,
            "fuel_station": "IndianOil NH48",
            "odometer": 60300.0,
            "description": "Driver diesel claim",
        },
    )
    assert create_res.status_code == 201, create_res.text
    expense_id = create_res.json()["id"]

    expense = await db_session.get(Expense, expense_id)
    assert expense is not None
    assert expense.status == ExpenseStatus.PENDING
    assert expense.operational_event_id is not None

    submit_event = await db_session.get(OperationalEvent, expense.operational_event_id)
    assert submit_event is not None
    assert submit_event.company_id == comp.id
    assert submit_event.event_type == EventType.EXPENSE_ADDED
    assert submit_event.entity_type == EntityType.EXPENSE
    assert submit_event.entity_id == expense.business_id
    assert submit_event.verification_status == OESVerificationStatus.PENDING

    approve_res = client.post(
        f"/api/v1/expenses/{expense_id}/approve",
        headers=manager_headers,
        json={"reviewer_notes": "Verified receipt"},
    )
    assert approve_res.status_code == 200, approve_res.text

    await db_session.refresh(expense)
    assert expense.status == ExpenseStatus.APPROVED
    assert expense.operational_event_id is not None
    assert expense.operational_event_id != submit_event.id

    approve_event = await db_session.get(OperationalEvent, expense.operational_event_id)
    assert approve_event is not None
    assert approve_event.company_id == comp.id
    assert approve_event.event_type == EventType.FUEL_FILLED
    assert approve_event.entity_type == EntityType.VEHICLE
    assert approve_event.entity_id == str(vehicle.id)
    assert approve_event.verification_status == OESVerificationStatus.VERIFIED

    ft_stmt = select(FuelTransaction).where(FuelTransaction.expense_id == expense.id)
    fuel_tx = (await db_session.execute(ft_stmt)).scalar_one_or_none()
    assert fuel_tx is not None
    assert fuel_tx.operational_event_id == approve_event.id

    fs_stmt = select(FuelState).where(FuelState.vehicle_id == vehicle.id)
    fuel_state = (await db_session.execute(fs_stmt)).scalar_one_or_none()
    assert fuel_state is not None
    assert fuel_state.last_operational_event_id == str(approve_event.id)


@pytest.mark.asyncio
async def test_driver_app_expense_and_non_fuel_approval_emit_operational_events(
    client: TestClient, db_session: AsyncSession
):
    """Driver app expense creation emits PENDING EXPENSE_ADDED, and non-fuel approval emits VERIFIED EXPENSE_APPROVED."""
    comp, _, _, driver, vehicle, manager_headers, driver_headers = await _seed_tenant_actors(db_session)

    res = client.post(
        "/api/v1/driver-app/expenses",
        headers=driver_headers,
        json={
            "category": "TOLL",
            "amount": 320.0,
            "vehicle_id": vehicle.id,
            "description": "Khalapur toll plaza",
        },
    )
    assert res.status_code in (200, 201), res.text
    expense_id = res.json()["id"]

    expense = await db_session.get(Expense, expense_id)
    assert expense is not None
    assert expense.operational_event_id is not None
    assert expense.origin_type == "driver_app"
    assert expense.origin_id == f"driver_{driver.id}"

    created_evt = await db_session.get(OperationalEvent, expense.operational_event_id)
    assert created_evt is not None
    assert created_evt.event_type == EventType.EXPENSE_ADDED
    assert created_evt.entity_type == EntityType.EXPENSE
    assert created_evt.entity_id == expense.business_id
    assert created_evt.verification_status == OESVerificationStatus.PENDING

    approve_res = client.post(
        f"/api/v1/expenses/{expense_id}/approve",
        headers=manager_headers,
        json={"approved_amount": 320.0},
    )
    assert approve_res.status_code == 200, approve_res.text

    await db_session.refresh(expense)
    approved_evt = await db_session.get(OperationalEvent, expense.operational_event_id)
    assert approved_evt is not None
    assert approved_evt.id != created_evt.id
    assert approved_evt.company_id == comp.id
    assert approved_evt.event_type == EventType.EXPENSE_APPROVED
    assert approved_evt.entity_type == EntityType.EXPENSE
    assert approved_evt.entity_id == expense.business_id
    assert approved_evt.verification_status == OESVerificationStatus.VERIFIED


@pytest.mark.asyncio
async def test_expense_service_and_tyre_service_mirror_operational_event_id(
    db_session: AsyncSession,
):
    """ExpenseService and TyreService set operational_event_id = event.id on created expenses."""
    comp, _, _, _, vehicle, _, _ = await _seed_tenant_actors(db_session)
    uow = _TestSessionUoW(db_session)
    exp_service = ExpenseService(uow)
    tyre_service = TyreService(uow)

    fuel_evt = OperationalEvent(
        id=uuid.uuid4(),
        company_id=comp.id,
        event_type=EventType.FUEL_FILLED,
        entity_type=EntityType.VEHICLE,
        entity_id=str(vehicle.id),
        occurred_at=datetime.now(timezone.utc),
        capture_method=CaptureMethod.TELEMATICS,
        verification_status=OESVerificationStatus.VERIFIED,
        payload={"liters": 80.0, "cost_inr": 7600.0},
    )
    mnt_evt = OperationalEvent(
        id=uuid.uuid4(),
        company_id=comp.id,
        event_type=EventType.MAINTENANCE_COMPLETED,
        entity_type=EntityType.MAINTENANCE,
        entity_id="901",
        occurred_at=datetime.now(timezone.utc),
        capture_method=CaptureMethod.MANUAL_ENTRY,
        verification_status=OESVerificationStatus.VERIFIED,
        payload={"cost": 2500.0, "vehicle_id": vehicle.id, "service_type": "Oil Change"},
    )
    exp_evt = OperationalEvent(
        id=uuid.uuid4(),
        company_id=comp.id,
        event_type=EventType.EXPENSE_ADDED,
        entity_type=EntityType.EXPENSE,
        entity_id=f"TICKET-{uuid.uuid4().hex[:6]}",
        occurred_at=datetime.now(timezone.utc),
        capture_method=CaptureMethod.MANUAL_ENTRY,
        verification_status=OESVerificationStatus.VERIFIED,
        payload={"category": "REPAIR", "amount": 1500.0, "vehicle_id": vehicle.id},
    )
    tyre_evt = OperationalEvent(
        id=uuid.uuid4(),
        company_id=comp.id,
        event_type=EventType.TYRE_REGISTERED,
        entity_type=EntityType.TYRE,
        entity_id=f"TYRE-{uuid.uuid4().hex[:6].upper()}",
        occurred_at=datetime.now(timezone.utc),
        capture_method=CaptureMethod.MANUAL_ENTRY,
        verification_status=OESVerificationStatus.VERIFIED,
        payload={"record_purchase_expense": True, "purchase_cost": 18000.0},
    )
    db_session.add_all([fuel_evt, mnt_evt, exp_evt, tyre_evt])
    await db_session.flush()

    await exp_service.apply_verified_event(fuel_evt)
    await exp_service.apply_verified_event(mnt_evt)
    await exp_service.apply_verified_event(exp_evt)
    await tyre_service.apply_verified_event(tyre_evt)

    fuel_exp = await uow.repositories.expense.get_expense_by_business_id(f"EXP-FUEL-{fuel_evt.id}")
    mnt_exp = await uow.repositories.expense.get_expense_by_business_id(f"EXP-MNT-{mnt_evt.id}")
    direct_exp = await uow.repositories.expense.get_expense_by_business_id(exp_evt.entity_id)
    tyre_exp = await uow.repositories.expense.get_expense_by_business_id(
        f"EXP-TYRE-PURCHASE-{tyre_evt.entity_id}"
    )

    assert fuel_exp is not None and fuel_exp.operational_event_id == fuel_evt.id
    assert mnt_exp is not None and mnt_exp.operational_event_id == mnt_evt.id
    assert direct_exp is not None and direct_exp.operational_event_id == exp_evt.id
    assert tyre_exp is not None and tyre_exp.operational_event_id == tyre_evt.id


@pytest.mark.asyncio
async def test_fuel_intelligence_handler_check_relevance_supports_vehicle_id_and_legacy_reg(
    db_session: AsyncSession,
):
    """FuelIntelligenceHandler.check_relevance matches canonical str(vehicle.id) and falls back to registration_number."""
    comp, _, _, _, vehicle, _, _ = await _seed_tenant_actors(db_session)
    now = datetime.now(timezone.utc)
    trip = Trip(
        trip_id=f"TRP-{uuid.uuid4().hex[:8].upper()}",
        company_id=comp.id,
        vehicle_id=vehicle.id,
        origin_location="Pune",
        destination_location="Mumbai",
        status=TripStatus.COMPLETED,
        actual_start_time=now - timedelta(hours=4),
        actual_end_time=now,
    )
    db_session.add(trip)
    await db_session.flush()

    uow = _TestSessionUoW(db_session)
    handler = FuelIntelligenceHandler()
    event_time = now - timedelta(hours=2)

    canonical_matches = await handler.check_relevance(
        uow=uow,
        event_type=EventType.FUEL_FILLED,
        entity_id=str(vehicle.id),
        payload={"liters": 50.0},
        occurred_at=event_time,
    )
    assert len(canonical_matches) == 1
    assert canonical_matches[0].id == trip.id

    legacy_matches = await handler.check_relevance(
        uow=uow,
        event_type=EventType.FUEL_FILLED,
        entity_id=vehicle.registration_number,
        payload={"liters": 50.0},
        occurred_at=event_time,
    )
    assert len(legacy_matches) == 1
    assert legacy_matches[0].id == trip.id
