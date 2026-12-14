"""
Tests for FleetGuard Copilot Receipt-to-Expense Draft & Confirm flow:
1. Valid PNG/JPEG upload with mocked Vision provider returns ReceiptDraftPayload,
   matches tenant vehicle UP-16-AB-1234, persists message_metadata.expense_drafts when
   conversation_id is given, and writes 0 rows to fuel_transactions/expenses.
2. Corrupt/non-image file is rejected with 400 (PIL.Image.verify()).
3. Flags math mismatch (liters * rate != amount) and near-duplicate FuelTransaction
   (+/-2h, +/-5 INR) within the same tenant while ignoring Tenant B transactions.
4. Enforces 403 for DRIVER role and missing X-CSRF-Token when cookie-authenticated.
5. Confirming via POST /api/v1/fuel/transactions links receipt_document_id, Evidence,
   idempotency_key, and returns operational_event_id.
"""

import io
import json
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import Response
from httpx import ASGITransport, AsyncClient
from PIL import Image
from sqlalchemy import delete, func, select

import database
from config import settings
from infrastructure.llm.openai_provider import OpenAIProvider
from infrastructure.llm.provider import LLMServiceUnavailableError, LLMValidationError
from main import app
from models.auth_session import AuthSession
from models.company import Company, CompanyStatus
from models.conversation import Conversation, ConversationMessage
from models.document import Document
from models.evidence import Evidence
from models.expense_domain import Expense
from models.fuel_domain import FuelState, FuelTransaction, FuelTransactionType
from models.operational_event import OperationalEvent
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from schemas.copilot import ReceiptExtractionResult
from utils.auth_cookies import set_auth_cookies
from utils.security import create_access_token, hash_password


def _make_png_bytes(color=(12, 160, 80)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (4, 4), color=color).save(buf, format="PNG")
    return buf.getvalue()


async def _cleanup_tenants(company_ids: list[int]) -> None:
    if not company_ids:
        return
    async with database.async_session_factory() as session:
        event_ids = (
            await session.execute(
                select(OperationalEvent.id).where(OperationalEvent.company_id.in_(company_ids))
            )
        ).scalars().all()
        if event_ids:
            await session.execute(delete(Evidence).where(Evidence.event_id.in_(event_ids)))

        vehicle_ids = (
            await session.execute(select(Vehicle.id).where(Vehicle.company_id.in_(company_ids)))
        ).scalars().all()
        if vehicle_ids:
            await session.execute(delete(FuelState).where(FuelState.vehicle_id.in_(vehicle_ids)))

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
        await session.execute(delete(Expense).where(Expense.company_id.in_(company_ids)))
        await session.execute(delete(OperationalEvent).where(OperationalEvent.company_id.in_(company_ids)))
        await session.execute(delete(Document).where(Document.company_id.in_(company_ids)))
        await session.execute(delete(Conversation).where(Conversation.company_id.in_(company_ids)))
        await session.execute(delete(AuthSession).where(AuthSession.company_id.in_(company_ids)))
        await session.execute(delete(Vehicle).where(Vehicle.company_id.in_(company_ids)))
        await session.execute(delete(User).where(User.company_id.in_(company_ids)))
        await session.execute(delete(Company).where(Company.id.in_(company_ids)))
        await session.commit()


