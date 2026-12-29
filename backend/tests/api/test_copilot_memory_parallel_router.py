"""
Tests for FleetGuard Copilot Upgrades:
1. Pinned Conversation `active_entities` memory (Python-only verification in company_id,
   30-minute per-slot TTL eviction, cross-tenant rejection, and PII-safe turn header injection).
2. Parallel read-only tool execution with per-task tenant-bound `open_read_uow(company_id)`
   (zero shared AsyncSessions across coroutines, concurrent execution proof, SSE streaming support).
3. Deterministic fast/reasoning `CopilotModelRouter` (zero extra LLM calls, routed model kwarg
   passed end-to-end through `CopilotService.chat` and `chat_stream`).
"""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import delete, func, select

import database
from config import settings
from infrastructure.llm.provider import LLMMessage, LLMResponse
from infrastructure.uow import SqlAlchemyUnitOfWork
from models.company import Company, CompanyStatus
from models.conversation import Conversation, ConversationMessage
from models.driver_domain import Driver, DriverStatus
from models.operational_event import OperationalEvent
from models.trip_domain import Trip, TripStatus
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from schemas.copilot import CopilotChatRequest, CopilotContext
from services.copilot_entity_memory import (
    ACTIVE_ENTITY_TTL_MINUTES,
    format_active_entities_header,
    prune_expired_entities,
)
from services.copilot_model_router import CopilotModelRouter
from services.copilot_service import CopilotService
from services.copilot_tools import COPILOT_TOOLS_DEFINITION, CopilotToolExecutor
from tests.evals.conftest import EvalUoW
from utils.security import hash_password

UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)


