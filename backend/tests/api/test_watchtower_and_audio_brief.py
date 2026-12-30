"""
Tests for FleetGuard Watchtower Engine and Cached Hinglish Morning Audio Brief:
1. Watchtower fires STATIONARY_FUEL_DROP & SILENT_GPS (plus DRIVER_INCIDENT &
   UNLOADING_DETENTION) with PII-free payloads and valid fleetguard:// deep-links,
   then suppresses duplicate fires within the 4-hour Redis cooldown window.
2. Watchtower suppresses alerts when an active SNOOZED or RESOLVED FindingResolution
   exists for the same finding_key (and resumes after snooze expiry).
3. GET /api/v1/copilot/morning-briefing/audio?lang=hinglish builds the deterministic
   Hinglish script (including pending approval count), returns audio/mpeg with
   X-Audio-Cache: MISS then HIT (synthesize_speech invoked once), and isolates
   Redis cache keys strictly by company_id.
4. Enforces 403 for DRIVER role on /morning-briefing/audio while supporting both
   Authorization: Bearer and HttpOnly cookies for managers.
"""

from __future__ import annotations

import re
import uuid
from datetime import date, datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

import database
from config import settings
from infrastructure.llm.openai_provider import OpenAIProvider
from main import app
from models.approval_queue import CopilotApprovalQueueItem
from models.auth_session import AuthSession
from models.company import Company, CompanyStatus
from models.driver_domain import Driver, DriverStatus
from models.expense_domain import Expense, ExpenseCategory, ExpenseStatus
from models.fuel_domain import FuelSource, FuelState, FuelStateReliability
from models.fuel_log import FuelLog
from models.location_tracking import LocationSource, VehicleCurrentLocation, VehicleLocation
from models.maintenance_domain import MaintenanceRecord, MaintenanceStatus
from models.operational_memory import FindingResolution
from models.trip_domain import Trip, TripStatus
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from services.cache_service import cache_service
from services.morning_briefing_service import (
    MorningBriefingService,
    normalize_text_for_indian_tts,
)
from services.watchtower_service import (
    WATCHTOWER_COOLDOWN_SECONDS,
    WatchtowerService,
)
from utils.security import create_access_token, hash_password

_UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)


class FakeAsyncRedis:
    """In-memory async Redis stub enforcing NX/EX semantics and tracking TTLs."""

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


