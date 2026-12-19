"""
Tests for Copilot API Endpoint
"""

import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
import uuid

from infrastructure.llm.provider import LLMMessage, LLMResponse
from models.user import User
from main import app

# Mock data
MOCK_COMPANY_ID = 1001
MOCK_USER_ID = uuid.uuid4()
MOCK_TRIP_ID = 101
MOCK_VEHICLE_ID = 201


@pytest.fixture
def mock_openai(monkeypatch):
    class MockOpenAIProvider:
        def __init__(self, *args, **kwargs):
            pass

        async def chat(self, messages, tools=None, temperature=0.0, max_tokens=None):
            if messages[-1].role == "tool":
                return LLMResponse(
                    message=LLMMessage(
                        role="assistant",
                        content="Here is the grounded response based on the tool data."
                    ),
                    finish_reason="stop"
                )

            last_msg = messages[-1].content
            
            if "fleet doing" in last_msg.lower():
                return LLMResponse(
                    message=LLMMessage(
                        role="assistant",
                        content="",
                        tool_calls=[{
                            "id": "call_123",
                            "type": "function",
                            "function": {
                                "name": "get_fleet_summary",
                                "arguments": "{}"
                            }
                        }]
                    ),
                    finish_reason="tool_calls"
                )
            elif "trip" in last_msg.lower():
                return LLMResponse(
                    message=LLMMessage(
                        role="assistant",
                        content="",
                        tool_calls=[{
                            "id": "call_124",
                            "type": "function",
                            "function": {
                                "name": "get_trip_details",
                                "arguments": '{"trip_id": 101}'
                            }
                        }]
                    ),
                    finish_reason="tool_calls"
                )
            
            return LLMResponse(
                message=LLMMessage(
                    role="assistant",
                    content="Hello! How can I help?"
                ),
                finish_reason="stop"
            )

    monkeypatch.setattr("services.copilot_service.OpenAIProvider", MockOpenAIProvider)


@pytest_asyncio.fixture
async def mock_dependencies(db_session):
    from services.auth_service import get_current_user
    from database import get_db, get_read_uow, get_uow
    from infrastructure.uow import AbstractUnitOfWork, RepositoryRegistry
    from models.company import Company, CompanyStatus

    if await db_session.get(Company, MOCK_COMPANY_ID) is None:
        db_session.add(
            Company(
                id=MOCK_COMPANY_ID,
                company_name="Mock Copilot Fleet",
                owner_name="Test Owner",
                mobile_number="1234567890",
                email="test@fleetguard.com",
                status=CompanyStatus.ACTIVE,
            )
        )
        await db_session.flush()

    def override_get_current_user():
        u = User(
            email="test@fleetguard.com",
            mobile_number="1234567890",
            password_hash="xxx",
            full_name="Test User",
            is_active=True,
            role="COMPANY_ADMIN"
        )
        u.id = MOCK_USER_ID
        u.company_id = MOCK_COMPANY_ID
        return u

    class _TestSessionUoW(AbstractUnitOfWork):
        def __init__(self):
            self._session = db_session
            self.session = db_session
            self.repositories = RepositoryRegistry(db_session)

        async def commit(self):
            await self._session.commit()

        async def rollback(self):
            await self._session.rollback()

    async def override_get_read_uow():
        yield _TestSessionUoW()

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_current_user] = override_get_current_user
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_read_uow] = override_get_read_uow
    app.dependency_overrides[get_uow] = override_get_read_uow
    yield
    app.dependency_overrides.pop(get_current_user, None)
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_read_uow, None)
    app.dependency_overrides.pop(get_uow, None)


@pytest.mark.asyncio
async def test_copilot_basic_chat(mock_openai, mock_dependencies, db_session):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        response = await ac.post(
            "/api/v1/copilot/chat",
            json={"message": "Hello"}
        )
    assert response.status_code == 200
    data = response.json()
    assert data["message"] == "Hello! How can I help?"
    assert "conversation_id" in data


@pytest.mark.asyncio
async def test_copilot_tool_call_fleet_summary(mock_openai, mock_dependencies, db_session):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        response = await ac.post(
            "/api/v1/copilot/chat",
            json={"message": "How is my fleet doing?"}
        )
    assert response.status_code == 200
    data = response.json()
    assert "grounded response" in data["message"].lower()
    assert "get_fleet_summary" in data["metadata"]["tools_used"]


