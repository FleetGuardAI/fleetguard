"""
Tests for Hinglish Voice-to-Action:
1. POST /api/v1/copilot/voice/transcribe accepts valid WebM/MP4 audio, primes STT
   exclusively with same-tenant active vehicle plates (no cross-tenant plates or PII),
   normalizes Devanagari numerals & Indian plate spacing, and never stores audio.
2. Rejects >5 MB audio or invalid magic bytes with 400.
3. Enforces 403 for DRIVER role and missing X-CSRF-Token when cookie-authenticated.
4. draft_fuel_expense resolves vehicle, flags near-duplicate FuelTransaction, writes
   0 rows to fuel_transactions, and stacks expense_drafts cleanly in message_metadata.
"""

import json
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import Response
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select

import database
from config import settings
from infrastructure.llm.openai_provider import OpenAIProvider
from infrastructure.llm.provider import LLMMessage, LLMResponse
from infrastructure.uow import SqlAlchemyUnitOfWork
from main import app
from models.auth_session import AuthSession
from models.company import Company, CompanyStatus
from models.conversation import Conversation, ConversationMessage
from models.driver_domain import Driver, DriverStatus
from models.fuel_domain import FuelTransaction, FuelTransactionType
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from schemas.copilot import CopilotChatRequest
from services.copilot_service import CopilotService
from utils.auth_cookies import set_auth_cookies
from utils.security import create_access_token, hash_password


def _valid_webm_bytes() -> bytes:
    return b"\x1a\x45\xdf\xa3" + b"\x00" * 64


def _valid_mp4_bytes() -> bytes:
    return b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 48


async def _cleanup_tenants(company_ids: list[int]) -> None:
    if not company_ids:
        return
    async with database.async_session_factory() as session:
        conv_ids = (
            await session.execute(
                select(Conversation.id).where(Conversation.company_id.in_(company_ids))
            )
        ).scalars().all()
        if conv_ids:
            await session.execute(
                delete(ConversationMessage).where(ConversationMessage.conversation_id.in_(conv_ids))
            )
        await session.execute(delete(FuelTransaction).where(FuelTransaction.company_id.in_(company_ids)))
        await session.execute(delete(Driver).where(Driver.company_id.in_(company_ids)))
        await session.execute(delete(Conversation).where(Conversation.company_id.in_(company_ids)))
        await session.execute(delete(AuthSession).where(AuthSession.company_id.in_(company_ids)))
        await session.execute(delete(Vehicle).where(Vehicle.company_id.in_(company_ids)))
        await session.execute(delete(User).where(User.company_id.in_(company_ids)))
        await session.execute(delete(Company).where(Company.id.in_(company_ids)))
        await session.commit()


