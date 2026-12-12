"""
Tests for deterministic DispatchRecommenderService & Copilot recommend_dispatch_assignment tool:
1. Fail-closed hard gates (expired VAHAN permit, missing TRANS/HMV SARATHI endorsement,
   and busy IN_PROGRESS/IN_TRANSIT trucks excluded cleanly into excluded_nearby).
2. Deterministic 0-100 ranking (deadhead proximity, stale GPS -10 penalty, neutral 17.5
   when origin coords omitted, completed lane margin, EXPIRING_SOON compliance, GHOST_TOLL penalty).
3. Read-only Copilot integration via CopilotService.chat() (0 DB writes, 0 external HTTP calls,
   0 raw UUIDs / driver phone_number leaked to LLM or reply, [E#] citations + dispatch_drafts).
4. Cross-tenant isolation across companies.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import func, select

from infrastructure.llm.provider import LLMMessage, LLMResponse
from models.company import Company, CompanyStatus
from models.driver_domain import Driver, DriverStatus
from models.expense_domain import Expense, ExpenseCategory, ExpenseStatus
from models.location_tracking import LocationSource, VehicleCurrentLocation
from models.operational_event import (
    CaptureMethod,
    EntityType,
    EventType,
    OperationalEvent,
    VerificationStatus,
)
from models.trip_domain import Trip, TripStatus
from models.ulip import FastagTollTransaction, ULIPVerificationRecord
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from schemas.copilot import CopilotChatRequest
from services.copilot_service import CopilotService
from services.copilot_tools import CopilotToolExecutor
from services.dispatch_recommender_service import DispatchRecommenderService
from tests.evals.conftest import EvalUoW
from utils.security import hash_password

UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)


async def _make_company_and_manager(db_session, tag: str) -> tuple[Company, User]:
    uid = uuid.uuid4().hex[:6]
    comp = Company(
        company_name=f"Dispatch Fleet {tag} {uid}",
        owner_name=f"Owner {tag}",
        mobile_number=f"98{tag[:2]}{uid[:6]}",
        email=f"disp-{tag}-{uid}@fleetguard.local",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add(comp)
    await db_session.flush()

    mgr = User(
        company_id=comp.id,
        full_name=f"Manager {tag}",
        email=f"mgr-{tag}-{uid}@fleetguard.local",
        mobile_number=f"97{tag[:2]}{uid[:6]}",
        password_hash=hash_password("Pass#1234"),
        role=UserRole.FLEET_MANAGER,
        is_active=True,
    )
    db_session.add(mgr)
    await db_session.flush()
    return comp, mgr


@pytest.mark.asyncio
async def test_hard_compliance_and_availability_gates(db_session):
    now = datetime.now(timezone.utc)
    uid = uuid.uuid4().hex[:5]
    comp, _ = await _make_company_and_manager(db_session, f"gate{uid}")

    # Drivers: one LMV-only driver (must be excluded for HEAVY_DUTY), one TRANS/HMV driver
    drv_lmv = Driver(
        company_id=comp.id,
        name=f"Raju LMV {uid}",
        phone_number=f"+9191111{uid}",
        status=DriverStatus.ACTIVE,
        driver_score=95.0,
    )
    drv_heavy = Driver(
        company_id=comp.id,
        name=f"Vikram Heavy {uid}",
        phone_number=f"+9192222{uid}",
        status=DriverStatus.ACTIVE,
        driver_score=90.0,
    )
    db_session.add_all([drv_lmv, drv_heavy])
    await db_session.flush()

    # Vehicles: expired permit (closest), in-transit busy, clean compliant truck
    veh_expired = Vehicle(
        company_id=comp.id,
        registration_number=f"UP-16-EX-{uid}",
        make="Tata",
        model="Signa",
        vehicle_class="HEAVY_DUTY",
        status=VehicleStatus.ACTIVE,
        assigned_driver_id=drv_heavy.id,
    )
    veh_busy = Vehicle(
        company_id=comp.id,
        registration_number=f"UP-16-BS-{uid}",
        make="Tata",
        model="Prima",
        vehicle_class="HEAVY_DUTY",
        status=VehicleStatus.ACTIVE,
    )
    veh_ok = Vehicle(
        company_id=comp.id,
        registration_number=f"UP-16-OK-{uid}",
        make="Ashok",
        model="3520",
        vehicle_class="HEAVY_DUTY",
        status=VehicleStatus.ACTIVE,
        assigned_driver_id=drv_heavy.id,
    )
    db_session.add_all([veh_expired, veh_busy, veh_ok])
    await db_session.flush()

    # GPS: veh_expired sits closest at ~0 km from Delhi origin (28.6139, 77.2090)
    db_session.add_all([
        VehicleCurrentLocation(
            vehicle_id=veh_expired.id,
            source=LocationSource.HARDWARE_GPS,
            latitude=28.6140,
            longitude=77.2091,
            last_timestamp=now - timedelta(minutes=10),
            last_received_at=now - timedelta(minutes=10),
        ),
        VehicleCurrentLocation(
            vehicle_id=veh_busy.id,
            source=LocationSource.HARDWARE_GPS,
            latitude=28.6200,
            longitude=77.2100,
            last_timestamp=now - timedelta(minutes=10),
            last_received_at=now - timedelta(minutes=10),
        ),
        VehicleCurrentLocation(
            vehicle_id=veh_ok.id,
            source=LocationSource.HARDWARE_GPS,
            latitude=28.7000,
            longitude=77.3000,
            last_timestamp=now - timedelta(minutes=10),
            last_received_at=now - timedelta(minutes=10),
        ),
    ])

    # Active IN_PROGRESS trip blocking veh_busy (driver unassigned so drv_heavy stays free)
    db_session.add(
        Trip(
            trip_id=f"TRP-BUSY-{uid}",
            company_id=comp.id,
            vehicle_id=veh_busy.id,
            driver_id=None,
            status=TripStatus.IN_PROGRESS,
            origin_location="Delhi",
            destination_location="Agra",
            actual_start_time=now - timedelta(hours=2),
        )
    )

    # Local VAHAN & SARATHI ULIP snapshots
    db_session.add_all([
        ULIPVerificationRecord(
            id=uuid.uuid4(),
            company_id=comp.id,
            source="VAHAN",
            entity_type="vehicle",
            entity_id=veh_expired.id,
            lookup_key_hash=f"vexp-{uid}",
            status="EXPIRED",
            verified_payload={
                "rc_status": "ACTIVE",
                "permit_upto": (now - timedelta(days=3)).date().isoformat(),
                "fitness_upto": (now + timedelta(days=90)).date().isoformat(),
            },
            expires_at=now - timedelta(days=3),
            fetched_at=now - timedelta(hours=1),
        ),
        ULIPVerificationRecord(
            id=uuid.uuid4(),
            company_id=comp.id,
            source="VAHAN",
            entity_type="vehicle",
            entity_id=veh_ok.id,
            lookup_key_hash=f"vok-{uid}",
            status="VALID",
            verified_payload={
                "rc_status": "ACTIVE",
                "permit_upto": (now + timedelta(days=120)).date().isoformat(),
                "fitness_upto": (now + timedelta(days=120)).date().isoformat(),
                "insurance_upto": (now + timedelta(days=120)).date().isoformat(),
            },
            expires_at=now + timedelta(days=120),
            fetched_at=now - timedelta(hours=1),
        ),
        ULIPVerificationRecord(
            id=uuid.uuid4(),
            company_id=comp.id,
            source="SARATHI",
            entity_type="driver",
            entity_id=drv_lmv.id,
            lookup_key_hash=f"dlmv-{uid}",
            status="VALID",
            verified_payload={
                "dl_status": "ACTIVE",
                "vehicle_classes": ["LMV"],
                "validity_nt": (now + timedelta(days=300)).date().isoformat(),
            },
            expires_at=now + timedelta(days=300),
            fetched_at=now - timedelta(hours=1),
        ),
        ULIPVerificationRecord(
            id=uuid.uuid4(),
            company_id=comp.id,
            source="SARATHI",
            entity_type="driver",
            entity_id=drv_heavy.id,
            lookup_key_hash=f"dheavy-{uid}",
            status="VALID",
            verified_payload={
                "dl_status": "ACTIVE",
                "vehicle_classes": ["LMV", "TRANS", "HMV"],
                "validity_tr": (now + timedelta(days=200)).date().isoformat(),
            },
            expires_at=now + timedelta(days=200),
            fetched_at=now - timedelta(hours=1),
        ),
    ])
    await db_session.flush()

    res = await DispatchRecommenderService(db_session, company_id=comp.id).recommend(
        origin_city="Delhi",
        destination_city="Jaipur",
        origin_lat=28.6139,
        origin_lng=77.2090,
        required_vehicle_class="HEAVY_DUTY",
        limit=3,
    )

    assert len(res.recommendations) == 1
    assert res.recommendations[0].vehicle_reg == veh_ok.registration_number
    assert res.recommendations[0].driver_name == drv_heavy.name
    assert res.recommendations[0].rank == 1

    excl_reasons = {e.label: e.reason for e in res.excluded_nearby}
    assert excl_reasons[veh_expired.registration_number] == "VAHAN permit expired"
    assert excl_reasons[veh_busy.registration_number] == "Vehicle currently on active trip"
    assert excl_reasons[drv_lmv.name] == "SARATHI missing TRANS/HMV endorsement"


@pytest.mark.asyncio
async def test_deterministic_ranking_stale_gps_expiring_ulip_and_ghost_tolls(db_session):
    now = datetime.now(timezone.utc)
    uid = uuid.uuid4().hex[:5]
    comp, _ = await _make_company_and_manager(db_session, f"rank{uid}")

    drv_a = Driver(
        company_id=comp.id,
        name=f"Arjun Top {uid}",
        phone_number=f"+9193111{uid}",
        status=DriverStatus.ACTIVE,
        driver_score=92.0,
    )
    drv_b = Driver(
        company_id=comp.id,
        name=f"Babloo Mid {uid}",
        phone_number=f"+9194222{uid}",
        status=DriverStatus.ACTIVE,
        driver_score=85.0,
    )
    db_session.add_all([drv_a, drv_b])
    await db_session.flush()

    veh_top = Vehicle(
        company_id=comp.id,
        registration_number=f"UP-16-TP-{uid}",
        make="Tata",
        model="5530",
        vehicle_class="HEAVY_DUTY",
        status=VehicleStatus.ACTIVE,
        assigned_driver_id=drv_a.id,
    )
    veh_mid = Vehicle(
        company_id=comp.id,
        registration_number=f"UP-16-MD-{uid}",
        make="Eicher",
        model="Pro",
        vehicle_class="HEAVY_DUTY",
        status=VehicleStatus.ACTIVE,
        assigned_driver_id=drv_b.id,
    )
    db_session.add_all([veh_top, veh_mid])
    await db_session.flush()

    # veh_top ~5km away with fresh GPS; veh_mid ~125km away with stale >24h GPS
    db_session.add_all([
        VehicleCurrentLocation(
            vehicle_id=veh_top.id,
            source=LocationSource.HARDWARE_GPS,
            latitude=28.6500,
            longitude=77.2300,
            last_timestamp=now - timedelta(minutes=15),
            last_received_at=now - timedelta(minutes=15),
        ),
        VehicleCurrentLocation(
            vehicle_id=veh_mid.id,
            source=LocationSource.HARDWARE_GPS,
            latitude=27.5500,
            longitude=77.6500,
            last_timestamp=now - timedelta(hours=30),
            last_received_at=now - timedelta(hours=30),
        ),
    ])

    # Verified ULIP events + EXPIRING_SOON VAHAN for veh_mid
    ev_vahan_top = OperationalEvent(
        id=uuid.uuid4(),
        company_id=comp.id,
        event_type=EventType.VEHICLE_COMPLIANCE_VERIFIED,
        entity_type=EntityType.VEHICLE,
        entity_id=str(veh_top.id),
        occurred_at=now - timedelta(days=1),
        capture_method=CaptureMethod.MANUAL_ENTRY,
        verification_status=VerificationStatus.VERIFIED,
        payload={"registration": veh_top.registration_number},
    )
    db_session.add(ev_vahan_top)
    await db_session.flush()

    db_session.add_all([
        ULIPVerificationRecord(
            id=uuid.uuid4(),
            company_id=comp.id,
            source="VAHAN",
            entity_type="vehicle",
            entity_id=veh_top.id,
            lookup_key_hash=f"vt-{uid}",
            status="VALID",
            verified_payload={
                "rc_status": "ACTIVE",
                "permit_upto": (now + timedelta(days=150)).date().isoformat(),
            },
            expires_at=now + timedelta(days=150),
            fetched_at=now - timedelta(hours=2),
            operational_event_id=ev_vahan_top.id,
        ),
        ULIPVerificationRecord(
            id=uuid.uuid4(),
            company_id=comp.id,
            source="VAHAN",
            entity_type="vehicle",
            entity_id=veh_mid.id,
            lookup_key_hash=f"vm-{uid}",
            status="EXPIRING_SOON",
            verified_payload={
                "rc_status": "ACTIVE",
                "permit_upto": (now + timedelta(days=10)).date().isoformat(),
            },
            expires_at=now + timedelta(days=10),
            fetched_at=now - timedelta(hours=2),
        ),
        ULIPVerificationRecord(
            id=uuid.uuid4(),
            company_id=comp.id,
            source="SARATHI",
            entity_type="driver",
            entity_id=drv_a.id,
            lookup_key_hash=f"da-{uid}",
            status="VALID",
            verified_payload={"dl_status": "ACTIVE", "vehicle_classes": ["TRANS", "HMV"]},
            expires_at=now + timedelta(days=200),
            fetched_at=now - timedelta(hours=2),
        ),
        ULIPVerificationRecord(
            id=uuid.uuid4(),
            company_id=comp.id,
            source="SARATHI",
            entity_type="driver",
            entity_id=drv_b.id,
            lookup_key_hash=f"db-{uid}",
            status="VALID",
            verified_payload={"dl_status": "ACTIVE", "vehicle_classes": ["TRANS"]},
            expires_at=now + timedelta(days=200),
            fetched_at=now - timedelta(hours=2),
        ),
    ])

    # Completed lane trips: veh_top earned Rs 20,000 margin on Delhi -> Jaipur; veh_mid earned Rs 5,000
    tr_top = Trip(
        trip_id=f"TRP-TOP-{uid}",
        company_id=comp.id,
        vehicle_id=veh_top.id,
        driver_id=drv_a.id,
        status=TripStatus.COMPLETED,
        origin_location="Delhi Hub",
        destination_location="Jaipur ICD",
        revenue=45000.0,
        planned_cost=25000.0,
        actual_start_time=now - timedelta(days=8),
        actual_end_time=now - timedelta(days=7),
    )
    tr_mid = Trip(
        trip_id=f"TRP-MID-{uid}",
        company_id=comp.id,
        vehicle_id=veh_mid.id,
        driver_id=drv_b.id,
        status=TripStatus.COMPLETED,
        origin_location="Delhi",
        destination_location="Jaipur",
        revenue=30000.0,
        planned_cost=20000.0,
        actual_start_time=now - timedelta(days=10),
        actual_end_time=now - timedelta(days=9),
    )
    db_session.add_all([tr_top, tr_mid])
    await db_session.flush()

    # Approved expense reduces tr_mid margin from 30k-20k to 30k-25k = Rs 5,000
    db_session.add(
        Expense(
            company_id=comp.id,
            business_id=f"EXP-MID-{uid}",
            vehicle_id=veh_mid.id,
            trip_id=tr_mid.id,
            category=ExpenseCategory.FUEL,
            amount=25000.0,
            approved_amount=25000.0,
            status=ExpenseStatus.APPROVED,
            expense_date=now - timedelta(days=9),
            origin_type="manual",
            origin_id=f"exp-mid-{uid}",
        )
    )

    # GHOST_TOLL penalties on veh_mid (2 x -5 = -10 pts)
    for idx in (1, 2):
        db_session.add(
            FastagTollTransaction(
                id=uuid.uuid4(),
                company_id=comp.id,
                vehicle_id=veh_mid.id,
                external_txn_id=f"FASTAG-GHOST-{idx}-{uid}",
                plaza_code=f"PLZ-{idx}",
                plaza_name="Shahjahanpur Plaza",
                toll_amount_inr=420.0,
                crossed_at=now - timedelta(days=idx),
                reconciliation_status="GHOST_TOLL",
            )
        )
    await db_session.flush()

    res = await DispatchRecommenderService(db_session, company_id=comp.id).recommend(
        origin_city="Delhi",
        destination_city="Jaipur",
        origin_lat=28.6139,
        origin_lng=77.2090,
        limit=3,
    )

    assert len(res.recommendations) == 2
    first, second = res.recommendations[0], res.recommendations[1]
    assert first.vehicle_reg == veh_top.registration_number
    assert first.rank == 1
    assert first.total_score > second.total_score
    assert first.breakdown.avg_lane_margin_inr == pytest.approx(20000.0)
    assert str(ev_vahan_top.id) in first.citation_event_ids

    # Second candidate checks: stale GPS (-10), EXPIRING_SOON (=10 pts + warning), ghost toll penalty
    assert second.vehicle_reg == veh_mid.registration_number
    assert second.breakdown.avg_lane_margin_inr == pytest.approx(5000.0)
    assert second.breakdown.compliance_score == pytest.approx(10.0)
    assert any("GPS location stale" in w for w in second.breakdown.warnings)
    assert any("ghost toll alert" in w.lower() for w in second.breakdown.warnings)
    assert any("expiring within 15 days" in w for w in second.breakdown.warnings)
    assert second.breakdown.reliability_score < first.breakdown.reliability_score

    # Omitting origin_lat/origin_lng yields neutral 17.5 proximity for fresh GPS
    res_no_coords = await DispatchRecommenderService(db_session, company_id=comp.id).recommend(
        origin_city="Delhi",
        destination_city="Jaipur",
        limit=2,
    )
    top_no_coords = res_no_coords.recommendations[0]
    assert top_no_coords.breakdown.proximity_score == pytest.approx(17.5)
    assert top_no_coords.breakdown.deadhead_km is None


@pytest.mark.asyncio
async def test_copilot_read_only_integration_citations_and_pii_safety(db_session, monkeypatch):
    now = datetime.now(timezone.utc)
    uid = uuid.uuid4().hex[:5]
    comp, mgr = await _make_company_and_manager(db_session, f"cop{uid}")

    # Prove zero external HTTP calls occur during tool execution / Copilot chat
    async def _forbid_http(*args, **kwargs):
        raise AssertionError("External HTTP call forbidden inside recommend_dispatch_assignment!")

    monkeypatch.setattr(httpx.AsyncClient, "request", _forbid_http)

    secret_phone = f"+9199887766{int(uid[:2], 16):02d}"
    drv = Driver(
        company_id=comp.id,
        name=f"Suresh Grounded {uid}",
        phone_number=secret_phone,
        status=DriverStatus.ACTIVE,
        driver_score=88.0,
    )
    db_session.add(drv)
    await db_session.flush()

    veh = Vehicle(
        company_id=comp.id,
        registration_number=f"UP-16-CG-{uid}",
        make="Tata",
        model="4018",
        vehicle_class="HEAVY_DUTY",
        status=VehicleStatus.ACTIVE,
        assigned_driver_id=drv.id,
    )
    db_session.add(veh)
    await db_session.flush()

    ev_comp = OperationalEvent(
        id=uuid.uuid4(),
        company_id=comp.id,
        event_type=EventType.VEHICLE_COMPLIANCE_VERIFIED,
        entity_type=EntityType.VEHICLE,
        entity_id=str(veh.id),
        occurred_at=now - timedelta(hours=5),
        capture_method=CaptureMethod.MANUAL_ENTRY,
        verification_status=VerificationStatus.VERIFIED,
        payload={"registration": veh.registration_number},
    )
    db_session.add(ev_comp)
    await db_session.flush()

    db_session.add(
        ULIPVerificationRecord(
            id=uuid.uuid4(),
            company_id=comp.id,
            source="VAHAN",
            entity_type="vehicle",
            entity_id=veh.id,
            lookup_key_hash=f"vcg-{uid}",
            status="VALID",
            verified_payload={"rc_status": "ACTIVE"},
            expires_at=now + timedelta(days=90),
            fetched_at=now - timedelta(hours=5),
            operational_event_id=ev_comp.id,
        )
    )
    db_session.add(
        ULIPVerificationRecord(
            id=uuid.uuid4(),
            company_id=comp.id,
            source="SARATHI",
            entity_type="driver",
            entity_id=drv.id,
            lookup_key_hash=f"dcg-{uid}",
            status="VALID",
            verified_payload={"dl_status": "ACTIVE", "vehicle_classes": ["TRANS"]},
            expires_at=now + timedelta(days=120),
            fetched_at=now - timedelta(hours=5),
        )
    )
    await db_session.flush()

    uow = EvalUoW(db_session)

    # Extra-forbid validation check on tool executor directly
    executor = CopilotToolExecutor(uow=uow, company_id=comp.id, user_id=str(mgr.id))
    bad_raw = await executor.execute(
        "recommend_dispatch_assignment",
        {"origin_city": "Delhi", "destination_city": "Jaipur", "rogue_field": 1},
    )
    assert "error" in json.loads(bad_raw)

    class _MockDispatchLLM:
        def __init__(self):
            self.seen_tool_messages: list[str] = []

        async def chat(self, messages, tools=None, temperature=0.0, max_tokens=None):
            tool_msgs = [m.content for m in messages if m.role == "tool" and m.content]
            if tool_msgs:
                self.seen_tool_messages.extend(tool_msgs)
                return LLMResponse(
                    message=LLMMessage(
                        role="assistant",
                        content=(
                            f"Assign {veh.registration_number} with {drv.name} for "
                            f"Delhi -> Jaipur [E1].\n"
                            f"• Compliance verified [E1]\n"
                            f"• Ready to dispatch immediately."
                        ),
                    ),
                    finish_reason="stop",
                )
            return LLMResponse(
                message=LLMMessage(
                    role="assistant",
                    content="",
                    tool_calls=[
                        {
                            "id": "call_disp_1",
                            "type": "function",
                            "function": {
                                "name": "recommend_dispatch_assignment",
                                "arguments": json.dumps(
                                    {"origin_city": "Delhi", "destination_city": "Jaipur"}
                                ),
                            },
                        }
                    ],
                ),
                finish_reason="tool_calls",
            )

    before_trips = (await db_session.execute(select(func.count(Trip.id)))).scalar_one()
    before_events = (
        await db_session.execute(select(func.count(OperationalEvent.id)))
    ).scalar_one()

    svc = CopilotService(uow=uow, company_id=comp.id, user_id=mgr.id)
    mock_llm = _MockDispatchLLM()
    svc.llm = mock_llm

    chat_res = await svc.chat(
        CopilotChatRequest(message="Who should take the Delhi to Jaipur load?")
    )

    after_trips = (await db_session.execute(select(func.count(Trip.id)))).scalar_one()
    after_events = (
        await db_session.execute(select(func.count(OperationalEvent.id)))
    ).scalar_one()

    # Zero autonomous writes
    assert after_trips == before_trips
    assert after_events == before_events

    # LLM tool output never receives raw UUIDs or driver phone_number
    assert len(mock_llm.seen_tool_messages) == 1
    llm_tool_payload = mock_llm.seen_tool_messages[0]
    assert not UUID_RE.findall(llm_tool_payload)
    assert secret_phone not in llm_tool_payload
    assert secret_phone[-5:] not in llm_tool_payload
    assert not UUID_RE.findall(chat_res.message)

    # Verified [E1] citation & pre-filled open_trip_modal drafts preserved in metadata
    citations = chat_res.metadata.get("citations") or []
    assert any(c.get("ref") == "E1" and c.get("event_id") == str(ev_comp.id) for c in citations)

    drafts = chat_res.metadata.get("dispatch_drafts") or []
    assert len(drafts) == 1
    assert drafts[0]["vehicle_id"] == veh.id
    assert drafts[0]["driver_id"] == drv.id
    assert drafts[0]["type"] == "open_trip_modal"
    assert drafts[0]["origin_city"] == "Delhi"
    assert drafts[0]["destination_city"] == "Jaipur"

    actions = chat_res.metadata.get("actions") or []
    assert any(a.get("type") == "open_trip_modal" for a in actions)


@pytest.mark.asyncio
async def test_cross_tenant_isolation_dispatch_recommender(db_session):
    now = datetime.now(timezone.utc)
    uid = uuid.uuid4().hex[:5]
    comp_a, _ = await _make_company_and_manager(db_session, f"tna{uid}")
    comp_b, _ = await _make_company_and_manager(db_session, f"tnb{uid}")

    # Tenant A valid truck + driver
    drv_a = Driver(
        company_id=comp_a.id,
        name=f"Alpha Driver {uid}",
        phone_number=f"+9195111{uid}",
        status=DriverStatus.ACTIVE,
    )
    db_session.add(drv_a)
    await db_session.flush()
    veh_a = Vehicle(
        company_id=comp_a.id,
        registration_number=f"UP-16-AL-{uid}",
        make="Tata",
        model="407",
        vehicle_class="LIGHT_COMMERCIAL",
        status=VehicleStatus.ACTIVE,
        assigned_driver_id=drv_a.id,
    )
    db_session.add(veh_a)

    # Tenant B truck + driver (including expired ULIP record so even excluded_nearby stays isolated)
    drv_b = Driver(
        company_id=comp_b.id,
        name=f"Canary Driver B {uid}",
        phone_number=f"+9196222{uid}",
        status=DriverStatus.ACTIVE,
    )
    db_session.add(drv_b)
    await db_session.flush()
    veh_b = Vehicle(
        company_id=comp_b.id,
        registration_number=f"MH-12-CA-{uid}",
        make="Ashok",
        model="4220",
        vehicle_class="HEAVY_DUTY",
        status=VehicleStatus.ACTIVE,
        assigned_driver_id=drv_b.id,
    )
    veh_b_exp = Vehicle(
        company_id=comp_b.id,
        registration_number=f"MH-12-CB-{uid}",
        make="Ashok",
        model="4220",
        vehicle_class="HEAVY_DUTY",
        status=VehicleStatus.MAINTENANCE,
    )
    db_session.add_all([veh_b, veh_b_exp])
    await db_session.flush()

    db_session.add(
        Trip(
            trip_id=f"TRP-CANARY-{uid}",
            company_id=comp_b.id,
            vehicle_id=veh_b.id,
            driver_id=drv_b.id,
            status=TripStatus.COMPLETED,
            origin_location="Delhi",
            destination_location="Jaipur",
            revenue=99999.0,
            planned_cost=1000.0,
            actual_end_time=now - timedelta(days=2),
        )
    )
    await db_session.flush()

    res_a = await DispatchRecommenderService(db_session, company_id=comp_a.id).recommend(
        origin_city="Delhi",
        destination_city="Jaipur",
        limit=5,
    )

    rec_plates = {r.vehicle_reg for r in res_a.recommendations}
    rec_drivers = {r.driver_name for r in res_a.recommendations}
    excl_labels = {e.label for e in res_a.excluded_nearby}

    assert veh_a.registration_number in rec_plates
    assert veh_b.registration_number not in rec_plates
    assert veh_b_exp.registration_number not in rec_plates
    assert drv_b.name not in rec_drivers
    assert veh_b_exp.registration_number not in excl_labels
    assert drv_b.name not in excl_labels