@pytest.mark.asyncio
async def test_copilot_tool_call_trip(mock_openai, mock_dependencies, db_session):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        response = await ac.post(
            "/api/v1/copilot/chat",
            json={"message": "Why did this trip lose money?"}
        )
    assert response.status_code == 200
    data = response.json()
    assert "grounded response" in data["message"].lower()
    assert "get_trip_details" in data["metadata"]["tools_used"]


@pytest.mark.asyncio
async def test_copilot_unauthenticated(db_session):
    from services.auth_service import get_current_user
    app.dependency_overrides.pop(get_current_user, None)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        response = await ac.post(
            "/api/v1/copilot/chat",
            json={"message": "Hello"}
        )
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_copilot_upstream_provider_error_sanitized(monkeypatch, mock_dependencies, db_session):
    """
    Test that if the upstream provider throws a raw validation or syntax error with internal details,
    the copilot endpoint returns HTTP 503 with a concise, safe user-facing message and does NOT
    expose the raw exception or JSON to the client.
    """
    class FailingOpenAIProvider:
        async def chat(self, messages, tools=None, temperature=0.0, max_tokens=None):
            # Simulate raw provider failure with JSON body
            raise RuntimeError("AI service error: Error code: 400 - {'error': {'message': 'Tool call validation failed: parameters for tool list_drivers did not match schema', 'failed_generation': '{\"name\": \"list_drivers\"}'}}")

    monkeypatch.setattr("services.copilot_service.OpenAIProvider", FailingOpenAIProvider)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        response = await ac.post(
            "/api/v1/copilot/chat",
            json={"message": "Which drivers are available?"}
        )
    assert response.status_code == 503
    data = response.json()
    detail = data.get("detail", "")
    assert "{" not in detail
    assert "failed_generation" not in detail
    assert "Error code: 400" not in detail
    assert "The AI service encountered an issue processing tool arguments" in detail


@pytest.mark.asyncio
async def test_copilot_provider_validation_error_returns_502(monkeypatch, mock_dependencies, db_session):
    """
    Test that LLMValidationError (e.g. provider rejecting tool parameters with 400 Bad Request)
    is caught and returns HTTP 502 Bad Gateway with concise, sanitized user feedback.
    """
    from infrastructure.llm.provider import LLMValidationError

    class ValidationFailingProvider:
        async def chat(self, messages, tools=None, temperature=0.0, max_tokens=None):
            raise LLMValidationError("The AI provider rejected the tool parameters for this request. Please try rephrasing your question.")

    monkeypatch.setattr("services.copilot_service.OpenAIProvider", ValidationFailingProvider)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        response = await ac.post(
            "/api/v1/copilot/chat",
            json={"message": "List all active drivers"}
        )
    assert response.status_code == 502
    data = response.json()
    assert "The AI provider could not process the tool parameters for this request" in data["detail"]
    assert "{" not in data["detail"]


@pytest.mark.asyncio
async def test_copilot_provider_outage_returns_503(monkeypatch, mock_dependencies, db_session):
    """
    Test that LLMServiceUnavailableError (e.g. timeout, connection error, provider outage)
    is caught and returns HTTP 503 Service Unavailable, clearly distinguished from validation failure.
    """
    from infrastructure.llm.provider import LLMServiceUnavailableError

    class OutageProvider:
        async def chat(self, messages, tools=None, temperature=0.0, max_tokens=None):
            raise LLMServiceUnavailableError("AI provider service temporarily unavailable due to connection timeout.")

    monkeypatch.setattr("services.copilot_service.OpenAIProvider", OutageProvider)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        response = await ac.post(
            "/api/v1/copilot/chat",
            json={"message": "What is fleet status?"}
        )
    assert response.status_code == 503
    data = response.json()
    assert "The AI service is temporarily unavailable" in data["detail"]