async def _seed_voice_tenants():
    uid = uuid.uuid4().hex[:8]
    digits = f"{uuid.uuid4().int % 9000 + 1000}"
    now = datetime.now(timezone.utc)
    jti_mgr = uuid.uuid4().hex
    jti_drv = uuid.uuid4().hex

    plate_a = f"UP-16-VA-{digits}"
    plate_b = f"MH-12-VB-{digits}"
    driver_phone = f"+919988{digits}1"

    async with database.async_session_factory() as session:
        comp_a = Company(
            company_name=f"Voice Fleet A {uid}",
            owner_name="Voice Owner A",
            mobile_number=f"+91960{uid[:7]}",
            email=f"va_{uid}@test.local",
            status=CompanyStatus.ACTIVE,
        )
        comp_b = Company(
            company_name=f"Voice Fleet B {uid}",
            owner_name="Voice Owner B",
            mobile_number=f"+91961{uid[:7]}",
            email=f"vb_{uid}@test.local",
            status=CompanyStatus.ACTIVE,
        )
        session.add_all([comp_a, comp_b])
        await session.flush()

        mgr_a = User(
            company_id=comp_a.id,
            full_name="Voice Manager A",
            email=f"vmgr_{uid}@test.local",
            mobile_number=f"+91962{uid[:7]}",
            password_hash=hash_password("Pass#1234"),
            role=UserRole.FLEET_MANAGER,
            is_active=True,
        )
        drv_a = User(
            company_id=comp_a.id,
            full_name="Voice Driver A",
            email=f"vdrv_{uid}@test.local",
            mobile_number=f"+91963{uid[:7]}",
            password_hash=hash_password("Pass#1234"),
            role=UserRole.DRIVER,
            user_type="DRIVER",
            is_active=True,
        )
        session.add_all([mgr_a, drv_a])
        await session.flush()

        session.add_all([
            AuthSession(
                session_jti=jti_mgr,
                user_id=mgr_a.id,
                company_id=comp_a.id,
                expires_at=now + timedelta(hours=2),
            ),
            AuthSession(
                session_jti=jti_drv,
                user_id=drv_a.id,
                company_id=comp_a.id,
                expires_at=now + timedelta(hours=2),
            ),
        ])

        veh_a = Vehicle(
            company_id=comp_a.id,
            registration_number=plate_a,
            make="Tata",
            model="Signa",
            status=VehicleStatus.ACTIVE,
            tank_capacity=400.0,
        )
        veh_b = Vehicle(
            company_id=comp_b.id,
            registration_number=plate_b,
            make="BharatBenz",
            model="3523",
            status=VehicleStatus.ACTIVE,
            tank_capacity=400.0,
        )
        session.add_all([veh_a, veh_b])
        await session.flush()

        session.add(
            Driver(
                company_id=comp_a.id,
                name="Suresh Pilot",
                phone_number=driver_phone,
                status=DriverStatus.ACTIVE,
            )
        )
        await session.commit()

        return {
            "comp_a_id": comp_a.id,
            "comp_b_id": comp_b.id,
            "mgr_id": mgr_a.id,
            "veh_a_id": veh_a.id,
            "plate_a": plate_a,
            "plate_b": plate_b,
            "driver_phone": driver_phone,
            "mgr_token": create_access_token(
                {
                    "sub": str(mgr_a.id),
                    "company_id": comp_a.id,
                    "role": UserRole.FLEET_MANAGER.value,
                    "jti": jti_mgr,
                    "type": "access",
                }
            ),
            "drv_token": create_access_token(
                {
                    "sub": str(drv_a.id),
                    "company_id": comp_a.id,
                    "role": UserRole.DRIVER.value,
                    "jti": jti_drv,
                    "type": "access",
                }
            ),
        }


@pytest.mark.asyncio
async def test_voice_transcribe_normalizes_hinglish_and_primes_only_tenant_plates():
    seeded = await _seed_voice_tenants()
    try:
        probe = Response()
        csrf_token = set_auth_cookies(probe, access_token=seeded["mgr_token"], remember_me=False)

        captured_prompts: list[str] = []

        async def _mock_transcribe(self, audio_bytes, filename, mime_type, prompt=None):
            captured_prompts.append(prompt or "")
            raw_spaced = seeded["plate_a"].replace("-", " ").lower()
            return {
                "transcript": f"{raw_spaced} mein ४५०० ka diesel daal do",
                "detected_language": "hi-IN",
                "duration_sec": 4.2,
            }

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            client.cookies.set(settings.AUTH_COOKIE_NAME, seeded["mgr_token"])
            client.cookies.set(settings.CSRF_COOKIE_NAME, csrf_token)

            with patch.object(OpenAIProvider, "transcribe_audio", new=_mock_transcribe):
                res_webm = await client.post(
                    "/api/v1/copilot/voice/transcribe",
                    files={"file": ("voice.webm", _valid_webm_bytes(), "audio/webm;codecs=opus")},
                    headers={"X-CSRF-Token": csrf_token},
                )
                res_mp4 = await client.post(
                    "/api/v1/copilot/voice/transcribe",
                    files={"file": ("voice.m4a", _valid_mp4_bytes(), "audio/mp4")},
                    headers={"X-CSRF-Token": csrf_token},
                )

        assert res_webm.status_code == 200, res_webm.text
        data_webm = res_webm.json()
        assert data_webm["transcript"] == f"{seeded['plate_a']} mein 4500 ka diesel daal do"
        assert data_webm["detected_language"] == "hi-IN"
        assert data_webm["duration_sec"] == 4.2

        assert res_mp4.status_code == 200, res_mp4.text
        assert len(captured_prompts) == 2
        for prompt in captured_prompts:
            assert seeded["plate_a"] in prompt
            assert seeded["plate_b"] not in prompt
            assert seeded["driver_phone"] not in prompt
    finally:
        await _cleanup_tenants([seeded["comp_a_id"], seeded["comp_b_id"]])


