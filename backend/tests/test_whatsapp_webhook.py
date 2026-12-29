"""
Tests for Meta WhatsApp Business Cloud API Outbound Alerts & 1-Tap Approve/Hold Webhook:
1. GET webhook verification: valid token -> 200 + challenge; wrong/missing token -> 403.
2. POST signature verification: missing or tampered X-Hub-Signature-256 -> 403.
3. Happy path (both `interactive.button_reply` AND template `button.payload` formats):
   APPROVE:<id> and HOLD:<id> resolve the item in `copilot_approval_queue` and
   remove it from `GET /api/v1/owner/today-feed`.
4. Idempotency: replaying the exact same `wamid` twice does not double-execute;
   tapping a button for an item already resolved via `owner_app` returns 200 and
   queues the "already resolved" confirmation.
5. Cross-tenant isolation (RLS): Owner B's phone sending APPROVE:<Owner_A_id>
   does NOT modify Owner A's row.
6. Outbound WhatsAppService unit tests with mocked `httpx` transport verifying
   template & interactive payloads and non-blocking error handling on 500/timeout.
7. Free-text fallback and status-only webhook callbacks.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from sqlalchemy import select

from config import settings
from models.approval_queue import CopilotApprovalQueueItem
from models.auth_session import AuthSession
from models.company import Company, CompanyStatus
from models.driver_domain import Driver, DriverStatus
from models.fuel_domain import FuelTransaction
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from models.whatsapp_event_log import WhatsAppEventLog
from services.whatsapp_service import WhatsAppService, normalize_whatsapp_phone
from utils.security import create_access_token, hash_password


def _sign_body(raw_body: bytes, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _meta_button_webhook_payload(
    *,
    wamid: str,
    from_phone: str,
    payload_str: str,
    fmt: str = "interactive",
) -> dict:
    if fmt == "template":
        msg = {
            "from": from_phone,
            "id": wamid,
            "timestamp": "1767000000",
            "type": "button",
            "button": {"payload": payload_str, "text": "Approve"},
        }
    elif fmt == "text":
        msg = {
            "from": from_phone,
            "id": wamid,
            "timestamp": "1767000000",
            "type": "text",
            "text": {"body": payload_str},
        }
    else:
        msg = {
            "from": from_phone,
            "id": wamid,
            "timestamp": "1767000000",
            "type": "interactive",
            "interactive": {
                "type": "button_reply",
                "button_reply": {"id": payload_str, "title": "Approve"},
            },
        }

    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "100000000001",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {"phone_number_id": "1234567890"},
                            "messages": [msg],
                        },
                    }
                ],
            }
        ],
    }


async def _seed_tenant(db_session, *, suffix: str, phone_str: str):
    now = datetime.now(timezone.utc)
    comp = Company(
        company_name=f"WA Fleet {suffix}",
        owner_name=f"Owner {suffix}",
        mobile_number=phone_str,
        email=f"wa_{suffix}_{uuid.uuid4().hex[:6]}@wa.test",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add(comp)
    await db_session.flush()

    owner = User(
        company_id=comp.id,
        full_name=f"Owner {suffix}",
        mobile_number=phone_str,
        email=f"wa_owner_{suffix}_{uuid.uuid4().hex[:6]}@wa.test",
        password_hash=hash_password("Pass123!"),
        role=UserRole.COMPANY_ADMIN,
        user_type="OWNER",
        allowed_platforms=["OWNER_WEB", "OWNER_APP"],
        is_active=True,
    )
    drv_user = User(
        company_id=comp.id,
        full_name=f"Drv {suffix}",
        mobile_number=f"+9191{uuid.uuid4().int % 100000000:08d}",
        email=f"wa_drv_{suffix}_{uuid.uuid4().hex[:6]}@wa.test",
        password_hash=hash_password("Pass123!"),
        role=UserRole.DRIVER,
        user_type="DRIVER",
        allowed_platforms=["DRIVER_APP"],
        is_active=True,
    )
    db_session.add_all([owner, drv_user])
    await db_session.flush()

    jti = f"jti_{uuid.uuid4().hex}"
    db_session.add(
        AuthSession(
            user_id=owner.id,
            company_id=comp.id,
            session_jti=jti,
            expires_at=now + timedelta(hours=2),
        )
    )

    driver = Driver(
        company_id=comp.id,
        user_id=drv_user.id,
        name=f"Ramesh {suffix}",
        phone_number=f"+9192{uuid.uuid4().int % 100000000:08d}",
        status=DriverStatus.ACTIVE,
    )
    vehicle = Vehicle(
        company_id=comp.id,
        registration_number=f"HR55-WA-{uuid.uuid4().int % 9000 + 1000}",
        make="Tata",
        model="Prima",
        status=VehicleStatus.ACTIVE,
        tank_capacity=400.0,
    )
    db_session.add_all([driver, vehicle])
    await db_session.flush()

    token = create_access_token(
        {
            "sub": str(owner.id),
            "company_id": comp.id,
            "role": UserRole.COMPANY_ADMIN.value,
            "jti": jti,
            "type": "access",
        }
    )
    await db_session.commit()
    return {
        "company": comp,
        "owner": owner,
        "driver": driver,
        "vehicle": vehicle,
        "headers": {"Authorization": f"Bearer {token}"},
    }


def test_phone_normalization():
    assert normalize_whatsapp_phone("+91 98765-43210") == "919876543210"
    assert normalize_whatsapp_phone("09876543210") == "919876543210"
    assert normalize_whatsapp_phone("9876543210") == "919876543210"
    assert normalize_whatsapp_phone("919876543210") == "919876543210"
    assert normalize_whatsapp_phone("123") is None


def test_whatsapp_webhook_get_verification(client, monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_VERIFY_TOKEN", "verify-secret-123")

    ok_res = client.get(
        "/api/v1/webhooks/whatsapp",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "verify-secret-123",
            "hub.challenge": "99887766",
        },
    )
    assert ok_res.status_code == 200
    assert ok_res.text == "99887766"

    bad_res = client.get(
        "/api/v1/webhooks/whatsapp",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "wrong-token",
            "hub.challenge": "99887766",
        },
    )
    assert bad_res.status_code == 403


def test_whatsapp_webhook_post_signature_verification(client, monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_APP_SECRET", "app-secret-xyz")
    body_bytes = json.dumps({"object": "whatsapp_business_account", "entry": []}).encode("utf-8")

    # Missing signature -> 403
    res_missing = client.post(
        "/api/v1/webhooks/whatsapp",
        content=body_bytes,
        headers={"Content-Type": "application/json"},
    )
    assert res_missing.status_code == 403

    # Tampered signature -> 403
    res_bad = client.post(
        "/api/v1/webhooks/whatsapp",
        content=body_bytes,
        headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": "sha256=deadbeef",
        },
    )
    assert res_bad.status_code == 403


@pytest.mark.asyncio
async def test_whatsapp_webhook_approve_hold_idempotency_and_rls(client, db_session, monkeypatch):
    secret = "wa-test-secret-999"
    monkeypatch.setattr(settings, "WHATSAPP_APP_SECRET", secret)
    monkeypatch.setattr(settings, "WHATSAPP_ENABLED", True)

    phone_a = f"+9198{uuid.uuid4().int % 100000000:08d}"
    phone_b = f"+9197{uuid.uuid4().int % 100000000:08d}"
    tenant_a = await _seed_tenant(db_session, suffix="A", phone_str=phone_a)
    tenant_b = await _seed_tenant(db_session, suffix="B", phone_str=phone_b)

    comp_a_id = tenant_a["company"].id
    owner_a_headers = tenant_a["headers"]

    item_approve = CopilotApprovalQueueItem(
        id=uuid.uuid4(),
        company_id=comp_a_id,
        submission_type="FUEL_RECEIPT",
        status="PENDING",
        driver_id=tenant_a["driver"].id,
        vehicle_id=tenant_a["vehicle"].id,
        source_channel="DRIVER_APP_CAMERA",
        draft_payload={"amount_inr": 4850, "liters": 50.0, "pump_name": "HP Pump"},
        idempotency_key=f"idem-wa-1-{uuid.uuid4().hex[:6]}",
    )
    item_hold = CopilotApprovalQueueItem(
        id=uuid.uuid4(),
        company_id=comp_a_id,
        submission_type="FUEL_RECEIPT",
        status="PENDING",
        driver_id=tenant_a["driver"].id,
        vehicle_id=tenant_a["vehicle"].id,
        source_channel="DRIVER_APP_CAMERA",
        draft_payload={"amount_inr": 2500, "liters": 25.0, "pump_name": "IOCL"},
        idempotency_key=f"idem-wa-2-{uuid.uuid4().hex[:6]}",
    )
    item_already_app = CopilotApprovalQueueItem(
        id=uuid.uuid4(),
        company_id=comp_a_id,
        submission_type="FUEL_RECEIPT",
        status="PENDING",
        driver_id=tenant_a["driver"].id,
        vehicle_id=tenant_a["vehicle"].id,
        source_channel="DRIVER_APP_CAMERA",
        draft_payload={"amount_inr": 1500, "liters": 15.0, "pump_name": "BPCL"},
        idempotency_key=f"idem-wa-3-{uuid.uuid4().hex[:6]}",
    )
    db_session.add_all([item_approve, item_hold, item_already_app])
    await db_session.commit()

    id_approve = str(item_approve.id)
    id_hold = str(item_hold.id)
    id_already_app = str(item_already_app.id)
    wa_phone_a = normalize_whatsapp_phone(phone_a)
    wa_phone_b = normalize_whatsapp_phone(phone_b)

    confirm_mock = AsyncMock(return_value="wamid.confirm.1")
    with (
        patch("services.approval_queue_service.emit_ws_room_event", new=AsyncMock()),
        patch.object(WhatsAppService, "send_text_confirmation", new=confirm_mock),
    ):
        # 1. Cross-tenant isolation: Owner B attempts to APPROVE Owner A's item -> must NOT mutate
        cross_payload = _meta_button_webhook_payload(
            wamid=f"wamid.cross.{uuid.uuid4().hex[:8]}",
            from_phone=wa_phone_b,
            payload_str=f"APPROVE:{id_approve}",
            fmt="interactive",
        )
        cross_bytes = json.dumps(cross_payload).encode("utf-8")
        cross_res = client.post(
            "/api/v1/webhooks/whatsapp",
            content=cross_bytes,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": _sign_body(cross_bytes, secret),
            },
        )
        assert cross_res.status_code == 200
        row_check = (
            await db_session.execute(
                select(CopilotApprovalQueueItem).where(
                    CopilotApprovalQueueItem.id == uuid.UUID(id_approve)
                )
            )
        ).scalar_one()
        assert row_check.status == "PENDING"
        assert "Could not find" in confirm_mock.call_args.kwargs["message_text"]

        # 2. Happy path (interactive.button_reply): Owner A approves item_approve
        confirm_mock.reset_mock()
        wamid_1 = f"wamid.apv.{uuid.uuid4().hex[:8]}"
        apv_payload = _meta_button_webhook_payload(
            wamid=wamid_1,
            from_phone=wa_phone_a,
            payload_str=f"APPROVE:{id_approve}",
            fmt="interactive",
        )
        apv_bytes = json.dumps(apv_payload).encode("utf-8")
        apv_res = client.post(
            "/api/v1/webhooks/whatsapp",
            content=apv_bytes,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": _sign_body(apv_bytes, secret),
            },
        )
        assert apv_res.status_code == 200
        assert "APPROVED" in confirm_mock.call_args.kwargs["message_text"]

        row_apv = (
            await db_session.execute(
                select(CopilotApprovalQueueItem).where(
                    CopilotApprovalQueueItem.id == uuid.UUID(id_approve)
                )
            )
        ).scalar_one()
        assert row_apv.status == "APPROVED"

        fuel_tx = (
            await db_session.execute(
                select(FuelTransaction).where(FuelTransaction.company_id == comp_a_id)
            )
        ).scalar_one_or_none()
        assert fuel_tx is not None
        assert fuel_tx.amount_liters == pytest.approx(50.0)

        # 3. Idempotency: replaying exact same wamid_1 does NOT re-execute or send duplicate confirmation
        confirm_mock.reset_mock()
        replay_res = client.post(
            "/api/v1/webhooks/whatsapp",
            content=apv_bytes,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": _sign_body(apv_bytes, secret),
            },
        )
        assert replay_res.status_code == 200
        assert confirm_mock.call_count == 0

        # 4. Happy path (template quick-reply button.payload): Owner A holds item_hold
        confirm_mock.reset_mock()
        hold_payload = _meta_button_webhook_payload(
            wamid=f"wamid.hold.{uuid.uuid4().hex[:8]}",
            from_phone=wa_phone_a,
            payload_str=f"HOLD:{id_hold}",
            fmt="template",
        )
        hold_bytes = json.dumps(hold_payload).encode("utf-8")
        hold_res = client.post(
            "/api/v1/webhooks/whatsapp",
            content=hold_bytes,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": _sign_body(hold_bytes, secret),
            },
        )
        assert hold_res.status_code == 200
        assert "HELD" in confirm_mock.call_args.kwargs["message_text"]

        row_hold = (
            await db_session.execute(
                select(CopilotApprovalQueueItem).where(
                    CopilotApprovalQueueItem.id == uuid.UUID(id_hold)
                )
            )
        ).scalar_one()
        assert row_hold.status == "REJECTED"

        # 5. Resolve item_already_app via owner_app first, then tap WhatsApp button -> "already resolved"
        app_resolve = client.post(
            f"/api/v1/owner/approvals/{id_already_app}/resolve",
            headers=owner_a_headers,
            json={"decision": "HOLD"},
        )
        assert app_resolve.status_code == 200

        confirm_mock.reset_mock()
        late_payload = _meta_button_webhook_payload(
            wamid=f"wamid.late.{uuid.uuid4().hex[:8]}",
            from_phone=wa_phone_a,
            payload_str=f"APPROVE:{id_already_app}",
            fmt="interactive",
        )
        late_bytes = json.dumps(late_payload).encode("utf-8")
        late_res = client.post(
            "/api/v1/webhooks/whatsapp",
            content=late_bytes,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": _sign_body(late_bytes, secret),
            },
        )
        assert late_res.status_code == 200
        assert "already resolved earlier" in confirm_mock.call_args.kwargs["message_text"]

        # 6. Verify all 3 resolved items are gone from GET /api/v1/owner/today-feed
        feed_res = client.get("/api/v1/owner/today-feed", headers=owner_a_headers)
        assert feed_res.status_code == 200
        assert feed_res.json()["summary"]["pending_count"] == 0
        assert feed_res.json()["action_cards"] == []

        # 7. Free-text message returns polite 1-line fallback without error
        confirm_mock.reset_mock()
        txt_payload = _meta_button_webhook_payload(
            wamid=f"wamid.txt.{uuid.uuid4().hex[:8]}",
            from_phone=wa_phone_a,
            payload_str="What is the truck status?",
            fmt="text",
        )
        txt_bytes = json.dumps(txt_payload).encode("utf-8")
        txt_res = client.post(
            "/api/v1/webhooks/whatsapp",
            content=txt_bytes,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": _sign_body(txt_bytes, secret),
            },
        )
        assert txt_res.status_code == 200
        assert "tap Approve or Hold" in confirm_mock.call_args.kwargs["message_text"]

        # 8. Status-only callback is ignored cleanly
        confirm_mock.reset_mock()
        status_bytes = json.dumps(
            {
                "object": "whatsapp_business_account",
                "entry": [
                    {
                        "changes": [
                            {
                                "value": {
                                    "statuses": [{"id": "wamid.out.1", "status": "delivered"}]
                                }
                            }
                        ]
                    }
                ],
            }
        ).encode("utf-8")
        status_res = client.post(
            "/api/v1/webhooks/whatsapp",
            content=status_bytes,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": _sign_body(status_bytes, secret),
            },
        )
        assert status_res.status_code == 200
        assert confirm_mock.call_count == 0


@pytest.mark.asyncio
async def test_whatsapp_outbound_service_payload_and_error_handling(db_session, monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_ENABLED", True)
    monkeypatch.setattr(settings, "WHATSAPP_API_TOKEN", "test-wa-token")
    monkeypatch.setattr(settings, "WHATSAPP_PHONE_NUMBER_ID", "999888777")
    monkeypatch.setattr(settings, "WHATSAPP_ALERT_TEMPLATE_NAME", "fleetguard_action_alert")

    tenant = await _seed_tenant(
        db_session,
        suffix="OUT",
        phone_str=f"+9194{uuid.uuid4().int % 100000000:08d}",
    )
    comp_id = tenant["company"].id
    captured_requests = []

    def _success_handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(
            {
                "url": str(request.url),
                "auth": request.headers.get("Authorization"),
                "json": json.loads(request.content.decode("utf-8")),
            }
        )
        return httpx.Response(200, json={"messages": [{"id": "wamid.out.abc123"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_success_handler)) as mock_client:
        svc = WhatsAppService(http_client=mock_client)
        wamid = await svc.send_action_card_alert(
            "+91 98765-43210",
            {
                "id": "appr-101",
                "card_type": "FUEL_LEAK",
                "title": "HR55 AB 1422 • Ramesh • ₹4,850",
                "explanation": "Claimed 55L vs expected 38L.",
                "rupee_impact": 4850,
            },
            company_id=comp_id,
            db=db_session,
        )

    assert wamid == "wamid.out.abc123"
    assert len(captured_requests) == 1
    req = captured_requests[0]
    assert req["url"] == "https://graph.facebook.com/v21.0/999888777/messages"
    assert req["auth"] == "Bearer test-wa-token"
    assert req["json"]["to"] == "919876543210"
    assert req["json"]["type"] == "template"
    assert req["json"]["template"]["name"] == "fleetguard_action_alert"
    btns = [c for c in req["json"]["template"]["components"] if c["type"] == "button"]
    assert btns[0]["parameters"][0]["payload"] == "HOLD:appr-101"
    assert btns[1]["parameters"][0]["payload"] == "APPROVE:appr-101"

    log_row = (
        await db_session.execute(
            select(WhatsAppEventLog).where(WhatsAppEventLog.wamid == "wamid.out.abc123")
        )
    ).scalar_one_or_none()
    assert log_row is not None
    assert log_row.direction == "OUTBOUND"
    assert log_row.event_type == "ALERT_SENT"
    assert log_row.status == "SENT"

    # Interactive session button format check
    interactive_payload = WhatsAppService().build_interactive_alert_payload(
        "09876543210",
        {
            "id": "appr-202",
            "card_type": "GPS_DROPOUT",
            "title": "MH12 AB 1111 • Suresh",
            "explanation": "No ping for 26 hours.",
            "rupee_impact": 0,
        },
    )
    assert interactive_payload["type"] == "interactive"
    assert interactive_payload["interactive"]["action"]["buttons"][0]["reply"]["id"] == "HOLD:appr-202"
    assert interactive_payload["interactive"]["action"]["buttons"][1]["reply"]["id"] == "APPROVE:appr-202"

    # Non-blocking on Meta API 500 or timeout
    def _error_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": {"message": "Internal Meta Error"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_error_handler)) as err_client:
        err_svc = WhatsAppService(http_client=err_client)
        wamid_err = await err_svc.send_action_card_alert(
            "9876543210",
            {"id": "appr-500", "card_type": "FUEL_LEAK", "title": "T1", "explanation": "E1"},
            company_id=comp_id,
            db=db_session,
        )
    assert wamid_err is None

    def _timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("Timed out")

    async with httpx.AsyncClient(transport=httpx.MockTransport(_timeout_handler)) as to_client:
        to_svc = WhatsAppService(http_client=to_client)
        wamid_to = await to_svc.send_text_confirmation(
            "9876543210",
            "Done",
            company_id=comp_id,
            db=db_session,
        )
    assert wamid_to is None
