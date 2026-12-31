"""
FleetGuard — Meta WhatsApp Business Cloud API Service

Stateless outbound alert & 1-line confirmation service using `httpx.AsyncClient`
with strict timeouts (5s) and non-blocking error handling so Meta API outages
never disrupt fuel OCR, trip creation, or approval pipelines.
"""

from __future__ import annotations

import logging
import re
import uuid
from typing import Any, Dict, List, Optional, Tuple

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import database
from config import settings
from database import bind_session_tenant
from models.company import Company
from models.driver_domain import Driver
from models.user import User, UserRole
from models.vehicle_domain import Vehicle
from models.whatsapp_event_log import WhatsAppEventLog

logger = logging.getLogger("fleetguard.services.whatsapp")

_WHATSAPP_HTTP_TIMEOUT = httpx.Timeout(5.0)
_ALLOWED_ALERT_CARD_TYPES = frozenset({"FUEL_LEAK", "GPS_DROPOUT", "SETTLEMENT_READY"})


def normalize_whatsapp_phone(raw: Optional[str]) -> Optional[str]:
    """
    Normalize Indian/E.164 phone numbers (e.g. `+91 98765-43210`, `09876543210`,
    `9876543210`) into Meta's digits-only E.164 format (`919876543210`).
    """
    if not raw:
        return None
    digits = re.sub(r"\D+", "", str(raw).strip())
    if not digits:
        return None
    if len(digits) == 11 and digits.startswith("0"):
        digits = "91" + digits[1:]
    elif len(digits) == 10:
        digits = "91" + digits
    if len(digits) < 10 or len(digits) > 15:
        return None
    return digits


def phone_lookup_candidates(raw_phone: str) -> List[str]:
    """Return likely DB storage formats matching a normalized WhatsApp E.164 number."""
    norm = normalize_whatsapp_phone(raw_phone)
    if not norm:
        return []
    candidates = [norm, f"+{norm}"]
    if norm.startswith("91") and len(norm) == 12:
        local10 = norm[2:]
        candidates.extend([local10, f"0{local10}"])
    return candidates