async def _cleanup_tenants(company_ids: list[int]) -> None:
    if not company_ids:
        return
    async with database.async_session_factory() as session:
        await session.execute(
            delete(FindingResolution).where(FindingResolution.company_id.in_(company_ids))
        )
        await session.execute(
            delete(CopilotApprovalQueueItem).where(
                CopilotApprovalQueueItem.company_id.in_(company_ids)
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
            await session.execute(delete(FuelLog).where(FuelLog.vehicle_id.in_(vehicle_ids)))
            await session.execute(delete(FuelState).where(FuelState.vehicle_id.in_(vehicle_ids)))

        await session.execute(
            delete(VehicleLocation).where(VehicleLocation.company_id.in_(company_ids))
        )
        await session.execute(
            delete(MaintenanceRecord).where(MaintenanceRecord.company_id.in_(company_ids))
        )
        await session.execute(delete(Expense).where(Expense.company_id.in_(company_ids)))
        await session.execute(delete(Trip).where(Trip.company_id.in_(company_ids)))
        await session.execute(delete(Vehicle).where(Vehicle.company_id.in_(company_ids)))
        await session.execute(delete(Driver).where(Driver.company_id.in_(company_ids)))
        await session.execute(delete(AuthSession).where(AuthSession.company_id.in_(company_ids)))
        await session.execute(delete(User).where(User.company_id.in_(company_ids)))
        await session.execute(delete(Company).where(Company.id.in_(company_ids)))
        await session.commit()


async def _seed_watchtower_tenants():
    uid = uuid.uuid4().hex[:8]
    digits = f"{uuid.uuid4().int % 9000 + 1000}"
    now = datetime.now(timezone.utc)
    today = date.today()
    jti_mgr_a = uuid.uuid4().hex
    jti_drv_a = uuid.uuid4().hex
    jti_mgr_b = uuid.uuid4().hex

    reg_a_fuel = f"UP-16-WT-{digits}"
    reg_a_silent = f"DL-01-WT-{digits}"
    reg_b = f"MH-12-WT-{digits}"
    driver_phone = f"+9198765{digits[:5]}"
    raw_event_uuid = str(uuid.uuid4())

    async with database.async_session_factory() as session:
        comp_a = Company(
            company_name=f"Watchtower A {uid}",
            owner_name="Owner A",
            mobile_number=f"+91940{uid[:7]}",
            email=f"wt_a_{uid}@test.local",
            status=CompanyStatus.ACTIVE,
        )
        comp_b = Company(
            company_name=f"Watchtower B {uid}",
            owner_name="Owner B",
            mobile_number=f"+91941{uid[:7]}",
            email=f"wt_b_{uid}@test.local",
            status=CompanyStatus.ACTIVE,
        )
        session.add_all([comp_a, comp_b])
        await session.flush()

        mgr_a = User(
            company_id=comp_a.id,
            full_name="Manager A",
            email=f"mgr_wt_a_{uid}@test.local",
            mobile_number=f"+91942{uid[:7]}",
            password_hash=hash_password("Pass#1234"),
            role=UserRole.FLEET_MANAGER,
            is_active=True,
        )
        drv_user_a = User(
            company_id=comp_a.id,
            full_name="Driver A",
            email=f"drv_wt_a_{uid}@test.local",
            mobile_number=driver_phone,
            password_hash=hash_password("Pass#1234"),
            role=UserRole.DRIVER,
            user_type="DRIVER",
            is_active=True,
        )
        mgr_b = User(
            company_id=comp_b.id,
            full_name="Manager B",
            email=f"mgr_wt_b_{uid}@test.local",
            mobile_number=f"+91943{uid[:7]}",
            password_hash=hash_password("Pass#1234"),
            role=UserRole.FLEET_MANAGER,
            is_active=True,
        )
        session.add_all([mgr_a, drv_user_a, mgr_b])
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
                user_id=drv_user_a.id,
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

        drv_a = Driver(
            company_id=comp_a.id,
            user_id=drv_user_a.id,
            name="Suresh Driver",
            phone_number=driver_phone,
            status=DriverStatus.ACTIVE,
        )
        veh_a_fuel = Vehicle(
            company_id=comp_a.id,
            registration_number=reg_a_fuel,
            make="Tata",
            model="Prima",
            status=VehicleStatus.ACTIVE,
            tank_capacity=400.0,
            last_service_date=now - timedelta(days=200),
            maintenance_interval_days=90,
            insurance_expiry=today + timedelta(days=2),
        )
        veh_a_silent = Vehicle(
            company_id=comp_a.id,
            registration_number=reg_a_silent,
            make="Eicher",
            model="Pro",
            status=VehicleStatus.ACTIVE,
            tank_capacity=300.0,
        )
        veh_b = Vehicle(
            company_id=comp_b.id,
            registration_number=reg_b,
            make="Ashok",
            model="Leyland",
            status=VehicleStatus.ACTIVE,
            tank_capacity=400.0,
        )
        session.add_all([drv_a, veh_a_fuel, veh_a_silent, veh_b])
        await session.flush()

        # 1) Stationary fuel drop on veh_a_fuel (>20L drop while speed==0 for 25 mins)
        session.add_all([
            FuelLog(
                vehicle_id=veh_a_fuel.id,
                timestamp=now - timedelta(minutes=25),
                raw_level=240.0,
                filtered_level=240.0,
                expected_level=240.0,
                speed=0.0,
                latitude=28.5355,
                longitude=77.3910,
            ),
            FuelLog(
                vehicle_id=veh_a_fuel.id,
                timestamp=now - timedelta(minutes=2),
                raw_level=210.0,
                filtered_level=210.0,
                expected_level=240.0,
                speed=0.0,
                latitude=28.5355,
                longitude=77.3910,
            ),
            FuelState(
                vehicle_id=veh_a_fuel.id,
                current_level=210.0,
                source=FuelSource.SENSOR,
                reliability=FuelStateReliability.HIGH,
                last_operational_event_id=raw_event_uuid,
                last_updated_at=now - timedelta(minutes=2),
            ),
        ])

        # 2) Silent GPS + Unloading Detention setup
        trip_silent = Trip(
            trip_id=f"TRP-SIL-{uid}",
            company_id=comp_a.id,
            vehicle_id=veh_a_silent.id,
            driver_id=drv_a.id,
            status=TripStatus.IN_PROGRESS,
            origin_location="Delhi",
            destination_location="Jaipur",
            destination_lat=26.9124,
            destination_lng=75.7873,
            actual_start_time=now - timedelta(hours=36),
        )
        # Tenant B vehicle with stationary drop (must NOT alert Tenant A)
        session.add_all([
            FuelLog(
                vehicle_id=veh_b.id,
                timestamp=now - timedelta(minutes=30),
                raw_level=250.0,
                filtered_level=250.0,
                expected_level=250.0,
                speed=0.0,
                latitude=19.0760,
                longitude=72.8777,
            ),
            FuelLog(
                vehicle_id=veh_b.id,
                timestamp=now - timedelta(minutes=1),
                raw_level=200.0,
                filtered_level=200.0,
                expected_level=250.0,
                speed=0.0,
                latitude=19.0760,
                longitude=72.8777,
            ),
        ])
        session.add(trip_silent)
        await session.flush()

        session.add(
            VehicleCurrentLocation(
                vehicle_id=veh_a_silent.id,
                source=LocationSource.HARDWARE_GPS,
                latitude=27.5,
                longitude=76.5,
                speed=40.0,
                last_timestamp=now - timedelta(hours=28),
                last_received_at=now - timedelta(hours=28),
            )
        )

        await session.commit()

    return {
        "comp_a_id": comp_a.id,
        "comp_b_id": comp_b.id,
        "mgr_a_id": mgr_a.id,
        "drv_a_id": drv_a.id,
        "veh_a_fuel_id": veh_a_fuel.id,
        "veh_a_silent_id": veh_a_silent.id,
        "veh_b_id": veh_b.id,
        "trip_silent_id": trip_silent.id,
        "reg_a_fuel": reg_a_fuel,
        "reg_a_silent": reg_a_silent,
        "reg_b": reg_b,
        "driver_phone": driver_phone,
        "raw_event_uuid": raw_event_uuid,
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
                "sub": str(drv_user_a.id),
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
async def test_watchtower_fires_pii_free_alerts_and_respects_redis_cooldown():
    """
    1) Fires STATIONARY_FUEL_DROP and SILENT_GPS (isolated to Tenant A) with
       PII-free push/WS text and fleetguard:// deep-links, then suppresses
       duplicates for 4h via atomic Redis SET NX EX cooldown keys.
    """
    data = await _seed_watchtower_tenants()
    company_ids = [data["comp_a_id"], data["comp_b_id"]]
    fake_redis = FakeAsyncRedis()
    ws_mock = AsyncMock()
    push_mock = AsyncMock()

    try:
        async with database.async_session_factory() as session:
            wt = WatchtowerService(
                db=session,
                company_id=data["comp_a_id"],
                redis_client=fake_redis,
                ws_broadcaster=ws_mock,
                push_notifier=push_mock,
            )
            first_alerts = await wt.evaluate_and_dispatch()
            rules_fired = {a.rule for a in first_alerts}
            assert rules_fired == {"STATIONARY_FUEL_DROP", "SILENT_GPS"}

            # Tenant B vehicle must never appear in Tenant A alerts
            assert all(a.vehicle_id != data["veh_b_id"] for a in first_alerts)

            fuel_alert = next(a for a in first_alerts if a.rule == "STATIONARY_FUEL_DROP")
            assert fuel_alert.vehicle_id == data["veh_a_fuel_id"]
            assert fuel_alert.vehicle_reg == data["reg_a_fuel"]
            assert (
                fuel_alert.deep_link
                == f"fleetguard://copilot?vehicle_id={data['veh_a_fuel_id']}"
                f"&prompt=Investigate+stationary+fuel+drop+on+{data['reg_a_fuel']}"
            )
            assert fuel_alert.citation_event_id == data["raw_event_uuid"]

            silent_alert = next(a for a in first_alerts if a.rule == "SILENT_GPS")
            assert silent_alert.deep_link == f"fleetguard://vehicles/{data['veh_a_silent_id']}"

            # Verify PII & UUID hygiene across WS and Push payloads
            assert ws_mock.await_count == 2
            for call in ws_mock.await_args_list:
                room, event_name, payload = call.args
                assert room == f"company:{data['comp_a_id']}:owners"
                assert event_name == "watchtower.alert"
                assert data["driver_phone"] not in payload["title"]
                assert data["driver_phone"] not in payload["body"]
                assert not _UUID_RE.search(payload["title"])
                assert not _UUID_RE.search(payload["body"])

            assert push_mock.await_count == 2
            for call in push_mock.await_args_list:
                push_payload = call.args[0]
                assert "citation_event_id" not in push_payload
                serialized = str(push_payload)
                assert data["driver_phone"] not in serialized
                assert not _UUID_RE.search(push_payload["body"])

            # Verify 4h company-prefixed Redis cooldown keys
            fuel_key = f"company:{data['comp_a_id']}:watchtower:STATIONARY_FUEL_DROP:{data['veh_a_fuel_id']}"
            silent_key = f"company:{data['comp_a_id']}:watchtower:SILENT_GPS:{data['veh_a_silent_id']}"
            assert fuel_key in fake_redis.store
            assert fake_redis.store[fuel_key][1] == WATCHTOWER_COOLDOWN_SECONDS
            assert silent_key in fake_redis.store
            assert fake_redis.store[silent_key][1] == WATCHTOWER_COOLDOWN_SECONDS

            # Second immediate evaluation must suppress all alerts via Redis cooldown
            second_alerts = await wt.evaluate_and_dispatch()
            assert second_alerts == []
            assert ws_mock.await_count == 2
            assert push_mock.await_count == 2
    finally:
        await _cleanup_tenants(company_ids)


@pytest.mark.asyncio
async def test_watchtower_unloading_detention_and_operational_memory_suppression():
    """
    2) Watchtower suppresses alerts when FindingResolution is SNOOZED (future)
       or RESOLVED, and resumes once snooze expires; also verifies UNLOADING_DETENTION
       and DRIVER_INCIDENT rules.
    """
    data = await _seed_watchtower_tenants()
    company_ids = [data["comp_a_id"], data["comp_b_id"]]
    fake_redis = FakeAsyncRedis()
    ws_mock = AsyncMock()
    now = datetime.now(timezone.utc)

    try:
        async with database.async_session_factory() as session:
            # Seed UNLOADING_DETENTION on a dedicated vehicle/trip + a PENDING DRIVER_INCIDENT
            veh_det = Vehicle(
                company_id=data["comp_a_id"],
                registration_number=f"RJ-14-WT-{uuid.uuid4().hex[:4].upper()}",
                make="Tata",
                model="Signa",
                status=VehicleStatus.ACTIVE,
                tank_capacity=350.0,
            )
            session.add(veh_det)
            await session.flush()

            trip_det = Trip(
                trip_id=f"TRP-DET-{uuid.uuid4().hex[:6]}",
                company_id=data["comp_a_id"],
                vehicle_id=veh_det.id,
                driver_id=data["drv_a_id"],
                status=TripStatus.IN_PROGRESS,
                origin_location="Gurugram",
                destination_location="Jaipur",
                destination_lat=26.9124,
                destination_lng=75.7873,
                actual_start_time=now - timedelta(hours=14),
            )
            session.add(trip_det)
            await session.flush()

            # Inside destination geofence for 7.5 hours without UNLOADING_DONE
            session.add_all([
                VehicleLocation(
                    company_id=data["comp_a_id"],
                    vehicle_id=veh_det.id,
                    driver_id=data["drv_a_id"],
                    latitude=26.9125,
                    longitude=75.7874,
                    speed=0.0,
                    timestamp=now - timedelta(hours=7, minutes=30),
                    source=LocationSource.HARDWARE_GPS,
                    event_fingerprint=uuid.uuid4().hex,
                ),
                VehicleCurrentLocation(
                    vehicle_id=veh_det.id,
                    source=LocationSource.HARDWARE_GPS,
                    latitude=26.9125,
                    longitude=75.7874,
                    speed=0.0,
                    last_timestamp=now - timedelta(minutes=5),
                    last_received_at=now - timedelta(minutes=5),
                ),
            ])

            inc_item = CopilotApprovalQueueItem(
                id=uuid.uuid4(),
                company_id=data["comp_a_id"],
                submission_type="INCIDENT_REPORT",
                status="PENDING",
                driver_id=data["drv_a_id"],
                vehicle_id=veh_det.id,
                trip_id=trip_det.id,
                source_channel="DRIVER_APP_CAMERA",
                draft_payload={
                    "title": "Brake pad warning",
                    "description": f"Driver called {data['driver_phone']} from highway",
                    "priority": "high",
                },
                idempotency_key=f"inc-{uuid.uuid4().hex[:8]}",
            )
            session.add(inc_item)

            # Snooze STATIONARY_FUEL_DROP until +2 days & RESOLVE SILENT_GPS
            fuel_fkey = f"watchtower:STATIONARY_FUEL_DROP:{data['veh_a_fuel_id']}"
            silent_fkey = f"watchtower:SILENT_GPS:{data['veh_a_silent_id']}"
            res_snooze = FindingResolution(
                id=uuid.uuid4(),
                company_id=data["comp_a_id"],
                finding_key=fuel_fkey,
                domain="fuel",
                entity_type="vehicle",
                entity_id=str(data["veh_a_fuel_id"]),
                status="SNOOZED",
                reason_note="Workshop calibration",
                snooze_until=now + timedelta(days=2),
                created_by=data["mgr_a_id"],
            )
            res_resolved = FindingResolution(
                id=uuid.uuid4(),
                company_id=data["comp_a_id"],
                finding_key=silent_fkey,
                domain="trip",
                entity_type="vehicle",
                entity_id=str(data["veh_a_silent_id"]),
                status="RESOLVED",
                reason_note="Device replaced",
                created_by=data["mgr_a_id"],
            )
            session.add_all([res_snooze, res_resolved])
            await session.commit()

            wt = WatchtowerService(
                db=session,
                company_id=data["comp_a_id"],
                redis_client=fake_redis,
                ws_broadcaster=ws_mock,
            )
            dispatched = await wt.evaluate_and_dispatch(now=now)
            rules_dispatched = {a.rule for a in dispatched}
            assert rules_dispatched == {"UNLOADING_DETENTION", "DRIVER_INCIDENT"}

            det_alert = next(a for a in dispatched if a.rule == "UNLOADING_DETENTION")
            assert det_alert.deep_link == f"fleetguard://trips/{trip_det.id}"

            inc_alert = next(a for a in dispatched if a.rule == "DRIVER_INCIDENT")
            assert inc_alert.deep_link == f"fleetguard://approvals/{inc_item.id}"
            assert data["driver_phone"] not in inc_alert.body

            # Confirm snoozed fuel drop did NOT burn Redis cooldown
            fuel_cd_key = f"company:{data['comp_a_id']}:watchtower:STATIONARY_FUEL_DROP:{data['veh_a_fuel_id']}"
            assert fuel_cd_key not in fake_redis.store

            # Expire snooze -> STATIONARY_FUEL_DROP resumes and fires; RESOLVED SILENT_GPS stays suppressed
            res_snooze.snooze_until = now - timedelta(minutes=5)
            await session.commit()

            resumed = await wt.evaluate_and_dispatch(now=now)
            assert [a.rule for a in resumed] == ["STATIONARY_FUEL_DROP"]
    finally:
        await _cleanup_tenants(company_ids)


@pytest.mark.asyncio
async def test_morning_briefing_audio_deterministic_hinglish_caching_and_rbac():
    """
    3) GET /api/v1/copilot/morning-briefing/audio?lang=hinglish builds deterministic
       Hinglish script with pending approvals count, caches MP3 bytes per company_id
       with X-Audio-Cache MISS/HIT, enforces 403 for DRIVER, and returns all-clear
       greeting when 0 exceptions & 0 pending approvals exist.
    """
    data = await _seed_watchtower_tenants()
    company_ids = [data["comp_a_id"], data["comp_b_id"]]
    fake_redis = FakeAsyncRedis()
    orig_redis = cache_service.redis_client
    now = datetime.now(timezone.utc)

    try:
        cache_service.redis_client = fake_redis

        # Seed overdue MaintenanceRecord + Fuel Expenses + 2 PENDING approval queue items in Tenant A
        async with database.async_session_factory() as session:
            session.add(
                MaintenanceRecord(
                    business_id=f"MNT-WT-{uuid.uuid4().hex[:6]}",
                    company_id=data["comp_a_id"],
                    vehicle_id=data["veh_a_fuel_id"],
                    service_type="Engine Overhaul",
                    description="Overdue major service",
                    status=MaintenanceStatus.SCHEDULED,
                    cost=15000.0,
                    scheduled_date=now - timedelta(days=5),
                )
            )
            session.add_all([
                Expense(
                    business_id=f"EXP-WT-1-{uuid.uuid4().hex[:6]}",
                    company_id=data["comp_a_id"],
                    vehicle_id=data["veh_a_fuel_id"],
                    category=ExpenseCategory.FUEL,
                    amount=22000.0,
                    expense_date=now - timedelta(days=1),
                    status=ExpenseStatus.APPROVED,
                    origin_type="manual",
                    origin_id="wt-seed-1",
                ),
                Expense(
                    business_id=f"EXP-WT-2-{uuid.uuid4().hex[:6]}",
                    company_id=data["comp_a_id"],
                    vehicle_id=data["veh_a_fuel_id"],
                    category=ExpenseCategory.FUEL,
                    amount=5000.0,
                    expense_date=now - timedelta(days=10),
                    status=ExpenseStatus.APPROVED,
                    origin_type="manual",
                    origin_id="wt-seed-2",
                ),
            ])
            for idx in range(2):
                session.add(
                    CopilotApprovalQueueItem(
                        id=uuid.uuid4(),
                        company_id=data["comp_a_id"],
                        submission_type="FUEL_RECEIPT",
                        status="PENDING",
                        driver_id=data["drv_a_id"],
                        vehicle_id=data["veh_a_fuel_id"],
                        source_channel="DRIVER_APP_CAMERA",
                        draft_payload={"amount_inr": 2500.0 + idx},
                        idempotency_key=f"audio-pending-{idx}-{uuid.uuid4().hex[:6]}",
                    )
                )
            await session.commit()

        synth_calls = []

        class _FakeGtts:
            def __init__(self, text, lang="en", tld="co.in", slow=False, **_kwargs):
                synth_calls.append({"provider": "gtts", "text": text, "lang": lang, "tld": tld, "slow": slow})

            def write_to_fp(self, fp):
                fp.write(b"ID3_GTTS_MP3_BYTES")

        orig_google_tts_key = getattr(settings, "GOOGLE_TTS_API_KEY", None)
        orig_openai_key = settings.OPENAI_API_KEY
        settings.GOOGLE_TTS_API_KEY = None
        settings.OPENAI_API_KEY = ""

        try:
            with patch("gtts.gTTS", _FakeGtts):
                transport = ASGITransport(app=app)
                async with AsyncClient(transport=transport, base_url="http://test") as client:
                    # DRIVER -> 403 Forbidden
                    drv_res = await client.get(
                        "/api/v1/copilot/morning-briefing/audio?lang=hinglish",
                        headers={"Authorization": f"Bearer {data['tok_drv_a']}"},
                    )
                    assert drv_res.status_code == 403

                    # Tenant A 1st call -> MISS (zero-key gTTS fallback works with both keys unset)
                    res1 = await client.get(
                        "/api/v1/copilot/morning-briefing/audio?lang=hinglish",
                        headers={"Authorization": f"Bearer {data['tok_mgr_a']}"},
                    )

                    assert res1.status_code == 200, res1.text
                    assert res1.headers["content-type"].startswith("audio/mpeg")
                    assert res1.headers.get("X-Audio-Cache") == "MISS"
                    assert res1.content == b"ID3_GTTS_MP3_BYTES"
                    assert len(synth_calls) == 1
                    assert synth_calls[0]["lang"] == "hi"
                    assert synth_calls[0]["tld"] == "co.in"

                    spoken_script = synth_calls[0]["text"]
                    assert "Namaste!" in spoken_script
                    assert "2,501 rupaye" in spoken_script or "2,500 rupaye" in spoken_script
                    assert "hold ke liye ready hai" in spoken_script

                    # Verify text endpoint includes matching today_script
                    text_res = await client.get(
                        "/api/v1/copilot/morning-briefing",
                        headers={"Authorization": f"Bearer {data['tok_mgr_a']}"},
                    )
                    assert text_res.status_code == 200
                    text_body = text_res.json()
                    assert text_body.get("today_script")
                    assert "hold ke liye ready hai" in text_body["today_script"]

                    # Tenant A 2nd call -> HIT (gTTS NOT called again)
                    res2 = await client.get(
                        "/api/v1/copilot/morning-briefing/audio?lang=hinglish",
                        headers={"Authorization": f"Bearer {data['tok_mgr_a']}"},
                    )
                    assert res2.status_code == 200
                    assert res2.headers.get("X-Audio-Cache") == "HIT"
                    assert res2.content == b"ID3_GTTS_MP3_BYTES"
                    assert len(synth_calls) == 1

                    # Cookie auth on Tenant A also hits cache cleanly
                    res_cookie = await client.get(
                        "/api/v1/copilot/morning-briefing/audio?lang=hinglish",
                        cookies={settings.AUTH_COOKIE_NAME: data["tok_mgr_a"]},
                    )
                    assert res_cookie.status_code == 200
                    assert res_cookie.headers.get("X-Audio-Cache") == "HIT"
                    assert len(synth_calls) == 1

                    # Tenant B (0 exceptions, 0 pending approvals) -> separate tenant cache key & all-clear Hinglish
                    res_b = await client.get(
                        "/api/v1/copilot/morning-briefing/audio?lang=hinglish",
                        headers={"Authorization": f"Bearer {data['tok_mgr_b']}"},
                    )
                    assert res_b.status_code == 200
                    assert res_b.headers.get("X-Audio-Cache") == "MISS"
                    assert len(synth_calls) == 2

                    script_b = synth_calls[1]["text"]
                    assert "Namaste!" in script_b
                    assert "koi pending bill ya cash leak alert nahi hai" in script_b

                    # English language routes to lang='en' with tld='co.in'
                    res_en = await client.get(
                        "/api/v1/copilot/morning-briefing/audio?lang=en",
                        headers={"Authorization": f"Bearer {data['tok_mgr_b']}"},
                    )
                    assert res_en.status_code == 200
                    assert res_en.headers.get("X-Audio-Cache") == "MISS"
                    assert len(synth_calls) == 3
                    assert synth_calls[2]["lang"] == "en"
                    assert synth_calls[2]["tld"] == "co.in"
        finally:
            settings.GOOGLE_TTS_API_KEY = orig_google_tts_key
            settings.OPENAI_API_KEY = orig_openai_key

        yyyy_mm_dd = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        keys_a = [
            k
            for k in fake_redis.store
            if k.startswith(f"company:{data['comp_a_id']}:brief_audio:{yyyy_mm_dd}:hinglish:")
        ]
        keys_b = [
            k
            for k in fake_redis.store
            if k.startswith(f"company:{data['comp_b_id']}:brief_audio:{yyyy_mm_dd}:hinglish:")
        ]
        assert len(keys_a) == 1
        assert len(keys_b) == 1
        assert fake_redis.store[keys_a[0]][1] == 6 * 3600

        # English template sanity check
        en_script = MorningBriefingService.build_audio_script(
            await _empty_briefing(),
            pending_approvals_count=1,
            lang="en",
        )
        assert "1 driver bill is pending approval" in en_script
    finally:
        cache_service.redis_client = orig_redis
        await _cleanup_tenants(company_ids)


async def _empty_briefing():
    from schemas.copilot import MorningBriefingResponse

    return MorningBriefingResponse(
        generated_at=datetime.now(timezone.utc),
        total_exceptions=0,
        total_estimated_inr_at_risk=0.0,
        suppressed_count=0,
        headline="All nominal.",
        items=[],
    )


def test_normalize_text_for_indian_tts():
    raw = "HR55 AB 1422 par ₹4,850 ka diesel leak hai. Dehradun → Delhi • HR55AB1422"
    normalized = normalize_text_for_indian_tts(raw)
    assert "4,850 rupaye" in normalized
    assert "H R 55, A B 14 22" in normalized
    assert "Dehradun se Delhi," in normalized


def test_build_today_audio_script_all_card_types_and_empty():
    from schemas.owner_today import TodayActionCard, TodayFeedResponse, TodaySummary

    populated_feed = TodayFeedResponse(
        summary=TodaySummary(
            leaks_caught_mtd_inr=14200,
            pending_count=3,
            active_trucks=4,
            total_trucks=5,
            briefing_audio_url="/api/v1/copilot/morning-briefing/audio?lang=hinglish",
            briefing_preview_text="Preview",
        ),
        action_cards=[
            TodayActionCard(
                id="c1",
                card_type="FUEL_LEAK",
                title="HR55 AB 1422 • Ramesh • ₹4,850",
                explanation="Excess fuel claimed",
                rupee_impact=4850,
            ),
            TodayActionCard(
                id="c2",
                card_type="GPS_DROPOUT",
                title="DL1GC4821 • Suresh • GPS Offline 3h",
                explanation="No ping for 3h",
                rupee_impact=0,
            ),
            TodayActionCard(
                id="c3",
                card_type="SETTLEMENT_READY",
                title="UP16 AB 9911 • Mohan • ₹1,500",
                explanation="POD uploaded",
                rupee_impact=1500,
            ),
        ],
    )
    hi_script = MorningBriefingService.build_today_audio_script(populated_feed, lang="hinglish")
    assert "5 mein se 4 gaadiyaan chal rahi hain" in hi_script
    assert "₹14,200 ka leakage roka gaya hai" in hi_script
    assert "HR55 AB 1422 par ₹4,850 ka extra diesel bill hold ke liye ready hai" in hi_script
    assert "DL1GC4821 ka GPS signal band hai ya gaadi ruki hui hai" in hi_script
    assert "UP16 AB 9911 ka ₹1,500 ka trip khata settlement approval ke liye ready hai" in hi_script

    en_script = MorningBriefingService.build_today_audio_script(populated_feed, lang="en")
    assert "4 of your 5 trucks are running today" in en_script
    assert "HR55 AB 1422 has a ₹4,850 fuel bill flagged to hold" in en_script

    empty_feed = TodayFeedResponse(
        summary=TodaySummary(
            leaks_caught_mtd_inr=0,
            pending_count=0,
            active_trucks=3,
            total_trucks=5,
            briefing_preview_text="All clear",
        ),
        action_cards=[],
    )
    clear_hi = MorningBriefingService.build_today_audio_script(empty_feed, lang="hinglish")
    assert "Aaj koi pending bill ya cash leak alert nahi hai" in clear_hi


@pytest.mark.asyncio
async def test_google_cloud_tts_primary_gtts_fallback_and_double_failure_503(monkeypatch):
    """
    Verify:
      1) When GOOGLE_TTS_API_KEY is set, Google Cloud TTS REST API is called first
         with Neural2 Indian voices and returns decoded audio/mpeg MP3 bytes.
      2) When Google Cloud TTS errors, synthesize_speech falls back cleanly to gTTS.
      3) When both Google Cloud TTS and gTTS fail, audio endpoint returns HTTP 503.
      4) GEMINI_API_KEY powers OpenAIProvider & AIExtractionService cleanly when OPENAI_API_KEY="".
      5) today-feed still advertises briefing_audio_url when OPENAI_API_KEY="".
    """
    import base64
    from services.ai_extraction_service import AIExtractionService

    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-gemini-key")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    monkeypatch.setattr(settings, "LLM_BASE_URL", None)
    monkeypatch.setattr(settings, "OPENAI_MODEL", "gpt-4o")

    provider = OpenAIProvider()
    assert provider.client is not None
    assert "generativelanguage.googleapis.com" in str(provider.client.base_url)
    assert provider.model == "gemini-3.5-flash-lite"

    extractor = AIExtractionService()
    assert extractor.is_available is True
    assert "generativelanguage.googleapis.com" in str(extractor.client.base_url)

    data = await _seed_watchtower_tenants()
    company_ids = [data["comp_a_id"], data["comp_b_id"]]
    fake_redis = FakeAsyncRedis()
    orig_redis = cache_service.redis_client

    google_calls = []

    class _FakeHttpxResp:
        def __init__(self, b64_audio: str, status_code: int = 200):
            self._b64 = b64_audio
            self.status_code = status_code

        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

        def json(self):
            return {"audioContent": self._b64}

    class _FakeAsyncClientSuccess:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, params=None, json=None):
            google_calls.append({"url": url, "params": params, "json": json})
            return _FakeHttpxResp(base64.b64encode(b"ID3_GOOGLE_NEURAL2_MP3").decode("ascii"))

    class _FakeAsyncClientFail:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, params=None, json=None):
            raise RuntimeError("Simulated Google Cloud TTS 500")

    gtts_calls = []

    class _FakeGttsSuccess:
        def __init__(self, text, lang="en", tld="co.in", slow=False, **_kwargs):
            gtts_calls.append({"text": text, "lang": lang, "tld": tld})

        def write_to_fp(self, fp):
            fp.write(b"ID3_GTTS_FALLBACK_MP3")

    class _FailingGtts:
        def __init__(self, *args, **kwargs):
            pass

        def write_to_fp(self, fp):
            raise RuntimeError("Simulated gTTS network outage")

    try:
        cache_service.redis_client = fake_redis

        # 1) Google Cloud TTS primary succeeds when GOOGLE_TTS_API_KEY is set
        monkeypatch.setattr(settings, "GOOGLE_TTS_API_KEY", "fake-google-tts-key")
        with patch("infrastructure.llm.openai_provider.httpx.AsyncClient", _FakeAsyncClientSuccess):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                feed_res = await client.get(
                    "/api/v1/owner/today-feed",
                    headers={"Authorization": f"Bearer {data['tok_mgr_a']}"},
                )
                assert feed_res.status_code == 200
                assert (
                    feed_res.json()["summary"]["briefing_audio_url"]
                    == "/api/v1/copilot/morning-briefing/audio?lang=hinglish"
                )

                res_google = await client.get(
                    "/api/v1/copilot/morning-briefing/audio?lang=hinglish",
                    headers={"Authorization": f"Bearer {data['tok_mgr_a']}"},
                )
                assert res_google.status_code == 200
                assert res_google.headers["content-type"].startswith("audio/mpeg")
                assert res_google.content == b"ID3_GOOGLE_NEURAL2_MP3"
                assert len(google_calls) == 1
                assert google_calls[0]["params"]["key"] == "fake-google-tts-key"
                assert google_calls[0]["json"]["voice"]["languageCode"] == "hi-IN"
                assert google_calls[0]["json"]["voice"]["name"] == "hi-IN-Neural2-B"
                assert google_calls[0]["json"]["audioConfig"]["audioEncoding"] == "MP3"
                assert google_calls[0]["json"]["audioConfig"]["speakingRate"] == 1.05

        # 2) Google Cloud TTS failure falls back cleanly to gTTS on English request (cache miss)
        with patch("infrastructure.llm.openai_provider.httpx.AsyncClient", _FakeAsyncClientFail), \
             patch("gtts.gTTS", _FakeGttsSuccess):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                res_fb = await client.get(
                    "/api/v1/copilot/morning-briefing/audio?lang=en",
                    headers={"Authorization": f"Bearer {data['tok_mgr_a']}"},
                )
                assert res_fb.status_code == 200
                assert res_fb.headers["content-type"].startswith("audio/mpeg")
                assert res_fb.content == b"ID3_GTTS_FALLBACK_MP3"
                assert len(gtts_calls) == 1
                assert gtts_calls[0]["lang"] == "en"
                assert gtts_calls[0]["tld"] == "co.in"

        # 3) Double failure (Google TTS error + gTTS error) returns HTTP 503 cleanly
        fake_redis.store.clear()
        with patch("infrastructure.llm.openai_provider.httpx.AsyncClient", _FakeAsyncClientFail), \
             patch("gtts.gTTS", _FailingGtts):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                err_res = await client.get(
                    "/api/v1/copilot/morning-briefing/audio?lang=hinglish",
                    headers={"Authorization": f"Bearer {data['tok_mgr_a']}"},
                )
                assert err_res.status_code == 503
    finally:
        cache_service.redis_client = orig_redis
        await _cleanup_tenants(company_ids)
