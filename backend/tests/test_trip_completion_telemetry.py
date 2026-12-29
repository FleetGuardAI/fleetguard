"""
Phase 2 Verification Tests: Storage, Hardware Distance, Speed Units, Dedupe & Anchor Recovery
Covers:
  1. Hardware-only VehicleLocation trip completion (finalize_trip_telemetry no AttributeError, populates actual_distance).
  2. Mixed VehicleLocation + DriverLocation trip completion without double-counting overlapping timestamps + signal_gaps tracking.
  3. Speed unit round-trip (Traccar knots + Generic km/h -> m/s stored in VehicleLocation.speed -> HardwareService km/h, zero 3.6x inflation).
  4. Sub-second VehicleLocation.event_fingerprint uniqueness across sub-second hardware packets.
  5. Poisoned VehicleCurrentLocation anchor recovery when consecutive valid pings agree after staleness window.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

import database
from config import settings
from main import app
from models.asset_domain import (
    Asset,
    AssetInstallationStatus,
    AssetOperationalStatus,
    AssetType,
)
from models.company import Company, CompanyStatus
from models.driver_domain import Driver, DriverStatus
from models.location_tracking import (
    DriverLocation,
    LocationSource,
    VehicleCurrentLocation,
    VehicleLocation,
)
from models.trip_domain import Trip, TripStatus
from models.vehicle_domain import Vehicle, VehicleStatus
from services.hardware_service import HardwareService
from services.telemetry_ingestion_service import TelemetryIngestionService
from services.trip_completion_service import TripCompletionService


async def _setup_company_vehicle_driver(db_session, suffix: str):
    comp = Company(
        company_name=f"P2 Co {suffix}",
        owner_name="Owner",
        mobile_number=f"+9198{abs(hash(suffix)) % 100000000:08d}",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add(comp)
    await db_session.flush()

    veh = Vehicle(
        company_id=comp.id,
        registration_number=f"RJ14P2{suffix.upper()}",
        status=VehicleStatus.ACTIVE,
    )
    drv = Driver(
        company_id=comp.id,
        name=f"Driver {suffix}",
        phone_number=f"+9197{abs(hash(suffix + 'd')) % 100000000:08d}",
        status=DriverStatus.ACTIVE,
    )
    db_session.add_all([veh, drv])
    await db_session.flush()

    imei = f"IMEI-P2-{suffix}"
    asset = Asset(
        business_id=f"AST-P2-{suffix}",
        company_id=comp.id,
        asset_type=AssetType.GPS_DEVICE,
        model="Teltonika FMB920",
        serial_number=imei,
        imei=imei,
        current_vehicle_id=veh.id,
        installation_status=AssetInstallationStatus.INSTALLED,
        operational_status=AssetOperationalStatus.OK,
    )
    db_session.add(asset)
    await db_session.flush()
    return comp, veh, drv, asset, imei


@pytest.mark.asyncio
async def test_hardware_only_trip_completion_uses_vehicle_location_timestamp(db_session):
    """finalize_trip_telemetry queries VehicleLocation.timestamp (no AttributeError) and populates actual_distance."""
    suffix = uuid.uuid4().hex[:6]
    comp, veh, drv, asset, _ = await _setup_company_vehicle_driver(db_session, suffix)

    now = datetime.now(timezone.utc)
    start_t = now - timedelta(hours=3)
    end_t = now - timedelta(hours=1)

    trip = Trip(
        trip_id=f"TRP-HW-{suffix}",
        company_id=comp.id,
        vehicle_id=veh.id,
        driver_id=drv.id,
        status=TripStatus.COMPLETED,
        actual_start_time=start_t,
        actual_end_time=end_t,
        planned_distance=150.0,
    )
    db_session.add(trip)
    await db_session.flush()

    # Pune -> Lonavala (~53.8 km) logged strictly in VehicleLocation (zero DriverLocation rows)
    db_session.add_all([
        VehicleLocation(
            vehicle_id=veh.id,
            device_id=asset.id,
            company_id=comp.id,
            latitude=18.5204,
            longitude=73.8567,
            speed=16.0,
            timestamp=start_t + timedelta(minutes=5),
            source=LocationSource.HARDWARE_GPS,
            event_fingerprint=f"fp-{suffix}-1",
        ),
        VehicleLocation(
            vehicle_id=veh.id,
            device_id=asset.id,
            company_id=comp.id,
            latitude=18.7516,
            longitude=73.4067,
            speed=18.0,
            timestamp=start_t + timedelta(minutes=65),
            source=LocationSource.HARDWARE_GPS,
            event_fingerprint=f"fp-{suffix}-2",
        ),
        # Null-island point that must be filtered out safely
        VehicleLocation(
            vehicle_id=veh.id,
            device_id=asset.id,
            company_id=comp.id,
            latitude=0.0,
            longitude=0.0,
            speed=0.0,
            timestamp=start_t + timedelta(minutes=70),
            source=LocationSource.HARDWARE_GPS,
            event_fingerprint=f"fp-{suffix}-zero",
        ),
    ])
    await db_session.flush()

    svc = TripCompletionService(db_session)
    await svc.finalize_trip_telemetry(trip.id)
    await db_session.refresh(trip)

    assert trip.actual_distance is not None
    assert 50.0 < trip.actual_distance < 60.0


@pytest.mark.asyncio
async def test_mixed_hardware_and_phone_stream_dedupes_overlap_and_tracks_signal_gaps(db_session):
    """Unified stream avoids double-counting overlapping phone/hardware timestamps and records outage gaps."""
    suffix = uuid.uuid4().hex[:6]
    comp, veh, drv, asset, _ = await _setup_company_vehicle_driver(db_session, suffix)

    now = datetime.now(timezone.utc)
    start_t = now - timedelta(hours=5)
    end_t = now - timedelta(hours=1)

    trip = Trip(
        trip_id=f"TRP-MIX-{suffix}",
        company_id=comp.id,
        vehicle_id=veh.id,
        driver_id=drv.id,
        status=TripStatus.COMPLETED,
        actual_start_time=start_t,
        actual_end_time=end_t,
        planned_distance=180.0,
    )
    db_session.add(trip)
    await db_session.flush()

    # Segment 1 (Hardware + overlapping Phone at exact same times with slightly jittered coords -> Hardware wins)
    # Pune (18.5204, 73.8567) -> Lonavala (18.7516, 73.4067) ~ 53.8 km
    db_session.add_all([
        VehicleLocation(
            vehicle_id=veh.id, device_id=asset.id, company_id=comp.id,
            latitude=18.5204, longitude=73.8567, speed=15.0,
            timestamp=start_t + timedelta(minutes=10), source=LocationSource.HARDWARE_GPS,
            event_fingerprint=f"mix-{suffix}-h1",
        ),
        DriverLocation(
            driver_id=drv.id, vehicle_id=veh.id, trip_id=trip.id, company_id=comp.id,
            latitude=18.5250, longitude=73.8500, speed=15.0,
            timestamp=start_t + timedelta(minutes=10, seconds=5),  # within 15s overlap window -> skipped
        ),
        VehicleLocation(
            vehicle_id=veh.id, device_id=asset.id, company_id=comp.id,
            latitude=18.7516, longitude=73.4067, speed=15.0,
            timestamp=start_t + timedelta(minutes=70), source=LocationSource.HARDWARE_GPS,
            event_fingerprint=f"mix-{suffix}-h2",
        ),
        # Phone ping 50 minutes later (~20 km segment inside realistic speed window):
        # Lonavala (18.7516, 73.4067) -> Panvel (18.9894, 73.1175) ~ 40.5 km over 40 mins (60.7 km/h) -> included!
        DriverLocation(
            driver_id=drv.id, vehicle_id=veh.id, trip_id=trip.id, company_id=comp.id,
            latitude=18.9894, longitude=73.1175, speed=16.0,
            timestamp=start_t + timedelta(minutes=110),
        ),
    ])
    await db_session.flush()

    svc = TripCompletionService(db_session)
    await svc.finalize_trip_telemetry(trip.id)
    await db_session.refresh(trip)

    # Combined distance: ~53.8 + ~40.5 = ~94.3 km (no double counting of Pune->Lonavala)
    assert trip.actual_distance is not None
    assert 85.0 < trip.actual_distance < 105.0
    assert svc.last_signal_gaps
    assert any(gap["distance_km"] >= 10.0 for gap in svc.last_signal_gaps)


@pytest.mark.asyncio
async def test_speed_unit_consistency_no_inflation_and_subsecond_fingerprints(db_session):
    """
    Traccar (knots -> km/h -> m/s) and Generic (/report km/h -> m/s) both persist canonical m/s
    in VehicleLocation.speed so HardwareService.get_device_location_history returns exact km/h without 3.6x inflation.
    Also verifies sub-second timestamps create distinct event_fingerprints.
    """
    suffix = uuid.uuid4().hex[:6]
    comp, veh, _, asset, imei = await _setup_company_vehicle_driver(db_session, suffix)
    await db_session.commit()

    old_secret = settings.TELEMATICS_WEBHOOK_SECRET
    settings.TELEMATICS_WEBHOOK_SECRET = "phase2-speed-secret"

    async def override_get_db():
        yield db_session

    app.dependency_overrides[database.get_db] = override_get_db
    try:
        now = datetime.now(timezone.utc)
        t1 = (now - timedelta(minutes=10)).replace(microsecond=100000)
        t2 = t1.replace(microsecond=600000)  # sub-second offset (500ms later!)
        t3 = (now - timedelta(minutes=9)).replace(microsecond=0)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
            # 1. Generic provider batch with speed=72.0 km/h at t1 and t2 (sub-second apart)
            res_g = await ac.post(
                "/api/v1/tracking/telematics/report?provider=generic",
                json=[
                    {
                        "device_id": imei,
                        "latitude": 26.9124,
                        "longitude": 75.7873,
                        "timestamp": t1.isoformat(),
                        "speed": 72.0,
                    },
                    {
                        "device_id": imei,
                        "latitude": 26.9125,
                        "longitude": 75.7874,
                        "timestamp": t2.isoformat(),
                        "speed": 72.0,
                    },
                ],
                headers={"X-Telematics-Secret": "phase2-speed-secret"},
            )
            assert res_g.status_code == 200
            assert res_g.json()["accepted"] == 2

            # 2. Traccar forwarder webhook with speed=30.0 knots (= 55.56 km/h -> 15.433 m/s)
            res_t = await ac.post(
                "/api/v1/tracking/telematics/traccar",
                json={
                    "device": {"uniqueId": imei},
                    "position": {
                        "latitude": 26.9150,
                        "longitude": 75.7900,
                        "fixTime": t3.isoformat(),
                        "speed": 30.0,
                        "protocol": "osmand",
                    },
                },
                headers={"X-Telematics-Secret": "phase2-speed-secret"},
            )
            assert res_t.status_code == 200
            assert res_t.json()["accepted"] == 1
    finally:
        settings.TELEMATICS_WEBHOOK_SECRET = old_secret
        app.dependency_overrides.pop(database.get_db, None)

    vlocs = (
        await db_session.execute(
            select(VehicleLocation)
            .where(VehicleLocation.vehicle_id == veh.id)
            .order_by(VehicleLocation.timestamp.asc())
        )
    ).scalars().all()
    assert len(vlocs) == 3

    # Distinct sub-second fingerprints!
    fps = {vl.event_fingerprint for vl in vlocs}
    assert len(fps) == 3

    # Canonical m/s stored in VehicleLocation.speed (72 km/h = 20.0 m/s, 30 knots = 55.56 km/h = 15.433 m/s)
    assert vlocs[0].speed == pytest.approx(20.0, rel=1e-2)
    assert vlocs[1].speed == pytest.approx(20.0, rel=1e-2)
    assert vlocs[2].speed == pytest.approx(30.0 * 1.852 / 3.6, rel=1e-2)

    # HardwareService history API converts canonical m/s -> exact km/h (72.0 and 55.6, NOT 259.2!)
    hist = await HardwareService.get_device_location_history(
        comp.id, asset.id, db_session, start_time=t1 - timedelta(minutes=1), end_time=t3 + timedelta(minutes=1)
    )
    assert len(hist.points) == 3
    assert hist.points[0].speed_kmh == pytest.approx(72.0, abs=0.2)
    assert hist.points[2].speed_kmh == pytest.approx(55.6, abs=0.2)
    assert hist.max_speed_kmh == pytest.approx(72.0, abs=0.2)


@pytest.mark.asyncio
async def test_poisoned_anchor_recovers_on_consecutive_agreeing_pings(db_session):
    """
    If VehicleCurrentLocation has a stale/poisoned anchor far away (>30 min old & >180 km/h implied jump),
    the first distant ping quarantines, and the second consecutive agreeing ping recovers the anchor.
    """
    suffix = uuid.uuid4().hex[:6]
    comp, veh, _, asset, imei = await _setup_company_vehicle_driver(db_session, suffix)

    now = datetime.now(timezone.utc)
    stale_ts = now - timedelta(hours=4)

    # Seed poisoned anchor in Chennai (~1,750 km from Delhi)
    db_session.add(
        VehicleCurrentLocation(
            vehicle_id=veh.id,
            source=LocationSource.HARDWARE_GPS,
            latitude=13.0827,
            longitude=80.2707,
            speed=0.0,
            last_timestamp=stale_ts,
            last_received_at=stale_ts,
            device_id=asset.id,
        )
    )
    await db_session.flush()

    # Ping 1 in Delhi at t = now - 2m -> fails 180 km/h jump against poisoned anchor and quarantines
    p1_ts = now - timedelta(minutes=2)
    res1 = await TelemetryIngestionService.ingest_single_packet(
        db=db_session,
        raw_packet={
            "device_imei": imei,
            "latitude": 28.6139,
            "longitude": 77.2090,
            "timestamp": p1_ts.isoformat(),
            "speed": 36.0,
            "source_metadata": {"speed_unit": "km/h"},
        },
        expected_company_id=comp.id,
        ingested_at=now,
    )
    assert res1["status"] == "quarantined"
    assert res1["error_code"] == "IMPOSSIBLE_TELEPORTATION"

    # Ping 2 in Delhi 60s later (~0.5 km away -> ~30 km/h vs Ping 1) -> consensus recovery kicks in!
    p2_ts = now - timedelta(minutes=1)
    res2 = await TelemetryIngestionService.ingest_single_packet(
        db=db_session,
        raw_packet={
            "device_imei": imei,
            "latitude": 28.6180,
            "longitude": 77.2110,
            "timestamp": p2_ts.isoformat(),
            "speed": 36.0,
            "source_metadata": {"speed_unit": "km/h"},
        },
        expected_company_id=comp.id,
        ingested_at=now,
    )
    assert res2["status"] == "accepted"

    curr_anchor = (
        await db_session.execute(
            select(VehicleCurrentLocation).where(
                VehicleCurrentLocation.vehicle_id == veh.id,
                VehicleCurrentLocation.source == LocationSource.HARDWARE_GPS,
            )
        )
    ).scalar_one()
    assert curr_anchor.latitude == pytest.approx(28.6180, abs=1e-4)
    assert curr_anchor.longitude == pytest.approx(77.2110, abs=1e-4)
    assert curr_anchor.speed == pytest.approx(10.0, abs=0.1)  # 36 km/h converted to 10 m/s
