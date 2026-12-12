"""
Tests for FleetGuard Telemetry DLQ, Two-Layer Deduplication, Physics Quarantine,
Monotonic Watermarks, Watchtower Suppression, and Deterministic Replay:
1. Duplicate packets are dropped by Redis `SET NX` (`company:{cid}:ingest:seen:{key}`)
   with 0 DB writes, and by the Postgres/SQLite unique index after Redis clear.
2. Null-island (0, 0), >180 km/h teleportation, >5 min future clock skew, and >5 km
   odometer rollback are quarantined into `telemetry_dead_letter_queue` (`PHYSICS_SANITY`)
   with 0 rows written to `operational_events` (plus SCHEMA invalid coordinates/missing IDs).
3. Out-of-order historical packets append to `operational_events` with `is_late_arrival=True`,
   never roll back `VehicleCurrentLocation` or `FuelState`, and suppress `WatchtowerService`.
4. `replay_dlq` recovers an `UNMAPPED_DEVICE` packet once the device is linked to an active
   vehicle and marks it `REPLAYED`; `rebuild_vehicle_projections` deterministically
   reconstructs `VehicleCurrentLocation` and `FuelState` from `operational_events`.
5. Enforces 403 for DRIVER role, 404 cross-tenant isolation on `/api/v1/telematics/*`,
   and verifies Alembic offline PostgreSQL SQL upgrade/downgrade emits strict RLS on
   `telemetry_dead_letter_queue`.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select

import database
from config import settings
from main import app
from models.asset_domain import (
    Asset,
    AssetInstallationStatus,
    AssetOperationalStatus,
    AssetType,
    ConnectionStatus,
)
from models.auth_session import AuthSession
from models.company import Company, CompanyStatus
from models.fuel_domain import FuelState
from models.location_tracking import VehicleCurrentLocation, VehicleLocation
from models.operational_event import EntityType, EventType, OperationalEvent
from models.outbox_event import OutboxEvent
from models.telemetry_dlq import TelemetryDeadLetterItem
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from services.cache_service import cache_service
from services.telemetry_ingestion_service import (
    DEDUPE_TTL_SECONDS,
    TelemetryIngestionService,
)
from services.telemetry_replay_service import TelemetryReplayService
from utils.security import create_access_token, hash_password


class FakeAsyncRedis:
    def __init__(self) -> None:
        self.store: dict[str, tuple[object, int | None]] = {}

    async def get(self, key: str):
        entry = self.store.get(key)
        return entry[0] if entry is not None else None

    async def set(self, key: str, value: object, ex: int | None = None, nx: bool = False):
        if nx and key in self.store:
            return None
        self.store[key] = (value, ex)
        return True

    async def setex(self, key: str, ttl: int, value: object):
        self.store[key] = (value, ttl)
        return True


async def _cleanup_tenants(company_ids: list[int], device_ids: list[str] | None = None) -> None:
    if not company_ids and not device_ids:
        return
    async with database.async_session_factory() as session:
        if company_ids:
            ev_ids = (
                await session.execute(
                    select(OperationalEvent.id).where(OperationalEvent.company_id.in_(company_ids))
                )
            ).scalars().all()
            if ev_ids:
                ev_str_ids = [str(eid) for eid in ev_ids]
                await session.execute(delete(OutboxEvent).where(OutboxEvent.event_id.in_(ev_str_ids)))

            await session.execute(
                delete(TelemetryDeadLetterItem).where(
                    TelemetryDeadLetterItem.company_id.in_(company_ids)
                )
            )
            vehicle_ids = (
                await session.execute(select(Vehicle.id).where(Vehicle.company_id.in_(company_ids)))
            ).scalars().all()
            if vehicle_ids:
                await session.execute(
                    delete(VehicleCurrentLocation).where(
                        VehicleCurrentLocation.vehicle_id.in_(vehicle_ids)
                    )
                )
                await session.execute(delete(FuelState).where(FuelState.vehicle_id.in_(vehicle_ids)))

            await session.execute(
                delete(VehicleLocation).where(VehicleLocation.company_id.in_(company_ids))
            )
            await session.execute(
                delete(OperationalEvent).where(OperationalEvent.company_id.in_(company_ids))
            )
            await session.execute(delete(Asset).where(Asset.company_id.in_(company_ids)))
            await session.execute(delete(Vehicle).where(Vehicle.company_id.in_(company_ids)))
            await session.execute(delete(AuthSession).where(AuthSession.company_id.in_(company_ids)))
            await session.execute(delete(User).where(User.company_id.in_(company_ids)))
            await session.execute(delete(Company).where(Company.id.in_(company_ids)))
        if device_ids:
            await session.execute(
                delete(TelemetryDeadLetterItem).where(
                    TelemetryDeadLetterItem.device_id.in_(device_ids)
                )
            )
        await session.commit()


async def _seed_telemetry_tenants():
    uid = uuid.uuid4().hex[:8]
    digits = f"{uuid.uuid4().int % 9000 + 1000}"
    now = datetime.now(timezone.utc)
    jti_mgr_a = uuid.uuid4().hex
    jti_drv_a = uuid.uuid4().hex
    jti_mgr_b = uuid.uuid4().hex

    imei_a = f"860{uuid.uuid4().int % 10**12:012d}"
    imei_unmapped = f"861{uuid.uuid4().int % 10**12:012d}"

    async with database.async_session_factory() as session:
        comp_a = Company(
            company_name=f"DLQ Fleet A {uid}",
            owner_name="Owner A",
            mobile_number=f"+91920{uid[:7]}",
            email=f"dlq_a_{uid}@test.local",
            status=CompanyStatus.ACTIVE,
        )
        comp_b = Company(
            company_name=f"DLQ Fleet B {uid}",
            owner_name="Owner B",
            mobile_number=f"+91921{uid[:7]}",
            email=f"dlq_b_{uid}@test.local",
            status=CompanyStatus.ACTIVE,
        )
        session.add_all([comp_a, comp_b])
        await session.flush()

        mgr_a = User(
            company_id=comp_a.id,
            full_name="DLQ Manager A",
            email=f"mgr_dlq_a_{uid}@test.local",
            mobile_number=f"+91922{uid[:7]}",
            password_hash=hash_password("Pass#1234"),
            role=UserRole.FLEET_MANAGER,
            is_active=True,
        )
        drv_a = User(
            company_id=comp_a.id,
            full_name="DLQ Driver A",
            email=f"drv_dlq_a_{uid}@test.local",
            mobile_number=f"+91923{uid[:7]}",
            password_hash=hash_password("Pass#1234"),
            role=UserRole.DRIVER,
            user_type="DRIVER",
            is_active=True,
        )
        mgr_b = User(
            company_id=comp_b.id,
            full_name="DLQ Manager B",
            email=f"mgr_dlq_b_{uid}@test.local",
            mobile_number=f"+91924{uid[:7]}",
            password_hash=hash_password("Pass#1234"),
            role=UserRole.FLEET_MANAGER,
            is_active=True,
        )
        session.add_all([mgr_a, drv_a, mgr_b])
        await session.flush()

        session.add_all([
            AuthSession(
                session_jti=jti_mgr_a,
                user_id=mgr_a.id,
                company_id=comp_a.id,
                expires_at=now + timedelta(hours=2),
            ),
            AuthSession(
                session_jti=jti_drv_a,
                user_id=drv_a.id,
                company_id=comp_a.id,
                expires_at=now + timedelta(hours=2),
            ),
            AuthSession(
                session_jti=jti_mgr_b,
                user_id=mgr_b.id,
                company_id=comp_b.id,
                expires_at=now + timedelta(hours=2),
            ),
        ])

        veh_a = Vehicle(
            company_id=comp_a.id,
            registration_number=f"UP-16-DQ-{digits}",
            make="Tata",
            model="Prima",
            status=VehicleStatus.ACTIVE,
            tank_capacity=400.0,
        )
        veh_b = Vehicle(
            company_id=comp_b.id,
            registration_number=f"MH-12-DQ-{digits}",
            make="Ashok",
            model="Captain",
            status=VehicleStatus.ACTIVE,
            tank_capacity=400.0,
        )
        session.add_all([veh_a, veh_b])
        await session.flush()

        asset_a = Asset(
            company_id=comp_a.id,
            business_id=f"HW-DQ-{uid}",
            asset_type=AssetType.GPS_DEVICE,
            model="Teltonika",
            imei=imei_a,
            serial_number=imei_a,
            current_vehicle_id=veh_a.id,
            installation_status=AssetInstallationStatus.INSTALLED,
            operational_status=AssetOperationalStatus.OK,
            connection_status=ConnectionStatus.CONNECTED.value,
        )
        asset_unmapped = Asset(
            company_id=comp_a.id,
            business_id=f"HW-UNM-{uid}",
            asset_type=AssetType.GPS_DEVICE,
            model="Concox",
            imei=imei_unmapped,
            serial_number=imei_unmapped,
            current_vehicle_id=None,
            installation_status=AssetInstallationStatus.REGISTERED,
            operational_status=AssetOperationalStatus.OK,
            connection_status=ConnectionStatus.PENDING.value,
        )
        session.add_all([asset_a, asset_unmapped])
        await session.commit()

    return {
        "comp_a_id": comp_a.id,
        "comp_b_id": comp_b.id,
        "veh_a_id": veh_a.id,
        "veh_b_id": veh_b.id,
        "asset_unmapped_id": asset_unmapped.id,
        "imei_a": imei_a,
        "imei_unmapped": imei_unmapped,
        "tok_mgr_a": create_access_token(
            {
                "sub": str(mgr_a.id),
                "company_id": comp_a.id,
                "role": UserRole.FLEET_MANAGER.value,
                "jti": jti_mgr_a,
                "type": "access",
            }
        ),
        "tok_drv_a": create_access_token(
            {
                "sub": str(drv_a.id),
                "company_id": comp_a.id,
                "role": UserRole.DRIVER.value,
                "jti": jti_drv_a,
                "type": "access",
            }
        ),
        "tok_mgr_b": create_access_token(
            {
                "sub": str(mgr_b.id),
                "company_id": comp_b.id,
                "role": UserRole.FLEET_MANAGER.value,
                "jti": jti_mgr_b,
                "type": "access",
            }
        ),
    }


@pytest.mark.asyncio
async def test_two_layer_dedupe_redis_and_db_unique_constraint():
    """
    1) Duplicate packets are dropped by Redis `company:{cid}:ingest:seen:{key}` (48h TTL)
       with 0 DB writes, and after clearing Redis the Postgres/SQLite partial unique index
       still prevents duplicate `operational_events`.
    """
    data = await _seed_telemetry_tenants()
    company_ids = [data["comp_a_id"], data["comp_b_id"]]
    fake_redis = FakeAsyncRedis()
    orig_redis = cache_service.redis_client
    orig_secret = settings.TELEMATICS_WEBHOOK_SECRET
    settings.TELEMATICS_WEBHOOK_SECRET = "dlq_test_secret_987"
    now = datetime.now(timezone.utc)

    packet = {
        "device_imei": data["imei_a"],
        "latitude": 28.5355,
        "longitude": 77.3910,
        "timestamp": (now - timedelta(minutes=2)).isoformat(),
        "speed": 48.0,
        "odometer": 10000.0,
        "fuel_level": 220.0,
    }

    try:
        cache_service.redis_client = fake_redis
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            r1 = await client.post(
                "/api/v1/tracking/telematics/webhook",
                headers={"X-Telematics-Secret": "dlq_test_secret_987"},
                json=[packet],
            )
            assert r1.status_code == 200, r1.text
            assert r1.json()["accepted"] == 1
            assert r1.json()["items"][0]["status"] == "accepted"

            seen_keys = [
                k
                for k in fake_redis.store
                if k.startswith(f"company:{data['comp_a_id']}:ingest:seen:")
            ]
            assert len(seen_keys) == 1
            assert fake_redis.store[seen_keys[0]][1] == DEDUPE_TTL_SECONDS

            # 2nd identical packet -> Redis Layer-1 drops with duplicate_ignored & 0 DB writes
            r2 = await client.post(
                "/api/v1/tracking/telematics/webhook",
                headers={"X-Telematics-Secret": "dlq_test_secret_987"},
                json=[packet],
            )
            assert r2.status_code == 200
            assert r2.json()["duplicates"] == 1
            assert r2.json()["items"][0]["status"] == "duplicate_ignored"

            # Simulate Redis restart (cache wiped) -> DB Layer-2 still blocks duplicate OES row
            fake_redis.store.clear()
            r3 = await client.post(
                "/api/v1/tracking/telematics/webhook",
                headers={"X-Telematics-Secret": "dlq_test_secret_987"},
                json=[packet],
            )
            assert r3.status_code == 200
            assert r3.json()["duplicates"] == 1

        async with database.async_session_factory() as s:
            ev_count = (
                await s.execute(
                    select(func.count(OperationalEvent.id)).where(
                        OperationalEvent.company_id == data["comp_a_id"],
                        OperationalEvent.entity_id == str(data["veh_a_id"]),
                    )
                )
            ).scalar_one()
            assert ev_count == 1
    finally:
        cache_service.redis_client = orig_redis
        settings.TELEMATICS_WEBHOOK_SECRET = orig_secret
        await _cleanup_tenants(company_ids, [data["imei_a"], data["imei_unmapped"]])


@pytest.mark.asyncio
async def test_physics_sanity_and_schema_quarantine_writes_zero_operational_events():
    """
    2) Null-island (0, 0), >180 km/h teleportation, >5 min future clock skew,
       >5 km odometer rollback, and SCHEMA violations are quarantined into
       `telemetry_dead_letter_queue` with 0 poison rows in `operational_events`.
    """
    data = await _seed_telemetry_tenants()
    company_ids = [data["comp_a_id"], data["comp_b_id"]]
    fake_redis = FakeAsyncRedis()
    orig_redis = cache_service.redis_client
    orig_secret = settings.TELEMATICS_WEBHOOK_SECRET
    settings.TELEMATICS_WEBHOOK_SECRET = "dlq_test_secret_987"
    now = datetime.now(timezone.utc)

    try:
        cache_service.redis_client = fake_redis
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # First valid baseline point at Delhi (28.6139, 77.2090), odometer 10,000 km
            base_res = await client.post(
                "/api/v1/tracking/telematics/webhook",
                headers={"X-Telematics-Secret": "dlq_test_secret_987"},
                json=[
                    {
                        "device_imei": data["imei_a"],
                        "latitude": 28.6139,
                        "longitude": 77.2090,
                        "timestamp": (now - timedelta(minutes=10)).isoformat(),
                        "speed": 50.0,
                        "odometer": 10000.0,
                    }
                ],
            )
            assert base_res.status_code == 200
            assert base_res.json()["accepted"] == 1

            # Poison batch: null island, >180 km/h teleport to Mumbai in 1 min, future skew,
            # >5 km odometer rollback, and schema missing device_id
            poison_batch = [
                {
                    "device_imei": data["imei_a"],
                    "latitude": 0.0,
                    "longitude": 0.0,
                    "timestamp": (now - timedelta(minutes=8)).isoformat(),
                },
                {
                    "device_imei": data["imei_a"],
                    "latitude": 19.0760,
                    "longitude": 72.8777,
                    "timestamp": (now - timedelta(minutes=9)).isoformat(),
                },
                {
                    "device_imei": data["imei_a"],
                    "latitude": 28.6200,
                    "longitude": 77.2150,
                    "timestamp": (now + timedelta(minutes=15)).isoformat(),
                },
                {
                    "device_imei": data["imei_a"],
                    "latitude": 28.6145,
                    "longitude": 77.2095,
                    "timestamp": (now - timedelta(minutes=7)).isoformat(),
                    "odometer": 9990.0,
                },
                {
                    "latitude": 28.61,
                    "longitude": 77.21,
                    "timestamp": (now - timedelta(minutes=6)).isoformat(),
                },
            ]
            poison_res = await client.post(
                "/api/v1/tracking/telematics/webhook",
                headers={"X-Telematics-Secret": "dlq_test_secret_987"},
                json=poison_batch,
            )
            assert poison_res.status_code == 200, poison_res.text
            assert poison_res.json()["accepted"] == 0
            assert poison_res.json()["quarantined"] == 5

        async with database.async_session_factory() as s:
            # Only the 1 clean baseline event exists in operational_events
            ev_count = (
                await s.execute(
                    select(func.count(OperationalEvent.id)).where(
                        OperationalEvent.company_id == data["comp_a_id"],
                    )
                )
            ).scalar_one()
            assert ev_count == 1

            dlq_rows = (
                await s.execute(
                    select(TelemetryDeadLetterItem).where(
                        TelemetryDeadLetterItem.company_id == data["comp_a_id"]
                    )
                )
            ).scalars().all()
            codes = {r.error_code for r in dlq_rows}
            assert "NULL_ISLAND_COORDINATES" in codes
            assert "IMPOSSIBLE_TELEPORTATION" in codes
            assert "FUTURE_CLOCK_SKEW" in codes
            assert "ODOMETER_ROLLBACK" in codes
            assert all(r.status == "QUARANTINED" for r in dlq_rows)
    finally:
        cache_service.redis_client = orig_redis
        settings.TELEMATICS_WEBHOOK_SECRET = orig_secret
        await _cleanup_tenants(company_ids, [data["imei_a"], data["imei_unmapped"]])


@pytest.mark.asyncio
async def test_out_of_order_late_packet_preserves_watermarks_and_suppresses_watchtower():
    """
    3) Out-of-order historical packets (>15 min late) append to `operational_events` with
       `is_late_arrival=True`, do NOT roll back `VehicleCurrentLocation` or `FuelState`,
       and do NOT invoke `WatchtowerService`.
    """
    data = await _seed_telemetry_tenants()
    company_ids = [data["comp_a_id"], data["comp_b_id"]]
    fake_redis = FakeAsyncRedis()
    orig_redis = cache_service.redis_client
    orig_secret = settings.TELEMATICS_WEBHOOK_SECRET
    settings.TELEMATICS_WEBHOOK_SECRET = "dlq_test_secret_987"
    now = datetime.now(timezone.utc)

    try:
        cache_service.redis_client = fake_redis
        wt_mock = AsyncMock(return_value=[])
        with patch("services.watchtower_service.WatchtowerService.evaluate_and_dispatch", new=wt_mock):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                # Newer live packet first (t - 2m)
                r_live = await client.post(
                    "/api/v1/tracking/telematics/webhook",
                    headers={"X-Telematics-Secret": "dlq_test_secret_987"},
                    json=[
                        {
                            "device_imei": data["imei_a"],
                            "latitude": 28.6139,
                            "longitude": 77.2090,
                            "timestamp": (now - timedelta(minutes=2)).isoformat(),
                            "speed": 60.0,
                            "fuel_level": 240.0,
                        }
                    ],
                )
                assert r_live.status_code == 200
                assert r_live.json()["accepted"] == 1
                assert wt_mock.await_count >= 1
                calls_after_live = wt_mock.await_count

                # Out-of-order historical packet (t - 3 hours) arrives late!
                r_late = await client.post(
                    "/api/v1/tracking/telematics/webhook",
                    headers={"X-Telematics-Secret": "dlq_test_secret_987"},
                    json=[
                        {
                            "device_imei": data["imei_a"],
                            "latitude": 28.4500,
                            "longitude": 77.0500,
                            "timestamp": (now - timedelta(hours=3)).isoformat(),
                            "speed": 42.0,
                            "fuel_level": 275.0,
                        }
                    ],
                )
                assert r_late.status_code == 200
                assert r_late.json()["accepted"] == 1
                assert r_late.json()["items"][0]["is_late_arrival"] is True
                # Watchtower MUST NOT be invoked for late historical packet
                assert wt_mock.await_count == calls_after_live

        async with database.async_session_factory() as s:
            evs = (
                await s.execute(
                    select(OperationalEvent)
                    .where(
                        OperationalEvent.company_id == data["comp_a_id"],
                        OperationalEvent.entity_id == str(data["veh_a_id"]),
                    )
                    .order_by(OperationalEvent.occurred_at.asc())
                )
            ).scalars().all()
            assert len(evs) == 2
            assert evs[0].event_metadata["is_late_arrival"] is True
            assert evs[1].event_metadata["is_late_arrival"] is False

            # VehicleCurrentLocation & FuelState remain at newer t - 2m state!
            vcl = (
                await s.execute(
                    select(VehicleCurrentLocation).where(
                        VehicleCurrentLocation.vehicle_id == data["veh_a_id"]
                    )
                )
            ).scalar_one()
            assert vcl.latitude == pytest.approx(28.6139)

            fs = (
                await s.execute(select(FuelState).where(FuelState.vehicle_id == data["veh_a_id"]))
            ).scalar_one()
            assert fs.current_level == pytest.approx(240.0)
    finally:
        cache_service.redis_client = orig_redis
        settings.TELEMATICS_WEBHOOK_SECRET = orig_secret
        await _cleanup_tenants(company_ids, [data["imei_a"], data["imei_unmapped"]])


@pytest.mark.asyncio
async def test_replay_dlq_and_rebuild_vehicle_projections_deterministic():
    """
    4) `replay_dlq` recovers an `UNMAPPED_DEVICE` packet once the device is mapped to
       a vehicle and marks it `REPLAYED`; `rebuild_vehicle_projections` deterministically
       reconstructs `VehicleCurrentLocation` and `FuelState` from `operational_events`.
    """
    data = await _seed_telemetry_tenants()
    company_ids = [data["comp_a_id"], data["comp_b_id"]]
    now = datetime.now(timezone.utc)

    try:
        async with database.async_session_factory() as session:
            # 1) Unmapped asset receives packet -> quarantined with UNMAPPED_DEVICE
            q_res = await TelemetryIngestionService.ingest_single_packet(
                db=session,
                raw_packet={
                    "device_imei": data["imei_unmapped"],
                    "latitude": 27.1767,
                    "longitude": 78.0081,
                    "timestamp": (now - timedelta(hours=2)).isoformat(),
                    "fuel_level": 185.0,
                },
                require_vehicle_mapping=True,
                create_dlq_row=True,
            )
            assert q_res["status"] == "quarantined"
            assert q_res["failure_stage"] == "UNMAPPED_DEVICE"
            await session.commit()

            # List DLQ via REST API
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                dlq_list = await client.get(
                    f"/api/v1/telematics/dlq?status=QUARANTINED&device_id={data['imei_unmapped']}",
                    headers={"Authorization": f"Bearer {data['tok_mgr_a']}"},
                )
                assert dlq_list.status_code == 200
                assert dlq_list.json()["total_count"] == 1

            # Map asset to veh_a and replay via /dlq/replay endpoint
            asset_obj = await session.get(Asset, data["asset_unmapped_id"])
            asset_obj.current_vehicle_id = data["veh_a_id"]
            await session.commit()

            wt_mock = AsyncMock(return_value=[])
            with patch("services.watchtower_service.WatchtowerService.evaluate_and_dispatch", new=wt_mock):
                async with AsyncClient(transport=transport, base_url="http://test") as client:
                    replay_res = await client.post(
                        "/api/v1/telematics/dlq/replay",
                        headers={"Authorization": f"Bearer {data['tok_mgr_a']}"},
                        json={"device_id": data["imei_unmapped"], "limit": 50},
                    )
                    assert replay_res.status_code == 200, replay_res.text
                    rbody = replay_res.json()
                    assert rbody["attempted"] == 1
                    assert rbody["replayed_count"] == 1
                    assert rbody["failed_count"] == 0
                    assert wt_mock.await_count == 0

            dlq_item = (
                await session.execute(
                    select(TelemetryDeadLetterItem).where(
                        TelemetryDeadLetterItem.company_id == data["comp_a_id"],
                        TelemetryDeadLetterItem.device_id == data["imei_unmapped"],
                    )
                )
            ).scalar_one()
            assert dlq_item.status == "REPLAYED"
            assert dlq_item.replayed_at is not None

            # 2) Corrupt live projections manually, add a newer OES event, and rebuild cleanly
            newer_ev = OperationalEvent(
                id=uuid.uuid4(),
                company_id=data["comp_a_id"],
                event_type=EventType.POSITION_RECORDED,
                entity_type=EntityType.VEHICLE,
                entity_id=str(data["veh_a_id"]),
                occurred_at=now - timedelta(minutes=30),
                capture_method="TELEMATICS",
                verification_status="VERIFIED",
                payload={"latitude": 28.9999, "longitude": 77.9999, "fuel_level": 162.5},
            )
            session.add(newer_ev)
            await session.flush()
            fs = (
                await session.execute(select(FuelState).where(FuelState.vehicle_id == data["veh_a_id"]))
            ).scalar_one()
            fs.current_level = 999.0  # stale/corrupted
            await session.commit()

            async with AsyncClient(transport=transport, base_url="http://test") as client:
                reb = await client.post(
                    f"/api/v1/telematics/vehicles/{data['veh_a_id']}/rebuild-projections",
                    headers={"Authorization": f"Bearer {data['tok_mgr_a']}"},
                    json={"from_timestamp": (now - timedelta(hours=3)).isoformat()},
                )
                assert reb.status_code == 200, reb.text
                rb_data = reb.json()
                assert rb_data["events_replayed"] == 2
                assert rb_data["current_latitude"] == pytest.approx(28.9999)
                assert rb_data["current_longitude"] == pytest.approx(77.9999)
                assert rb_data["current_fuel_level"] == pytest.approx(162.5)
    finally:
        await _cleanup_tenants(company_ids, [data["imei_a"], data["imei_unmapped"]])


@pytest.mark.asyncio
async def test_telematics_dlq_rbac_and_cross_tenant_isolation():
    """5a) Enforces 403 for DRIVER role and 404 cross-tenant isolation on /api/v1/telematics/*."""
    data = await _seed_telemetry_tenants()
    company_ids = [data["comp_a_id"], data["comp_b_id"]]
    now = datetime.now(timezone.utc)

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            assert (
                await client.get(
                    "/api/v1/telematics/dlq",
                    headers={"Authorization": f"Bearer {data['tok_drv_a']}"},
                )
            ).status_code == 403
            assert (
                await client.post(
                    "/api/v1/telematics/dlq/replay",
                    headers={"Authorization": f"Bearer {data['tok_drv_a']}"},
                )
            ).status_code == 403
            assert (
                await client.post(
                    f"/api/v1/telematics/vehicles/{data['veh_a_id']}/rebuild-projections",
                    headers={"Authorization": f"Bearer {data['tok_drv_a']}"},
                    json={"from_timestamp": now.isoformat()},
                )
            ).status_code == 403

            # Cross-tenant manager gets 404 rebuilding Tenant A vehicle projections
            cross = await client.post(
                f"/api/v1/telematics/vehicles/{data['veh_a_id']}/rebuild-projections",
                headers={"Authorization": f"Bearer {data['tok_mgr_b']}"},
                json={"from_timestamp": now.isoformat()},
            )
            assert cross.status_code == 404
    finally:
        await _cleanup_tenants(company_ids, [data["imei_a"], data["imei_unmapped"]])


def test_alembic_telemetry_dlq_offline_rls_sql(monkeypatch, capsys):
    """
    5b) Verify Alembic offline PostgreSQL SQL upgrade/downgrade emits strict RLS on
        `telemetry_dead_letter_queue` and creates `external_event_key` unique index.
    """
    backend_dir = Path(__file__).resolve().parents[2]
    alembic_ini = backend_dir / "alembic.ini"
    monkeypatch.setenv("OVERRIDE_DATABASE_URL", "postgresql://user:pass@localhost:5432/fleetguard")

    cfg_up = Config(str(alembic_ini))
    cfg_up.config_file_name = None
    cfg_up.set_main_option("script_location", str(backend_dir / "migrations"))
    command.upgrade(cfg_up, "d3e4f5a6b7c8:e4f5a6b7c8d9", sql=True)
    up_sql = capsys.readouterr().out

    assert "CREATE TABLE telemetry_dead_letter_queue" in up_sql
    assert "ALTER TABLE telemetry_dead_letter_queue ENABLE ROW LEVEL SECURITY;" in up_sql
    assert "ALTER TABLE telemetry_dead_letter_queue FORCE ROW LEVEL SECURITY;" in up_sql
    assert (
        "CREATE POLICY tenant_isolation_telemetry_dlq ON telemetry_dead_letter_queue"
        in up_sql
    )
    assert "uq_operational_events_company_external_key" in up_sql
    assert "current_setting('app.current_company_id', true)" in up_sql
    assert "WITH CHECK" in up_sql

    cfg_down = Config(str(alembic_ini))
    cfg_down.config_file_name = None
    cfg_down.set_main_option("script_location", str(backend_dir / "migrations"))
    command.downgrade(cfg_down, "e4f5a6b7c8d9:d3e4f5a6b7c8", sql=True)
    down_sql = capsys.readouterr().out

    assert (
        "DROP POLICY IF EXISTS tenant_isolation_telemetry_dlq ON telemetry_dead_letter_queue;"
        in down_sql
    )
    assert "ALTER TABLE telemetry_dead_letter_queue NO FORCE ROW LEVEL SECURITY;" in down_sql
    assert "ALTER TABLE telemetry_dead_letter_queue DISABLE ROW LEVEL SECURITY;" in down_sql
    assert "DROP TABLE telemetry_dead_letter_queue;" in down_sql