async def _seed_two_tenants(reg_a: str | None = None):
    uid = uuid.uuid4().hex[:8]
    digits = f"{uuid.uuid4().int % 9000 + 1000}"
    now = datetime.now(timezone.utc)
    jti_mgr = uuid.uuid4().hex
    jti_drv = uuid.uuid4().hex
    target_reg_a = reg_a or f"UP-16-XY-{digits}"

    async with database.async_session_factory() as session:
        comp_a = Company(
            company_name=f"Receipt Fleet A {uid}",
            owner_name="Owner A",
            mobile_number=f"+91970{uid[:7]}",
            email=f"rec_a_{uid}@test.local",
            status=CompanyStatus.ACTIVE,
        )
        comp_b = Company(
            company_name=f"Receipt Fleet B {uid}",
            owner_name="Owner B",
            mobile_number=f"+91971{uid[:7]}",
            email=f"rec_b_{uid}@test.local",
            status=CompanyStatus.ACTIVE,
        )
        session.add_all([comp_a, comp_b])
        await session.flush()

        mgr_a = User(
            company_id=comp_a.id,
            full_name="Fleet Manager A",
            email=f"mgr_rec_{uid}@test.local",
            mobile_number=f"+91972{uid[:7]}",
            password_hash=hash_password("Pass#1234"),
            role=UserRole.FLEET_MANAGER,
            is_active=True,
        )
        drv_a = User(
            company_id=comp_a.id,
            full_name="Driver A",
            email=f"drv_rec_{uid}@test.local",
            mobile_number=f"+91973{uid[:7]}",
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
            registration_number=target_reg_a,
            make="Tata",
            model="Prima",
            status=VehicleStatus.ACTIVE,
            tank_capacity=400.0,
        )
        veh_b = Vehicle(
            company_id=comp_b.id,
            registration_number=f"MH-12-ZZ-{digits}",
            make="Ashok",
            model="Captain",
            status=VehicleStatus.ACTIVE,
            tank_capacity=400.0,
        )
        session.add_all([veh_a, veh_b])
        await session.flush()

        # Tenant B fuel transaction that MUST NOT trigger duplicate warning in Tenant A
        tx_b = FuelTransaction(
            company_id=comp_b.id,
            vehicle_id=veh_b.id,
            transaction_type=FuelTransactionType.FILL,
            amount_liters=50.0,
            price_per_liter=95.0,
            total_cost=4750.0,
            timestamp=now,
        )
        session.add(tx_b)

        conv_id = str(uuid.uuid4())
        session.add(
            Conversation(
                id=conv_id,
                user_id=mgr_a.id,
                company_id=comp_a.id,
                title="Receipt Check",
            )
        )
        await session.commit()

        return {
            "comp_a_id": comp_a.id,
            "comp_b_id": comp_b.id,
            "mgr_id": mgr_a.id,
            "drv_id": drv_a.id,
            "veh_a_id": veh_a.id,
            "veh_a_reg": veh_a.registration_number,
            "veh_b_id": veh_b.id,
            "conv_id": conv_id,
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
async def test_receipt_extract_matches_vehicle_writes_zero_fuel_rows_and_confirms():
    seeded = await _seed_two_tenants(reg_a="UP-16-AB-1234")
    try:
        png_bytes = _make_png_bytes((20, 140, 60))
        now = datetime.now(timezone.utc)

        probe = Response()
        csrf_token = set_auth_cookies(probe, access_token=seeded["mgr_token"], remember_me=False)

        mocked_ocr = ReceiptExtractionResult(
            vehicle_reg_raw="up 16 ab 1234",
            amount_inr=4750.0,
            liters=50.0,
            rate_per_liter=95.0,
            occurred_at=now,
            pump_name="IndianOil Highway",
            odometer_km=124500,
            low_confidence_fields=[],
        )

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            client.cookies.set(settings.AUTH_COOKIE_NAME, seeded["mgr_token"])
            client.cookies.set(settings.CSRF_COOKIE_NAME, csrf_token)

            with patch.object(
                OpenAIProvider,
                "extract_structured_from_image",
                new=AsyncMock(return_value=mocked_ocr),
            ):
                res = await client.post(
                    "/api/v1/copilot/receipts/extract",
                    files={"file": ("receipt.png", png_bytes, "image/png")},
                    data={"conversation_id": seeded["conv_id"]},
                    headers={"X-CSRF-Token": csrf_token},
                )

            assert res.status_code == 200, res.text
            draft = res.json()
            assert draft["matched_vehicle_id"] == seeded["veh_a_id"]
            assert draft["matched_vehicle_reg"] == "UP-16-AB-1234"
            assert draft["amount_inr"] == 4750.0
            assert draft["liters"] == 50.0
            assert draft["status"] == "DRAFT"
            assert draft["duplicate_warnings"] == []  # Tenant B tx ignored
            assert draft["warnings"] == []
            assert draft["receipt_document_id"]
            assert len(draft["receipt_sha256"]) == 64

            # Zero autonomous mutations in fuel_transactions or expenses for Company A
            async with database.async_session_factory() as check_session:
                tx_count = (
                    await check_session.execute(
                        select(func.count(FuelTransaction.id)).where(
                            FuelTransaction.company_id == seeded["comp_a_id"]
                        )
                    )
                ).scalar_one()
                exp_count = (
                    await check_session.execute(
                        select(func.count(Expense.id)).where(
                            Expense.company_id == seeded["comp_a_id"]
                        )
                    )
                ).scalar_one()
                assert tx_count == 0
                assert exp_count == 0

                msg_row = (
                    await check_session.execute(
                        select(ConversationMessage).where(
                            ConversationMessage.conversation_id == seeded["conv_id"]
                        )
                    )
                ).scalar_one()
                assert msg_row.message_metadata["expense_drafts"][0]["draft_id"] == draft["draft_id"]

            # Confirm via POST /api/v1/fuel/transactions with Idempotency-Key + receipt metadata
            confirm_payload = {
                "vehicle_id": draft["matched_vehicle_id"],
                "quantity_liters": draft["liters"],
                "price_per_liter": 95.0,
                "odometer": draft["odometer_km"],
                "station": draft["pump_name"],
                "receipt_document_id": draft["receipt_document_id"],
                "receipt_sha256": draft["receipt_sha256"],
            }
            confirm_res = await client.post(
                "/api/v1/fuel/transactions",
                json=confirm_payload,
                headers={
                    "X-CSRF-Token": csrf_token,
                    "Idempotency-Key": draft["draft_id"],
                },
            )
            assert confirm_res.status_code == 201, confirm_res.text
            logged = confirm_res.json()
            assert logged["operational_event_id"]

            # Idempotent replay with same Idempotency-Key returns same FuelTransaction without duplicate
            replay_res = await client.post(
                "/api/v1/fuel/transactions",
                json=confirm_payload,
                headers={
                    "X-CSRF-Token": csrf_token,
                    "Idempotency-Key": draft["draft_id"],
                },
            )
            assert replay_res.status_code == 201
            assert replay_res.json()["id"] == logged["id"]

            async with database.async_session_factory() as check_session:
                tx_count_after = (
                    await check_session.execute(
                        select(func.count(FuelTransaction.id)).where(
                            FuelTransaction.company_id == seeded["comp_a_id"]
                        )
                    )
                ).scalar_one()
                assert tx_count_after == 1

                evd_rows = (
                    await check_session.execute(
                        select(Evidence).where(
                            Evidence.event_id == uuid.UUID(logged["operational_event_id"])
                        )
                    )
                ).scalars().all()
                assert len(evd_rows) == 1
                assert evd_rows[0].raw_data["receipt_sha256"] == draft["receipt_sha256"]
    finally:
        await _cleanup_tenants([seeded["comp_a_id"], seeded["comp_b_id"]])


@pytest.mark.asyncio
async def test_receipt_extract_rejects_corrupt_image_with_400():
    seeded = await _seed_two_tenants()
    try:
        probe = Response()
        csrf_token = set_auth_cookies(probe, access_token=seeded["mgr_token"], remember_me=False)

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            client.cookies.set(settings.AUTH_COOKIE_NAME, seeded["mgr_token"])
            client.cookies.set(settings.CSRF_COOKIE_NAME, csrf_token)

            res = await client.post(
                "/api/v1/copilot/receipts/extract",
                files={"file": ("corrupt.png", b"\x89PNG\r\n\x1a\nnot-a-valid-png", "image/png")},
                headers={"X-CSRF-Token": csrf_token},
            )
            assert res.status_code == 400
    finally:
        await _cleanup_tenants([seeded["comp_a_id"], seeded["comp_b_id"]])


@pytest.mark.asyncio
async def test_receipt_extract_flags_math_mismatch_and_tenant_near_duplicate():
    seeded = await _seed_two_tenants()
    try:
        now = datetime.now(timezone.utc)
        png_bytes = _make_png_bytes((220, 40, 40))

        async with database.async_session_factory() as session:
            session.add(
                FuelTransaction(
                    company_id=seeded["comp_a_id"],
                    vehicle_id=seeded["veh_a_id"],
                    transaction_type=FuelTransactionType.FILL,
                    amount_liters=50.0,
                    price_per_liter=95.0,
                    total_cost=4752.0,  # within +/-5 INR of 4750.0
                    timestamp=now - timedelta(minutes=30),  # within +/-2 hours
                )
            )
            await session.commit()

        probe = Response()
        csrf_token = set_auth_cookies(probe, access_token=seeded["mgr_token"], remember_me=False)

        mismatch_ocr = ReceiptExtractionResult(
            vehicle_reg_raw=seeded["veh_a_reg"][-4:],  # unique last-4 fallback
            amount_inr=4750.0,
            liters=40.0,  # 40 * 95 = 3800 != 4750
            rate_per_liter=95.0,
            occurred_at=now,
            pump_name="HPCL Station",
            low_confidence_fields=["odometer_km"],
        )

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            client.cookies.set(settings.AUTH_COOKIE_NAME, seeded["mgr_token"])
            client.cookies.set(settings.CSRF_COOKIE_NAME, csrf_token)

            with patch.object(
                OpenAIProvider,
                "extract_structured_from_image",
                new=AsyncMock(return_value=mismatch_ocr),
            ):
                res = await client.post(
                    "/api/v1/copilot/receipts/extract",
                    files={"file": ("mismatch.png", png_bytes, "image/png")},
                    headers={"X-CSRF-Token": csrf_token},
                )

            assert res.status_code == 200, res.text
            data = res.json()
            assert data["matched_vehicle_id"] == seeded["veh_a_id"]
            assert any("Math mismatch" in w for w in data["warnings"])
            assert any("odometer_km" in w for w in data["warnings"])
            assert any("Possible duplicate fill" in w for w in data["duplicate_warnings"])
    finally:
        await _cleanup_tenants([seeded["comp_a_id"], seeded["comp_b_id"]])


@pytest.mark.asyncio
async def test_receipt_extract_enforces_driver_rbac_and_csrf():
    seeded = await _seed_two_tenants()
    try:
        png_bytes = _make_png_bytes((50, 50, 50))

        probe_mgr = Response()
        csrf_mgr = set_auth_cookies(probe_mgr, access_token=seeded["mgr_token"], remember_me=False)

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Cookie-authenticated manager WITHOUT X-CSRF-Token -> 403
            client.cookies.set(settings.AUTH_COOKIE_NAME, seeded["mgr_token"])
            client.cookies.set(settings.CSRF_COOKIE_NAME, csrf_mgr)
            no_csrf = await client.post(
                "/api/v1/copilot/receipts/extract",
                files={"file": ("r.png", png_bytes, "image/png")},
            )
            assert no_csrf.status_code == 403

            # 2. DRIVER role -> 403
            client.cookies.clear()
            drv_res = await client.post(
                "/api/v1/copilot/receipts/extract",
                files={"file": ("r.png", png_bytes, "image/png")},
                headers={"Authorization": f"Bearer {seeded['drv_token']}"},
            )
            assert drv_res.status_code == 403
    finally:
        await _cleanup_tenants([seeded["comp_a_id"], seeded["comp_b_id"]])


@pytest.mark.asyncio
async def test_receipt_extract_handles_rgba_png_and_noisy_ocr_coercion():
    seeded = await _seed_two_tenants(reg_a="UP-16-AB-1234")
    try:
        rgba_buf = io.BytesIO()
        Image.new("RGBA", (8, 8), color=(16, 180, 90, 200)).save(rgba_buf, format="PNG")
        rgba_png = rgba_buf.getvalue()

        probe = Response()
        csrf_token = set_auth_cookies(probe, access_token=seeded["mgr_token"], remember_me=False)

        noisy_json = json.dumps(
            {
                "vehicle_reg_raw": "up 16 ab 1234",
                "amount_inr": "₹1,450",
                "liters": "15.0 L",
                "rate_per_liter": 0,
                "occurred_at": "illegible-date",
                "pump_name": "Nayara Fuel",
                "odometer_km": "125,000 km",
                "unexpected_extra_key": "ignored",
            }
        )
        fake_response = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=noisy_json))]
        )

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            client.cookies.set(settings.AUTH_COOKIE_NAME, seeded["mgr_token"])
            client.cookies.set(settings.CSRF_COOKIE_NAME, csrf_token)

            with patch(
                "openai.resources.chat.completions.AsyncCompletions.create",
                new=AsyncMock(return_value=fake_response),
            ):
                res = await client.post(
                    "/api/v1/copilot/receipts/extract",
                    files={"file": ("rgba_receipt.png", rgba_png, "image/png")},
                    headers={"X-CSRF-Token": csrf_token},
                )

            assert res.status_code == 200, res.text
            data = res.json()
            assert data["matched_vehicle_id"] == seeded["veh_a_id"]
            assert data["amount_inr"] == 1450.0
            assert data["liters"] == 15.0
            assert data["rate_per_liter"] is None
            assert data["occurred_at"] is None
            assert data["odometer_km"] == 125000
            assert "rate_per_liter" in data["low_confidence_fields"]
            assert "occurred_at" in data["low_confidence_fields"]

            async with database.async_session_factory() as check_session:
                doc = (
                    await check_session.execute(
                        select(Document).where(Document.company_id == seeded["comp_a_id"])
                    )
                ).scalar_one()
                assert doc.mime_type == "image/png"
    finally:
        await _cleanup_tenants([seeded["comp_a_id"], seeded["comp_b_id"]])


