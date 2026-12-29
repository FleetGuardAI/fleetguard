"""
Unit and Integration Tests for Copilot SSE Streaming, StreamingCitationGuard,
RLS-safe session lifecycle, and double-submit CSRF enforcement.
"""

import json
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select

from main import app
from config import settings
from database import async_session_factory
from infrastructure.llm.openai_provider import OpenAIProvider
from models.auth_session import AuthSession
from models.company import Company, CompanyStatus
from models.conversation import ConversationMessage
from models.user import User, UserRole
from services.copilot_service import StreamingCitationGuard
from utils.auth_cookies import set_auth_cookies
from utils.security import create_access_token, hash_password


def _parse_sse_events(body_text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for raw_frame in body_text.replace("\r\n", "\n").split("\n\n"):
        if not raw_frame.strip():
            continue
        ev_name = "message"
        data_lines = []
        for line in raw_frame.split("\n"):
            if line.startswith("event:"):
                ev_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if data_lines:
            events.append((ev_name, json.loads("\n".join(data_lines))))
    return events


# ---------------------------------------------------------------------------
# 1. StreamingCitationGuard Unit Tests
# ---------------------------------------------------------------------------

def test_streaming_citation_guard_preserves_split_verified_ref():
    ev_uuid = "11111111-2222-3333-4444-555555555555"
    guard = StreamingCitationGuard(
        verified_by_ref={"E1": {"ref": "E1", "event_id": ev_uuid}},
        ref_by_event_id={ev_uuid: "E1"},
    )
    chunks = ["Inspect event ", "[", "E1", "]", " right now [note]."]
    emitted = "".join(guard.feed(c) for c in chunks) + guard.flush()
    assert emitted == "Inspect event [E1] right now [note]."
    assert "E1" in guard.cited_refs


def test_streaming_citation_guard_strips_split_hallucinated_ref():
    ev_uuid = "11111111-2222-3333-4444-555555555555"
    guard = StreamingCitationGuard(
        verified_by_ref={"E1": {"ref": "E1", "event_id": ev_uuid}},
        ref_by_event_id={ev_uuid: "E1"},
    )
    chunks = ["Check ", "[E9", "9]", " and ", "[", "E1", "]", "."]
    emitted = "".join(guard.feed(c) for c in chunks) + guard.flush()
    assert "[E99]" not in emitted
    assert "[E1]" in emitted
    assert guard.cited_refs == {"E1"}


def test_streaming_citation_guard_maps_split_verified_and_unverified_uuids():
    known_uuid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    unknown_uuid = "99999999-8888-7777-6666-555555555555"
    guard = StreamingCitationGuard(
        verified_by_ref={"E1": {"ref": "E1", "event_id": known_uuid}},
        ref_by_event_id={known_uuid: "E1"},
    )
    chunks = [
        "Known ",
        "aaaaaaaa-bbbb",
        "-cccc-dddd-eeeeeeeeeeee",
        " and unknown ",
        "99999999-8888-7777",
        "-6666-555555555555",
        " done.",
    ]
    emitted = "".join(guard.feed(c) for c in chunks) + guard.flush()
    assert known_uuid not in emitted
    assert unknown_uuid not in emitted
    assert "[E1]" in emitted
    assert "[unverified-id-removed]" in emitted
    assert guard.cited_refs == {"E1"}


# ---------------------------------------------------------------------------
# 2. OpenAIProvider.chat_stream Unit Test
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_openai_provider_chat_stream_assembles_tokens_and_tool_calls():
    chunks = [
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    finish_reason=None,
                    delta=SimpleNamespace(
                        content="Checking ",
                        tool_calls=[
                            SimpleNamespace(
                                index=0,
                                id="call_abc",
                                type="function",
                                function=SimpleNamespace(name="get_fleet_", arguments='{"inc'),
                            )
                        ],
                    ),
                )
            ]
        ),
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    finish_reason="tool_calls",
                    delta=SimpleNamespace(
                        content="now.",
                        tool_calls=[
                            SimpleNamespace(
                                index=0,
                                id=None,
                                type=None,
                                function=SimpleNamespace(name="health", arguments='lude_findings": true}'),
                            )
                        ],
                    ),
                )
            ]
        ),
    ]

    async def _fake_stream():
        for ch in chunks:
            yield ch

    provider = OpenAIProvider()
    provider.client = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(create=AsyncMock(return_value=_fake_stream()))
        )
    )

    events = []
    async for ev in provider.chat_stream([]):
        events.append(ev)

    assert events[0] == {"type": "token", "delta": "Checking "}
    assert events[1] == {"type": "token", "delta": "now."}
    assert events[2]["type"] == "tool_calls"
    assert events[2]["tool_calls"][0]["id"] == "call_abc"
    assert events[2]["tool_calls"][0]["function"]["name"] == "get_fleet_health"
    assert events[2]["tool_calls"][0]["function"]["arguments"] == '{"include_findings": true}'
    assert events[3] == {"type": "done", "finish_reason": "tool_calls"}


