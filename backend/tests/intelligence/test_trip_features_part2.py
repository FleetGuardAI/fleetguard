"""
Integration tests for Trip & Trip Intelligence Part 2 Features:
1. Multi-stop waypoints & GPS breadcrumb / dwell-stop replay endpoint
2. Corridor lane benchmark leaderboard & tyre wear cost attribution in post-trip intelligence
3. Trip-linked driver advances, wallet transactions, expenses & customer balance settlement ledger
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from models.company import Company
from models.driver_domain import Driver, DriverStatus
from models.driver_wallet import TransactionStatus, TransactionType, WalletTransaction
from models.expense_domain import Expense, ExpenseCategory, ExpenseStatus
from models.location_tracking import LocationSource, VehicleLocation
from models.payment_domain import (
    AdvancePurpose,
    AdvanceStatus,
    DriverAdvance,
    PaymentLifecycleStatus,
    PaymentMethod,
    PaymentTransaction,
    PaymentTransactionType,
    RecipientType,
)
from models.proof_of_delivery import ProofOfDelivery
from models.trip_domain import Trip, TripStatus
from models.tyre_domain import Tyre, TyreStatus
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from routers.trip_domain import (
    get_corridor_benchmark,
    get_trip_settlement_summary,
    get_trip_telemetry_breadcrumbs,
)
from services.trip_intelligence_service import TripIntelligenceService
from tests.intelligence.test_fleet_intelligence_integrity import SessionUnitOfWork


@pytest.mark.asyncio
async def test_trip_waypoints_breadcrumbs_and_dwell_stops(db_session):
    now = datetime.now(timezone.utc)
    comp = Company(company_name=f"Brc-{uuid.uuid4().hex[:6]}", owner_name="Owner", mobile_number=f"m_{uuid.uuid4().hex[:8]}")
    db_session.add(comp)
    await db_session.flush()

    user = User(
        company_id=comp.id,
        full_name="Ops",
        mobile_number=f"91{uuid.uuid4().hex[:8]}",
        password_hash="h",
        role=UserRole.COMPANY_ADMIN,
        is_active=True,
    )
    veh = Vehicle(company_id=comp.id, registration_number=f"BC-{uuid.uuid4().hex[:4].upper()}", status=VehicleStatus.ACTIVE)
    db_session.add_all([user, veh])
    await db_session.flush()

    t_start = now - timedelta(hours=3)
    trip = Trip(
        company_id=comp.id,
        vehicle_id=veh.id,
        trip_id=f"TRP-{uuid.uuid4().hex[:6].upper()}",
        status=TripStatus.IN_PROGRESS,
        origin_location="Mumbai",
        origin_lat=19.076,
        origin_lng=72.877,
        destination_location="Pune",
        destination_lat=18.520,
        destination_lng=73.856,
        waypoints=[{"name": "Lonavala Weighbridge", "lat": 18.75, "lng": 73.40, "stop_type": "WEIGHBRIDGE"}],
        actual_start_time=t_start,
    )
    db_session.add(trip)
    await db_session.flush()

    pts = [
        VehicleLocation(company_id=comp.id, vehicle_id=veh.id, latitude=19.07, longitude=72.88, speed=52.0, timestamp=t_start + timedelta(minutes=10), source=LocationSource.HARDWARE_GPS),
        VehicleLocation(company_id=comp.id, vehicle_id=veh.id, latitude=18.75, longitude=73.40, speed=0.0, timestamp=t_start + timedelta(minutes=30), source=LocationSource.HARDWARE_GPS),
        VehicleLocation(company_id=comp.id, vehicle_id=veh.id, latitude=18.75, longitude=73.40, speed=0.5, timestamp=t_start + timedelta(minutes=52), source=LocationSource.HARDWARE_GPS),
        VehicleLocation(company_id=comp.id, vehicle_id=veh.id, latitude=18.60, longitude=73.70, speed=48.0, timestamp=t_start + timedelta(minutes=75), source=LocationSource.HARDWARE_GPS),
    ]
    db_session.add_all(pts)
    await db_session.commit()

    res = await get_trip_telemetry_breadcrumbs(trip.id, db=db_session, current_user=user)
    assert res["total_points"] == 4
    assert len(res["points"]) == 4
    assert len(res["stops"]) == 1
    assert res["stops"][0]["duration_minutes"] == pytest.approx(22.0, abs=0.5)
    assert len(trip.waypoints) == 1
    assert trip.waypoints[0]["stop_type"] == "WEIGHBRIDGE"


@pytest.mark.asyncio
async def test_corridor_benchmark_and_tyre_wear_attribution(db_session):
    now = datetime.now(timezone.utc)
    comp = Company(company_name=f"Cor-{uuid.uuid4().hex[:6]}", owner_name="Owner", mobile_number=f"m_{uuid.uuid4().hex[:8]}")
    db_session.add(comp)
    await db_session.flush()

    user = User(
        company_id=comp.id,
        full_name="Owner",
        mobile_number=f"92{uuid.uuid4().hex[:8]}",
        password_hash="h",
        role=UserRole.COMPANY_ADMIN,
        is_active=True,
    )
    veh = Vehicle(company_id=comp.id, registration_number=f"LN-{uuid.uuid4().hex[:4].upper()}", status=VehicleStatus.ACTIVE)
    drv = Driver(company_id=comp.id, name="Vikram", phone_number=f"94{uuid.uuid4().hex[:8]}", status=DriverStatus.ACTIVE)
    db_session.add_all([user, veh, drv])
    await db_session.flush()

    tyres = [
        Tyre(company_id=comp.id, serial_number=f"TY-{uuid.uuid4().hex[:8]}", purchase_cost=40000.0, current_vehicle_id=veh.id, current_status=TyreStatus.INSTALLED),
        Tyre(company_id=comp.id, serial_number=f"TY-{uuid.uuid4().hex[:8]}", purchase_cost=40000.0, current_vehicle_id=veh.id, current_status=TyreStatus.INSTALLED),
    ]
    db_session.add_all(tyres)

    t1 = Trip(
        company_id=comp.id,
        vehicle_id=veh.id,
        driver_id=drv.id,
        trip_id=f"TRP-{uuid.uuid4().hex[:6].upper()}",
        status=TripStatus.COMPLETED,
        origin_location="Mumbai",
        origin_lat=19.076,
        origin_lng=72.877,
        destination_location="Pune",
        destination_lat=18.520,
        destination_lng=73.856,
        planned_distance=160.0,
        actual_distance=160.0,
        revenue=20000.0,
        actual_start_time=now - timedelta(hours=10),
        actual_end_time=now - timedelta(hours=5),
    )
    t2 = Trip(
        company_id=comp.id,
        vehicle_id=veh.id,
        driver_id=drv.id,
        trip_id=f"TRP-{uuid.uuid4().hex[:6].upper()}",
        status=TripStatus.COMPLETED,
        origin_location="Mumbai Port",
        origin_lat=19.05,
        origin_lng=72.86,
        destination_location="Pune Chakan",
        destination_lat=18.55,
        destination_lng=73.84,
        planned_distance=165.0,
        actual_distance=165.0,
        revenue=22000.0,
        actual_start_time=now - timedelta(days=1, hours=6),
        actual_end_time=now - timedelta(days=1),
    )
    db_session.add_all([t1, t2])
    await db_session.flush()

    db_session.add_all([
        Expense(
            company_id=comp.id,
            trip_id=t1.id,
            vehicle_id=veh.id,
            business_id=f"EXP-{uuid.uuid4().hex[:8]}",
            origin_id=f"orig-{uuid.uuid4().hex[:8]}",
            category=ExpenseCategory.FUEL,
            amount=10000.0,
            approved_amount=10000.0,
            status=ExpenseStatus.APPROVED,
            expense_date=now,
        ),
        Expense(
            company_id=comp.id,
            trip_id=t1.id,
            vehicle_id=veh.id,
            business_id=f"EXP-{uuid.uuid4().hex[:8]}",
            origin_id=f"orig-{uuid.uuid4().hex[:8]}",
            category=ExpenseCategory.DETENTION,
            amount=1500.0,
            approved_amount=1500.0,
            status=ExpenseStatus.APPROVED,
            expense_date=now,
        ),
        Expense(
            company_id=comp.id,
            trip_id=t2.id,
            vehicle_id=veh.id,
            business_id=f"EXP-{uuid.uuid4().hex[:8]}",
            origin_id=f"orig-{uuid.uuid4().hex[:8]}",
            category=ExpenseCategory.FUEL,
            amount=11000.0,
            approved_amount=11000.0,
            status=ExpenseStatus.APPROVED,
            expense_date=now,
        ),
    ])
    await db_session.commit()

    bench = await get_corridor_benchmark(
        origin_lat=19.08, origin_lng=72.88, destination_lat=18.53, destination_lng=73.85,
        radius_km=25.0, db=db_session, current_user=user,
    )
    assert bench["sample_trips"] == 2
    assert bench["detention_rate_pct"] == 50.0
    assert bench["avg_margin_pct"] is not None and bench["avg_margin_pct"] > 0
    assert bench["top_vehicles"][0]["registration_number"] == veh.registration_number
    assert bench["top_drivers"][0]["driver_id"] == drv.id

    intel = await TripIntelligenceService(SessionUnitOfWork(db_session)).compute_intelligence(t1)
    assert "tyre_lifecycle" in intel.data_sources_used
    tyre_contrib = next((c for c in intel.profit_loss_contributors if "Tyre Wear" in c.title), None)
    assert tyre_contrib is not None
    # 2 tyres * 40000 / 80000 = 1.0 INR/km * 160km = 160.0 INR
    assert tyre_contrib.impact_amount == pytest.approx(160.0, abs=1.0)


@pytest.mark.asyncio
async def test_trip_settlement_summary_and_wallet_advances(db_session):
    now = datetime.now(timezone.utc)
    comp = Company(company_name=f"Set-{uuid.uuid4().hex[:6]}", owner_name="Owner", mobile_number=f"m_{uuid.uuid4().hex[:8]}")
    db_session.add(comp)
    await db_session.flush()

    user = User(
        company_id=comp.id,
        full_name="Accountant",
        mobile_number=f"95{uuid.uuid4().hex[:8]}",
        password_hash="h",
        role=UserRole.COMPANY_ADMIN,
        is_active=True,
    )
    drv = Driver(company_id=comp.id, name="Manoj", phone_number=f"96{uuid.uuid4().hex[:8]}", status=DriverStatus.ACTIVE)
    db_session.add_all([user, drv])
    await db_session.flush()

    trip = Trip(
        company_id=comp.id,
        driver_id=drv.id,
        trip_id=f"TRP-{uuid.uuid4().hex[:6].upper()}",
        status=TripStatus.COMPLETED,
        revenue=35000.0,
    )
    db_session.add(trip)
    await db_session.flush()

    db_session.add_all([
        Expense(
            company_id=comp.id, trip_id=trip.id, driver_id=drv.id,
            business_id=f"EXP-{uuid.uuid4().hex[:8]}", origin_id=f"orig-{uuid.uuid4().hex[:8]}", category=ExpenseCategory.TOLL,
            amount=4000.0, approved_amount=3800.0, status=ExpenseStatus.APPROVED, expense_date=now,
        ),
        Expense(
            company_id=comp.id, trip_id=trip.id, driver_id=drv.id,
            business_id=f"EXP-{uuid.uuid4().hex[:8]}", origin_id=f"orig-{uuid.uuid4().hex[:8]}", category=ExpenseCategory.FOOD_ALLOWANCE,
            amount=700.0, status=ExpenseStatus.PENDING, expense_date=now,
        ),
        DriverAdvance(
            company_id=comp.id, driver_id=drv.id, trip_id=trip.id,
            amount=2000.0, disbursed_amount=2000.0, remaining_balance=2000.0,
            purpose=AdvancePurpose.TRIP_EXPENSES, payment_method=PaymentMethod.CASH,
            status=AdvanceStatus.DISBURSED, issued_by="Ops",
        ),
        WalletTransaction(
            company_id=comp.id, driver_id=drv.id, transaction_type=TransactionType.ADVANCE,
            amount=500.0, status=TransactionStatus.COMPLETED, reference_id=trip.trip_id,
            description="Gate cash",
        ),
        PaymentTransaction(
            company_id=comp.id, trip_id=trip.id, transaction_type=PaymentTransactionType.CUSTOMER_RECEIPT,
            recipient_type=RecipientType.OTHER, recipient_name="Consignee Co",
            gross_amount=15000.0, net_amount=15000.0, status=PaymentLifecycleStatus.COMPLETED,
            initiated_by="Accounts",
        ),
        ProofOfDelivery(company_id=comp.id, trip_id=trip.id, driver_id=drv.id, remarks="Clean POD"),
    ])
    await db_session.commit()

    summary = await get_trip_settlement_summary(trip.id, db=db_session, current_user=user)
    assert summary["pod_submitted"] is True
    assert summary["approved_expenses_total"] == 3800.0
    assert summary["pending_expenses_total"] == 700.0
    assert summary["advance_disbursed_total"] == 2500.0
    assert summary["net_driver_payable"] == 1300.0
    assert summary["customer_received_total"] == 15000.0
    assert summary["customer_receivable_balance"] == 20000.0