@pytest.mark.asyncio
async def test_receipt_extract_returns_structured_422_and_503_on_vision_errors():
    seeded = await _seed_two_tenants()
    try:
        png_bytes = _make_png_bytes((90, 90, 90))
        probe = Response()
        csrf_token = set_auth_cookies(probe, access_token=seeded["mgr_token"], remember_me=False)

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            client.cookies.set(settings.AUTH_COOKIE_NAME, seeded["mgr_token"])
            client.cookies.set(settings.CSRF_COOKIE_NAME, csrf_token)

            with patch.object(
                OpenAIProvider,
                "extract_structured_from_image",
                new=AsyncMock(side_effect=LLMValidationError("Vision model rejected image payload.")),
            ):
                res_422 = await client.post(
                    "/api/v1/copilot/receipts/extract",
                    files={"file": ("bad_ocr.png", png_bytes, "image/png")},
                    headers={"X-CSRF-Token": csrf_token},
                )
            assert res_422.status_code == 422
            assert "Vision model rejected" in res_422.json()["detail"]

            with patch.object(
                OpenAIProvider,
                "extract_structured_from_image",
                new=AsyncMock(side_effect=LLMServiceUnavailableError("AI Vision API key is not configured.")),
            ):
                res_503 = await client.post(
                    "/api/v1/copilot/receipts/extract",
                    files={"file": ("no_key.png", png_bytes, "image/png")},
                    headers={"X-CSRF-Token": csrf_token},
                )
            assert res_503.status_code == 503
            assert "AI Vision API key" in res_503.json()["detail"]

            async with database.async_session_factory() as check_session:
                doc_count = (
                    await check_session.execute(
                        select(func.count(Document.id)).where(Document.company_id == seeded["comp_a_id"])
                    )
                ).scalar_one()
                assert doc_count == 0
    finally:
        await _cleanup_tenants([seeded["comp_a_id"], seeded["comp_b_id"]])