# ---------------------------------------------------------------------------
# 3. SSE Endpoint Integration Test (CSRF + Sequence + Persistence)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_copilot_chat_stream_sse_csrf_and_persistence():
    uid = uuid.uuid4().hex[:8]
    digits = f"{uuid.uuid4().int % 100000:05d}"
    event_uuid = str(uuid.uuid4())
    jti = f"stream-jti-{uid}"

    async with async_session_factory() as session:
        company = Company(
            company_name=f"Stream Fleet {uid}",
            owner_name="Stream Owner",
            mobile_number=f"+9198300{digits}",
            email=f"stream_{uid}@fleetguard.test",
            status=CompanyStatus.ACTIVE,
        )
        session.add(company)
        await session.flush()

        user = User(
            company_id=company.id,
            full_name="Stream Manager",
            mobile_number=f"+9198300{digits}",
            email=f"stream_{uid}@fleetguard.test",
            password_hash=hash_password("StreamPass123!"),
            role=UserRole.FLEET_MANAGER,
            is_active=True,
        )
        session.add(user)
        await session.flush()

        auth_sess = AuthSession(
            user_id=user.id,
            company_id=company.id,
            session_jti=jti,
            remember_me=False,
            expires_at=datetime.now(timezone.utc).replace(year=2030),
        )
        session.add(auth_sess)
        await session.commit()
        company_id = company.id
        user_id = user.id

    access_token = create_access_token(
        {"sub": str(user_id), "company_id": company_id, "role": UserRole.FLEET_MANAGER.value, "jti": jti, "type": "access"}
    )

    from fastapi import Response
    cookie_probe = Response()
    csrf_token = set_auth_cookies(cookie_probe, access_token=access_token, remember_me=False)

    fake_tool_payload = json.dumps({
        "status": "ok",
        "findings": [
            {
                "finding_id": "FIND-FUEL-STREAM-1",
                "category": "FUEL",
                "severity": "HIGH",
                "title": "Fuel Anomaly Detected",
                "summary": "Unexplained fuel drop detected.",
                "citations": [
                    {
                        "event_id": event_uuid,
                        "event_type": "FUEL_FILLED",
                        "occurred_at": "2026-12-09T10:00:00Z",
                        "verification_status": "VERIFIED",
                        "label": "Fuel · ₹4,200",
                    }
                ],
            }
        ],
    })

    call_count = {"n": 0}

    async def _mock_chat_stream(self, messages, tools=None, temperature=0.0, max_tokens=None):
        call_count["n"] += 1
        if call_count["n"] == 1:
            yield {
                "type": "tool_calls",
                "tool_calls": [
                    {
                        "id": "call_stream_1",
                        "type": "function",
                        "function": {"name": "get_fleet_anomalies", "arguments": "{}"},
                    }
                ],
            }
            yield {"type": "done", "finish_reason": "tool_calls"}
        else:
            for part in ["Anomalies detected in ", "[", "E1", "]", " [E9", "9]."]:
                yield {"type": "token", "delta": part}
            yield {"type": "done", "finish_reason": "stop"}

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        client.cookies.set(settings.AUTH_COOKIE_NAME, access_token)
        client.cookies.set(settings.CSRF_COOKIE_NAME, csrf_token)

        # 1. Cookie-authenticated stream without X-CSRF-Token is rejected with 403
        no_csrf = await client.post(
            "/api/v1/copilot/chat/stream",
            json={"message": "Check fuel anomalies"},
        )
        assert no_csrf.status_code == 403

        # 2. With valid X-CSRF-Token, verify SSE stream events & final DB persistence
        with (
            patch.object(OpenAIProvider, "chat_stream", new=_mock_chat_stream),
            patch("services.copilot_tools.CopilotToolExecutor.execute", new=AsyncMock(return_value=fake_tool_payload)),
        ):
            res = await client.post(
                "/api/v1/copilot/chat/stream",
                json={"message": "Check fuel anomalies"},
                headers={"X-CSRF-Token": csrf_token},
            )

    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/event-stream")
    events = _parse_sse_events(res.text)
    names = [ev[0] for ev in events]

    assert "status" in names
    assert "citations" in names
    assert "token" in names
    assert names[-1] == "done"

    # Order check: tool status -> citations -> tokens -> done
    assert names.index("status") < names.index("citations") < names.index("token") < names.index("done")

    citations_ev = next(d for n, d in events if n == "citations")
    assert len(citations_ev["citations"]) == 1
    assert citations_ev["citations"][0]["ref"] == "E1"
    assert citations_ev["citations"][0]["event_id"] == event_uuid

    streamed_text = "".join(d["delta"] for n, d in events if n == "token")
    assert "[E1]" in streamed_text
    assert "[E99]" not in streamed_text

    done_ev = events[-1][1]
    conv_id = done_ev["conversation_id"]
    msg_id = done_ev["message_id"]
    assert done_ev["metadata"]["citations"][0]["cited_in_prose"] is True

    async with async_session_factory() as session:
        saved = (
            await session.execute(
                select(ConversationMessage).where(ConversationMessage.id == msg_id)
            )
        ).scalar_one_or_none()
        assert saved is not None
        assert saved.conversation_id == conv_id
        assert saved.role == "assistant"
        assert "[E1]" in saved.content
        assert "[E99]" not in saved.content
        assert saved.message_metadata["citations"][0]["cited_in_prose"] is True


