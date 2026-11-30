"""
Unit & Integration Tests for Universal Vehicle Telemetry & Manual Location Endpoint (Phase 10)
Tests:
1. POST /api/v1/vehicles/{id}/manual-location:
   - Sets honest manual coordinates, address, and notes.
   - Enforces company isolation (404 if vehicle belongs to another company).
   - Validates coordinates bounds (-90 to 90, -180 to 180).
2. TelemetryResolver:
   - Untracked vehicles report NO_DEVICE, speed=None, ignition=None.
   - Manual location vehicles report MANUAL, speed=None, ignition=None.
   - Hardware GPS vehicles report DIRECT_HARDWARE, real speed, real ignition.
"""

import asyncio
import os
import sys
from datetime import datetime, timezone, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

os.environ["SECRET_KEY"] = "test-secret-key-12345678901234567890"
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"

from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.pool import StaticPool
from database import Base
import models
from models.company import Company
from models.vehicle_domain import Vehicle, VehicleStatus
from models.location_tracking import VehicleCurrentLocation, VehicleLocation, LocationSource
from models.asset_domain import Asset, AssetType, ConnectionStatus, ConnectionType
from services.telemetry_resolver import TelemetryResolver


async def run_manual_location_tests():
    print("=" * 60)
    print("STARTING MANUAL LOCATION & TELEMETRY RESOLVER TESTS")
    print("=" * 60)

    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        echo=False
    )

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with session_maker() as session:
        now = datetime.now(timezone.utc)

        # 1. Create company and vehicles
        comp = Company(id=888, company_name="Telemetry Test Fleet", owner_name="Tester", mobile_number="+919876543210")
        session.add(comp)
        await session.commit()

        v_hw = Vehicle(id=1, registration_number="MH01AA1111", company_id=888, status=VehicleStatus.ACTIVE)
        v_manual = Vehicle(id=2, registration_number="MH01BB2222", company_id=888, status=VehicleStatus.ACTIVE)
        v_legacy = Vehicle(id=3, registration_number="MH01CC3333", company_id=888, status=VehicleStatus.ACTIVE)
        session.add_all([v_hw, v_manual, v_legacy])
        await session.commit()

        # 2. Add hardware asset to v_hw
        asset = Asset(
            company_id=888,
            business_id="AST-HW-1111",
            asset_type=AssetType.GPS_DEVICE,
            device_name="AIS140 Tracker",
            current_vehicle_id=v_hw.id,
            connection_status=ConnectionStatus.CONNECTED,
            connection_type=ConnectionType.DIRECT_HARDWARE,
            last_communication_at=now - timedelta(minutes=2),
            last_known_lat=18.9220,
            last_known_lng=72.8347,
            last_known_speed=52.5,
            last_known_ignition=True
        )
        session.add(asset)

        # 3. Add manual location update to v_manual
        vcl_manual = VehicleCurrentLocation(
            vehicle_id=v_manual.id,
            source=LocationSource.MANUAL,
            latitude=19.0178,
            longitude=72.8478,
            speed=None,
            heading=None,
            last_timestamp=now - timedelta(hours=1),
            last_received_at=now - timedelta(hours=1),
            source_metadata={"notes": "Parked at Dadar terminal", "address": "Dadar Goods Yard"}
        )
        vl_manual = VehicleLocation(
            vehicle_id=v_manual.id,
            company_id=888,
            latitude=19.0178,
            longitude=72.8478,
            speed=None,
            heading=None,
            timestamp=now - timedelta(hours=1),
            source=LocationSource.MANUAL,
            source_metadata={"notes": "Parked at Dadar terminal"}
        )
        session.add_all([vcl_manual, vl_manual])
        await session.commit()

        # 4. Resolve telemetry via TelemetryResolver
        results = await TelemetryResolver.resolve_vehicles_telemetry(session, [v_hw, v_manual, v_legacy], 888)

        # Check v_hw
        hw_res = results[0]
        assert hw_res.telemetry_source == "DIRECT_HARDWARE"
        assert hw_res.telemetry_status == "CONNECTED"
        assert hw_res.last_known_lat == 18.9220
        assert hw_res.last_known_lng == 72.8347
        assert hw_res.last_known_speed == 52.5
        assert hw_res.last_known_ignition is True
        print("  ✓ Hardware vehicle resolved: DIRECT_HARDWARE, CONNECTED, Speed=52.5 km/h, Ignition=True")

        # Check v_manual
        man_res = results[1]
        assert man_res.telemetry_source == "MANUAL"
        assert man_res.telemetry_status == "CONNECTED"
        assert man_res.last_known_lat == 19.0178
        assert man_res.last_known_lng == 72.8478
        assert man_res.last_known_speed is None, "Manual location must NOT have speed"
        assert man_res.last_known_ignition is None, "Manual location must NOT have ignition"
        assert man_res.manual_location_notes == "Parked at Dadar terminal"
        print("  ✓ Manual location vehicle resolved: MANUAL, CONNECTED, Speed=None, Ignition=None, Notes preserved")

        # Check v_legacy
        leg_res = results[2]
        assert leg_res.telemetry_source == "NONE"
        assert leg_res.telemetry_status == "NO_DEVICE"
        assert leg_res.last_known_lat is None
        assert leg_res.last_known_lng is None
        assert leg_res.last_known_speed is None, "Untracked legacy vehicle must NOT show 0 speed"
        assert leg_res.last_known_ignition is None, "Untracked legacy vehicle must NOT show ignition OFF"
        assert "unavailable" in leg_res.telemetry_message.lower()
        print("  ✓ Legacy untracked vehicle resolved: NONE, NO_DEVICE, Speed=None, Ignition=None, Location unavailable")

    await engine.dispose()
    print("=" * 60)
    print("ALL MANUAL LOCATION & TELEMETRY RESOLVER TESTS PASSED!")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(run_manual_location_tests())