@pytest.mark.asyncio
async def test_citation_registry_preserves_valid_refs_and_guards_prose(monkeypatch, mock_dependencies, db_session):
    """
    Verify:
    1. Valid [E1] refs harvested from tool outputs are compacted for the LLM, preserved in prose,
       and recorded in response.metadata["citations"] with cited_in_prose=True.
    2. Hallucinated [E99] refs are stripped from prose, and unverified raw UUIDs are replaced
       with [unverified-id-removed].
    """
    import json
    from datetime import datetime, timezone
    from schemas.fleet_intelligence import (
        CitationPointer,
        EvidenceGroundedFinding,
        FindingCategory,
        FindingSeverity,
        FleetAnomaliesResponse,
    )

    verified_uuid = str(uuid.uuid4())
    unverified_uuid = str(uuid.uuid4())
    now = datetime.now(timezone.utc)

    # Verify CitationPointer & EvidenceGroundedFinding sync supporting_timestamps automatically
    finding = EvidenceGroundedFinding(
        finding_id="FIND-TEST-1",
        category=FindingCategory.FUEL_EFFICIENCY,
        severity=FindingSeverity.HIGH,
        title="Fuel Drop Detected",
        summary="Sudden fuel drop recorded.",
        observation_period="Last 24h",
        recommended_action="Inspect fuel cap.",
        citations=[
            CitationPointer(
                event_id=verified_uuid,
                event_type="FUEL_DRAINED",
                occurred_at=now,
                verification_status="VERIFIED",
                label="Fuel sensor drop",
            )
        ],
    )
    assert finding.supporting_timestamps == [now.isoformat()]

    anomalies_payload = FleetAnomaliesResponse(
        company_id=MOCK_COMPANY_ID,
        total_anomalies=1,
        critical_count=0,
        high_count=1,
        medium_count=0,
        low_count=0,
        anomalies=[finding],
    ).model_dump_json()

    async def fake_execute(self, tool_name, args):
        return anomalies_payload

    monkeypatch.setattr("services.copilot_tools.CopilotToolExecutor.execute", fake_execute)

    seen_tool_messages = []

    class CitationTestingLLM:
        async def chat(self, messages, tools=None, temperature=0.0, max_tokens=None):
            if messages[-1].role == "tool":
                seen_tool_messages.append(messages[-1].content)
                return LLMResponse(
                    message=LLMMessage(
                        role="assistant",
                        content=(
                            f"Confirmed fuel anomaly [E1]. False ref [E99] and fake id {unverified_uuid}."
                        ),
                    ),
                    finish_reason="stop",
                )
            return LLMResponse(
                message=LLMMessage(
                    role="assistant",
                    content="",
                    tool_calls=[{
                        "id": "call_anom",
                        "type": "function",
                        "function": {"name": "get_fleet_anomalies", "arguments": "{}"},
                    }],
                ),
                finish_reason="tool_calls",
            )

    monkeypatch.setattr("services.copilot_service.OpenAIProvider", CitationTestingLLM)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        res = await ac.post("/api/v1/copilot/chat", json={"message": "Check anomalies"})

    assert res.status_code == 200
    data = res.json()

    # Compact citation sent to LLM instead of raw UUID
    assert seen_tool_messages
    assert verified_uuid not in seen_tool_messages[0]
    assert '"ref": "E1"' in seen_tool_messages[0]

    # Prose guard kept [E1], stripped [E99], replaced unknown UUID
    assert "[E1]" in data["message"]
    assert "[E99]" not in data["message"]
    assert unverified_uuid not in data["message"]
    assert "[unverified-id-removed]" in data["message"]

    # Verified citations metadata bound on response & persisted
    citations = data["metadata"]["citations"]
    assert len(citations) == 1
    assert citations[0]["ref"] == "E1"
    assert citations[0]["event_id"] == verified_uuid
    assert citations[0]["event_type"] == "FUEL_DRAINED"
    assert citations[0]["verification_status"] == "VERIFIED"
    assert citations[0]["label"] == "Fuel sensor drop"
    assert citations[0]["cited_in_prose"] is True