@pytest.mark.asyncio
async def test_gemini_thought_signature_extra_content_preserved_across_stream_turns(monkeypatch):
    """
    Verify streamed Gemini tool-call chunks carrying `extra_content: {"google": {"thought_signature": "sig_123"}}`
    (via `extra_content` or `model_extra`) are preserved by `OpenAIProvider.chat_stream()` and
    replayed verbatim inside the follow-up assistant message's `tool_calls` payload (without
    injecting `extra_content: None` on normal non-Gemini tool calls).
    """
    from types import SimpleNamespace
    from infrastructure.llm.openai_provider import OpenAIProvider
    from infrastructure.llm.provider import LLMMessage
    from schemas.copilot import LLMChatOutput

    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-gemini-key")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    monkeypatch.setattr(settings, "LLM_BASE_URL", None)

    provider = OpenAIProvider()
    captured_requests: list[dict] = []

    class _FakeStream:
        def __init__(self, chunks):
            self._chunks = list(chunks)

        def __aiter__(self):
            self._idx = 0
            return self

        async def __anext__(self):
            if self._idx >= len(self._chunks):
                raise StopAsyncIteration
            ch = self._chunks[self._idx]
            self._idx += 1
            return ch

    async def _fake_create(**kwargs):
        captured_requests.append(kwargs)
        if len(captured_requests) == 1:
            tc_gemini = SimpleNamespace(
                index=0,
                id="call_gem_1",
                type="function",
                function=SimpleNamespace(name="list_drivers", arguments="{}"),
                model_extra={"extra_content": {"google": {"thought_signature": "sig_123"}}},
            )
            tc_plain = SimpleNamespace(
                index=1,
                id="call_plain_2",
                type="function",
                function=SimpleNamespace(name="get_vehicle_summary", arguments='{"vehicle_identifier": "HR55"}'),
            )
            return _FakeStream([
                SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            finish_reason=None,
                            delta=SimpleNamespace(content=None, tool_calls=[tc_gemini, tc_plain]),
                        )
                    ]
                ),
                SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            finish_reason="tool_calls",
                            delta=SimpleNamespace(content=None, tool_calls=None),
                        )
                    ]
                ),
            ])
        return _FakeStream([
            SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        finish_reason="stop",
                        delta=SimpleNamespace(content="Done checking.", tool_calls=None),
                    )
                ]
            )
        ])

    monkeypatch.setattr(provider.client.chat.completions, "create", _fake_create)

    # Turn 1 stream: emit tool calls
    events_1 = [
        ev
        async for ev in provider.chat_stream(
            [LLMMessage(role="user", content="List drivers")],
            tools=[],
        )
    ]
    tool_ev = next(ev for ev in events_1 if ev["type"] == "tool_calls")
    turn_tool_calls = tool_ev["tool_calls"]
    assert turn_tool_calls[0]["extra_content"] == {"google": {"thought_signature": "sig_123"}}
    assert "extra_content" not in turn_tool_calls[1]

    # Validate through CopilotService's Pydantic schema + dump with exclude_none=True
    validated = LLMChatOutput.model_validate({
        "role": "assistant",
        "content": "",
        "tool_calls": turn_tool_calls,
    })
    serialized_calls = [tc.model_dump(exclude_none=True) for tc in validated.tool_calls]
    assert serialized_calls[0]["extra_content"] == {"google": {"thought_signature": "sig_123"}}
    assert "extra_content" not in serialized_calls[1]

    # Turn 2 stream: replay assistant message + tool response into OpenAIProvider
    events_2 = [
        ev
        async for ev in provider.chat_stream(
            [
                LLMMessage(role="user", content="List drivers"),
                LLMMessage(role="assistant", content="", tool_calls=serialized_calls),
                LLMMessage(role="tool", name="list_drivers", tool_call_id="call_gem_1", content="[]"),
                LLMMessage(role="tool", name="get_vehicle_summary", tool_call_id="call_plain_2", content="{}"),
            ],
            tools=[],
        )
    ]
    assert any(ev["type"] == "token" and ev["delta"] == "Done checking." for ev in events_2)
    replayed_assistant = captured_requests[1]["messages"][1]
    assert replayed_assistant["role"] == "assistant"
    assert replayed_assistant["tool_calls"][0]["extra_content"] == {
        "google": {"thought_signature": "sig_123"}
    }
    assert "extra_content" not in replayed_assistant["tool_calls"][1]