async def find_owner_by_whatsapp_phone(
    session: AsyncSession,
    raw_from: Optional[str],
) -> Optional[User]:
    """
    Authenticate an inbound WhatsApp sender by matching `from` against active
    non-driver Fleet Owner / Admin users in the database.

    Uses the same pre-auth lookup pattern as login/OTP (`users` and `companies`
    are excluded from strict PostgreSQL RLS so sender resolution succeeds prior
    to `bind_session_tenant`). Callers MUST bind `owner.company_id` immediately
    afterward before touching any tenant-scoped table.
    """
    norm = normalize_whatsapp_phone(raw_from)
    if not norm:
        return None

    # Ensure no stale tenant context leaks into pre-auth lookup
    session.info.pop("company_id", None)

    candidates = phone_lookup_candidates(norm)
    allowed_roles = (UserRole.COMPANY_ADMIN, UserRole.ADMIN, UserRole.FLEET_MANAGER)

    # 1. Fast indexed lookup on User.mobile_number
    matched_users = (
        await session.execute(
            select(User).where(
                User.mobile_number.in_(candidates),
                User.is_active.is_(True),
                User.role.in_(allowed_roles),
                User.user_type != "DRIVER",
            )
        )
    ).scalars().all()
    if matched_users:
        matched_users.sort(
            key=lambda u: (0 if u.role == UserRole.COMPANY_ADMIN else 1, u.id)
        )
        for u in matched_users:
            if u.company_id is not None:
                return u

    # 2. Check Company.mobile_number -> active COMPANY_ADMIN
    company_id = (
        await session.execute(
            select(Company.id).where(Company.mobile_number.in_(candidates)).limit(1)
        )
    ).scalar_one_or_none()
    if company_id is not None:
        owner = (
            await session.execute(
                select(User)
                .where(
                    User.company_id == company_id,
                    User.is_active.is_(True),
                    User.role.in_((UserRole.COMPANY_ADMIN, UserRole.ADMIN)),
                )
                .order_by(User.id.asc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if owner is not None:
            return owner

    # 3. Fallback for legacy formatted numbers containing spaces/hyphens
    all_admins = (
        await session.execute(
            select(User).where(
                User.is_active.is_(True),
                User.role.in_(allowed_roles),
                User.user_type != "DRIVER",
            )
        )
    ).scalars().all()
    all_admins.sort(key=lambda u: (0 if u.role == UserRole.COMPANY_ADMIN else 1, u.id))
    for u in all_admins:
        if u.company_id is not None and normalize_whatsapp_phone(u.mobile_number) == norm:
            return u

    return None


async def resolve_company_owner_phone(
    session: AsyncSession,
    company_id: int,
) -> Optional[str]:
    """Return normalized WhatsApp E.164 phone for the company's primary owner."""
    owner_phone = (
        await session.execute(
            select(User.mobile_number)
            .where(
                User.company_id == company_id,
                User.is_active.is_(True),
                User.role == UserRole.COMPANY_ADMIN,
            )
            .order_by(User.id.asc())
            .limit(1)
        )
    ).scalar_one_or_none()
    norm = normalize_whatsapp_phone(owner_phone)
    if norm:
        return norm

    comp_phone = (
        await session.execute(
            select(Company.mobile_number).where(Company.id == company_id).limit(1)
        )
    ).scalar_one_or_none()
    return normalize_whatsapp_phone(comp_phone)


def _extract_card_fields(card: Any) -> Tuple[str, str, str, str, int]:
    """Extract (approval_id, card_type, title, explanation, rupee_impact) from dict or model."""
    if isinstance(card, dict):
        approval_id = str(card.get("id") or "").strip()
        card_type = str(card.get("card_type") or "FUEL_LEAK").upper()
        title = str(card.get("title") or "FleetGuard Alert").strip()
        explanation = str(card.get("explanation") or "Action required in FleetGuard.").strip()
        rupee_raw = card.get("rupee_impact") or 0
    else:
        approval_id = str(getattr(card, "id", "") or "").strip()
        card_type = str(getattr(card, "card_type", "FUEL_LEAK") or "FUEL_LEAK").upper()
        title = str(getattr(card, "title", "FleetGuard Alert") or "FleetGuard Alert").strip()
        explanation = str(
            getattr(card, "explanation", "Action required in FleetGuard.")
            or "Action required in FleetGuard."
        ).strip()
        rupee_raw = getattr(card, "rupee_impact", 0) or 0

    try:
        rupee_impact = max(0, int(round(float(rupee_raw))))
    except (TypeError, ValueError):
        rupee_impact = 0

    return approval_id, card_type, title, explanation, rupee_impact


class WhatsAppService:
    """Stateless Meta WhatsApp Business Cloud API client."""

    def __init__(self, http_client: Optional[httpx.AsyncClient] = None):
        self._http_client = http_client

    @property
    def _messages_url(self) -> str:
        version = (settings.WHATSAPP_API_VERSION or "v21.0").strip()
        phone_id = (settings.WHATSAPP_PHONE_NUMBER_ID or "").strip()
        return f"https://graph.facebook.com/{version}/{phone_id}/messages"

    def build_template_alert_payload(
        self,
        owner_phone: str,
        card: Any,
    ) -> Dict[str, Any]:
        """Build Meta Utility Template payload with Hold / Approve quick-reply buttons."""
        norm_phone = normalize_whatsapp_phone(owner_phone) or owner_phone
        approval_id, card_type, title, explanation, rupee_impact = _extract_card_fields(card)
        summary_line = explanation[:220]
        header_line = title[:120]
        if rupee_impact > 0 and "₹" not in header_line:
            header_line = f"{header_line} • ₹{rupee_impact:,}"[:120]

        return {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": norm_phone,
            "type": "template",
            "template": {
                "name": settings.WHATSAPP_ALERT_TEMPLATE_NAME or "fleetguard_action_alert",
                "language": {"code": "en"},
                "components": [
                    {
                        "type": "body",
                        "parameters": [
                            {"type": "text", "text": header_line},
                            {"type": "text", "text": summary_line},
                        ],
                    },
                    {
                        "type": "button",
                        "sub_type": "quick_reply",
                        "index": "0",
                        "parameters": [
                            {"type": "payload", "payload": f"HOLD:{approval_id}"}
                        ],
                    },
                    {
                        "type": "button",
                        "sub_type": "quick_reply",
                        "index": "1",
                        "parameters": [
                            {"type": "payload", "payload": f"APPROVE:{approval_id}"}
                        ],
                    },
                ],
            },
        }

    def build_interactive_alert_payload(
        self,
        owner_phone: str,
        card: Any,
    ) -> Dict[str, Any]:
        """Build Meta Interactive Reply-Button payload for active 24h session windows."""
        norm_phone = normalize_whatsapp_phone(owner_phone) or owner_phone
        approval_id, card_type, title, explanation, rupee_impact = _extract_card_fields(card)
        tag = {
            "FUEL_LEAK": "Fuel Alert",
            "GPS_DROPOUT": "GPS Alert",
            "SETTLEMENT_READY": "Settlement Ready",
        }.get(card_type, "Action Needed")
        impact_suffix = (
            f" (₹{rupee_impact:,})" if rupee_impact > 0 and "₹" not in title else ""
        )
        body_text = f"*{tag}*: {title}{impact_suffix}\n{explanation}"[:1024]

        return {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": norm_phone,
            "type": "interactive",
            "interactive": {
                "type": "button",
                "body": {"text": body_text},
                "action": {
                    "buttons": [
                        {
                            "type": "reply",
                            "reply": {
                                "id": f"HOLD:{approval_id}",
                                "title": "Hold",
                            },
                        },
                        {
                            "type": "reply",
                            "reply": {
                                "id": f"APPROVE:{approval_id}",
                                "title": "Approve",
                            },
                        },
                    ]
                },
            },
        }

    async def _post_message(self, payload: Dict[str, Any]) -> Tuple[Optional[str], str]:
        """Execute non-blocking HTTP POST to Meta Graph API and return `(wamid, status)`."""
        if not settings.WHATSAPP_API_TOKEN or not settings.WHATSAPP_PHONE_NUMBER_ID:
            logger.warning("WhatsApp enabled but API token or phone number ID is missing.")
            return None, "MISCONFIGURED"

        headers = {
            "Authorization": f"Bearer {settings.WHATSAPP_API_TOKEN}",
            "Content-Type": "application/json",
        }
        try:
            if self._http_client is not None:
                resp = await self._http_client.post(
                    self._messages_url,
                    json=payload,
                    headers=headers,
                    timeout=_WHATSAPP_HTTP_TIMEOUT,
                )
            else:
                async with httpx.AsyncClient(timeout=_WHATSAPP_HTTP_TIMEOUT) as client:
                    resp = await client.post(
                        self._messages_url,
                        json=payload,
                        headers=headers,
                    )

            if resp.status_code >= 400:
                logger.warning(
                    "WhatsApp Cloud API returned %s: %s",
                    resp.status_code,
                    resp.text[:300],
                )
                return None, f"HTTP_{resp.status_code}"

            data = resp.json() if resp.content else {}
            messages = data.get("messages") if isinstance(data, dict) else None
            wamid = None
            if isinstance(messages, list) and messages and isinstance(messages[0], dict):
                raw_id = messages[0].get("id")
                wamid = str(raw_id) if raw_id else None
            return wamid, "SENT"
        except Exception as exc:
            logger.warning("WhatsApp outbound request failed cleanly: %s", exc)
            return None, "FAILED"

    async def _log_outbound(
        self,
        *,
        db: Optional[AsyncSession],
        company_id: Optional[int],
        wamid: Optional[str],
        approval_id: Optional[str],
        phone_e164: str,
        event_type: str,
        status: str,
    ) -> None:
        async def _write(session: AsyncSession) -> None:
            if company_id is not None:
                await bind_session_tenant(session, company_id)
            session.add(
                WhatsAppEventLog(
                    id=uuid.uuid4(),
                    company_id=company_id,
                    wamid=wamid,
                    direction="OUTBOUND",
                    approval_id=approval_id,
                    phone_e164=phone_e164,
                    event_type=event_type,
                    status=status,
                )
            )
            await session.flush()

        try:
            if db is not None:
                await _write(db)
                await db.commit()
            else:
                async with database.async_session_factory() as session:
                    await _write(session)
                    await session.commit()
        except Exception as exc:
            logger.warning("Failed to record WhatsApp outbound log: %s", exc)

    async def send_action_card_alert(
        self,
        owner_phone: str,
        card: Any,
        *,
        company_id: Optional[int] = None,
        db: Optional[AsyncSession] = None,
        use_interactive: bool = False,
    ) -> Optional[str]:
        """Push an actionable Hold/Approve WhatsApp alert to the fleet owner."""
        if not settings.WHATSAPP_ENABLED:
            logger.debug("WHATSAPP_ENABLED=False; skipping outbound action card alert.")
            return None

        norm_phone = normalize_whatsapp_phone(owner_phone)
        if not norm_phone:
            logger.warning("Skipping WhatsApp alert: invalid owner phone '%s'.", owner_phone)
            return None

        approval_id, _, _, _, _ = _extract_card_fields(card)
        payload = (
            self.build_interactive_alert_payload(norm_phone, card)
            if use_interactive
            else self.build_template_alert_payload(norm_phone, card)
        )
        wamid, delivery_status = await self._post_message(payload)
        await self._log_outbound(
            db=db,
            company_id=company_id,
            wamid=wamid,
            approval_id=approval_id or None,
            phone_e164=norm_phone,
            event_type="ALERT_SENT",
            status=delivery_status,
        )
        return wamid

    async def send_text_confirmation(
        self,
        owner_phone: str,
        message_text: str,
        *,
        company_id: Optional[int] = None,
        approval_id: Optional[str] = None,
        db: Optional[AsyncSession] = None,
    ) -> Optional[str]:
        """Send a 1-line WhatsApp text confirmation or polite fallback reply."""
        if not settings.WHATSAPP_ENABLED:
            logger.debug("WHATSAPP_ENABLED=False; skipping outbound confirmation.")
            return None

        norm_phone = normalize_whatsapp_phone(owner_phone)
        if not norm_phone:
            logger.warning("Skipping WhatsApp text: invalid phone '%s'.", owner_phone)
            return None

        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": norm_phone,
            "type": "text",
            "text": {"preview_url": False, "body": message_text[:1024]},
        }
        wamid, delivery_status = await self._post_message(payload)
        await self._log_outbound(
            db=db,
            company_id=company_id,
            wamid=wamid,
            approval_id=approval_id,
            phone_e164=norm_phone,
            event_type="CONFIRMATION_SENT",
            status=delivery_status,
        )
        return wamid

    async def send_compliance_expiry_alert(
        self,
        *,
        db: AsyncSession,
        company_id: int,
        alert_id: str,
        message_text: str,
    ) -> Optional[str]:
        """
        Send a vehicle compliance expiry/escalation WhatsApp alert when
        WhatsApp notifications are enabled and owner phone is configured.
        Gracefully no-ops otherwise and never raises on HTTP/API errors.
        """
        if not settings.WHATSAPP_ENABLED:
            logger.debug("WHATSAPP_ENABLED=False; skipping compliance expiry alert.")
            return None

        owner_phone = await resolve_company_owner_phone(db, company_id)
        if not owner_phone:
            logger.debug(
                "No valid owner phone configured for company_id=%s; skipping WhatsApp compliance alert.",
                company_id,
            )
            return None

        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": owner_phone,
            "type": "text",
            "text": {"preview_url": False, "body": message_text[:1024]},
        }
        wamid, delivery_status = await self._post_message(payload)
        await self._log_outbound(
            db=db,
            company_id=company_id,
            wamid=wamid,
            approval_id=f"compliance:{alert_id}",
            phone_e164=owner_phone,
            event_type="COMPLIANCE_ALERT_SENT",
            status=delivery_status,
        )
        return wamid

    async def send_settlement_slip(
        self,
        owner_phone: Optional[str],
        slip_text: str,
        *,
        company_id: int,
        approval_id: Optional[str] = None,
        driver_phone: Optional[str] = None,
        db: Optional[AsyncSession] = None,
    ) -> Optional[str]:
        """
        Send the formatted Hindi/Hinglish Trip Settlement Slip to the fleet owner
        (and optionally to the driver when `WHATSAPP_SEND_SLIP_TO_DRIVER=True`).
        Logs each delivery in `whatsapp_event_log` with `event_type="SETTLEMENT_SLIP_SENT"`,
        never raising on Meta API errors or timeouts.
        """
        if not settings.WHATSAPP_ENABLED:
            logger.debug("WHATSAPP_ENABLED=False; skipping settlement slip send.")
            return None

        recipients: List[str] = []
        norm_owner = normalize_whatsapp_phone(owner_phone) if owner_phone else None
        if norm_owner:
            recipients.append(norm_owner)

        if settings.WHATSAPP_SEND_SLIP_TO_DRIVER and driver_phone:
            norm_driver = normalize_whatsapp_phone(driver_phone)
            if norm_driver and norm_driver not in recipients:
                recipients.append(norm_driver)

        if not recipients:
            logger.warning(
                "Skipping WhatsApp settlement slip for company_id=%s: no valid recipient phone.",
                company_id,
            )
            return None

        first_wamid: Optional[str] = None
        for idx, recipient in enumerate(recipients):
            payload = {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": recipient,
                "type": "text",
                "text": {"preview_url": False, "body": slip_text[:4096]},
            }
            wamid, delivery_status = await self._post_message(payload)
            if idx == 0:
                first_wamid = wamid
            await self._log_outbound(
                db=db,
                company_id=company_id,
                wamid=wamid,
                approval_id=approval_id,
                phone_e164=recipient,
                event_type="SETTLEMENT_SLIP_SENT",
                status=delivery_status,
            )
        return first_wamid


async def dispatch_approval_alert_background(
    *,
    company_id: int,
    approval_id: str,
    card_type: str,
    vehicle_id: Optional[int],
    driver_id: int,
    draft_payload: Dict[str, Any],
) -> None:
    """
    BackgroundTasks entrypoint invoked after staging a new `copilot_approval_queue` row.
    Fails silently with warning logs so driver submission pipelines never block.
    """
    if not settings.WHATSAPP_ENABLED or card_type not in _ALLOWED_ALERT_CARD_TYPES:
        return

    try:
        async with database.async_session_factory() as session:
            await bind_session_tenant(session, company_id)
            owner_phone = await resolve_company_owner_phone(session, company_id)
            if not owner_phone:
                return

            veh_reg: Optional[str] = None
            if vehicle_id is not None:
                veh_reg = (
                    await session.execute(
                        select(Vehicle.registration_number).where(
                            Vehicle.id == vehicle_id,
                            Vehicle.company_id == company_id,
                        )
                    )
                ).scalar_one_or_none()

            drv_name = (
                await session.execute(
                    select(Driver.name).where(
                        Driver.id == driver_id,
                        Driver.company_id == company_id,
                    )
                )
            ).scalar_one_or_none()

            rupee_raw = (
                draft_payload.get("rupee_impact_inr")
                or draft_payload.get("rupee_impact")
                or draft_payload.get("amount_inr")
                or draft_payload.get("amount")
                or 0
            )
            try:
                rupee_impact = max(0, int(round(float(rupee_raw))))
            except (TypeError, ValueError):
                rupee_impact = 0

            title_parts = [p for p in (veh_reg or draft_payload.get("vehicle_reg_raw"), drv_name) if p]
            if rupee_impact > 0:
                title_parts.append(f"₹{rupee_impact:,}")
            title = " • ".join(str(p) for p in title_parts) or "Pending Action"

            explanation = (
                draft_payload.get("explanation")
                or draft_payload.get("description")
                or draft_payload.get("remarks")
                or (
                    f"Fuel bill ₹{rupee_impact:,} at {draft_payload.get('pump_name') or 'fuel pump'} awaiting review."
                    if card_type == "FUEL_LEAK"
                    else "Driver submission requires your review."
                )
            )

            await WhatsAppService().send_action_card_alert(
                owner_phone,
                {
                    "id": approval_id,
                    "card_type": card_type,
                    "title": title,
                    "explanation": str(explanation),
                    "rupee_impact": rupee_impact,
                },
                company_id=company_id,
                db=session,
            )
    except Exception as exc:
        logger.warning("Background WhatsApp alert dispatch failed cleanly: %s", exc)


async def dispatch_settlement_slip_background(
    *,
    company_id: int,
    trip_id: int,
    approval_id: str,
    owner_phone: Optional[str] = None,
    driver_phone: Optional[str] = None,
) -> None:
    """
    BackgroundTasks entrypoint invoked when a SETTLEMENT_READY item is APPROVED.
    Opens a fresh DB session, binds PostgreSQL RLS for `company_id`, computes the
    deterministic Hinglish/Hindi Trip Settlement Slip, and sends it via WhatsAppService.
    """
    if not settings.WHATSAPP_ENABLED:
        return

    try:
        from services.settlement_slip_service import (
            calculate_trip_settlement,
            format_whatsapp_settlement_slip,
        )

        async with database.async_session_factory() as session:
            await bind_session_tenant(session, company_id)
            breakdown = await calculate_trip_settlement(session, company_id, trip_id)
            resolved_owner_phone = owner_phone or await resolve_company_owner_phone(
                session, company_id
            )
            if not resolved_owner_phone:
                logger.warning(
                    "Skipping settlement slip WhatsApp for company_id=%s: no owner phone.",
                    company_id,
                )
                return

            resolved_driver_phone = driver_phone or breakdown.driver_phone
            slip_text = format_whatsapp_settlement_slip(breakdown)
            await WhatsAppService().send_settlement_slip(
                resolved_owner_phone,
                slip_text,
                company_id=company_id,
                approval_id=approval_id,
                driver_phone=resolved_driver_phone,
                db=session,
            )
    except Exception as exc:
        logger.warning("Background WhatsApp settlement slip dispatch failed cleanly: %s", exc)
