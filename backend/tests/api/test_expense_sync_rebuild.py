import uuid
from datetime import datetime, timedelta, timezone
import pytest
from sqlalchemy import select
from models.company import Company
from models.user import User, UserRole
from models.auth_session import AuthSession
from models.vehicle_domain import Vehicle, VehicleStatus
from models.driver_domain import Driver, DriverStatus
from models.fuel_domain import FuelTransaction, FuelState
from models.notification import Notification
from utils.security import create_access_token, hash_password


async def _seed_user(db_session, company_id: int, role: UserRole):
    user = User(
        company_id=company_id,
        full_name=f"{role.value} SyncUser",
        mobile_number=f"+9195{uuid.uuid4().int % 100000000:08d}",
        email=f"{role.value.lower()}_{uuid.uuid4().hex[:6]}@sync.com",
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
async def test_cross_platform_expense_fuel_sync_idempotency_and_rollback(client, db_session):
    comp = Company(company_name="Sync Logistics", owner_name="Owner", mobile_number="+919800000020")
    db_session.add(comp)
    await db_session.flush()

    owner, owner_headers = await _seed_user(db_session, comp.id, UserRole.COMPANY_ADMIN)
    drv_user, drv_headers = await _seed_user(db_session, comp.id, UserRole.DRIVER)

    drv = Driver(company_id=comp.id, user_id=drv_user.id, name="Vikram", phone_number=drv_user.mobile_number, status=DriverStatus.ACTIVE)
    veh = Vehicle(
        company_id=comp.id,
        registration_number="TN09CD5678",
        make="BharatBenz",
        model="2823C",
        year=2023,
        tank_capacity=300.0,
        current_odometer=40000.0,
        status=VehicleStatus.ACTIVE,
    )
    db_session.add_all([drv, veh])
    await db_session.commit()
    await db_session.refresh(veh)

    idem_key = f"offline-{uuid.uuid4().hex[:8]}"

    # 1. Driver submits Fuel claim with idempotency_key (must NOT create premature FuelTransaction)
    sub_res = client.post(
        "/api/v1/driver-app/expenses",
        headers=drv_headers,
        json={
            "category": "FUEL",
            "amount": 4750.0,
            "description": "IOCL Highway Diesel Fill",
            "vehicle_id": veh.id,
            "fuel_quantity_liters": 50.0,
            "price_per_liter": 95.0,
            "fuel_station": "IOCL Chengalpattu",
            "odometer_reading": 40500.0,
            "idempotency_key": idem_key,
        },
    )
    assert sub_res.status_code == 201, sub_res.text
    exp_id = sub_res.json()["id"]
    assert sub_res.json()["status"] == "PENDING"

    # Retried offline sync with same idempotency_key -> deduplicates cleanly!
    retry_res = client.post(
        "/api/v1/driver-app/expenses",
        headers=drv_headers,
        json={
            "category": "FUEL",
            "amount": 4750.0,
            "description": "IOCL Highway Diesel Fill",
            "vehicle_id": veh.id,
            "fuel_quantity_liters": 50.0,
            "idempotency_key": idem_key,
        },
    )
    assert retry_res.status_code == 201
    assert retry_res.json()["id"] == exp_id

    # Verify zero FuelTransactions exist before approval
    tx_before = (await db_session.execute(select(FuelTransaction).where(FuelTransaction.expense_id == exp_id))).scalars().all()
    assert len(tx_before) == 0

    # 2. Owner App approves via /api/v1/owner/dashboard/expenses/{id}/approve -> creates SINGLE FuelTransaction & updates FuelState!
    app_res = client.patch(f"/api/v1/owner/dashboard/expenses/{exp_id}/approve", headers=owner_headers)
    assert app_res.status_code == 200, app_res.text
    assert app_res.json()["status"] == "APPROVED"

    tx_after = (await db_session.execute(select(FuelTransaction).where(FuelTransaction.expense_id == exp_id))).scalars().all()
    assert len(tx_after) == 1
    assert tx_after[0].amount_liters == 50.0

    fs_after = (await db_session.execute(select(FuelState).where(FuelState.vehicle_id == veh.id))).scalar_one()
    assert fs_after.current_level == 50.0

    # 3. Verify GET /api/v1/fuel/transactions & /export do NOT crash on Driver.full_name bug
    fuel_tx_res = client.get("/api/v1/fuel/transactions", headers=owner_headers)
    assert fuel_tx_res.status_code == 200, fuel_tx_res.text
    assert fuel_tx_res.json()[0]["driver_name"] == "Vikram"

    fuel_exp_res = client.get("/api/v1/fuel/reports/export", headers=owner_headers)
    assert fuel_exp_res.status_code == 200, fuel_exp_res.text

    # 4. Cancel approved expense -> rolls back FuelState & removes FuelTransaction!
    cancel_res = client.post(f"/api/v1/expenses/{exp_id}/cancel", headers=owner_headers)
    assert cancel_res.status_code == 200, cancel_res.text
    assert cancel_res.json()["status"] == "CANCELLED"

    tx_cancelled = (await db_session.execute(select(FuelTransaction).where(FuelTransaction.expense_id == exp_id))).scalars().all()
    assert len(tx_cancelled) == 0
    fs_rolled = (await db_session.execute(select(FuelState).where(FuelState.vehicle_id == veh.id))).scalar_one()
    assert fs_rolled.current_level == 0.0

    # 5. Request Correction -> Driver resubmits via PATCH -> status resets to PENDING & Notification emitted
    toll_res = client.post(
        "/api/v1/expenses",
        headers=drv_headers,
        json={"category": "TOLL", "amount": 450.0, "description": "Krishnagiri Toll", "vehicle_id": veh.id},
    )
    assert toll_res.status_code == 201
    toll_id = toll_res.json()["id"]

    corr_res = client.post(
        f"/api/v1/expenses/{toll_id}/request-correction",
        headers=owner_headers,
        json={"correction_notes": "Please verify toll plaza amount"},
    )
    assert corr_res.status_code == 200
    assert corr_res.json()["status"] == "UNDER_REVIEW"

    resub_res = client.patch(
        f"/api/v1/expenses/{toll_id}",
        headers=drv_headers,
        json={"amount": 420.0, "description": "Krishnagiri Toll (corrected)"},
    )
    assert resub_res.status_code == 200
    assert resub_res.json()["status"] == "PENDING"
    assert resub_res.json()["amount"] == 420.0

    notifs = (await db_session.execute(select(Notification).where(Notification.company_id == comp.id))).scalars().all()
    assert len(notifs) >= 4