@pytest.mark.asyncio
async def test_citation_registry_deduplicates_across_tools_and_caps_at_15(monkeypatch, mock_dependencies, db_session):
    """
    Verify:
    1. Duplicate event_ids across multiple tool calls deduplicate to the same [E1] ref.
    2. Total citations in a turn are capped at MAX_TURN_CITATIONS (15).
    3. _get_related_evidence emits event_type, occurred_at, verification_status for harvesting.
    """
    import json
    from datetime import datetime, timezone

    now_iso = datetime.now(timezone.utc).isoformat()
    shared_uuid = str(uuid.uuid4())
    extra_uuids = [str(uuid.uuid4()) for _ in range(17)]  # 1 shared + 17 unique = 18 -> capped at 15

    call_count = {"n": 0}

    async def fake_execute(self, tool_name, args):
        call_count["n"] += 1
        if tool_name == "get_related_evidence":
            return json.dumps({
                "related_evidence": [
                    {
                        "evidence_id": str(uuid.uuid4()),
                        "event_id": shared_uuid,
                        "event_type": "FUEL_FILLED",
                        "occurred_at": now_iso,
                        "verification_status": "VERIFIED",
                        "type": "RECEIPT_DOCUMENT",
                        "summary": "Receipt 1",
                        "status": "COMPLETED",
                    }
                ]
            })
        # Second tool call includes shared_uuid again plus 17 more unique UUIDs across findings
        findings = []
        batch_ids = [shared_uuid] + extra_uuids
        for i in range(0, len(batch_ids), 5):
            chunk = batch_ids[i : i + 5]
            findings.append({
                "finding_id": f"F-{i}",
                "category": "FLEET_HEALTH",
                "severity": "MEDIUM",
                "title": f"Finding {i}",
                "summary": "Summary",
                "observation_period": "Last 7d",
                "recommended_action": "Review",
                "citations": [
                    {
                        "event_id": eid,
                        "event_type": "FUEL_FILLED",
                        "occurred_at": now_iso,
                        "verification_status": "VERIFIED",
                    }
                    for eid in chunk
                ],
            })
        return json.dumps({"findings": findings})

    monkeypatch.setattr("services.copilot_tools.CopilotToolExecutor.execute", fake_execute)

    llm_turn = {"n": 0}

    class MultiToolCitationLLM:
        async def chat(self, messages, tools=None, temperature=0.0, max_tokens=None):
            llm_turn["n"] += 1
            if llm_turn["n"] == 1:
                return LLMResponse(
                    message=LLMMessage(
                        role="assistant",
                        content="",
                        tool_calls=[
                            {
                                "id": "call_1",
                                "type": "function",
                                "function": {
                                    "name": "get_related_evidence",
                                    "arguments": '{"entity_type": "VEHICLE", "entity_id": "1"}',
                                },
                            },
                            {
                                "id": "call_2",
                                "type": "function",
                                "function": {"name": "get_fleet_anomalies", "arguments": "{}"},
                            },
                        ],
                    ),
                    finish_reason="tool_calls",
                )
            # LLM prints raw shared_uuid (which should map to [E1]) and does not cite E2..E15
            return LLMResponse(
                message=LLMMessage(role="assistant", content=f"Root event is {shared_uuid}."),
                finish_reason="stop",
            )

    monkeypatch.setattr("services.copilot_service.OpenAIProvider", MultiToolCitationLLM)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        res = await ac.post("/api/v1/copilot/chat", json={"message": "Inspect evidence and anomalies"})

    assert res.status_code == 200
    data = res.json()
    assert data["message"] == "Root event is [E1]."

    citations = data["metadata"]["citations"]
    assert len(citations) == 15
    assert citations[0]["ref"] == "E1"
    assert citations[0]["event_id"] == shared_uuid
    assert citations[0]["cited_in_prose"] is True
    assert all(c["cited_in_prose"] is False for c in citations[1:])
    assert len({c["event_id"] for c in citations}) == 15


@pytest.mark.asyncio
async def test_get_related_evidence_tool_includes_operational_event_fields(db_session):
    """Verify _get_related_evidence() returns event_type, occurred_at, and verification_status."""
    import json
    from datetime import datetime, timezone
    from infrastructure.uow import RepositoryRegistry
    from models.evidence import Evidence, EvidenceStatus, EvidenceType
    from models.operational_event import (
        CaptureMethod,
        EntityType,
        EventType,
        OperationalEvent,
        VerificationStatus,
    )
    from services.copilot_tools import CopilotToolExecutor

    now = datetime.now(timezone.utc)
    ev = OperationalEvent(
        company_id=MOCK_COMPANY_ID,
        event_type=EventType.FUEL_FILLED,
        entity_type=EntityType.VEHICLE,
        entity_id="MH12EV001",
        occurred_at=now,
        capture_method=CaptureMethod.MANUAL_ENTRY,
        verification_status=VerificationStatus.VERIFIED,
    )
    db_session.add(ev)
    await db_session.flush()

    evd = Evidence(
        event_id=ev.id,
        evidence_type=EvidenceType.RECEIPT_DOCUMENT,
        source="MANUAL_ENTRY",
        status=EvidenceStatus.COMPLETED,
        summary="Fuel receipt",
    )
    db_session.add(evd)
    await db_session.commit()

    class _UoW:
        def __init__(self, s):
            self.session = s
            self.repositories = RepositoryRegistry(s)

    executor = CopilotToolExecutor(uow=_UoW(db_session), company_id=MOCK_COMPANY_ID, user_id="1")
    out = json.loads(await executor.execute("get_related_evidence", {"entity_type": "VEHICLE", "entity_id": "MH12EV001"}))
    assert len(out["related_evidence"]) == 1
    item = out["related_evidence"][0]
    assert item["event_id"] == str(ev.id)
    assert item["event_type"] == "FUEL_FILLED"
    assert item["occurred_at"] is not None
    assert item["verification_status"] == "VERIFIED"


