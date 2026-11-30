"""
Direct Async Runner for Operations Engine Backend Tests.
Tests:
1. Empty company database (zeroed metrics, baseline readiness cards).
2. Multi-tenant company aggregation (vehicles, ongoing trips, delayed trips, completed trips, revenue, expenses, maintenance, alerts).
3. Cross-company tenant isolation (verifying Company A metrics DO NOT leak to Company B).
"""

import asyncio
import os
import sys

# Ensure backend directory is in path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ["SECRET_KEY"] = "test-secret-key-12345678901234567890"
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"

from datetime import datetime, timedelta, timezone
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.pool import StaticPool
from database import Base
import models
from models.company import Company
from models.vehicle_domain import Vehicle, VehicleStatus
from models.driver_domain import Driver, DriverStatus
from models.trip_domain import Trip, TripStatus
from models.expense_domain import Expense, ExpenseCategory, ExpenseStatus
from models.fuel_domain import FuelTransaction
from models.maintenance_domain import MaintenanceRecord, MaintenanceStatus
from models.ticket import Ticket, TicketStatus
from models.asset_domain import Asset, AssetType, ConnectionStatus, ConnectionType
from models.location_tracking import VehicleCurrentLocation, LocationSource
from services.operations_engine_service import OperationsEngineService
from services.telemetry_resolver import TelemetryResolver


