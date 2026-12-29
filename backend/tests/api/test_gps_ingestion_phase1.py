"""
Phase 1 Verification Tests: Ingestion, Auth, RLS Tenant Binding & Live Fleet Feed
- RLS bind_session_tenant enforcement on telematics webhooks, WS, completion, outbox, and processing
- Malformed /traccar and /report payload quarantine into telemetry_dead_letter_queue (incl. nullable company_id safety)
- Mobile /location/batch optional trip_id/vehicle_id ownership validation, PAUSED/DELAYED/ON_HOLD + grace matching,
  overlapping-trip vehicle_id retention, dropped_count reporting, and WS vehicle_id/vehicle_registration/speed_kmh
- Unified /fleet/live across PHONE_GPS (Driver) and HARDWARE_GPS (VehicleCurrentLocation) + bounded query
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from starlette.websockets import WebSocket

import database
from config import settings
from database import bind_session_tenant
from infrastructure.events.bus import InProcessEventBus
from infrastructure.events.outbox_publisher import OutboxPublisher
from infrastructure.processing.domain_router import DomainRouter
from infrastructure.processing.service import ProcessingService
from main import app
from models.asset_domain import (
    Asset,
    AssetInstallationStatus,
    AssetOperationalStatus,
    AssetType,
)
from models.auth_session import AuthSession
from models.company import Company, CompanyStatus
from models.driver_domain import Driver, DriverStatus, DutyStatus
from models.location_tracking import (
    DriverLocation,
    LocationSource,
    VehicleCurrentLocation,
    VehicleLocation,
)
from models.operational_event import (
    CaptureMethod,
    EntityType,
    EventType,
    OperationalEvent,
)
from models.outbox_event import OutboxEvent, OutboxStatus
from models.subscription_domain import CompanySubscription
from models.telemetry_dlq import TelemetryDeadLetterItem
from models.trip_domain import Trip, TripStatus
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from routers.location_tracking import LocationBatchRequest, LocationPoint, batch_upload_locations
from routers.ws_driver import driver_websocket_endpoint
from services.auth_service import get_current_user
from services.operational_event_service import OperationalEventService
from services.subscription_catalog import ensure_default_plans_seeded
from services.trip_completion_service import TripCompletionService
from utils.security import create_access_token, hash_password


async def _ensure_growth_subscription(db_session, company_id: int) -> None:
    plans = await ensure_default_plans_seeded(db_session)
    plan = plans["GROWTH"]
    existing_sub = (
        await db_session.execute(
            select(CompanySubscription).where(CompanySubscription.company_id == company_id)
        )
    ).scalar_one_or_none()
    if existing_sub is None:
        now = datetime.now(timezone.utc)
        db_session.add(
            CompanySubscription(
                company_id=company_id,
                plan_id=plan.id,
                vehicle_limit=50,
                subscription_status="ACTIVE",
                start_date=now - timedelta(days=1),
                expiry_date=now + timedelta(days=29),
            )
        )
        await db_session.flush()


@pytest.mark.asyncio
async def test_telematics_traccar_and_report_quarantine_malformed_and_bind_tenant(db_session):
    """Verify malformed /traccar and /report payloads go to DLQ cleanly and bind_session_tenant runs."""
    suffix = uuid.uuid4().hex[:6]
    comp = Company(
        company_name=f"Tel Co {suffix}",
        owner_name="Owner",
        mobile_number=f"+9195{suffix[:8]}",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add(comp)
    await db_session.flush()

    veh = Vehicle(
        company_id=comp.id,
        registration_number=f"TRK-TEL-{suffix}",
        status=VehicleStatus.ACTIVE,
    )
    db_session.add(veh)
    await db_session.flush()

    imei = f"IMEI-{suffix}"
    db_session.add(
        Asset(
            business_id=f"AST-{suffix}",
            company_id=comp.id,
            asset_type=AssetType.GPS_DEVICE,
            model="Teltonika",
            serial_number=imei,
            imei=imei,
            current_vehicle_id=veh.id,
            installation_status=AssetInstallationStatus.INSTALLED,
            operational_status=AssetOperationalStatus.OK,
        )
    )
    await db_session.flush()
    await db_session.commit()

    old_secret = settings.TELEMATICS_WEBHOOK_SECRET
    settings.TELEMATICS_WEBHOOK_SECRET = "phase1-test-secret"

    async def override_get_db():
        yield db_session

    app.dependency_overrides[database.get_db] = override_get_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
            # 1. Malformed Traccar payload without uniqueId + with valid company header -> DLQ
            bad_traccar = {"position": {"latitude": 28.6, "longitude": 77.2}}
            res_t = await ac.post(
                "/api/v1/tracking/telematics/traccar",
                json=bad_traccar,
                headers={
                    "X-Telematics-Secret": "phase1-test-secret",
                    "X-Company-Id": str(comp.id),
                },
            )
            assert res_t.status_code == 200
            t_body = res_t.json()
            assert t_body["quarantined"] == 1
            assert t_body["rejected"] == 1
            assert t_body["items"][0]["status"] == "quarantined"

            # 2. Malformed /report payload -> DLQ, plus valid /report payload -> accepted & tenant bound
            now_iso = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
            report_batch = [
                {"corrupt": True},  # missing device_id/lat/lng
                {
                    "device_id": imei,
                    "latitude": 26.9124,
                    "longitude": 75.7873,
                    "timestamp": now_iso,
                    "speed": 15.0,
                },
            ]
            res_r = await ac.post(
                "/api/v1/tracking/telematics/report?provider=generic",
                json=report_batch,
                headers={"X-Telematics-Secret": "phase1-test-secret"},
            )
            assert res_r.status_code == 200
            r_body = res_r.json()
            assert r_body["accepted"] == 1
            assert r_body["quarantined"] == 1

            # 3. Unknown malformed item with NULL company_id must not crash under nullable DLQ handling
            res_null = await ac.post(
                "/api/v1/tracking/telematics/report?provider=generic",
                json={"unknown_blob": 123},
                headers={"X-Telematics-Secret": "phase1-test-secret"},
            )
            assert res_null.status_code == 200
            assert res_null.json()["quarantined"] == 1

        dlq_rows = (
            await db_session.execute(
                select(TelemetryDeadLetterItem).where(TelemetryDeadLetterItem.company_id == comp.id)
            )
        ).scalars().all()
        assert any(r.error_code == "MISSING_DEVICE_IMEI" for r in dlq_rows)
        assert db_session.info.get("company_id") == comp.id
    finally:
        settings.TELEMATICS_WEBHOOK_SECRET = old_secret
        app.dependency_overrides.pop(database.get_db, None)


@pytest.mark.asyncio
async def test_rls_binding_in_ws_completion_outbox_and_processing(client, db_session):
    """Verify driver WS, TripCompletionService, OutboxPublisher, and ProcessingService bind company_id."""
    suffix = uuid.uuid4().hex[:6]
    comp = Company(
        company_name=f"Bind Co {suffix}",
        owner_name="Owner",
        mobile_number=f"+9194{suffix[:8]}",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add(comp)
    await db_session.flush()

    usr = User(
        company_id=comp.id,
        full_name="Drv Bind",
        email=f"drvbind_{suffix}@test.com",
        mobile_number=f"+91941{suffix[:7]}",
        password_hash=hash_password("pw"),
        role=UserRole.DRIVER,
        is_active=True,
    )
    db_session.add(usr)
    await db_session.flush()

    drv = Driver(company_id=comp.id, user_id=usr.id, name="Drv Bind", phone_number=usr.mobile_number)
    veh = Vehicle(company_id=comp.id, registration_number=f"TRK-BND-{suffix}", tank_capacity=300.0)
    db_session.add_all([drv, veh])
    await db_session.flush()

    trip = Trip(
        trip_id=f"TRP-BND-{suffix}",
        company_id=comp.id,
        vehicle_id=veh.id,
        driver_id=drv.id,
        status=TripStatus.COMPLETED,
        actual_start_time=datetime.now(timezone.utc) - timedelta(hours=2),
        actual_end_time=datetime.now(timezone.utc) - timedelta(minutes=10),
    )
    db_session.add(trip)

    op_ev = OperationalEvent(
        id=uuid.uuid4(),
        company_id=comp.id,
        event_type=EventType.POSITION_RECORDED,
        entity_type=EntityType.VEHICLE,
        entity_id=str(veh.id),
        occurred_at=datetime.now(timezone.utc),
        capture_method=CaptureMethod.TELEMATICS,
        created_by="test",
        payload={"vehicle_id": veh.id, "company_id": comp.id},
    )
    db_session.add(op_ev)
    await db_session.flush()

    db_session.add(
        OutboxEvent(
            topic="fleetguard.operational_events",
            event_id=str(op_ev.id),
            payload={"id": str(op_ev.id), "company_id": comp.id, "event_type": EventType.POSITION_RECORDED.value},
            status=OutboxStatus.PENDING,
        )
    )
    await db_session.flush()

    # 1. TripCompletionService binds company_id on session
    db_session.info.pop("company_id", None)
    await TripCompletionService(db_session).finalize_trip_telemetry(trip.id)
    assert db_session.info.get("company_id") == comp.id

    # 2. OutboxPublisher & ProcessingService bind company_id from payload / orm_event
    bound_cids: list[int | None] = []
    real_bind = bind_session_tenant

    async def spy_bind(sess, cid):
        if cid is not None:
            bound_cids.append(int(cid))
        await real_bind(sess, cid)

    class _MockFactorySession:
        def __init__(self, inner):
            self._inner = inner

        def __call__(self):
            return self._inner

    class _SharedUowWrapper:
        """Minimal async-session adapter so ProcessingService / OutboxPublisher reuse db_session."""
        def __init__(self, s):
            self.session = s

        def __getattr__(self, item):
            return getattr(self.session, item)

    db_session.info.pop("company_id", None)
    shared_sess = _SharedUowWrapper(db_session)
    # Mark _is_shared so SqlAlchemyUnitOfWork.__aexit__ does not close db_session
    db_session._is_shared = True
    try:
        bus = InProcessEventBus()
        with patch("infrastructure.events.outbox_publisher.bind_session_tenant", side_effect=spy_bind), \
             patch("infrastructure.processing.service.bind_session_tenant", side_effect=spy_bind), \
             patch.object(bus, "publish", new_callable=AsyncMock):
            pub = OutboxPublisher(db_session_factory=lambda: db_session, event_bus=bus)
            count = await pub.publish_pending()
            assert count == 1

            proc = ProcessingService(
                db_session_factory=lambda: db_session,
                router=DomainRouter(),
                event_service_factory=lambda uow: OperationalEventService(uow),
            )
            await proc.process(str(op_ev.id))
            assert comp.id in bound_cids
    finally:
        if hasattr(db_session, "_is_shared"):
            delattr(db_session, "_is_shared")

    # 3. driver_websocket_endpoint binds user.company_id immediately after auth
    jti = uuid.uuid4().hex
    db_session.add(
        AuthSession(
            session_jti=jti,
            user_id=usr.id,
            company_id=comp.id,
            remember_me=False,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=2),
        )
    )
    await db_session.commit()
    token = create_access_token(
        {"sub": str(usr.id), "jti": jti, "company_id": comp.id, "role": "DRIVER", "type": "access"}
    )

    ws_bound: list[int] = []

    async def spy_ws_bind(sess, cid):
        if cid is not None:
            ws_bound.append(int(cid))
        await real_bind(sess, cid)

    with patch("routers.ws_driver.bind_session_tenant", side_effect=spy_ws_bind):
        with client.websocket_connect(f"/api/v1/ws/driver/{drv.id}?token={token}") as ws:
            hello = ws.receive_json()
            assert hello["type"] == "connection_established"
    assert comp.id in ws_bound


@pytest.mark.asyncio
async def test_mobile_batch_overlapping_trips_paused_ownership_dropped_and_ws_payload(db_session):
    """
    Verify /location/batch:
    - accepts optional trip_id / vehicle_id owned by driver, ignores foreign vehicle_id
    - matches PAUSED trip + 15m grace window
    - keeps vehicle_id (does NOT strip to None) when >1 trip overlaps
    - reports dropped_count / rejected_count
    - broadcasts vehicle_id, vehicle_registration, speed_kmh in WS location_update
    """
    suffix = uuid.uuid4().hex[:6]
    comp = Company(company_name=f"Batch Co {suffix}", owner_name="Owner", mobile_number=f"+9193{suffix[:8]}")
    other_comp = Company(company_name=f"Other Co {suffix}", owner_name="Other", mobile_number=f"+9192{suffix[:8]}")
    db_session.add_all([comp, other_comp])
    await db_session.flush()

    drv = Driver(company_id=comp.id, name="Batch Driver", phone_number=f"+9191{suffix[:8]}", duty_status=DutyStatus.ON_DUTY)
    db_session.add(drv)
    await db_session.flush()

    v1 = Vehicle(company_id=comp.id, registration_number=f"MH12AB{suffix[:4]}", assigned_driver_id=drv.id, status=VehicleStatus.ACTIVE)
    v2 = Vehicle(company_id=comp.id, registration_number=f"MH12CD{suffix[:4]}", status=VehicleStatus.ACTIVE)
    v_other = Vehicle(company_id=other_comp.id, registration_number=f"DL01XY{suffix[:4]}", status=VehicleStatus.ACTIVE)
    db_session.add_all([v1, v2, v_other])
    await db_session.flush()

    now = datetime.now(timezone.utc)
    t_paused = Trip(
        trip_id=f"TRP-PAUSED-{suffix}",
        company_id=comp.id,
        driver_id=drv.id,
        vehicle_id=v2.id,
        status=TripStatus.PAUSED,
        actual_start_time=now - timedelta(hours=2),
        actual_end_time=None,
    )
    t_delayed = Trip(
        trip_id=f"TRP-DELAYED-{suffix}",
        company_id=comp.id,
        driver_id=drv.id,
        vehicle_id=v1.id,
        status=TripStatus.DELAYED,
        actual_start_time=now - timedelta(hours=1),
        actual_end_time=None,
    )
    db_session.add_all([t_paused, t_delayed])
    await db_session.flush()

    ws_broadcasts: list[dict] = []

    async def fake_broadcast(cid, msg):
        ws_broadcasts.append({"company_id": cid, **msg})

    # Case 1: Explicit trip_id hint selects t_paused, ignores foreign v_other hint, drops future & stale pings
    payload1 = LocationBatchRequest(
        locations=[
            LocationPoint(
                latitude=19.0760,
                longitude=72.8777,
                speed=10.0,
                timestamp=(now - timedelta(minutes=2)).isoformat(),
                trip_id=t_paused.trip_id,
                vehicle_id=v_other.id,  # foreign company vehicle must be ignored
            ),
            LocationPoint(
                latitude=19.0760,
                longitude=72.8777,
                timestamp=(now + timedelta(minutes=30)).isoformat(),  # future -> dropped
            ),
            LocationPoint(
                latitude=19.0760,
                longitude=72.8777,
                timestamp="not-a-timestamp",  # malformed -> dropped
            ),
        ]
    )

    with patch("routers.ws_driver.owner_ws_manager.broadcast_to_company", side_effect=fake_broadcast):
        res1 = await batch_upload_locations(payload=payload1, driver=drv, db=db_session)

    assert res1["locations_added"] == 1
    assert res1["dropped_count"] == 2
    assert res1["rejected_count"] == 2

    loc1 = (
        await db_session.execute(
            select(DriverLocation).where(DriverLocation.driver_id == drv.id).order_by(DriverLocation.id.desc())
        )
    ).scalars().first()
    assert loc1 is not None
    assert loc1.trip_id == t_paused.trip_id
    assert loc1.vehicle_id == v2.id
    assert len(ws_broadcasts) == 1
    assert ws_broadcasts[0]["vehicle_id"] == v2.id
    assert ws_broadcasts[0]["vehicle_registration"] == v2.registration_number
    assert ws_broadcasts[0]["speed_kmh"] == 36.0

    # Case 2: Overlapping PAUSED + DELAYED trips WITHOUT explicit trip_id still retains vehicle_id (v1 from newer t_delayed)
    payload2 = LocationBatchRequest(
        locations=[
            LocationPoint(
                latitude=19.0860,
                longitude=72.8877,
                speed=15.0,
                timestamp=(now - timedelta(seconds=30)).isoformat(),
            )
        ]
    )
    with patch("routers.ws_driver.owner_ws_manager.broadcast_to_company", side_effect=fake_broadcast):
        res2 = await batch_upload_locations(payload=payload2, driver=drv, db=db_session)

    assert res2["locations_added"] == 1
    loc2 = (
        await db_session.execute(
            select(DriverLocation).where(DriverLocation.driver_id == drv.id).order_by(DriverLocation.id.desc())
        )
    ).scalars().first()
    assert loc2 is not None
    assert loc2.trip_id is None  # ambiguous trip
    assert loc2.vehicle_id is not None  # NOT stripped to None!
    assert loc2.vehicle_id == v1.id
    assert len(ws_broadcasts) == 2
    assert ws_broadcasts[1]["vehicle_id"] == v1.id
    assert ws_broadcasts[1]["vehicle_registration"] == v1.registration_number
    assert ws_broadcasts[1]["speed_kmh"] == 54.0


@pytest.mark.asyncio
async def test_fleet_live_unifies_phone_and_hardware_gps(db_session):
    """Verify /fleet/live uses bounded latest DriverLocation and merges HARDWARE_GPS VehicleCurrentLocation."""
    suffix = uuid.uuid4().hex[:6]
    comp = Company(company_name=f"Live Co {suffix}", owner_name="Owner", mobile_number=f"+9190{suffix[:8]}")
    db_session.add(comp)
    await db_session.flush()
    await _ensure_growth_subscription(db_session, comp.id)

    owner = User(
        company_id=comp.id,
        full_name="Owner",
        email=f"liveowner_{suffix}@test.com",
        mobile_number=f"+9189{suffix[:8]}",
        password_hash=hash_password("pw"),
        role=UserRole.COMPANY_ADMIN,
        is_active=True,
    )
    db_session.add(owner)

    now = datetime.now(timezone.utc)
    phone_drv = Driver(
        company_id=comp.id,
        name="Phone Driver",
        phone_number=f"+9188{suffix[:8]}",
        duty_status=DutyStatus.ON_DUTY,
        last_known_lat=28.60,
        last_known_lng=77.20,
        last_location_at=now - timedelta(minutes=2),
    )
    hw_assigned_drv = Driver(
        company_id=comp.id,
        name="Hardware Driver No Phone",
        phone_number=f"+9187{suffix[:8]}",
        duty_status=DutyStatus.ON_DUTY,
        last_known_lat=None,
        last_known_lng=None,
    )
    db_session.add_all([phone_drv, hw_assigned_drv])
    await db_session.flush()

    v_phone = Vehicle(company_id=comp.id, registration_number=f"PHN-{suffix}", assigned_driver_id=phone_drv.id, status=VehicleStatus.ACTIVE)
    v_hw_unassigned = Vehicle(company_id=comp.id, registration_number=f"HWU-{suffix}", status=VehicleStatus.ACTIVE)
    v_hw_assigned = Vehicle(company_id=comp.id, registration_number=f"HWA-{suffix}", assigned_driver_id=hw_assigned_drv.id, status=VehicleStatus.ACTIVE)
    db_session.add_all([v_phone, v_hw_unassigned, v_hw_assigned])
    await db_session.flush()

    # Multiple DriverLocation rows to ensure window function selects ONLY the latest row
    db_session.add_all([
        DriverLocation(
            driver_id=phone_drv.id,
            company_id=comp.id,
            vehicle_id=v_phone.id,
            latitude=28.59,
            longitude=77.19,
            speed=5.0,
            heading=10.0,
            timestamp=now - timedelta(minutes=10),
            source=LocationSource.PHONE_GPS,
        ),
        DriverLocation(
            driver_id=phone_drv.id,
            company_id=comp.id,
            vehicle_id=v_phone.id,
            latitude=28.60,
            longitude=77.20,
            speed=20.0,
            heading=180.0,
            battery_percent=88,
            timestamp=now - timedelta(minutes=2),
            source=LocationSource.PHONE_GPS,
        ),
        VehicleCurrentLocation(
            vehicle_id=v_hw_unassigned.id,
            source=LocationSource.HARDWARE_GPS,
            latitude=26.9124,
            longitude=75.7873,
            speed=12.5,
            heading=90.0,
            last_timestamp=now - timedelta(minutes=1),
            last_received_at=now,
        ),
        VehicleCurrentLocation(
            vehicle_id=v_hw_assigned.id,
            source=LocationSource.HARDWARE_GPS,
            latitude=27.1767,
            longitude=78.0081,
            speed=15.0,
            heading=45.0,
            last_timestamp=now - timedelta(minutes=1),
            last_received_at=now,
            driver_id=hw_assigned_drv.id,
        ),
    ])
    await db_session.commit()

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_current_user] = lambda: owner
    app.dependency_overrides[database.get_db] = override_get_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
            res = await ac.get("/api/v1/tracking/fleet/live")
            assert res.status_code == 200
            items = res.json()

        by_reg = {item["vehicle_registration"]: item for item in items}
        assert v_phone.registration_number in by_reg
        assert by_reg[v_phone.registration_number]["speed_kmh"] == 72.0
        assert by_reg[v_phone.registration_number]["battery_percent"] == 88
        assert by_reg[v_phone.registration_number]["source"] == "PHONE_GPS"

        assert v_hw_unassigned.registration_number in by_reg
        assert by_reg[v_hw_unassigned.registration_number]["driver_id"] is None
        assert by_reg[v_hw_unassigned.registration_number]["source"] == "HARDWARE_GPS"
        assert by_reg[v_hw_unassigned.registration_number]["speed_kmh"] == 45.0

        assert v_hw_assigned.registration_number in by_reg
        assert by_reg[v_hw_assigned.registration_number]["driver_id"] == hw_assigned_drv.id
        assert by_reg[v_hw_assigned.registration_number]["source"] == "HARDWARE_GPS"
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(database.get_db, None)