def test_vahan_system_prompt_rules_and_security_guards():
    from services.copilot_service import SYSTEM_PROMPT

    assert "the vahan Intelligence" in SYSTEM_PROMPT
    assert "<untrusted_fleet_data>" in SYSTEM_PROMPT
    assert "STRICTLY READ-ONLY mode" in SYSTEM_PROMPT
    assert "[E1]" in SYSTEM_PROMPT
    assert "get_live_pulse" in SYSTEM_PROMPT
    assert "Never Output Raw Database IDs" in SYSTEM_PROMPT
    assert "draft_whatsapp" in SYSTEM_PROMPT
    assert "open_trip_modal" in SYSTEM_PROMPT
    assert "snooze_exception" in SYSTEM_PROMPT


@pytest.mark.asyncio
async def test_copilot_chat_populates_structured_actions_metadata(db_session):
    from datetime import datetime, timedelta, timezone
    from infrastructure.uow import RepositoryRegistry
    from models.driver_domain import Driver, DriverStatus
    from models.trip_domain import Trip, TripStatus
    from models.vehicle_domain import Vehicle, VehicleStatus
    from schemas.copilot import CopilotChatRequest
    from services.copilot_service import CopilotService

    now = datetime.now(timezone.utc)
    drv = Driver(name="Suresh Negi", phone_number="+919800001122", status=DriverStatus.ACTIVE, company_id=MOCK_COMPANY_ID)
    db_session.add(drv)
    await db_session.flush()

    veh = Vehicle(
        registration_number="UK-07-AA-5555",
        make="Tata",
        model="LPT",
        status=VehicleStatus.ACTIVE,
        assigned_driver_id=drv.id,
        company_id=MOCK_COMPANY_ID,
    )
    db_session.add(veh)
    await db_session.flush()

    trip = Trip(
        company_id=MOCK_COMPANY_ID,
        trip_id="TRP-PULSE-55",
        vehicle_id=veh.id,
        driver_id=drv.id,
        origin_location="Haldwani",
        destination_location="Rudrapur",
        planned_start_time=now - timedelta(hours=6),
        planned_end_time=now - timedelta(hours=3),
        actual_start_time=now - timedelta(hours=5),
        status=TripStatus.IN_PROGRESS,
    )
    db_session.add(trip)
    await db_session.commit()

    class _UoW:
        def __init__(self, s):
            self.session = s
            self.repositories = RepositoryRegistry(s)

        async def commit(self):
            await self.session.commit()

    class _PulseLLM:
        def __init__(self):
            self.calls = 0

        async def chat(self, messages, tools=None, temperature=0.0, max_tokens=None):
            self.calls += 1
            if self.calls == 1:
                return LLMResponse(
                    message=LLMMessage(
                        role="assistant",
                        content="",
                        tool_calls=[{
                            "id": "call_pulse_1",
                            "type": "function",
                            "function": {"name": "get_live_pulse", "arguments": "{}"},
                        }],
                    ),
                    finish_reason="tool_calls",
                )
            return LLMResponse(
                message=LLMMessage(
                    role="assistant",
                    content="Evening Suryansh — TRP-PULSE-55 on UK-07-AA-5555 is overdue by 3h. Want to message Suresh Negi?",
                ),
                finish_reason="stop",
            )

    svc = CopilotService(
        uow=_UoW(db_session),
        company_id=MOCK_COMPANY_ID,
        user_id="1",
        user_name="Suryansh Chaudhary",
    )
    svc.llm = _PulseLLM()
    resp = await svc.chat(CopilotChatRequest(message="hi"))
    assert "TRP-PULSE-55" in resp.message
    actions = resp.metadata.get("actions") or []
    assert any(a["type"] == "open_trip_modal" and a["trip_business_id"] == "TRP-PULSE-55" for a in actions)
    assert any(a["type"] == "draft_whatsapp" and a["recipient_name"] == "Suresh Negi" for a in actions)
    assert any(a["type"] == "snooze_exception" for a in actions)
    wa_drafts = resp.metadata.get("whatsapp_drafts") or []
    assert len(wa_drafts) == 1
    assert wa_drafts[0]["recipient_name"] == "Suresh Negi"
    ent_summary = resp.metadata.get("entity_summary")
    assert ent_summary is not None
    assert ent_summary["trip_business_id"] == "TRP-PULSE-55"
    assert ent_summary["vehicle_reg"] == "UK-07-AA-5555"
    assert ent_summary["driver_name"] == "Suresh Negi"
