"""
Tests for FleetGuard tenant-scoped ULIP integration:
1. VAHAN verification -> ULIPVerificationRecord, VEHICLE_COMPLIANCE_VERIFIED event,
   PII scrubbing, and tenant-scoped Redis cache hit (company:{cid}:ulip:vahan:{vid}).
2. SARATHI verification -> scrubs raw PII (aadhaar, address, phone_number, father_name)
   and flags MISMATCH when a non-TRANS/HMV driver is assigned to a heavy vehicle.
3. FASTag toll reconciliation -> idempotent on duplicate external_txn_id, matches active
   trips (MATCHED), flags tolls >25 km from GPS as GHOST_TOLL, emits TOLL_CROSSED events.
4. Watchtower rules (GHOST_TOLL_DETECTED, EXPIRED_COMPLIANCE_ON_ACTIVE_TRIP with
   cooldowns & snoozes), MorningBriefingService ULIP expiry items, read-only Copilot
   get_ulip_compliance_and_tolls with [E#] citations, and LiveULIPProvider token cache + retry.
5. RBAC (403 for DRIVER), cross-tenant 404 isolation, and Alembic offline PostgreSQL RLS
   verification for both ulip_verification_records and fastag_toll_transactions.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select

import database
from infrastructure.llm.provider import LLMMessage, LLMProvider, LLMResponse
from infrastructure.ulip.ulip_client import LiveULIPProvider, MockULIPProvider
from main import app
from models.auth_session import AuthSession
from models.company import Company, CompanyStatus
from models.conversation import Conversation, ConversationMessage
from models.driver_domain import Driver, DriverStatus
from models.location_tracking import LocationSource, VehicleCurrentLocation, VehicleLocation
from models.operational_event import EventType, OperationalEvent
from models.operational_memory import FindingResolution
from models.trip_domain import Trip, TripStatus
from models.ulip import FastagTollTransaction, ULIPVerificationRecord
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from schemas.copilot import CopilotChatRequest
from services.cache_service import cache_service
from services.copilot_service import CopilotService
from services.copilot_tools import CopilotToolExecutor
from services.morning_briefing_service import MorningBriefingService
from services.ulip_service import ULIPService
from services.watchtower_service import WatchtowerService
from tests.evals.conftest import EvalUoW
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

    async def delete(self, key: str):
        self.store.pop(key, None)
        return 1


class FakeCopilotULIPLLM(LLMProvider):
    def __init__(self, reg_no: str):
        self.reg_no = reg_no
        self.turn = 0

    async def chat(self, messages, tools=None, temperature=0.0, max_tokens=None) -> LLMResponse:
        self.turn += 1
        if self.turn == 1:
            return LLMResponse(
                message=LLMMessage(
                    role="assistant",
                    content="",
                    tool_calls=[
                        {
                            "id": "call_ulip_1",
                            "type": "function",
                            "function": {
                                "name": "get_ulip_compliance_and_tolls",
                                "arguments": json.dumps(
                                    {"vehicle_identifier": self.reg_no, "period_days": 30}
                                ),
                            },
                        }
                    ],
                ),
                finish_reason="tool_calls",
            )
        return LLMResponse(
            message=LLMMessage(
                role="assistant",
                content=(
                    f"Vehicle {self.reg_no} VAHAN status is verified [E1] and FASTag toll "
                    f"events were recorded [E2]."
                ),
            ),
            finish_reason="stop",
        )

    async def chat_stream(self, messages, tools=None, temperature=0.0, max_tokens=None):
        resp = await self.chat(messages, tools=tools, temperature=temperature, max_tokens=max_tokens)
        if resp.message.content:
            yield {"type": "token", "delta": resp.message.content}
        if resp.message.tool_calls:
            yield {"type": "tool_calls", "tool_calls": resp.message.tool_calls}
        yield {"type": "done", "finish_reason": resp.finish_reason or "stop"}


async def _cleanup_tenants(company_ids: list[int]) -> None:
    if not company_ids:
        return
    async with database.async_session_factory() as session:
        await session.execute(
            delete(FastagTollTransaction).where(
                FastagTollTransaction.company_id.in_(company_ids)
            )
        )
        await session.execute(
            delete(ULIPVerificationRecord).where(
                ULIPVerificationRecord.company_id.in_(company_ids)
            )
        )
        await session.execute(
            delete(FindingResolution).where(FindingResolution.company_id.in_(company_ids))
        )
        conv_ids = (
            await session.execute(
                select(Conversation.id).where(Conversation.company_id.in_(company_ids))
            )
        ).scalars().all()
        if conv_ids:
            await session.execute(
                delete(ConversationMessage).where(ConversationMessage.conversation_id.in_(conv_ids))
            )
        await session.execute(
            delete(Conversation).where(Conversation.company_id.in_(company_ids))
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
        await session.execute(
            delete(VehicleLocation).where(VehicleLocation.company_id.in_(company_ids))
        )
        await session.execute(
            delete(OperationalEvent).where(OperationalEvent.company_id.in_(company_ids))
        )
        await session.execute(delete(Trip).where(Trip.company_id.in_(company_ids)))
        await session.execute(delete(Vehicle).where(Vehicle.company_id.in_(company_ids)))
        await session.execute(delete(Driver).where(Driver.company_id.in_(company_ids)))
        await session.execute(delete(AuthSession).where(AuthSession.company_id.in_(company_ids)))
        await session.execute(delete(User).where(User.company_id.in_(company_ids)))
        await session.execute(delete(Company).where(Company.id.in_(company_ids)))
        await session.commit()


async def _seed_ulip_tenants():
    uid = uuid.uuid4().hex[:8]
    digits = f"{uuid.uuid4().int % 9000 + 1000}"
    now = datetime.now(timezone.utc)
    jti_mgr_a = uuid.uuid4().hex
    jti_drv_a = uuid.uuid4().hex
    jti_mgr_b = uuid.uuid4().hex

    reg_a = f"UP-16-UL-{digits}"
    reg_a_exp = f"DL-01-EXPIRED-{digits}"
    reg_b = f"MH-12-UL-{digits}"

    async with database.async_session_factory() as session:
        comp_a = Company(
            company_name=f"ULIP Fleet A {uid}",
            owner_name="Owner A",
            mobile_number=f"+91930{uid[:7]}",
            email=f"ulip_a_{uid}@test.local",
            status=CompanyStatus.ACTIVE,
        )
        comp_b = Company(
            company_name=f"ULIP Fleet B {uid}",
            owner_name="Owner B",
            mobile_number=f"+91931{uid[:7]}",
            email=f"ulip_b_{uid}@test.local",
            status=CompanyStatus.ACTIVE,
        )
        session.add_all([comp_a, comp_b])
        await session.flush()

        mgr_a = User(
            company_id=comp_a.id,
            full_name="ULIP Manager A",
            email=f"mgr_ulip_a_{uid}@test.local",
            mobile_number=f"+91932{uid[:7]}",
            password_hash=hash_password("Pass#1234"),
            role=UserRole.FLEET_MANAGER,
            is_active=True,
        )
        drv_user_a = User(
            company_id=comp_a.id,
            full_name="ULIP Driver A",
            email=f"drv_ulip_a_{uid}@test.local",
            mobile_number=f"+91933{uid[:7]}",
            password_hash=hash_password("Pass#1234"),
            role=UserRole.DRIVER,
            user_type="DRIVER",
            is_active=True,
        )
        mgr_b = User(
            company_id=comp_b.id,
            full_name="ULIP Manager B",
            email=f"mgr_ulip_b_{uid}@test.local",
            mobile_number=f"+91934{uid[:7]}",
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
            name="Mahesh Kumar",
            phone_number=f"+91935{uid[:7]}",
            status=DriverStatus.ACTIVE,
        )
        session.add(drv_a)
        await session.flush()

        veh_a = Vehicle(
            company_id=comp_a.id,
            registration_number=reg_a,
            make="Tata",
            model="Prima 5530",
            vehicle_class="HEAVY_DUTY",
            gross_vehicle_weight_tonnes=55.0,
            assigned_driver_id=drv_a.id,
            status=VehicleStatus.ACTIVE,
            tank_capacity=400.0,
        )
        veh_a_exp = Vehicle(
            company_id=comp_a.id,
            registration_number=reg_a_exp,
            make="Ashok",
            model="3520",
            vehicle_class="HEAVY_DUTY",
            status=VehicleStatus.ACTIVE,
            tank_capacity=350.0,
        )
        veh_b = Vehicle(
            company_id=comp_b.id,
            registration_number=reg_b,
            make="Eicher",
            model="Pro",
            vehicle_class="HEAVY_DUTY",
            status=VehicleStatus.ACTIVE,
            tank_capacity=300.0,
        )
        session.add_all([veh_a, veh_a_exp, veh_b])
        await session.flush()

        trip_a = Trip(
            trip_id=f"TRP-UL-{uid}",
            company_id=comp_a.id,
            vehicle_id=veh_a.id,
            driver_id=drv_a.id,
            status=TripStatus.IN_PROGRESS,
            origin_location="Gurugram",
            destination_location="Jaipur",
            actual_start_time=now - timedelta(hours=22),
        )
        trip_exp = Trip(
            trip_id=f"TRP-ULEXP-{uid}",
            company_id=comp_a.id,
            vehicle_id=veh_a_exp.id,
            driver_id=drv_a.id,
            status=TripStatus.IN_PROGRESS,
            origin_location="Delhi",
            destination_location="Agra",
            actual_start_time=now - timedelta(hours=3),
        )
        session.add_all([trip_a, trip_exp])
        await session.commit()

    return {
        "comp_a_id": comp_a.id,
        "comp_b_id": comp_b.id,
        "mgr_a_id": mgr_a.id,
        "drv_a_id": drv_a.id,
        "veh_a_id": veh_a.id,
        "veh_a_exp_id": veh_a_exp.id,
        "veh_b_id": veh_b.id,
        "trip_a_id": trip_a.id,
        "trip_exp_id": trip_exp.id,
        "reg_a": reg_a,
        "reg_a_exp": reg_a_exp,
        "reg_b": reg_b,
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
async def test_vahan_and_sarathi_verification_caching_pii_scrubbing_and_mismatch():
    """
    1) VAHAN persists ULIPVerificationRecord, emits VEHICLE_COMPLIANCE_VERIFIED event,
       scrubs owner PII, and serves subsequent calls from Redis (company:{cid}:ulip:vahan:{vid}).
    2) SARATHI scrubs raw PII (aadhaar, address, father_name, phone_number) and flags
       status='MISMATCH' when non-TRANS/HMV driver is assigned to a heavy commercial vehicle.
    """
    data = await _seed_ulip_tenants()
    company_ids = [data["comp_a_id"], data["comp_b_id"]]
    fake_redis = FakeAsyncRedis()
    orig_redis = cache_service.redis_client

    try:
        cache_service.redis_client = fake_redis

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # First VAHAN verify -> live/mock fetch + DB insert + Redis populate
            res1 = await client.post(
                f"/api/v1/ulip/vehicles/{data['veh_a_id']}/verify",
                headers={"Authorization": f"Bearer {data['tok_mgr_a']}"},
            )
            assert res1.status_code == 200, res1.text
            body1 = res1.json()
            assert body1["source"] == "VAHAN"
            assert body1["status"] == "VALID"
            assert body1["cache_hit"] is False
            assert body1["operational_event_id"] is not None
            assert "owner_mobile" not in body1["verified_payload"]
            assert "present_address" not in body1["verified_payload"]
            assert "father_name" not in body1["verified_payload"]
            assert body1["verified_payload"]["rc_status"] == "ACTIVE"

            vahan_cache_key = f"company:{data['comp_a_id']}:ulip:vahan:{data['veh_a_id']}"
            assert vahan_cache_key in fake_redis.store
            assert fake_redis.store[vahan_cache_key][1] == 24 * 3600

            # Second VAHAN verify -> Redis cache hit
            res2 = await client.post(
                f"/api/v1/ulip/vehicles/{data['veh_a_id']}/verify",
                headers={"Authorization": f"Bearer {data['tok_mgr_a']}"},
            )
            assert res2.status_code == 200
            assert res2.json()["cache_hit"] is True

            # Verify VAHAN OperationalEvent exists in DB
            async with database.async_session_factory() as s:
                ev = (
                    await s.execute(
                        select(OperationalEvent).where(
                            OperationalEvent.id == uuid.UUID(body1["operational_event_id"]),
                            OperationalEvent.company_id == data["comp_a_id"],
                        )
                    )
                ).scalar_one()
                assert ev.event_type == EventType.VEHICLE_COMPLIANCE_VERIFIED

            # SARATHI verify with LMV-only DL for driver assigned to HEAVY_DUTY vehicle -> MISMATCH + PII scrubbed
            res_drv = await client.post(
                f"/api/v1/ulip/drivers/{data['drv_a_id']}/verify",
                headers={"Authorization": f"Bearer {data['tok_mgr_a']}"},
                json={"dl_number": "DL01LMVONLY9988", "dob": "1990-05-14"},
            )
            assert res_drv.status_code == 200, res_drv.text
            drv_body = res_drv.json()
            assert drv_body["source"] == "SARATHI"
            assert drv_body["status"] == "MISMATCH"
            vp = drv_body["verified_payload"]
            assert vp["vehicle_classes"] == ["MCWG", "LMV"]
            assert "aadhaar" not in vp
            assert "address" not in vp
            assert "father_name" not in vp
            assert "phone_number" not in vp
            assert "CLASS_MISMATCH" in vp.get("mismatch_reason", "")
    finally:
        cache_service.redis_client = orig_redis
        await _cleanup_tenants(company_ids)


@pytest.mark.asyncio
async def test_fastag_reconciliation_idempotency_ghost_toll_watchtower_briefing_and_copilot():
    """
    3) & 4) FASTag reconciliation is idempotent, matches active trips, flags >25km GPS
       mismatches as GHOST_TOLL, emits TOLL_CROSSED events, triggers Watchtower
       (GHOST_TOLL_DETECTED & EXPIRED_COMPLIANCE_ON_ACTIVE_TRIP with cooldown/snooze),
       surfaces ULIP expiry in MorningBriefingService, and returns [E#] citations via
       read-only Copilot get_ulip_compliance_and_tolls.
    """
    data = await _seed_ulip_tenants()
    company_ids = [data["comp_a_id"], data["comp_b_id"]]
    fake_redis = FakeAsyncRedis()
    orig_redis = cache_service.redis_client
    now = datetime.now(timezone.utc)

    class CustomTollProvider(MockULIPProvider):
        async def fetch_fastag_transactions(self, reg_no, from_dt, to_dt):
            return [
                {
                    "external_txn_id": f"TXN-MATCH-{data['veh_a_id']}",
                    "plaza_code": "NH48-KHERKI",
                    "plaza_name": "Kherki Daula Plaza",
                    "plaza_lat": 28.3965,
                    "plaza_lng": 76.9822,
                    "toll_amount_inr": 250.0,
                    "crossed_at": (now - timedelta(hours=2)).isoformat(),
                },
                {
                    "external_txn_id": f"TXN-GHOST-{data['veh_a_id']}",
                    "plaza_code": "MH04-MULUND",
                    "plaza_name": "Mulund Ghost Plaza",
                    "plaza_lat": 19.1726,  # Mumbai (~1,140 km from Gurugram GPS!)
                    "plaza_lng": 72.9565,
                    "toll_amount_inr": 420.0,
                    "crossed_at": (now - timedelta(hours=1)).isoformat(),
                },
            ]

    try:
        cache_service.redis_client = fake_redis

        async with database.async_session_factory() as session:
            # GPS pings near Kherki Daula (28.40, 76.98) within +/-30 min of BOTH crossings
            session.add_all([
                VehicleLocation(
                    company_id=data["comp_a_id"],
                    vehicle_id=data["veh_a_id"],
                    driver_id=data["drv_a_id"],
                    latitude=28.3970,
                    longitude=76.9830,
                    speed=55.0,
                    timestamp=now - timedelta(hours=2, minutes=5),
                    source=LocationSource.HARDWARE_GPS,
                    event_fingerprint=uuid.uuid4().hex,
                ),
                VehicleLocation(
                    company_id=data["comp_a_id"],
                    vehicle_id=data["veh_a_id"],
                    driver_id=data["drv_a_id"],
                    latitude=28.3980,
                    longitude=76.9840,
                    speed=50.0,
                    timestamp=now - timedelta(hours=1, minutes=5),
                    source=LocationSource.HARDWARE_GPS,
                    event_fingerprint=uuid.uuid4().hex,
                ),
            ])
            await session.commit()

            svc = ULIPService(
                db=session,
                company_id=data["comp_a_id"],
                provider=CustomTollProvider(),
                redis_client=fake_redis,
            )
            # Also verify veh_a (VALID) and veh_a_exp (EXPIRED via MockULIPProvider reg_no keyword)
            await svc.verify_vehicle_vahan(data["veh_a_id"], actor_user_id=data["mgr_a_id"])
            exp_vahan = await svc.verify_vehicle_vahan(
                data["veh_a_exp_id"], actor_user_id=data["mgr_a_id"]
            )
            assert exp_vahan.status == "EXPIRED"

            rec1 = await svc.reconcile_fastag_tolls(
                data["veh_a_id"], lookback_hours=24, actor_user_id=data["mgr_a_id"]
            )
            assert rec1.new_transactions_count == 2
            assert rec1.duplicate_skipped_count == 0
            assert rec1.matched_count == 1
            assert rec1.ghost_toll_count == 1
            assert rec1.total_toll_inr == pytest.approx(670.0)
            statuses = {t.external_txn_id: t.reconciliation_status for t in rec1.transactions}
            assert statuses[f"TXN-MATCH-{data['veh_a_id']}"] == "MATCHED"
            assert statuses[f"TXN-GHOST-{data['veh_a_id']}"] == "GHOST_TOLL"
            assert all(t.trip_id == data["trip_a_id"] for t in rec1.transactions)
            assert all(t.operational_event_id is not None for t in rec1.transactions)

            # Second reconcile -> strict idempotency skips duplicates
            rec2 = await svc.reconcile_fastag_tolls(
                data["veh_a_id"], lookback_hours=24, actor_user_id=data["mgr_a_id"]
            )
            assert rec2.new_transactions_count == 0
            assert rec2.duplicate_skipped_count == 2

            # Watchtower rules: GHOST_TOLL_DETECTED & EXPIRED_COMPLIANCE_ON_ACTIVE_TRIP
            wt_redis = FakeAsyncRedis()
            ws_mock = AsyncMock()
            wt = WatchtowerService(
                db=session,
                company_id=data["comp_a_id"],
                redis_client=wt_redis,
                ws_broadcaster=ws_mock,
            )
            wt_alerts = await wt.evaluate_and_dispatch(
                rules=["GHOST_TOLL_DETECTED", "EXPIRED_COMPLIANCE_ON_ACTIVE_TRIP"],
                now=now,
            )
            assert {a.rule for a in wt_alerts} == {
                "GHOST_TOLL_DETECTED",
                "EXPIRED_COMPLIANCE_ON_ACTIVE_TRIP",
            }
            # Cooldown suppresses second immediate Watchtower run
            assert (
                await wt.evaluate_and_dispatch(
                    rules=["GHOST_TOLL_DETECTED", "EXPIRED_COMPLIANCE_ON_ACTIVE_TRIP"],
                    now=now,
                )
                == []
            )

            # Snooze EXPIRED_COMPLIANCE_ON_ACTIVE_TRIP and confirm fresh WT instance skips it
            exp_alert = next(
                a for a in wt_alerts if a.rule == "EXPIRED_COMPLIANCE_ON_ACTIVE_TRIP"
            )
            session.add(
                FindingResolution(
                    id=uuid.uuid4(),
                    company_id=data["comp_a_id"],
                    finding_key=exp_alert.finding_key,
                    domain="document",
                    entity_type="vehicle",
                    entity_id=str(data["veh_a_exp_id"]),
                    status="SNOOZED",
                    reason_note="Renewal challan in transit",
                    snooze_until=now + timedelta(days=3),
                    created_by=data["mgr_a_id"],
                )
            )
            await session.commit()
            wt_fresh = WatchtowerService(
                db=session,
                company_id=data["comp_a_id"],
                redis_client=FakeAsyncRedis(),
                ws_broadcaster=AsyncMock(),
            )
            fresh_alerts = await wt_fresh.evaluate_and_dispatch(
                rules=["EXPIRED_COMPLIANCE_ON_ACTIVE_TRIP"],
                now=now,
            )
            assert fresh_alerts == []

            # MorningBriefingService surfaces EXPIRED ULIPVerificationRecord in document domain
            briefing = await MorningBriefingService(
                db=session, company_id=data["comp_a_id"]
            ).generate_briefing(limit=10)
            ulip_brief_items = [
                it for it in briefing.items if it.id.startswith("document:ulip:VAHAN:")
            ]
            assert len(ulip_brief_items) == 1
            assert ulip_brief_items[0].severity == "critical"
            assert len(ulip_brief_items[0].citations) == 1

            # Read-only Copilot tool + full CopilotService citation verification with 0 DB writes
            uow = EvalUoW(session)
            before_ulip = (
                await session.execute(select(func.count(ULIPVerificationRecord.id)))
            ).scalar_one()
            before_tolls = (
                await session.execute(select(func.count(FastagTollTransaction.id)))
            ).scalar_one()

            tool_executor = CopilotToolExecutor(
                uow=uow,
                company_id=data["comp_a_id"],
                user_id=str(data["mgr_a_id"]),
            )
            tool_raw = await tool_executor.execute(
                "get_ulip_compliance_and_tolls",
                {"vehicle_identifier": data["reg_a"], "period_days": 30},
            )
            tool_data = json.loads(tool_raw)
            assert tool_data["vahan_compliance"]["status"] == "VALID"
            assert tool_data["toll_summary"]["total_toll_inr"] == pytest.approx(670.0)
            assert tool_data["toll_summary"]["ghost_toll_count"] == 1
            assert len(tool_data["citations"]) >= 2

            # Extra fields strictly rejected by GetUlipComplianceInput(extra="forbid")
            bad_raw = await tool_executor.execute(
                "get_ulip_compliance_and_tolls",
                {"vehicle_identifier": data["reg_a"], "extra_field": "nope"},
            )
            assert "error" in json.loads(bad_raw)

            copilot_svc = CopilotService(
                uow=uow,
                company_id=data["comp_a_id"],
                user_id=data["mgr_a_id"],
            )
            copilot_svc.llm = FakeCopilotULIPLLM(data["reg_a"])
            chat_res = await copilot_svc.chat(
                CopilotChatRequest(
                    message=f"Check VAHAN status and FASTag tolls for {data['reg_a']}"
                )
            )
            assert "[E1]" in chat_res.message
            assert "[E2]" in chat_res.message
            assert len(chat_res.metadata.get("citations") or []) >= 2

            after_ulip = (
                await session.execute(select(func.count(ULIPVerificationRecord.id)))
            ).scalar_one()
            after_tolls = (
                await session.execute(select(func.count(FastagTollTransaction.id)))
            ).scalar_one()
            assert after_ulip == before_ulip
            assert after_tolls == before_tolls
    finally:
        cache_service.redis_client = orig_redis
        await _cleanup_tenants(company_ids)


@pytest.mark.asyncio
async def test_live_ulip_provider_stampede_lock_token_cache_and_backoff():
    """Verify LiveULIPProvider pins base_url, caches token in Redis with lock, and retries 429/503."""
    fake_redis = FakeAsyncRedis()
    login_calls = 0
    vahan_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal login_calls, vahan_calls
        assert str(request.url).startswith("https://www.ulip.dpiit.gov.in")
        if request.url.path.endswith("/user/login"):
            login_calls += 1
            return httpx.Response(
                200, json={"response": {"id": "live-jwt-token", "expires_in": 1800}}
            )
        if request.url.path.endswith("/VAHAN/01"):
            vahan_calls += 1
            if vahan_calls == 1:
                return httpx.Response(503, json={"error": "upstream busy"})
            return httpx.Response(200, json={"response": [{"rc_status": "ACTIVE"}]})
        return httpx.Response(404)

    async with httpx.AsyncClient(
        base_url="https://www.ulip.dpiit.gov.in",
        transport=httpx.MockTransport(handler),
        timeout=8.0,
    ) as client:
        provider = LiveULIPProvider(redis_client=fake_redis, http_client=client)
        provider.username = "demo-user"
        provider.password = "demo-pass"

        # Two concurrent auth calls -> asyncio.Lock prevents login stampede (1 login call)
        tokens = await asyncio.gather(provider._authenticate(), provider._authenticate())
        assert tokens == ["live-jwt-token", "live-jwt-token"]
        assert login_calls == 1
        assert fake_redis.store["ulip:auth:token"] == ("live-jwt-token", 1500)

        # VAHAN retries transient 503 once and succeeds
        vahan_res = await provider.fetch_vahan("UP16AB1234")
        assert vahan_res["rc_status"] == "ACTIVE"
        assert vahan_calls == 2


@pytest.mark.asyncio
async def test_ulip_rbac_and_cross_tenant_isolation():
    """Enforces 403 for DRIVER role and 404 across tenants on all /api/v1/ulip endpoints."""
    data = await _seed_ulip_tenants()
    company_ids = [data["comp_a_id"], data["comp_b_id"]]
    fake_redis = FakeAsyncRedis()
    orig_redis = cache_service.redis_client

    try:
        cache_service.redis_client = fake_redis
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # DRIVER blocked with 403
            drv_vahan = await client.post(
                f"/api/v1/ulip/vehicles/{data['veh_a_id']}/verify",
                headers={"Authorization": f"Bearer {data['tok_drv_a']}"},
            )
            assert drv_vahan.status_code == 403

            drv_toll = await client.post(
                f"/api/v1/ulip/vehicles/{data['veh_a_id']}/reconcile-tolls",
                headers={"Authorization": f"Bearer {data['tok_drv_a']}"},
            )
            assert drv_toll.status_code == 403

            # Cross-tenant manager gets 404 on Tenant A vehicle & driver
            cross_vahan = await client.post(
                f"/api/v1/ulip/vehicles/{data['veh_a_id']}/verify",
                headers={"Authorization": f"Bearer {data['tok_mgr_b']}"},
            )
            assert cross_vahan.status_code == 404

            cross_sarathi = await client.post(
                f"/api/v1/ulip/drivers/{data['drv_a_id']}/verify",
                headers={"Authorization": f"Bearer {data['tok_mgr_b']}"},
                json={"dl_number": "UP1620200001234", "dob": "1990-01-01"},
            )
            assert cross_sarathi.status_code == 404

            cross_tolls = await client.post(
                f"/api/v1/ulip/vehicles/{data['veh_a_id']}/reconcile-tolls",
                headers={"Authorization": f"Bearer {data['tok_mgr_b']}"},
            )
            assert cross_tolls.status_code == 404
    finally:
        cache_service.redis_client = orig_redis
        await _cleanup_tenants(company_ids)


def test_alembic_ulip_tables_offline_rls_sql(monkeypatch, capsys):
    """
    Verify Alembic offline PostgreSQL SQL upgrade/downgrade emits strict RLS
    on both `ulip_verification_records` and `fastag_toll_transactions`.
    """
    backend_dir = Path(__file__).resolve().parents[2]
    alembic_ini = backend_dir / "alembic.ini"
    monkeypatch.setenv("OVERRIDE_DATABASE_URL", "postgresql://user:pass@localhost:5432/fleetguard")

    cfg_up = Config(str(alembic_ini))
    cfg_up.config_file_name = None
    cfg_up.set_main_option("script_location", str(backend_dir / "migrations"))
    command.upgrade(cfg_up, "c2d3e4f5a6b7:d3e4f5a6b7c8", sql=True)
    up_sql = capsys.readouterr().out

    for tbl in ("ulip_verification_records", "fastag_toll_transactions"):
        assert f"CREATE TABLE {tbl}" in up_sql
        assert f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;" in up_sql
        assert f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY;" in up_sql
        assert f"CREATE POLICY tenant_isolation_{tbl} ON {tbl}" in up_sql
    assert "current_setting('app.current_company_id', true)" in up_sql
    assert "WITH CHECK" in up_sql

    cfg_down = Config(str(alembic_ini))
    cfg_down.config_file_name = None
    cfg_down.set_main_option("script_location", str(backend_dir / "migrations"))
    command.downgrade(cfg_down, "d3e4f5a6b7c8:c2d3e4f5a6b7", sql=True)
    down_sql = capsys.readouterr().out

    for tbl in ("ulip_verification_records", "fastag_toll_transactions"):
        assert f"DROP POLICY IF EXISTS tenant_isolation_{tbl} ON {tbl};" in down_sql
        assert f"ALTER TABLE {tbl} NO FORCE ROW LEVEL SECURITY;" in down_sql
        assert f"ALTER TABLE {tbl} DISABLE ROW LEVEL SECURITY;" in down_sql
        assert f"DROP TABLE {tbl};" in down_sql
