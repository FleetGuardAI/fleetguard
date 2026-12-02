import uuid
from datetime import datetime, timedelta, timezone
import pytest
from models.company import Company
from models.user import User, UserRole
from models.auth_session import AuthSession
from models.vehicle_domain import Vehicle, VehicleStatus
from models.driver_domain import Driver, DriverStatus
from utils.security import create_access_token, hash_password


async def _seed_user(db_session, company_id: int, role: UserRole):
    user = User(
        company_id=company_id,
        full_name=f"{role.value} User",
        mobile_number=f"+9197{uuid.uuid4().int % 100000000:08d}",
        email=f"{role.value.lower()}_{uuid.uuid4().hex[:6]}@test.com",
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
async def test_maintenance_analytics_inventory_preventive_and_completion(client, db_session):
    comp = Company(company_name="Vahan Maint Co", owner_name="Owner", mobile_number="+919800000001")
    db_session.add(comp)
    await db_session.flush()

    owner, owner_headers = await _seed_user(db_session, comp.id, UserRole.COMPANY_ADMIN)

    veh = Vehicle(
        company_id=comp.id,
        registration_number="MH12AB1234",
        make="Tata",
        model="Prima",
        year=2023,
        status=VehicleStatus.ACTIVE,
        current_odometer=25000.0,
        maintenance_interval_km=10000.0,
        last_service_odometer=24000.0,
    )
    db_session.add(veh)
    await db_session.commit()
    await db_session.refresh(veh)

    # 1. Verify /maintenance/analytics no longer collides with /{maintenance_id} (HTTP 422 fix)
    analytics_res = client.get("/api/v1/maintenance/analytics", headers=owner_headers)
    assert analytics_res.status_code == 200, analytics_res.text
    analytics = analytics_res.json()
    assert analytics["total_spend"] == 0.0
    assert analytics["total_events"] == 0

    # 2. Spare parts inventory CRUD + negative stock prevention + CSV export
    sku_res = client.post(
        "/api/v1/maintenance/inventory",
        headers=owner_headers,
        json={
            "sku": "OIL-15W40",
            "name": "Diesel Engine Oil 15W40",
            "category": "LUBRICANTS",
            "unit": "LITERS",
            "current_stock": 20.0,
            "reorder_level": 8.0,
            "min_stock": 5.0,
            "unit_cost": 450.0,
        },
    )
    assert sku_res.status_code == 201, sku_res.text
    part_id = sku_res.json()["id"]

    # Negative stock prevention
    bad_issue = client.post(
        f"/api/v1/maintenance/inventory/{part_id}/stock",
        headers=owner_headers,
        json={"operation": "ISSUE", "quantity": 999.0},
    )
    assert bad_issue.status_code == 400

    # Export CSV works
    csv_res = client.get("/api/v1/maintenance/inventory/export", headers=owner_headers)
    assert csv_res.status_code == 200
    assert "OIL-15W40" in csv_res.text

    # 3. Create Preventive Schedule + check evaluate-due
    sched_res = client.post(
        "/api/v1/maintenance/schedules",
        headers=owner_headers,
        json={
            "vehicle_id": veh.id,
            "title": "10,000 KM Engine PM",
            "service_type": "PREVENTIVE_SERVICE",
            "interval_km": 10000.0,
            "interval_days": 90,
            "last_performed_odometer": 15200.0,
            "reminder_km_before": 500.0,
        },
    )
    assert sched_res.status_code == 201, sched_res.text
    assert sched_res.json()["due_status"] == "DUE_SOON"  # 25200 - 25000 = 200 <= 500

    eval_res = client.post("/api/v1/maintenance/evaluate-due", headers=owner_headers)
    assert eval_res.status_code == 200
    assert eval_res.json()["due_soon"] >= 1

    # 4. Schedule maintenance + attach task, inventory part & labour -> complete -> stock deducted + expense created
    mnt_res = client.post(
        "/api/v1/maintenance",
        headers=owner_headers,
        json={
            "vehicle_id": veh.id,
            "category": "PREVENTIVE",
            "service_type": "OIL_AND_FILTER_CHANGE",
            "priority": "HIGH",
            "status": "SCHEDULED",
            "workshop": "Tata Authorized Hub",
            "description": "Routine 25k oil service",
            "odometer": 25100.0,
            "other_cost": 300.0,
            "tasks": [{"task_type": "OIL_CHANGE", "description": "Drain & refill 15W40"}],
        },
    )
    assert mnt_res.status_code == 201, mnt_res.text
    mnt_id = mnt_res.json()["id"]
    assert mnt_res.json()["other_cost"] == 300.0

    # Add inventory spare part (deduct_stock=False so complete deducts atomically!)
    part_add = client.post(
        f"/api/v1/maintenance/{mnt_id}/parts",
        headers=owner_headers,
        json={"spare_part_id": part_id, "quantity": 14, "deduct_stock": False},
    )
    assert part_add.status_code == 201, part_add.text

    labour_add = client.post(
        f"/api/v1/maintenance/{mnt_id}/labour",
        headers=owner_headers,
        json={"description": "Senior Mechanic Bay", "hours": 2.0, "hourly_rate": 500.0},
    )
    assert labour_add.status_code == 201, labour_add.text

    comp_res = client.post(
        f"/api/v1/maintenance/{mnt_id}/complete",
        headers=owner_headers,
        json={"odometer": 25200.0, "downtime_hours": 3.5, "invoice_number": "INV-9901"},
    )
    assert comp_res.status_code == 200, comp_res.text
    completed = comp_res.json()
    assert completed["status"] == "COMPLETED"
    # 14*450 (6300) + 2*500 (1000) + 300 = 7600.0
    assert completed["cost"] == 7600.0
    assert completed["expense_id"] is not None

    # Inventory stock dropped 20 - 14 = 6 (<= reorder_level 8 -> LOW_STOCK + notification!)
    inv_after = client.get("/api/v1/maintenance/inventory", headers=owner_headers).json()
    assert inv_after[0]["current_stock"] == 6.0
    assert inv_after[0]["stock_status"] == "LOW_STOCK"

    # Analytics reflects live completed record & inventory value
    analytics_after = client.get("/api/v1/maintenance/analytics", headers=owner_headers).json()
    assert analytics_after["total_spend"] == 7600.0
    assert analytics_after["completed_count"] == 1
    assert analytics_after["low_stock_parts_count"] == 1
    assert analytics_after["inventory_valuation"] == 2700.0


@pytest.mark.asyncio
async def test_driver_breakdown_ticket_and_owner_conversion(client, db_session):
    comp = Company(company_name="Breakdown Fleet", owner_name="Owner", mobile_number="+919800000002")
    db_session.add(comp)
    await db_session.flush()

    owner, owner_headers = await _seed_user(db_session, comp.id, UserRole.COMPANY_ADMIN)
    drv_user, drv_headers = await _seed_user(db_session, comp.id, UserRole.DRIVER)

    drv = Driver(company_id=comp.id, user_id=drv_user.id, name="Ramesh", phone_number=drv_user.mobile_number, status=DriverStatus.ACTIVE)
    veh = Vehicle(company_id=comp.id, registration_number="KA01XY9988", make="Ashok Leyland", model="Boss", year=2022, status=VehicleStatus.ACTIVE)
    db_session.add_all([drv, veh])
    await db_session.commit()
    await db_session.refresh(veh)

    brk_res = client.post(
        "/api/v1/driver-app/breakdowns",
        headers=drv_headers,
        json={
            "vehicle_id": veh.id,
            "title": "Alternator belt snapped on NH-44",
            "description": "Battery warning light red, vehicle stopped near Tumkur toll.",
            "severity": "CRITICAL",
            "location_text": "NH-44 KM 72",
            "odometer": 81400.0,
        },
    )
    assert brk_res.status_code == 201, brk_res.text
    ticket_id = brk_res.json()["id"]
    assert brk_res.json()["status"] == "REPORTED"

    # Owner acknowledges, assigns mechanic & spawns linked MaintenanceRecord
    upd_res = client.patch(
        f"/api/v1/maintenance/breakdowns/{ticket_id}",
        headers=owner_headers,
        json={
            "status": "ASSIGNED",
            "assigned_mechanic": "Highway Recovery Team #4",
            "estimated_cost": 4500.0,
            "create_maintenance_record": True,
        },
    )
    assert upd_res.status_code == 200, upd_res.text
    assert upd_res.json()["status"] == "IN_PROGRESS"
    assert upd_res.json()["maintenance_record_id"] is not None