async def _make_tenant(db_session, tag: str) -> tuple[Company, User]:
    uid = uuid.uuid4().hex[:6]
    comp = Company(
        company_name=f"Copilot Mem {tag} {uid}",
        owner_name=f"Owner {tag}",
        mobile_number=f"99{tag[:2]}{uid[:6]}",
        email=f"cmem-{tag}-{uid}@fleetguard.local",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add(comp)
    await db_session.flush()

    mgr = User(
        company_id=comp.id,
        full_name=f"Manager {tag}",
        email=f"mgr-{tag}-{uid}@fleetguard.local",
        mobile_number=f"98{tag[:2]}{uid[:6]}",
        password_hash=hash_password("Pass#1234"),
        role=UserRole.FLEET_MANAGER,
        is_active=True,
    )
    db_session.add(mgr)
    await db_session.flush()
    return comp, mgr


@pytest.mark.asyncio
async def test_pinned_entity_memory_lifecycle_and_ttl(db_session):
    now = datetime.now(timezone.utc)
    uid = uuid.uuid4().hex[:5]
    comp, mgr = await _make_tenant(db_session, f"mem{uid}")

    secret_phone = f"+9197654321{int(uid[:2], 16):02d}"
    drv = Driver(
        company_id=comp.id,
        name=f"Ramesh Mem {uid}",
        phone_number=secret_phone,
        status=DriverStatus.ACTIVE,
    )
    db_session.add(drv)
    await db_session.flush()

    veh = Vehicle(
        company_id=comp.id,
        registration_number=f"UP-16-MM-{uid[:4]}",
        make="Tata",
        model="Signa",
        vehicle_class="HEAVY_DUTY",
        status=VehicleStatus.ACTIVE,
        assigned_driver_id=drv.id,
    )
    db_session.add(veh)
    await db_session.flush()

    trip = Trip(
        trip_id=f"TRP-{int(uid, 16) % 9000 + 1000}",
        company_id=comp.id,
        vehicle_id=veh.id,
        driver_id=drv.id,
        status=TripStatus.IN_PROGRESS,
        origin_location="Agra",
        destination_location="Pune",
        actual_start_time=now - timedelta(hours=3),
    )
    db_session.add(trip)
    await db_session.flush()

    # Guardrail: No LLM write tool exposed for active_entities
    tool_names = {t["function"]["name"] for t in COPILOT_TOOLS_DEFINITION}
    assert not any("active_entit" in name or "memory" in name for name in tool_names)

    captured_prompts: list[str] = []

    class _MemLLM:
        async def chat(self, messages, tools=None, temperature=0.0, max_tokens=None):
            captured_prompts.append(messages[-1].content)
            return LLMResponse(
                message=LLMMessage(role="assistant", content="Noted and checked."),
                finish_reason="stop",
            )

    uow = EvalUoW(db_session)
    svc = CopilotService(uow=uow, company_id=comp.id, user_id=mgr.id)
    svc.llm = _MemLLM()

    # Turn 1: explicit context selects Trip -> pins trip, vehicle, and driver cleanly
    res1 = await svc.chat(
        CopilotChatRequest(
            message="Check delay on this trip",
            context=CopilotContext(screen="trips", entity_type="trip", entity_id=str(trip.id)),
        )
    )
    active1 = res1.metadata.get("active_entities") or {}
    assert active1["vehicle"]["id"] == veh.id
    assert active1["vehicle"]["reg"] == veh.registration_number
    assert active1["driver"]["id"] == drv.id
    assert active1["driver"]["name"] == drv.name
    assert active1["trip"]["id"] == trip.id
    assert active1["trip"]["route"] == "Agra -> Pune"

    # Turn 2: follow-up without any explicit context or entity string in message
    res2 = await svc.chat(
        CopilotChatRequest(
            conversation_id=res1.conversation_id,
            message="Ab iska driver aur status batao",
        )
    )
    turn2_prompt = captured_prompts[-1]
    assert veh.registration_number in turn2_prompt
    assert drv.name in turn2_prompt
    assert "Agra -> Pune" in turn2_prompt
    # PII & raw UUID safety: never inject phone_number, raw DB IDs, or UUIDs into header
    header_block = turn2_prompt.split("</untrusted_fleet_data>")[0]
    assert secret_phone not in header_block
    assert secret_phone[-6:] not in header_block
    assert not UUID_RE.findall(header_block)
    assert f"id: {veh.id}" not in header_block.lower()
    assert res2.metadata["active_entities"]["vehicle"]["reg"] == veh.registration_number

    # Simulate >30m inactivity on vehicle & driver while keeping trip fresh (5m ago)
    conv_row = await uow.repositories.conversation.get_conversation(
        res1.conversation_id, mgr.id, comp.id
    )
    expired_iso = (datetime.now(timezone.utc) - timedelta(minutes=ACTIVE_ENTITY_TTL_MINUTES + 5)).isoformat()
    fresh_iso = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    await uow.repositories.conversation.update_metadata(
        res1.conversation_id,
        mgr.id,
        comp.id,
        {
            "active_entities": {
                "vehicle": {"id": veh.id, "reg": veh.registration_number, "updated_at": expired_iso},
                "driver": {"id": drv.id, "name": drv.name, "updated_at": expired_iso},
                "trip": {"id": trip.id, "route": "Agra -> Pune", "updated_at": fresh_iso},
            }
        },
    )

    res3 = await svc.chat(
        CopilotChatRequest(
            conversation_id=res1.conversation_id,
            message="What about the route?",
        )
    )
    active3 = res3.metadata.get("active_entities") or {}
    assert "vehicle" not in active3
    assert "driver" not in active3
    assert active3["trip"]["route"] == "Agra -> Pune"
    turn3_block = captured_prompts[-1].split("</untrusted_fleet_data>")[0]
    assert veh.registration_number not in turn3_block
    assert drv.name not in turn3_block
    assert "Agra -> Pune" in turn3_block

    # Direct unit test of prune_expired_entities + format_active_entities_header
    pruned = prune_expired_entities({
        "vehicle": {"id": 1, "reg": "UP-16-AB-1234", "updated_at": expired_iso},
        "driver": {"id": 2, "name": "Ramesh Kumar", "phone_number": "9999999999", "updated_at": fresh_iso},
    })
    assert "vehicle" not in pruned
    assert pruned["driver"] == {"id": 2, "name": "Ramesh Kumar", "updated_at": fresh_iso}
    assert "9999999999" not in format_active_entities_header(pruned)


@pytest.mark.asyncio
async def test_entity_memory_rejects_cross_tenant_entities(db_session):
    uid = uuid.uuid4().hex[:5]
    comp_a, mgr_a = await _make_tenant(db_session, f"tna{uid}")
    comp_b, _ = await _make_tenant(db_session, f"tnb{uid}")

    veh_b = Vehicle(
        company_id=comp_b.id,
        registration_number=f"MH-12-BB-{uid[:4]}",
        make="Eicher",
        model="Pro",
        vehicle_class="HEAVY_DUTY",
        status=VehicleStatus.ACTIVE,
    )
    db_session.add(veh_b)
    await db_session.flush()

    captured: list[str] = []

    class _ProbeLLM:
        async def chat(self, messages, tools=None, temperature=0.0, max_tokens=None):
            captured.append(messages[-1].content)
            return LLMResponse(
                message=LLMMessage(role="assistant", content="Checked."),
                finish_reason="stop",
            )

    uow = EvalUoW(db_session)
    svc = CopilotService(uow=uow, company_id=comp_a.id, user_id=mgr_a.id)
    svc.llm = _ProbeLLM()

    res = await svc.chat(
        CopilotChatRequest(
            message=f"Tell me about {veh_b.registration_number}",
            context=CopilotContext(screen="vehicles", entity_type="vehicle", entity_id=str(veh_b.id)),
        )
    )
    assert res.metadata.get("active_entities") == {}
    assert f"[Vehicle Verified: {veh_b.registration_number}" not in captured[-1]
    assert "[Active Entities" not in captured[-1]


@pytest.mark.asyncio
async def test_parallel_read_tools_isolated_uows_and_concurrency(monkeypatch):
    """
    Use committed tenant rows (cleaned up in finally) so parallel tasks open distinct
    short-lived `open_read_uow(company_id)` connections and run concurrently without sharing
    any SQLAlchemy AsyncSession across coroutines.
    """
    uid = uuid.uuid4().hex[:6]
    now = datetime.now(timezone.utc)
    created_company_ids: list[int] = []

    async with database.async_session_factory() as s:
        comp_a = Company(
            company_name=f"Par Fleet A {uid}",
            owner_name="Par Owner",
            mobile_number=f"9600{uid}",
            email=f"par_a_{uid}@test.local",
            status=CompanyStatus.ACTIVE,
        )
        comp_b = Company(
            company_name=f"Par Fleet B {uid}",
            owner_name="Par Canary",
            mobile_number=f"9601{uid}",
            email=f"par_b_{uid}@test.local",
            status=CompanyStatus.ACTIVE,
        )
        s.add_all([comp_a, comp_b])
        await s.flush()
        created_company_ids = [comp_a.id, comp_b.id]

        mgr_a = User(
            company_id=comp_a.id,
            full_name="Par Manager",
            email=f"par_mgr_{uid}@test.local",
            mobile_number=f"9602{uid}",
            password_hash=hash_password("Pass#1234"),
            role=UserRole.FLEET_MANAGER,
            is_active=True,
        )
        s.add(mgr_a)
        await s.flush()

        drv_a = Driver(
            company_id=comp_a.id,
            name=f"Par Driver A {uid}",
            phone_number=f"+9191234{uid[:5]}",
            status=DriverStatus.ACTIVE,
        )
        drv_b = Driver(
            company_id=comp_b.id,
            name=f"CANARY DRIVER B {uid}",
            phone_number=f"+9191239{uid[:5]}",
            status=DriverStatus.ACTIVE,
        )
        s.add_all([drv_a, drv_b])
        await s.flush()

        veh_a = Vehicle(
            company_id=comp_a.id,
            registration_number=f"UP-16-PA-{uid[:4]}",
            make="Tata",
            model="Prima",
            vehicle_class="HEAVY_DUTY",
            status=VehicleStatus.ACTIVE,
            assigned_driver_id=drv_a.id,
        )
        s.add(veh_a)
        await s.commit()

        comp_a_id = comp_a.id
        mgr_a_id = mgr_a.id
        veh_a_reg = veh_a.registration_number

    try:
        opened_sessions: list[tuple[int, int | None]] = []
        orig_open_read_uow = database.open_read_uow

        @asynccontextmanager
        async def _spied_open_read_uow(company_id=None):
            async with orig_open_read_uow(company_id) as uow:
                opened_sessions.append((id(uow.session), uow.session.info.get("company_id")))
                yield uow

        monkeypatch.setattr(database, "open_read_uow", _spied_open_read_uow)

        # Prove true concurrent coroutine execution across the 3 parallel tools
        in_flight = 0
        max_in_flight = 0
        orig_exec = CopilotToolExecutor.execute

        async def _delayed_exec(self, tool_name, arguments):
            nonlocal in_flight, max_in_flight
            in_flight += 1
            max_in_flight = max(max_in_flight, in_flight)
            try:
                await asyncio.sleep(0.05)
                return await orig_exec(self, tool_name, arguments)
            finally:
                in_flight -= 1

        monkeypatch.setattr(CopilotToolExecutor, "execute", _delayed_exec)

        class _ParallelLLM:
            def __init__(self):
                self.turns = 0
                self.seen_models: list[str | None] = []

            async def chat(self, messages, tools=None, temperature=0.0, max_tokens=None, model=None):
                self.turns += 1
                self.seen_models.append(model)
                if self.turns == 1:
                    return LLMResponse(
                        message=LLMMessage(
                            role="assistant",
                            content="",
                            tool_calls=[
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "get_vehicle_summary",
                                        "arguments": json.dumps({"vehicle_identifier": veh_a_reg}),
                                    },
                                },
                                {
                                    "id": "call_2",
                                    "type": "function",
                                    "function": {"name": "list_drivers", "arguments": "{}"},
                                },
                                {
                                    "id": "call_3",
                                    "type": "function",
                                    "function": {"name": "get_maintenance_priorities", "arguments": "{}"},
                                },
                            ],
                        ),
                        finish_reason="tool_calls",
                    )
                return LLMResponse(
                    message=LLMMessage(role="assistant", content="Synthesized vehicle, driver, and maintenance status."),
                    finish_reason="stop",
                )

            async def chat_stream(self, messages, tools=None, temperature=0.0, max_tokens=None, model=None):
                resp = await self.chat(messages, tools=tools, model=model)
                if resp.message.content:
                    yield {"type": "token", "delta": resp.message.content}
                if resp.message.tool_calls:
                    yield {"type": "tool_calls", "tool_calls": resp.message.tool_calls}
                yield {"type": "done", "finish_reason": resp.finish_reason or "stop"}

        monkeypatch.setattr(settings, "COPILOT_FAST_MODEL", "fg-fast-test")
        monkeypatch.setattr(settings, "COPILOT_REASONING_MODEL", "fg-reasoning-test")

        async with SqlAlchemyUnitOfWork(database.async_session_factory) as main_uow:
            await database.bind_session_tenant(main_uow.session, comp_a_id)
            main_sess_id = id(main_uow.session)

            svc = CopilotService(uow=main_uow, company_id=comp_a_id, user_id=mgr_a_id)
            llm_spy = _ParallelLLM()
            svc.llm = llm_spy

            res = await svc.chat(CopilotChatRequest(message="Check fleet truck summary and drivers"))
            assert len(res.metadata["tools_used"]) == 3
            assert res.metadata["tools_used"] == [
                "get_vehicle_summary",
                "list_drivers",
                "get_maintenance_priorities",
            ]
            # Each parallel tool opened its own distinct tenant-bound AsyncSession (never main_sess_id)
            assert len(opened_sessions) == 3
            sess_ids = {sid for sid, _ in opened_sessions}
            assert len(sess_ids) == 3
            assert main_sess_id not in sess_ids
            assert all(cid == comp_a_id for _, cid in opened_sessions)
            assert max_in_flight >= 2

            # Zero Canary / cross-tenant data leaked into driver list metadata
            assert not any("CANARY DRIVER B" in str(d) for d in res.metadata.get("drivers", []))

            # Deterministic fast/reasoning routing across turns without any extra LLM call
            assert llm_spy.turns == 2
            assert llm_spy.seen_models[0] == "fg-fast-test"
            assert llm_spy.seen_models[1] == "fg-reasoning-test"
            assert res.metadata["model_route"]["tier"] == "escalated"

            # Verify streaming path also emits tool_start / tool_end cleanly for parallel tools
            opened_sessions.clear()
            svc.llm = _ParallelLLM()
            stream_events = [
                ev async for ev in svc.chat_stream(CopilotChatRequest(message="Check truck and drivers"))
            ]
            ev_names = [e["event"] for e in stream_events]
            assert ev_names.count("status") == 6  # 3 tool_start + 3 tool_end
            assert ev_names[-1] == "done"
            done_meta = stream_events[-1]["data"]["metadata"]
            assert done_meta["model_route"]["tier"] == "escalated"
            assert len(opened_sessions) == 3
    finally:
        async with database.async_session_factory() as s:
            conv_ids = (
                await s.execute(
                    select(Conversation.id).where(Conversation.company_id.in_(created_company_ids))
                )
            ).scalars().all()
            if conv_ids:
                await s.execute(delete(ConversationMessage).where(ConversationMessage.conversation_id.in_(conv_ids)))
            await s.execute(delete(Conversation).where(Conversation.company_id.in_(created_company_ids)))
            await s.execute(delete(Trip).where(Trip.company_id.in_(created_company_ids)))
            await s.execute(delete(Vehicle).where(Vehicle.company_id.in_(created_company_ids)))
            await s.execute(delete(Driver).where(Driver.company_id.in_(created_company_ids)))
            await s.execute(delete(User).where(User.company_id.in_(created_company_ids)))
            await s.execute(delete(Company).where(Company.id.in_(created_company_ids)))
            await s.commit()