async def run_all_tests():
    print("=" * 60)
    print("STARTING OPERATIONS ENGINE BACKEND TEST SUITE")
    print("=" * 60)

    # Use StaticPool with in-memory SQLite so all connections share the same memory DB
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        echo=False
    )

    async with engine.begin() as conn:
        print("[SETUP] Creating in-memory SQLite tables...")
        await conn.run_sync(Base.metadata.create_all)
        print("[SETUP] Tables created successfully.")

    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    # -------------------------------------------------------------
    # TEST 1: Empty Company Verification
    # -------------------------------------------------------------
    print("\n[TEST 1] Testing Operations Engine on Empty Company...")
    async with session_maker() as session:
        empty_company_id = 99999
        data = await OperationsEngineService.get_operations_engine_data(session, empty_company_id)

        assert data.fleet.total_vehicles == 0, f"Expected 0 vehicles, got {data.fleet.total_vehicles}"
        assert data.fleet.active_vehicles == 0
        assert data.fleet.utilization_percentage == 0.0
        assert data.trips.total == 0
        assert data.trips.ongoing == 0
        assert data.financials.revenue == 0.0
        assert data.financials.expenses == 0.0
        assert data.financials.net_profit == 0.0
        assert len(data.alerts) == 0, f"Expected 0 alerts, got {len(data.alerts)}"
        assert len(data.insights) >= 5, f"Expected >= 5 baseline insight cards, got {len(data.insights)}"
        print("  ✓ Empty company returned clean zeroed metrics without crashing.")
        print(f"  ✓ Baseline cards generated: {[c.title for c in data.insights]}")

    # -------------------------------------------------------------
    # TEST 2: Multi-Tenant Operational Aggregation & Isolation
    # -------------------------------------------------------------
    print("\n[TEST 2] Testing Multi-Tenant Aggregation & Cross-Company Isolation...")
    async with session_maker() as session:
        now = datetime.now(timezone.utc)

        # 1. Create Companies
        comp_a = Company(id=701, company_name="Alpha Fleet Co", owner_name="Alpha Owner", mobile_number="+919999999001")
        comp_b = Company(id=702, company_name="Beta Transport Co", owner_name="Beta Owner", mobile_number="+919999999002")
        session.add_all([comp_a, comp_b])
        await session.commit()

        # 2. Company A Vehicles: 3 total (2 active, 1 maintenance)
        v1 = Vehicle(registration_number="DL01AA1001", company_id=701, status=VehicleStatus.ACTIVE)
        v2 = Vehicle(registration_number="DL01AA1002", company_id=701, status=VehicleStatus.ACTIVE)
        v3 = Vehicle(registration_number="DL01AA1003", company_id=701, status=VehicleStatus.MAINTENANCE)

        # Company B Vehicle: 1 active
        v_b = Vehicle(registration_number="KA05BB2001", company_id=702, status=VehicleStatus.ACTIVE)
        session.add_all([v1, v2, v3, v_b])
        await session.commit()

        # 3. Company A Drivers: 2 active
        d1 = Driver(name="Amit Sharma", phone_number="+919111111111", company_id=701, status=DriverStatus.ACTIVE)
        d2 = Driver(name="Sunil Verma", phone_number="+919222222222", company_id=701, status=DriverStatus.ACTIVE)

        # Company B Driver: 1 active
        d_b = Driver(name="Kiran Rao", phone_number="+919333333333", company_id=702, status=DriverStatus.ACTIVE)
        session.add_all([d1, d2, d_b])
        await session.commit()

        # 4. Company A Trips:
        # Trip 1: Ongoing on v1 with d1 (Delayed: planned_end_time in the past)
        t1 = Trip(
            trip_id="TRIP-ALPHA-01",
            company_id=701,
            vehicle_id=v1.id,
            driver_id=d1.id,
            status=TripStatus.IN_PROGRESS,
            planned_start_time=now - timedelta(hours=6),
            planned_end_time=now - timedelta(hours=1),
            revenue=60000.0
        )
        # Trip 2: Completed on v2 with d2
        t2 = Trip(
            trip_id="TRIP-ALPHA-02",
            company_id=701,
            vehicle_id=v2.id,
            driver_id=d2.id,
            status=TripStatus.COMPLETED,
            planned_start_time=now - timedelta(days=2),
            actual_end_time=now - timedelta(days=1),
            revenue=90000.0
        )
        # Company B Trip:
        t_b = Trip(
            trip_id="TRIP-BETA-01",
            company_id=702,
            vehicle_id=v_b.id,
            driver_id=d_b.id,
            status=TripStatus.COMPLETED,
            revenue=140000.0
        )
        session.add_all([t1, t2, t_b])
        await session.commit()

        # 5. Company A Expenses:
        # Fuel: 30,000, Maintenance: 15,000, Toll: 5,000
        e1 = Expense(
            business_id="EXP-A-01",
            company_id=701,
            vehicle_id=v1.id,
            category=ExpenseCategory.FUEL,
            amount=30000.0,
            status=ExpenseStatus.APPROVED,
            expense_date=now - timedelta(days=1),
            origin_id="ORIGIN-EXP-A-01"
        )
        e2 = Expense(
            business_id="EXP-A-02",
            company_id=701,
            vehicle_id=v3.id,
            category=ExpenseCategory.MAINTENANCE,
            amount=15000.0,
            status=ExpenseStatus.APPROVED,
            expense_date=now - timedelta(days=2),
            origin_id="ORIGIN-EXP-A-02"
        )
        e3 = Expense(
            business_id="EXP-A-03",
            company_id=701,
            category=ExpenseCategory.TOLL,
            amount=5000.0,
            status=ExpenseStatus.APPROVED,
            expense_date=now - timedelta(hours=10),
            origin_id="ORIGIN-EXP-A-03"
        )
        # Company B Expense:
        e_b = Expense(
            business_id="EXP-B-01",
            company_id=702,
            category=ExpenseCategory.FUEL,
            amount=50000.0,
            status=ExpenseStatus.APPROVED,
            expense_date=now - timedelta(days=1),
            origin_id="ORIGIN-EXP-B-01"
        )
        session.add_all([e1, e2, e3, e_b])
        await session.commit()

        # 6. Company A Maintenance:
        m1 = MaintenanceRecord(
            business_id="MAINT-A-01",
            company_id=701,
            vehicle_id=v3.id,
            status=MaintenanceStatus.SCHEDULED,
            scheduled_date=now - timedelta(days=1),  # Overdue!
            cost=15000.0
        )
        session.add(m1)
        await session.commit()

        # 7. Fuel Transactions (Testing Anti-Double Counting):
        # Linked fuel transaction (expense_id = e1.id) -> 30,000 (already in e1)
        ft_linked = FuelTransaction(
            company_id=701,
            vehicle_id=v1.id,
            expense_id=e1.id,
            transaction_type=models.fuel_domain.FuelTransactionType.FILL,
            amount_liters=300.0,
            total_cost=30000.0,
            timestamp=now - timedelta(days=1)
        )
        # Unlinked fuel transaction (expense_id = None) -> 5,000 (new unrecorded fuel cost)
        ft_unlinked = FuelTransaction(
            company_id=701,
            vehicle_id=v2.id,
            expense_id=None,
            transaction_type=models.fuel_domain.FuelTransactionType.FILL,
            amount_liters=50.0,
            total_cost=5000.0,
            timestamp=now - timedelta(hours=5)
        )
        session.add_all([ft_linked, ft_unlinked])
        await session.commit()

        # 8. Hardware Asset & Manual Telemetry Tracking:
        # Asset 1 assigned to v1: Hardware GPS, connected and fresh
        hw_asset = Asset(
            company_id=701,
            business_id="AST-GPS-01",
            asset_type=AssetType.GPS_DEVICE,
            device_name="Teltonika FMB920",
            current_vehicle_id=v1.id,
            connection_status=ConnectionStatus.CONNECTED,
            connection_type=ConnectionType.DIRECT_HARDWARE,
            last_communication_at=now - timedelta(minutes=3),
            last_known_lat=19.0760,
            last_known_lng=72.8777,
            last_known_speed=45.0,
            last_known_ignition=True
        )
        session.add(hw_asset)

        # Vehicle 2: Manual Location Report (no hardware)
        vcl_manual = VehicleCurrentLocation(
            vehicle_id=v2.id,
            source=LocationSource.MANUAL,
            latitude=28.7041,
            longitude=77.1025,
            speed=None,
            heading=None,
            last_timestamp=now - timedelta(hours=2),
            last_received_at=now - timedelta(hours=2),
            source_metadata={"notes": "Parked at Delhi yard"}
        )
        session.add(vcl_manual)

        # Vehicle 3: Legacy Untracked Vehicle (NO device, NO location)
        await session.commit()

        # -------------------------------------------------------------
        # Verify Company A Aggregation
        # -------------------------------------------------------------
        data_a = await OperationsEngineService.get_operations_engine_data(session, 701)

        print("  -> Company A Fleet:", data_a.fleet)
        assert data_a.fleet.total_vehicles == 3
        assert data_a.fleet.active_vehicles == 2
        assert data_a.fleet.vehicles_on_trip == 1
        assert data_a.fleet.idle_vehicles == 1
        assert round(data_a.fleet.utilization_percentage, 1) == 33.3
        print("  ✓ Fleet metrics validated (3 vehicles, 2 active, 1 on trip, 33.3% utilization)")

        print("  -> Company A Trips:", data_a.trips)
        assert data_a.trips.total == 2
        assert data_a.trips.ongoing == 1
        assert data_a.trips.completed == 1
        assert data_a.trips.delayed == 1
        assert data_a.trips.completion_rate == 50.0
        print("  ✓ Trip metrics validated (2 total, 1 ongoing, 1 completed, 1 delayed)")

        print("  -> Company A Drivers:", data_a.drivers)
        assert data_a.drivers.total == 2
        assert data_a.drivers.active == 2
        assert data_a.drivers.assigned == 1
        assert data_a.drivers.unassigned == 1
        print("  ✓ Driver metrics validated (2 active, 1 assigned, 1 unassigned)")

        print("  -> Company A Financials:", data_a.financials)
        # Revenue = 60k + 90k = 150,000
        # Expenses: e1(30k) + e2(15k) + e3(5k) + unlinked fuel(5k) = 55,000 (ft_linked is NOT duplicated!)
        assert data_a.financials.revenue == 150000.0
        assert data_a.financials.expenses == 55000.0, f"Expected 55k without double counting, got {data_a.financials.expenses}"
        assert data_a.financials.fuel_expenses == 35000.0, f"Expected 35k fuel expense, got {data_a.financials.fuel_expenses}"
        assert data_a.financials.maintenance_expenses == 15000.0
        assert data_a.financials.net_profit == 95000.0, f"Expected 95k net profit, got {data_a.financials.net_profit}"
        assert round(data_a.financials.profit_margin, 1) == 63.3
        print("  ✓ Financial anti-double-counting validated: ft_linked (₹30k) ignored, unlinked (₹5k) incorporated cleanly.")

        print("  -> Company A Telemetry Coverage:", data_a.telemetry)
        assert data_a.telemetry.total_vehicles == 3
        assert data_a.telemetry.gps_connected == 1, f"Expected 1 GPS connected, got {data_a.telemetry.gps_connected}"
        assert data_a.telemetry.manual_tracked == 1, f"Expected 1 manual tracked, got {data_a.telemetry.manual_tracked}"
        assert data_a.telemetry.untracked == 1, f"Expected 1 untracked legacy truck, got {data_a.telemetry.untracked}"
        assert round(data_a.telemetry.coverage_percentage, 1) == 66.7
        print("  ✓ Universal Telemetry Coverage validated: 1 GPS, 1 Manual, 1 Legacy untracked (66.7% coverage)")

        # Verify TelemetryResolver for honest telemetry
        resolved_v = await TelemetryResolver.resolve_vehicles_telemetry(session, [v1, v2, v3], 701)
        assert resolved_v[0].telemetry_source == "DIRECT_HARDWARE"
        assert resolved_v[0].telemetry_status == "CONNECTED"
        assert resolved_v[0].last_known_speed == 45.0
        assert resolved_v[0].last_known_ignition is True

        assert resolved_v[1].telemetry_source == "MANUAL"
        assert resolved_v[1].telemetry_status == "CONNECTED"
        assert resolved_v[1].last_known_speed is None  # NOT 0!
        assert resolved_v[1].last_known_ignition is None  # NOT False!
        assert resolved_v[1].manual_location_notes == "Parked at Delhi yard"

        assert resolved_v[2].telemetry_source == "NONE"
        assert resolved_v[2].telemetry_status == "NO_DEVICE"
        assert resolved_v[2].last_known_speed is None  # NOT 0!
        assert resolved_v[2].last_known_ignition is None  # NOT False!
        assert resolved_v[2].last_known_lat is None
        print("  ✓ Honest Telemetry Resolution validated: Untracked truck has speed=None, ignition=None, NO_DEVICE.")

        print("  -> Company A Maintenance:", data_a.maintenance)
        assert data_a.maintenance.pending == 1
        assert data_a.maintenance.overdue == 1
        print("  ✓ Maintenance metrics validated (1 pending, 1 overdue)")

        print("  -> Company A Alerts:", [a.title for a in data_a.alerts])
        alert_ids = [a.id for a in data_a.alerts]
        assert "alert_delayed_trips" in alert_ids, "Expected delayed trips alert"
        assert "alert_overdue_maint" in alert_ids, "Expected overdue maintenance alert"
        print("  ✓ Operational alerts validated (Delayed trips alert & Overdue maintenance alert triggered)")

        # -------------------------------------------------------------
        # Verify Company B Isolation (NO LEAKAGE from Company A)
        # -------------------------------------------------------------
        data_b = await OperationsEngineService.get_operations_engine_data(session, 702)

        print("\n  -> Company B Multi-Tenant Isolation Check:")
        print("  Company B Fleet:", data_b.fleet)
        assert data_b.fleet.total_vehicles == 1, f"Company B should have 1 vehicle, got {data_b.fleet.total_vehicles}"
        assert data_b.trips.total == 1, f"Company B should have 1 trip, got {data_b.trips.total}"
        assert data_b.trips.ongoing == 0
        assert data_b.trips.delayed == 0, "Company A's delayed trip must not leak to Company B"
        assert data_b.financials.revenue == 140000.0, f"Company B revenue should be 140k, got {data_b.financials.revenue}"
        assert data_b.financials.expenses == 50000.0, f"Company B expense should be 50k, got {data_b.financials.expenses}"
        assert data_b.financials.net_profit == 90000.0
        assert data_b.maintenance.pending == 0, "Company A's overdue maintenance must not leak to Company B"
        # Verify Company B does NOT have any Company A operational alerts (delayed trips, overdue maintenance)
        b_alert_ids = [a.id for a in data_b.alerts]
        assert "alert_delayed_trips" not in b_alert_ids, "Company A delayed trip alert leaked to Company B"
        assert "alert_overdue_maint" not in b_alert_ids, "Company A overdue maintenance alert leaked to Company B"
        print("  ✓ Strict multi-tenancy confirmed: ZERO data leakage between Company A and Company B.")

    await engine.dispose()
    print("\n" + "=" * 60)
    print("ALL OPERATIONS ENGINE BACKEND TESTS PASSED!")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(run_all_tests())
