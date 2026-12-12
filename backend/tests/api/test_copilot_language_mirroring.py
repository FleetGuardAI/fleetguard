"""
Tests for deterministic Hinglish language detection, per-turn override directives,
and filtering assistant error bubbles out of LLM history in FleetGuard Copilot.
"""

from __future__ import annotations

import uuid

import pytest

from infrastructure.llm.provider import LLMMessage, LLMResponse
from models.company import Company, CompanyStatus
from models.user import User, UserRole
from schemas.copilot import CopilotChatRequest
from services.copilot_service import CopilotService, _detect_turn_language
from tests.evals.conftest import EvalUoW
from utils.security import hash_password


def test_detect_turn_language_classification():
    # 1. Hinglish with English UI words ("whatsapp", "message", "send", "button")
    assert (
        _detect_turn_language(
            "maii iss whatsaapp message pe send ka button nhi aa raha hai"
        )
        == "hinglish"
    )
    # 2. Hinglish vehicle + diesel query
    assert _detect_turn_language("UP-16-AB-1234 ka diesel avg batao") == "hinglish"
    # 3. English query (including single weak English token 'me' stays 'en')
    assert _detect_turn_language("Show fuel spend for UP-16-AB-1234") == "en"
    assert _detect_turn_language("Show me fuel expenses for UP-16-AB-1234") == "en"
    # 4. Devanagari script detection
    assert _detect_turn_language("आज कितना डीज़ल खर्च हुआ?") == "hindi_devanagari"


@pytest.mark.asyncio
async def test_hinglish_override_and_error_bubble_filtering_in_llm_history(db_session):
    uid = uuid.uuid4().hex[:6]
    comp = Company(
        company_name=f"Lang Fleet {uid}",
        owner_name="Lang Owner",
        mobile_number=f"9100{uid}",
        email=f"lang-{uid}@fleetguard.local",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add(comp)
    await db_session.flush()

    mgr = User(
        company_id=comp.id,
        full_name="Suryansh Owner",
        email=f"langmgr-{uid}@fleetguard.local",
        mobile_number=f"9101{uid}",
        password_hash=hash_password("Pass#1234"),
        role=UserRole.FLEET_MANAGER,
        is_active=True,
    )
    db_session.add(mgr)
    await db_session.flush()

    uow = EvalUoW(db_session)
    conv_id = str(uuid.uuid4())
    await uow.repositories.conversation.create_conversation(
        conversation_id=conv_id,
        user_id=mgr.id,
        company_id=comp.id,
        title="WhatsApp issue",
    )
    await uow.repositories.conversation.add_message(
        conversation_id=conv_id,
        role="user",
        content="Whatsapp card kholo",
    )
    # Persisted English error bubbles (both prefix "Error:" and metadata.is_error=True)
    await uow.repositories.conversation.add_message(
        conversation_id=conv_id,
        role="assistant",
        content="Error: Server error (500): Upstream timeout",
    )
    await uow.repositories.conversation.add_message(
        conversation_id=conv_id,
        role="assistant",
        content="Something went wrong in the previous turn.",
        message_metadata={"is_error": True},
    )
    # Normal assistant message should stay in LLM history
    await uow.repositories.conversation.add_message(
        conversation_id=conv_id,
        role="assistant",
        content="Aapka WhatsApp draft taiyar hai.",
    )
    await db_session.flush()

    captured_messages: list[LLMMessage] = []

    class _CaptureLangLLM:
        async def chat(self, messages, tools=None, temperature=0.0, max_tokens=None, model=None):
            captured_messages.extend(messages)
            return LLMResponse(
                message=LLMMessage(
                    role="assistant",
                    content="WhatsApp app pe direct send nahi hota, card me link se open karein.",
                ),
                finish_reason="stop",
            )

    svc = CopilotService(uow=uow, company_id=comp.id, user_id=mgr.id, user_name=mgr.full_name)
    svc.llm = _CaptureLangLLM()

    res = await svc.chat(
        CopilotChatRequest(
            conversation_id=conv_id,
            language="en",
            message="maii iss whatsaapp message pe send ka button nhi aa raha hai",
        )
    )
    assert "WhatsApp" in res.message

    # System prompt carries top-priority LANGUAGE MIRRORING (STRICT)
    assert "LANGUAGE MIRRORING (STRICT):" in captured_messages[0].content

    # Error bubbles are excluded from LLM payload while UI DB history preserves them
    all_llm_text = "\n".join(m.content for m in captured_messages)
    assert "Error: Server error (500)" not in all_llm_text
    assert "Something went wrong in the previous turn." not in all_llm_text
    assert "Aapka WhatsApp draft taiyar hai." in all_llm_text

    # Hinglish system override is injected immediately before the latest user message
    assert captured_messages[-1].role == "user"
    assert captured_messages[-2].role == "system"
    assert (
        captured_messages[-2].content
        == "CRITICAL: The user's latest message is in Hinglish. "
        "You MUST reply in natural Hinglish (Roman script). Do NOT reply in pure English."
    )

    # DB still retains the error messages for UI history display
    db_msgs = await uow.repositories.conversation.get_messages(conv_id)
    assert any(m.content.startswith("Error: Server error (500)") for m in db_msgs)

    # Verify Devanagari override injection as well
    captured_messages.clear()
    await svc.chat(
        CopilotChatRequest(
            conversation_id=conv_id,
            language="en",
            message="आज कितना डीज़ल खर्च हुआ?",
        )
    )
    assert captured_messages[-1].role == "user"
    assert captured_messages[-2].role == "system"
    assert "Devanagari" in captured_messages[-2].content
