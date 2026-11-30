"""
FleetGuard — Operations Engine Backend Tests
Validates real database aggregation, multi-tenancy isolation,
financial calculations, trip tracking, maintenance, and alerts.
"""

import pytest
from datetime import datetime, timedelta, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi.testclient import TestClient

from main import app
from database import get_db
from models.user import User, UserRole
from models.company import Company
from models.vehicle_domain import Vehicle, VehicleStatus
from models.driver_domain import Driver, DriverStatus
from models.trip_domain import Trip, TripStatus
from models.expense_domain import Expense, ExpenseCategory, ExpenseStatus
from models.fuel_domain import FuelTransaction
from models.fuel_log import FuelLog
from models.maintenance_domain import MaintenanceRecord, MaintenanceStatus
from models.ticket import Ticket, TicketStatus, RiskLevel
from services.operations_engine_service import OperationsEngineService
from services.auth_service import get_current_user


@pytest.mark.asyncio
async def test_operations_engine_empty_company(db_session: AsyncSession):
    """Verify that an empty company returns clean zeroed metrics without crashing."""
    empty_company_id = 99999
    data = await OperationsEngineService.get_operations_engine_data(db_session, empty_company_id)

    assert data.fleet.total_vehicles == 0
    assert data.fleet.active_vehicles == 0
    assert data.fleet.utilization_percentage == 0.0
    assert data.trips.total == 0
    assert data.financials.revenue == 0.0
    assert data.financials.expenses == 0.0
    assert data.financials.net_profit == 0.0
    assert len(data.alerts) == 0
    assert len(data.insights) >= 5  # Baseline readiness insight cards generated


