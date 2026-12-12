"""
Focused Optimization Suite for FleetGuard Copilot:
1. Entity memory precedence (explicit > routeContext > pinned), 30m TTL, cross-tenant rejection,
   and PII-safe wrapped 2-line turn context injection.
2. Parallel read-only tool execution (MAX_PARALLEL_TOOLS=4 semaphore, distinct tenant-bound
   open_read_uow sessions, tool_call_id order preservation, [E#] deduplication, metadata merge,
   and isolated per-tool error fallback without crashing sibling tools).
3. Deterministic CopilotModelRouter + mid-turn escalation (`escalated` on >2 tools or
   GHOST_TOLL / STATIONARY_FUEL_DROP) + persisted `execution_trace` in `message_metadata`.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, select

import database
from config import settings
from infrastructure.llm.provider import LLMMessage, LLMResponse
from infrastructure.uow import SqlAlchemyUnitOfWork
from models.company import Company, CompanyStatus
from models.conversation import Conversation, ConversationMessage
from models.driver_domain import Driver, DriverStatus
from models.trip_domain import Trip, TripStatus
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from schemas.copilot import CopilotChatRequest
from services.copilot_entity_memory import ACTIVE_ENTITY_TTL_MINUTES
from services.copilot_model_router import CopilotModelRouter
from services.copilot_service import MAX_PARALLEL_TOOLS, CopilotService
from services.copilot_tools import CopilotToolExecutor
from tests.evals.conftest import EvalUoW
from utils.security import hash_password


async def _seed_tenant(db_session, tag: str) -> tuple[Company, User]:
    uid = uuid.uuid4().hex[:6]
    comp = Company(
        company_name=f"Opt Fleet {tag} {uid}",
        owner_name=f"Owner {tag}",
        mobile_number=f"95{tag[:2]}{uid[:6]}",
        email=f"opt-{tag}-{uid}@fleetguard.local",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add(comp)
    await db_session.flush()

    mgr = User(
        company_id=comp.id,
        full_name=f"Mgr {tag}",
        email=f"optmgr-{tag}-{uid}@fleetguard.local",
        mobile_number=f"94{tag[:2]}{uid[:6]}",
        password_hash=hash_password("Pass#1234"),
        role=UserRole.FLEET_MANAGER,
        is_active=True,
    )
    db_session.add(mgr)
    await db_session.flush()
    return comp, mgr


@pytest.mark.asyncio
async def test_entity_memory_precedence_route_context_ttl_and_pii_safety(db_session):
    now = datetime.now(timezone.utc)
    uid = uuid.uuid4().hex[:5]
    comp_a, mgr_a = await _seed_tenant(db_session, f"opta{uid}")
    comp_b, _ = await _seed_tenant(db_session, f"optb{uid}")

    secret_phone = f"+9199001122{int(uid[:2], 16):02d}"
    drv = Driver(
        company_id=comp_a.id,
        name=f"Ramesh Opti {uid}",
        phone_number=secret_phone,
        status=DriverStatus.ACTIVE,
    )
    db_session.add(drv)
    await db_session.flush()

    veh1 = Vehicle(
        company_id=comp_a.id,
        registration_number=f"UP-16-OA-{uid[:4]}",
        make="Tata",
        model="Signa",
        vehicle_class="HEAVY_DUTY",
        status=VehicleStatus.ACTIVE,
        assigned_driver_id=drv.id,
    )
    veh2 = Vehicle(
        company_id=comp_a.id,
        registration_number=f"UP-16-OB-{uid[:4]}",
        make="Ashok",
        model="3520",
        vehicle_class="HEAVY_DUTY",
        status=VehicleStatus.ACTIVE,
    )
    veh_b = Vehicle(
        company_id=comp_b.id,
        registration_number=f"MH-12-XB-{uid[:4]}",
        make="Eicher",
        model="Pro",
        vehicle_class="HEAVY_DUTY",
        status=VehicleStatus.ACTIVE,
    )
    db_session.add_all([veh1, veh2, veh_b])
    await db_session.flush()

    trip = Trip(
        trip_id=f"TRP-{int(uid, 16) % 9000 + 1000}",
        company_id=comp_a.id,
        vehicle_id=veh1.id,
        driver_id=drv.id,
        status=TripStatus.IN_PROGRESS,
        origin_location="Agra",
        destination_location="Pune",
        actual_start_time=now - timedelta(hours=2),
    )
    db_session.add(trip)
    await db_session.flush()

    prompts_seen: list[str] = []

    class _CaptureLLM:
        async def chat(self, messages, tools=None, temperature=0.0, max_tokens=None, model=None):
            prompts_seen.append(messages[-1].content)
            return LLMResponse(
                message=LLMMessage(role="assistant", content="Status checked."),
                finish_reason="stop",
            )

    uow = EvalUoW(db_session)
    svc = CopilotService(uow=uow, company_id=comp_a.id, user_id=mgr_a.id)
    svc.llm = _CaptureLLM()

    # 1) Turn 1: frontend routeContext pins veh1
    r1 = await svc.chat(
        CopilotChatRequest(
            message="How is this truck running?",
            routeContext=f"/vehicles/{veh1.id}",
        )
    )
    assert r1.metadata["execution_trace"]["entity_resolution_source"] == "route_context"
    assert r1.metadata["active_entities"]["vehicle"]["reg"] == veh1.registration_number

    # 2) Turn 2: follow-up turn resolves from pinned entity
    r2 = await svc.chat(
        CopilotChatRequest(
            conversation_id=r1.conversation_id,
            message="What is its current maintenance state?",
        )
    )
    assert r2.metadata["execution_trace"]["entity_resolution_source"] == "pinned"
    assert f"Active context: Vehicle {veh1.registration_number}" in prompts_seen[-1]
    assert secret_phone not in prompts_seen[-1]

    # 3) Turn 3: explicit plate mention + routeContext -> explicit wins & overwrites pinned vehicle
    r3 = await svc.chat(
        CopilotChatRequest(
            conversation_id=r1.conversation_id,
            message=f"Actually check {veh2.registration_number} instead",
            routeContext=f"/vehicles/{veh1.id}",
        )
    )
    assert r3.metadata["execution_trace"]["entity_resolution_source"] == "explicit"
    assert r3.metadata["active_entities"]["vehicle"]["id"] == veh2.id
    assert r3.metadata["active_entities"]["vehicle"]["reg"] == veh2.registration_number

    # 4) Stale pinned entries (> 30 min) expire automatically on next turn
    stale_iso = (datetime.now(timezone.utc) - timedelta(minutes=ACTIVE_ENTITY_TTL_MINUTES + 1)).isoformat()
    await uow.repositories.conversation.update_metadata(
        r1.conversation_id,
        mgr_a.id,
        comp_a.id,
        {
            "active_entities": {
                "vehicle": {"id": veh2.id, "reg": veh2.registration_number, "updated_at": stale_iso},
            }
        },
    )
    r4 = await svc.chat(
        CopilotChatRequest(
            conversation_id=r1.conversation_id,
            message="Check location",
        )
    )
    assert r4.metadata["execution_trace"]["entity_resolution_source"] == "none"
    assert r4.metadata["active_entities"] == {}
    assert "Active context:" not in prompts_seen[-1]

    # 5) Cross-tenant routeContext ID is silently ignored & never pinned
    r5 = await svc.chat(
        CopilotChatRequest(
            message="Open vehicle details",
            routeContext=f"/vehicles/{veh_b.id}",
        )
    )
    assert r5.metadata["execution_trace"]["entity_resolution_source"] == "none"
    assert r5.metadata["active_entities"] == {}
    assert veh_b.registration_number not in prompts_seen[-1]


@pytest.mark.asyncio
async def test_parallel_tool_execution_semaphore_isolation_and_error_handling(monkeypatch):
    uid = uuid.uuid4().hex[:6]
    shared_uuid = str(uuid.uuid4())
    extra_uuids = [str(uuid.uuid4()) for _ in range(4)]
    now_iso = datetime.now(timezone.utc).isoformat()
    created_cids: list[int] = []

    async with database.async_session_factory() as s:
        comp = Company(
            company_name=f"ParOpt {uid}",
            owner_name="Owner",
            mobile_number=f"9300{uid}",
            email=f"paropt-{uid}@test.local",
            status=CompanyStatus.ACTIVE,
        )
        s.add(comp)
        await s.flush()
        created_cids.append(comp.id)
        mgr = User(
            company_id=comp.id,
            full_name="ParOpt Mgr",
            email=f"paroptmgr-{uid}@test.local",
            mobile_number=f"9301{uid}",
            password_hash=hash_password("Pass#1234"),
            role=UserRole.FLEET_MANAGER,
            is_active=True,
        )
        s.add(mgr)
        await s.commit()
        comp_id, mgr_id = comp.id, mgr.id

    try:
        opened_sessions: list[tuple[int, int | None]] = []
        orig_open = database.open_read_uow

        @asynccontextmanager
        async def _spied_open(company_id=None):
            async with orig_open(company_id) as task_uow:
                opened_sessions.append((id(task_uow.session), task_uow.session.info.get("company_id")))
                yield task_uow

        monkeypatch.setattr(database, "open_read_uow", _spied_open)

        in_flight = 0
        max_in_flight = 0

        async def _mock_execute(self, tool_name, args):
            nonlocal in_flight, max_in_flight
            in_flight += 1
            max_in_flight = max(max_in_flight, in_flight)
            try:
                await asyncio.sleep(0.04)
                idx = int(args.get("vehicle_id", 0) or 0)
                if idx == 3:
                    raise RuntimeError("Simulated isolated tool failure")
                cit_uuid = shared_uuid if idx in (1, 2) else extra_uuids[idx % len(extra_uuids)]
                payload = {
                    "ok": True,
                    "idx": idx,
                    "citations": [
                        {
                            "event_id": cit_uuid,
                            "event_type": "FUEL_FILLED",
                            "occurred_at": now_iso,
                            "verification_status": "VERIFIED",
                            "label": f"Check {idx}",
                        }
                    ],
                }
                if idx == 1:
                    payload["expense_draft"] = {"amount_inr": 1500.0, "vehicle_id": 1}
                elif idx == 2:
                    payload["whatsapp_draft"] = {"recipient_name": "Ramesh", "message_text": "Hi"}
                elif idx == 4:
                    payload["dispatch_drafts"] = [{"type": "open_trip_modal", "label": "Assign", "vehicle_id": 4}]
                return json.dumps(payload)
            finally:
                in_flight -= 1

        monkeypatch.setattr(CopilotToolExecutor, "execute", _mock_execute)

        assert MAX_PARALLEL_TOOLS == 4

        seen_tool_msg_order: list[str] = []

        class _FiveToolLLM:
            def __init__(self):
                self.turn = 0

            async def chat(self, messages, tools=None, temperature=0.0, max_tokens=None, model=None):
                self.turn += 1
                if self.turn == 1:
                    return LLMResponse(
                        message=LLMMessage(
                            role="assistant",
                            content="",
                            tool_calls=[
                                {
                                    "id": f"call_ord_{i}",
                                    "type": "function",
                                    "function": {
                                        "name": "get_vehicle_summary",
                                        "arguments": json.dumps({"vehicle_id": i}),
                                    },
                                }
                                for i in range(1, 6)
                            ],
                        ),
                        finish_reason="tool_calls",
                    )
                for m in messages:
                    if m.role == "tool" and m.tool_call_id:
                        seen_tool_msg_order.append(m.tool_call_id)
                return LLMResponse(
                    message=LLMMessage(role="assistant", content="Done [E1]."),
                    finish_reason="stop",
                )

        async with SqlAlchemyUnitOfWork(database.async_session_factory) as main_uow:
            await database.bind_session_tenant(main_uow.session, comp_id)
            svc = CopilotService(uow=main_uow, company_id=comp_id, user_id=mgr_id)
            svc.llm = _FiveToolLLM()

            res = await svc.chat(CopilotChatRequest(message="Check vehicles"))

            # Semaphore cap strictly respected: <= MAX_PARALLEL_TOOLS (4) concurrent out of 5 calls
            assert 2 <= max_in_flight <= MAX_PARALLEL_TOOLS
            assert len(opened_sessions) == 5
            assert len({sid for sid, _ in opened_sessions}) == 5
            assert all(cid == comp_id for _, cid in opened_sessions)

            # Tool messages re-assembled in exact tool_call_id order
            assert seen_tool_msg_order == [f"call_ord_{i}" for i in range(1, 6)]

            # Failing call #3 isolated cleanly as error payload without dropping siblings #1,#2,#4,#5
            db_msgs = await main_uow.repositories.conversation.get_messages(res.conversation_id)
            tool_msgs = [m for m in db_msgs if m.role == "tool"]
            assert [m.tool_call_id for m in tool_msgs] == [f"call_ord_{i}" for i in range(1, 6)]
            err_payload = json.loads(tool_msgs[2].content)
            assert err_payload["error"] == "Tool Execution Error"
            assert err_payload["tool_call_id"] == "call_ord_3"

            # Shared UUID deduplicated to a single [E1] citation + drafts merged
            cit_ids = [c["event_id"] for c in res.metadata["citations"]]
            assert cit_ids.count(shared_uuid) == 1
            assert len(res.metadata["expense_drafts"]) == 1
            assert len(res.metadata["whatsapp_drafts"]) == 1
            assert len(res.metadata["dispatch_drafts"]) == 1

            # execution_trace recorded accurately
            trace = res.metadata["execution_trace"]
            assert trace["tools_executed"] == 5
            assert trace["parallel"] is True
            assert isinstance(trace["tool_wall_ms"], int) and trace["tool_wall_ms"] >= 0
    finally:
        async with database.async_session_factory() as s:
            conv_ids = (
                await s.execute(select(Conversation.id).where(Conversation.company_id.in_(created_cids)))
            ).scalars().all()
            if conv_ids:
                await s.execute(delete(ConversationMessage).where(ConversationMessage.conversation_id.in_(conv_ids)))
            await s.execute(delete(Conversation).where(Conversation.company_id.in_(created_cids)))
            await s.execute(delete(User).where(User.company_id.in_(created_cids)))
            await s.execute(delete(Company).where(Company.id.in_(created_cids)))
            await s.commit()


@pytest.mark.asyncio
async def test_model_router_escalation_and_execution_trace(db_session, monkeypatch):
    uid = uuid.uuid4().hex[:5]
    comp, mgr = await _seed_tenant(db_session, f"rt{uid}")

    monkeypatch.setattr(settings, "COPILOT_FAST_MODEL", None)
    monkeypatch.setattr(settings, "COPILOT_REASONING_MODEL", None)
    monkeypatch.setattr(settings, "OPENAI_FAST_MODEL", "gpt-4o-mini")
    monkeypatch.setattr(settings, "OPENAI_REASONING_MODEL", "gpt-4o")

    # Direct unit tests of CopilotModelRouter.select_tier
    assert CopilotModelRouter.select_tier("Where is truck UP-16-AB-1234?", False) == "fast"
    assert CopilotModelRouter.select_tier("x" * 140, True) == "reasoning"
    for kw in ("why", "kyun", "compare", "best truck", "margin", "audit", "investigate", "dispatch", "recommend", "pnl", "khata"):
        assert CopilotModelRouter.select_tier(f"Check {kw} now", False) == "reasoning"

    # End-to-end Ghost Toll mid-turn escalation from fast -> escalated (OPENAI_REASONING_MODEL)
    async def _ghost_toll_exec(self, tool_name, args):
        return json.dumps({
            "vehicle_id": 1,
            "toll_summary": {"ghost_toll_count": 1},
            "recent_tolls": [{"reconciliation_status": "GHOST_TOLL", "plaza_name": "Kherki"}],
        })

    monkeypatch.setattr(CopilotToolExecutor, "execute", _ghost_toll_exec)

    seen_models: list[str | None] = []

    class _GhostEscalationLLM:
        def __init__(self):
            self.turn = 0

        async def chat(self, messages, tools=None, temperature=0.0, max_tokens=None, model=None):
            self.turn += 1
            seen_models.append(model)
            if self.turn == 1:
                return LLMResponse(
                    message=LLMMessage(
                        role="assistant",
                        content="",
                        tool_calls=[
                            {
                                "id": "call_gt_1",
                                "type": "function",
                                "function": {"name": "get_ulip_compliance_and_tolls", "arguments": '{"vehicle_identifier": "UP-16-AB-1234"}'},
                            }
                        ],
                    ),
                    finish_reason="tool_calls",
                )
            return LLMResponse(
                message=LLMMessage(role="assistant", content="Found a GHOST_TOLL discrepancy."),
                finish_reason="stop",
            )

    uow = EvalUoW(db_session)
    svc = CopilotService(uow=uow, company_id=comp.id, user_id=mgr.id)
    svc.llm = _GhostEscalationLLM()

    res = await svc.chat(CopilotChatRequest(message="Check toll records"))
    assert seen_models == ["gpt-4o-mini", "gpt-4o"]

    trace = res.metadata["execution_trace"]
    assert trace["model_tier"] == "escalated"
    assert trace["tools_executed"] == 1
    assert trace["parallel"] is False

    # Confirm execution_trace was persisted onto ConversationMessage.message_metadata in DB
    db_msgs = await uow.repositories.conversation.get_messages(res.conversation_id)
    assistant_msgs = [m for m in db_msgs if m.role == "assistant" and m.message_metadata]
    assert assistant_msgs
    persisted_trace = assistant_msgs[-1].message_metadata["execution_trace"]
    assert persisted_trace == trace