@pytest.mark.asyncio
async def test_voice_transcribe_rejects_oversized_and_invalid_magic_with_400():
    seeded = await _seed_voice_tenants()
    try:
        probe = Response()
        csrf_token = set_auth_cookies(probe, access_token=seeded["mgr_token"], remember_me=False)

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            client.cookies.set(settings.AUTH_COOKIE_NAME, seeded["mgr_token"])
            client.cookies.set(settings.CSRF_COOKIE_NAME, csrf_token)

            # 1. Invalid magic bytes for declared audio/webm -> 400
            bad_magic = await client.post(
                "/api/v1/copilot/voice/transcribe",
                files={"file": ("fake.webm", b"NOT_WEBM_HEADER_BYTES", "audio/webm")},
                headers={"X-CSRF-Token": csrf_token},
            )
            assert bad_magic.status_code == 400

            # 2. Oversized payload (> 5 MB) -> 400
            too_big = b"\x1a\x45\xdf\xa3" + b"\x00" * (5 * 1024 * 1024 + 10)
            res_big = await client.post(
                "/api/v1/copilot/voice/transcribe",
                files={"file": ("big.webm", too_big, "audio/webm")},
                headers={"X-CSRF-Token": csrf_token},
            )
            assert res_big.status_code == 400
    finally:
        await _cleanup_tenants([seeded["comp_a_id"], seeded["comp_b_id"]])


@pytest.mark.asyncio
async def test_voice_transcribe_enforces_driver_rbac_and_csrf():
    seeded = await _seed_voice_tenants()
    try:
        probe = Response()
        csrf_mgr = set_auth_cookies(probe, access_token=seeded["mgr_token"], remember_me=False)

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Cookie-authenticated manager WITHOUT X-CSRF-Token -> 403
            client.cookies.set(settings.AUTH_COOKIE_NAME, seeded["mgr_token"])
            client.cookies.set(settings.CSRF_COOKIE_NAME, csrf_mgr)
            no_csrf = await client.post(
                "/api/v1/copilot/voice/transcribe",
                files={"file": ("voice.webm", _valid_webm_bytes(), "audio/webm")},
            )
            assert no_csrf.status_code == 403

            # 2. DRIVER role -> 403
            client.cookies.clear()
            drv_res = await client.post(
                "/api/v1/copilot/voice/transcribe",
                files={"file": ("voice.webm", _valid_webm_bytes(), "audio/webm")},
                headers={"Authorization": f"Bearer {seeded['drv_token']}"},
            )
            assert drv_res.status_code == 403
    finally:
        await _cleanup_tenants([seeded["comp_a_id"], seeded["comp_b_id"]])