@pytest.mark.asyncio
async def test_operations_engine_aggregation_and_tenant_isolation(db_session: AsyncSession):
    """
    Test real aggregation across vehicles, trips, drivers, expenses,
    fuel logs, and maintenance, ensuring STRICT company-level isolation.
    """
    now = datetime.now(timezone.utc)

    # 1. Create Company A and Company B
    company_a = Company(id=801, company_name="Alpha Logistics", owner_name="Owner A", mobile_number="+919888888001")
    company_b = Company(id=802, company_name="Beta Transport", owner_name="Owner B", mobile_number="+919888888002")
    db_session.add_all([company_a, company_b])
    await db_session.flush()

    # 2. Company A: 3 Vehicles (2 active, 1 maintenance)
    v1 = Vehicle(registration_number="MH12AA1001", company_id=801, status=VehicleStatus.ACTIVE, tank_capacity=400.0)
    v2 = Vehicle(registration_number="MH12AA1002", company_id=801, status=VehicleStatus.ACTIVE, tank_capacity=350.0)
    v3 = Vehicle(registration_number="MH12AA1003", company_id=801, status=VehicleStatus.MAINTENANCE, tank_capacity=400.0)

    # Company B: 1 Vehicle
    v_b = Vehicle(registration_number="KA01BB2001", company_id=802, status=VehicleStatus.ACTIVE, tank_capacity=300.0)
    db_session.add_all([v1, v2, v3, v_b])
    await db_session.flush()

    # 3. Company A: 2 Drivers (2 active)
    d1 = Driver(name="Ramesh Kumar", phone_number="+919876540001", company_id=801, status=DriverStatus.ACTIVE)
    d2 = Driver(name="Suresh Singh", phone_number="+919876540002", company_id=801, status=DriverStatus.ACTIVE)

    # Company B: 1 Driver
    d_b = Driver(name="Vijay Patil", phone_number="+919876540003", company_id=802, status=DriverStatus.ACTIVE)
    db_session.add_all([d1, d2, d_b])
    await db_session.flush()

    # 4. Company A: Trips (1 ongoing on v1, 1 completed on v2, 1 delayed on v1)
    t1 = Trip(
        trip_id="TRIP-A-01",
        company_id=801,
        vehicle_id=v1.id,
        driver_id=d1.id,
        status=TripStatus.IN_PROGRESS,
        planned_start_time=now - timedelta(hours=5),
        planned_end_time=now - timedelta(hours=1),  # Past due -> Delayed!
        revenue=50000.0
    )
    t2 = Trip(
        trip_id="TRIP-A-02",
        company_id=801,
        vehicle_id=v2.id,
        driver_id=d2.id,
        status=TripStatus.COMPLETED,
        planned_start_time=now - timedelta(days=2),
        actual_end_time=now - timedelta(days=1),
        revenue=80000.0
    )

    # Company B: Trip
    t_b = Trip(
        trip_id="TRIP-B-01",
        company_id=802,
        vehicle_id=v_b.id,
        driver_id=d_b.id,
        status=TripStatus.COMPLETED,
        revenue=120000.0
    )
    db_session.add_all([t1, t2, t_b])
    await db_session.flush()

    # 5. Company A: Expenses (Fuel: ₹25,000, Maintenance: ₹10,000, Toll: ₹5,000)
    e1 = Expense(
        business_id="EXP-A-01",
        company_id=801,
        vehicle_id=v1.id,
        category=ExpenseCategory.FUEL,
        amount=25000.0,
        status=ExpenseStatus.APPROVED,
        expense_date=now - timedelta(days=1),
        origin_id="ORIGIN-EXP-A-01"
    )
    e2 = Expense(
        business_id="EXP-A-02",
        company_id=801,
        vehicle_id=v3.id,
        category=ExpenseCategory.MAINTENANCE,
        amount=10000.0,
        status=ExpenseStatus.APPROVED,
        expense_date=now - timedelta(days=2),
        origin_id="ORIGIN-EXP-A-02"
    )
    e3 = Expense(
        business_id="EXP-A-03",
        company_id=801,
        category=ExpenseCategory.TOLL,
        amount=5000.0,
        status=ExpenseStatus.APPROVED,
        expense_date=now - timedelta(hours=12),
        origin_id="ORIGIN-EXP-A-03"
    )

    # Company B: Expense ₹60,000
    e_b = Expense(
        business_id="EXP-B-01",
        company_id=802,
        category=ExpenseCategory.FUEL,
        amount=60000.0,
        status=ExpenseStatus.APPROVED,
        expense_date=now - timedelta(days=1),
        origin_id="ORIGIN-EXP-B-01"
    )
    db_session.add_all([e1, e2, e3, e_b])
    await db_session.flush()

    # 6. Company A: Maintenance (1 overdue)
    m1 = MaintenanceRecord(
        business_id="MAINT-A-01",
        company_id=801,
        vehicle_id=v3.id,
        status=MaintenanceStatus.SCHEDULED,
        scheduled_date=now - timedelta(days=2),  # Past due -> Overdue!
        cost=10000.0
    )
    db_session.add(m1)
    await db_session.flush()

    # 7. Run Operations Engine for Company A
    data_a = await OperationsEngineService.get_operations_engine_data(db_session, 801)

    # Verify Fleet Metrics
    assert data_a.fleet.total_vehicles == 3
    assert data_a.fleet.active_vehicles == 2
    assert data_a.fleet.vehicles_on_trip == 1
    assert data_a.fleet.idle_vehicles == 1
    assert data_a.fleet.utilization_percentage == pytest.approx(33.3, rel=1e-1)

    # Verify Trip Metrics
    assert data_a.trips.total == 2
    assert data_a.trips.ongoing == 1
    assert data_a.trips.completed == 1
    assert data_a.trips.delayed == 1
    assert data_a.trips.completion_rate == 50.0

    # Verify Driver Metrics
    assert data_a.drivers.total == 2
    assert data_a.drivers.active == 2
    assert data_a.drivers.assigned == 1
    assert data_a.drivers.unassigned == 1

    # Verify Financial Metrics (Revenue: 50,000 + 80,000 = 130,000; Exp: 25k + 10k + 5k = 40k)
    assert data_a.financials.revenue == 130000.0
    assert data_a.financials.expenses == 40000.0
    assert data_a.financials.fuel_expenses == 25000.0
    assert data_a.financials.maintenance_expenses == 10000.0
    assert data_a.financials.net_profit == 90000.0
    assert data_a.financials.profit_margin == pytest.approx(69.2, rel=1e-1)

    # Verify Maintenance
    assert data_a.maintenance.pending == 1
    assert data_a.maintenance.overdue == 1

    # Verify Operational Alerts
    alert_ids = [a.id for a in data_a.alerts]
    assert "alert_delayed_trips" in alert_ids
    assert "alert_overdue_maint" in alert_ids

    # Verify Company B Isolation (Data MUST NOT leak to Company B)
    data_b = await OperationsEngineService.get_operations_engine_data(db_session, 802)
    assert data_b.fleet.total_vehicles == 1
    assert data_b.trips.total == 1
    assert data_b.trips.ongoing == 0
    assert data_b.financials.revenue == 120000.0
    assert data_b.financials.expenses == 60000.0
    assert data_b.financials.net_profit == 60000.0
    assert data_b.maintenance.pending == 0
    assert data_b.maintenance.overdue == 0