def test_copilot_model_router_deterministic_tiers(monkeypatch):
    monkeypatch.setattr(settings, "COPILOT_FAST_MODEL", "model-fast-01")
    monkeypatch.setattr(settings, "COPILOT_REASONING_MODEL", "model-reason-01")
    router = CopilotModelRouter()

    # Fast tier cases
    for prompt in (
        "Hi",
        "Where is UP-16-AB-1234?",
        "List available drivers right now",
        "2000 ka diesel dala UP-16-AB-1234 me",
    ):
        decision = router.select_route(message=prompt, tools_used=[], iteration=1)
        assert decision.tier == "fast", f"Expected fast for: {prompt}"
        assert decision.model == "model-fast-01"

    # Reasoning tier cases
    for prompt in (
        "Why did UP-16-AB-1234 diesel spend spike vs last 30 days?",
        "Compare profit margin between Delhi -> Jaipur and Agra -> Pune",
        "Which truck should we recommend for the Delhi load?",
        "Investigate possible fuel theft and ghost toll anomalies on MH-12-XY-9999",
    ):
        decision = router.select_route(message=prompt, tools_used=[], iteration=1)
        assert decision.tier == "reasoning", f"Expected reasoning for: {prompt}"
        assert decision.model == "model-reason-01"

    # Iteration 2 after >2 tools upgrades to escalated -> reasoning model
    synth = router.select_route(
        message="Check my truck",
        tools_used=["get_vehicle_summary", "get_maintenance_priorities", "list_drivers"],
        iteration=2,
    )
    assert synth.tier == "escalated"
    assert synth.model == "model-reason-01"