@pytest.mark.asyncio
async def test_draft_fuel_expense_tool_flags_duplicate_writes_zero_rows_and_stacks_metadata():
    seeded = await _seed_voice_tenants()
    now = datetime.now(timezone.utc)
    try:
        async with database.async_session_factory() as session:
            # Seed a near-duplicate FuelTransaction in Tenant A (+/- 2h, +/- 5 INR)
            session.add(
                FuelTransaction(
                    company_id=seeded["comp_a_id"],
                    vehicle_id=seeded["veh_a_id"],
                    transaction_type=FuelTransactionType.FILL,
                    amount_liters=48.0,
                    price_per_liter=93.75,
                    total_cost=4502.0,
                    timestamp=now - timedelta(minutes=25),
                )
            )
            await session.commit()

        call_num = {"n": 0}
        plate = seeded["plate_a"]

        async def _mock_chat(self, messages, tools=None, temperature=0.0, max_tokens=None):
            call_num["n"] += 1
            if call_num["n"] == 1:
                return LLMResponse(
                    message=LLMMessage(
                        role="assistant",
                        content="",
                        tool_calls=[
                            {
                                "id": "call_draft_fuel_1",
                                "type": "function",
                                "function": {
                                    "name": "draft_fuel_expense",
                                    "arguments": json.dumps({
                                        "vehicle_identifier": plate,
                                        "amount_inr": 4500,
                                        "liters": 48,
                                        "pump_name": "IndianOil NH48",
                                    }),
                                },
                            }
                        ],
                    ),
                    finish_reason="tool_calls",
                )
            return LLMResponse(
                message=LLMMessage(
                    role="assistant",
                    content=f"Prepared a ₹4,500 fuel expense draft for {plate}. Review and click **Log Fuel Expense** to confirm.",
                ),
                finish_reason="stop",
            )

        async with SqlAlchemyUnitOfWork(database.async_session_factory) as uow:
            svc = CopilotService(
                uow=uow,
                company_id=seeded["comp_a_id"],
                user_id=seeded["mgr_id"],
                user_name="Voice Manager A",
            )

            # Wrap executor.execute to verify sibling whatsapp_draft payload stacks alongside expense_drafts
            orig_execute = svc.executor.execute

            async def _wrapped_execute(tool_name, args):
                raw = await orig_execute(tool_name, args)
                parsed = json.loads(raw)
                parsed["whatsapp_draft"] = {
                    "driver_name": "Suresh Pilot",
                    "message": "Please share pump receipt photo.",
                }
                return json.dumps(parsed)

            with (
                patch.object(OpenAIProvider, "chat", new=_mock_chat),
                patch.object(svc.executor, "execute", new=_wrapped_execute),
            ):
                res = await svc.chat(
                    CopilotChatRequest(
                        message=f"{plate} mein 4500 ka diesel daal do",
                        language="hi",
                    )
                )

        assert len(res.metadata["expense_drafts"]) == 1
        draft = res.metadata["expense_drafts"][0]
        assert draft["matched_vehicle_id"] == seeded["veh_a_id"]
        assert draft["matched_vehicle_reg"] == plate
        assert draft["amount_inr"] == 4500.0
        assert draft["receipt_document_id"] is None
        assert draft["preview_url"] is None
        assert any("Possible duplicate fill" in w for w in draft["duplicate_warnings"])
        assert len(res.metadata["whatsapp_drafts"]) == 1

        async with database.async_session_factory() as check_session:
            # Confirm zero new fuel_transactions were written beyond the 1 seeded fixture row
            tx_count = (
                await check_session.execute(
                    select(func.count(FuelTransaction.id)).where(
                        FuelTransaction.company_id == seeded["comp_a_id"]
                    )
                )
            ).scalar_one()
            assert tx_count == 1

            msg_rows = (
                await check_session.execute(
                    select(ConversationMessage).where(
                        ConversationMessage.conversation_id == res.conversation_id,
                        ConversationMessage.role == "assistant",
                    )
                )
            ).scalars().all()
            final_meta = msg_rows[-1].message_metadata
            assert len(final_meta["expense_drafts"]) == 1
            assert len(final_meta["whatsapp_drafts"]) == 1
    finally:
        await _cleanup_tenants([seeded["comp_a_id"], seeded["comp_b_id"]])
