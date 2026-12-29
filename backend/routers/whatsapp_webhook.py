"""
FleetGuard — Meta WhatsApp Business Cloud API Webhook Router

Stateless 1-tap Approve / Hold / Acknowledge webhook handler:
- GET  /api/v1/webhooks/whatsapp : Meta challenge verification (`hub.verify_token`)
- POST /api/v1/webhooks/whatsapp : HMAC-SHA256 verified button reply callback
  with `wamid` idempotency, owner phone authentication, PostgreSQL RLS tenant
  binding, shared `resolve_approval_item` execution, and 1-line confirmation.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import uuid
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from config import settings
from database import bind_request_tenant_sessions, bind_session_tenant, get_uow
from infrastructure.uow import AbstractUnitOfWork
from models.whatsapp_event_log import WhatsAppEventLog
from schemas.owner_today import ApprovalResolveDecision
from services.owner_today_service import (
    ApprovalResolutionOutcome,
    resolve_approval_item,
)
from services.whatsapp_service import (
    WhatsAppService,
    dispatch_settlement_slip_background,
    find_owner_by_whatsapp_phone,
    normalize_whatsapp_phone,
)

logger = logging.getLogger("fleetguard.routers.whatsapp_webhook")

router = APIRouter(
    prefix="/api/v1/webhooks/whatsapp",
    tags=["WhatsApp Webhook"],
)

_VALID_DECISIONS = frozenset({"APPROVE", "HOLD", "ACKNOWLEDGE"})


def _verify_meta_signature(raw_body: bytes, signature_header: Optional[str]) -> bool:
    app_secret = (settings.WHATSAPP_APP_SECRET or "").strip()
    if not app_secret or not signature_header:
        return False
    sig = signature_header.strip()
    if not sig.startswith("sha256="):
        return False
    expected = (
        "sha256="
        + hmac.new(
            app_secret.encode("utf-8"),
            raw_body,
            hashlib.sha256,
        ).hexdigest()
    )
    return hmac.compare_digest(sig, expected)


def _extract_button_payload(msg: Dict[str, Any]) -> Optional[str]:
    """
    Extract button callback payload from both Meta formats:
    1) Template quick-reply: msg["type"] == "button" -> msg["button"]["payload"]
    2) Interactive reply:    msg["type"] == "interactive" -> msg["interactive"]["button_reply"]["id"]
    """
    msg_type = str(msg.get("type") or "").strip().lower()
    if msg_type == "button":
        btn = msg.get("button")
        if isinstance(btn, dict) and btn.get("payload"):
            return str(btn["payload"]).strip()
    elif msg_type == "interactive":
        interactive = msg.get("interactive")
        if isinstance(interactive, dict):
            btn_reply = interactive.get("button_reply")
            if isinstance(btn_reply, dict) and btn_reply.get("id"):
                return str(btn_reply["id"]).strip()
    return None


def _parse_decision_payload(
    raw_payload: str,
) -> Optional[Tuple[ApprovalResolveDecision, str]]:
    if ":" not in raw_payload:
        return None
    decision_raw, approval_id_raw = raw_payload.split(":", 1)
    decision = decision_raw.strip().upper()
    approval_id = approval_id_raw.strip()
    if decision not in _VALID_DECISIONS or not approval_id:
        return None
    return decision, approval_id  # type: ignore[return-value]


async def _send_confirmation_task(
    *,
    owner_phone: str,
    message_text: str,
    company_id: int,
    approval_id: Optional[str] = None,
) -> None:
    await WhatsAppService().send_text_confirmation(
        owner_phone=owner_phone,
        message_text=message_text,
        company_id=company_id,
        approval_id=approval_id,
    )


@router.get("")
async def verify_whatsapp_webhook(
    hub_mode: Optional[str] = Query(None, alias="hub.mode"),
    hub_verify_token: Optional[str] = Query(None, alias="hub.verify_token"),
    hub_challenge: Optional[str] = Query(None, alias="hub.challenge"),
) -> PlainTextResponse:
    """Meta WhatsApp Cloud API webhook challenge verification."""
    expected_token = (settings.WHATSAPP_VERIFY_TOKEN or "").strip()
    if (
        hub_mode == "subscribe"
        and expected_token
        and hub_verify_token is not None
        and hmac.compare_digest(hub_verify_token, expected_token)
    ):
        return PlainTextResponse(content=hub_challenge or "", status_code=200)

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Webhook verification failed.",
    )


@router.post("")
async def receive_whatsapp_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    uow: AbstractUnitOfWork = Depends(get_uow),
) -> Dict[str, str]:
    """
    Receive Meta WhatsApp Business Cloud API button replies.
    Strictly verifies X-Hub-Signature-256 before parsing or mutating state.
    """
    raw_body = await request.body()
    sig_header = request.headers.get("X-Hub-Signature-256")
    if not _verify_meta_signature(raw_body, sig_header):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid webhook signature.",
        )

    try:
        body = json.loads(raw_body.decode("utf-8") or "{}")
    except Exception:
        logger.warning("Received malformed JSON on verified WhatsApp webhook.")
        return {"status": "ok"}

    if not isinstance(body, dict):
        return {"status": "ok"}

    session = getattr(uow, "session", None) or getattr(uow, "_session", None)
    entries = body.get("entry")
    if not isinstance(entries, list):
        return {"status": "ok"}

    for entry in entries:
        if not isinstance(entry, dict):
            continue
        changes = entry.get("changes")
        if not isinstance(changes, list):
            continue
        for change in changes:
            if not isinstance(change, dict):
                continue
            value = change.get("value")
            if not isinstance(value, dict):
                continue

            messages: List[Any] = value.get("messages") or []
            if not isinstance(messages, list) or not messages:
                # Status-only callbacks (sent/delivered/read) are acknowledged and ignored
                continue

            for msg in messages:
                if not isinstance(msg, dict):
                    continue
                wamid = str(msg.get("id") or "").strip()
                raw_from = str(msg.get("from") or "").strip()
                norm_phone = normalize_whatsapp_phone(raw_from)

                if not wamid or not norm_phone:
                    continue

                # Idempotency check by wamid
                existing = (
                    await session.execute(
                        select(WhatsAppEventLog.id).where(
                            WhatsAppEventLog.wamid == wamid
                        )
                    )
                ).scalar_one_or_none()
                if existing is not None:
                    logger.info("Duplicate WhatsApp webhook wamid=%s ignored.", wamid)
                    continue

                owner = await find_owner_by_whatsapp_phone(session, raw_from)
                if owner is None or owner.company_id is None:
                    logger.warning(
                        "WhatsApp message wamid=%s from unrecognized phone=%s ignored.",
                        wamid,
                        norm_phone,
                    )
                    continue

                # Bind PostgreSQL RLS tenant context for matched owner's company
                await bind_session_tenant(session, owner.company_id)
                await bind_request_tenant_sessions(request, session, owner.company_id)

                raw_payload = _extract_button_payload(msg)
                if raw_payload is None:
                    log_row = WhatsAppEventLog(
                        id=uuid.uuid4(),
                        company_id=owner.company_id,
                        wamid=wamid,
                        direction="INBOUND",
                        approval_id=None,
                        phone_e164=norm_phone,
                        event_type="IGNORED",
                        status="FREE_TEXT",
                    )
                    session.add(log_row)
                    try:
                        await session.flush()
                        await uow.commit()
                    except IntegrityError:
                        await uow.rollback()
                        continue

                    background_tasks.add_task(
                        _send_confirmation_task,
                        owner_phone=norm_phone,
                        message_text=(
                            "Please tap Approve or Hold on an alert, "
                            "or open the FleetGuard Owner App."
                        ),
                        company_id=owner.company_id,
                    )
                    continue

                parsed = _parse_decision_payload(raw_payload)
                if parsed is None:
                    log_row = WhatsAppEventLog(
                        id=uuid.uuid4(),
                        company_id=owner.company_id,
                        wamid=wamid,
                        direction="INBOUND",
                        approval_id=None,
                        phone_e164=norm_phone,
                        event_type="IGNORED",
                        status="INVALID_PAYLOAD",
                    )
                    session.add(log_row)
                    try:
                        await session.flush()
                        await uow.commit()
                    except IntegrityError:
                        await uow.rollback()
                        continue

                    background_tasks.add_task(
                        _send_confirmation_task,
                        owner_phone=norm_phone,
                        message_text=(
                            "Please tap Approve or Hold on an alert, "
                            "or open the FleetGuard Owner App."
                        ),
                        company_id=owner.company_id,
                    )
                    continue

                decision, approval_id = parsed

                # Claim wamid atomically before resolution to prevent concurrent replay races
                log_row = WhatsAppEventLog(
                    id=uuid.uuid4(),
                    company_id=owner.company_id,
                    wamid=wamid,
                    direction="INBOUND",
                    approval_id=approval_id,
                    phone_e164=norm_phone,
                    event_type="BUTTON_REPLY",
                    status="PROCESSING",
                )
                session.add(log_row)
                try:
                    await session.flush()
                except IntegrityError:
                    await uow.rollback()
                    logger.info("Concurrent duplicate WhatsApp wamid=%s ignored.", wamid)
                    continue

                res = await resolve_approval_item(
                    uow,
                    tenant_id=owner.company_id,
                    approval_id=approval_id,
                    decision=decision,
                    resolved_via="whatsapp",
                    reviewer_user_id=owner.id,
                )
                log_row.status = res.outcome.value
                await session.flush()
                await uow.commit()

                if res.outcome == ApprovalResolutionOutcome.RESOLVED:
                    if res.should_send_settlement_slip and res.trip_id is not None:
                        background_tasks.add_task(
                            dispatch_settlement_slip_background,
                            company_id=owner.company_id,
                            trip_id=res.trip_id,
                            approval_id=approval_id,
                            owner_phone=norm_phone,
                        )
                        continue
                    verb = {
                        "APPROVE": "APPROVED",
                        "HOLD": "HELD",
                        "ACKNOWLEDGE": "ACKNOWLEDGED",
                    }.get(decision, decision)
                    summary_label = res.item_summary or approval_id
                    confirm_text = f"✅ Done: {summary_label} {verb}. Fleet records updated."
                elif res.outcome == ApprovalResolutionOutcome.ALREADY_RESOLVED:
                    confirm_text = "ℹ️ This item was already resolved earlier."
                else:
                    confirm_text = "⚠️ Could not find this pending item for your fleet."

                background_tasks.add_task(
                    _send_confirmation_task,
                    owner_phone=norm_phone,
                    message_text=confirm_text,
                    company_id=owner.company_id,
                    approval_id=approval_id,
                )

    return {"status": "ok"}