def test_alembic_conversation_metadata_migration_compiles():
    backend_dir = Path(__file__).resolve().parents[2]
    alembic_cfg = Config()
    alembic_cfg.set_main_option("script_location", str(backend_dir / "migrations"))
    alembic_cfg.set_main_option("sqlalchemy.url", "sqlite+aiosqlite:///./test_db.sqlite")
    command.upgrade(alembic_cfg, "e4f5a6b7c8d9:f5a6b7c8d9e0", sql=True)


def test_copilot_router_and_openai_provider_gemini_guard(monkeypatch):
    """
    When GEMINI_API_KEY is active or LLM_BASE_URL points to Google Gemini,
    neither CopilotModelRouter nor OpenAIProvider may send `gpt-*` (e.g. gpt-4o-mini)
    to Gemini's OpenAI-compatible endpoint; default falls back to gemini-3.5-flash-lite
    and respects configured GEMINI_MODEL / OPENAI_MODEL values.
    """
    from infrastructure.llm.openai_provider import OpenAIProvider

    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-gemini-key")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    monkeypatch.setattr(settings, "LLM_BASE_URL", None)
    monkeypatch.setattr(settings, "GEMINI_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setattr(settings, "OPENAI_MODEL", "gpt-4o")
    monkeypatch.setattr(settings, "OPENAI_FAST_MODEL", "gpt-4o-mini")
    monkeypatch.setattr(settings, "OPENAI_REASONING_MODEL", "gpt-4o")
    monkeypatch.setattr(settings, "COPILOT_FAST_MODEL", None)
    monkeypatch.setattr(settings, "COPILOT_REASONING_MODEL", None)

    router = CopilotModelRouter()
    assert router.select_route(message="Hi").model == "gemini-3.5-flash-lite"
    assert router.select_route(message="Why did diesel spend spike?").model == "gemini-3.5-flash-lite"

    provider = OpenAIProvider()
    assert provider.model == "gemini-3.5-flash-lite"
    kwargs_guarded = provider._build_completion_kwargs(
        [LLMMessage(role="user", content="hi")],
        tools=None,
        temperature=0.0,
        max_tokens=None,
        stream=True,
        model="gpt-4o-mini",
    )
    assert kwargs_guarded["model"] == "gemini-3.5-flash-lite"

    # Also test explicit LLM_BASE_URL pointing to Gemini with custom GEMINI_MODEL
    monkeypatch.setattr(settings, "GEMINI_API_KEY", None)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "key-for-compat")
    monkeypatch.setattr(
        settings,
        "LLM_BASE_URL",
        "https://generativelanguage.googleapis.com/v1beta/openai/",
    )
    monkeypatch.setattr(settings, "GEMINI_MODEL", "gemini-2.5-flash")

    router2 = CopilotModelRouter()
    assert router2.select_route(message="Hi").model == "gemini-2.5-flash"
    provider2 = OpenAIProvider()
    kwargs_custom = provider2._build_completion_kwargs(
        [LLMMessage(role="user", content="hi")],
        tools=None,
        temperature=0.0,
        max_tokens=None,
        stream=True,
        model="gpt-4o-mini",
    )
    assert kwargs_custom["model"] == "gemini-2.5-flash"
