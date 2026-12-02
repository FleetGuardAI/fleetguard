"""
FleetGuard — Unified Cross-Platform Realtime Sync & Notification Dispatcher

Synchronizes operational & financial state transitions across:
1. PostgreSQL `notifications` table (company owners & targeted users)
2. Owner/Web Dashboard WebSocket (`owner_ws_manager`)
3. Driver Mobile WebSocket (`ws_manager`)
4. Best-effort Firebase Cloud Messaging (FCM) push when configured
"""

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.driver_domain import Driver
from models.notification import Notification, NotificationCategory
from models.user import User
from routers.ws_driver import owner_ws_manager, ws_manager

logger = logging.getLogger("fleetguard.realtime_sync")


async def _send_fcm_push_if_configured(
    tokens: list[str],
    title: str,
    body: str,
    data: Optional[Dict[str, Any]] = None,
) -> None:
    """Best-effort legacy FCM HTTP dispatch if FCM_SERVER_KEY is configured."""
    server_key = os.environ.get("FCM_SERVER_KEY", "").strip()
    clean_tokens = [t.strip() for t in tokens if t and str(t).strip()]
    if not server_key or not clean_tokens:
        return

    str_data = {str(k): str(v) for k, v in (data or {}).items() if v is not None}
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            for token in set(clean_tokens):
                await client.post(
                    "https://fcm.googleapis.com/fcm/send",
                    headers={
                        "Authorization": f"key={server_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "to": token,
                        "notification": {"title": title, "body": body},
                        "data": str_data,
                        "priority": "high",
                    },
                )
    except Exception as exc:
        logger.debug(f"FCM push skipped/failed cleanly: {exc}")


async def emit_realtime_notification(
    db: AsyncSession,
    *,
    company_id: int,
    category: NotificationCategory = NotificationCategory.SYSTEM,
    title: str,
    description: str,
    event_type: str,
    payload: Optional[Dict[str, Any]] = None,
    target_user_id: Optional[int] = None,
    target_driver_id: Optional[int] = None,
    reference_type: Optional[str] = None,
    reference_id: Optional[str] = None,
    action_url: Optional[str] = None,
    persist_notification: bool = True,
) -> Optional[Notification]:
    """
    Persist a Notification row (flushed, caller commits or uses same transaction)
    and broadcast live WebSocket + optional FCM push updates to Owner and Driver clients.
    """
    notif: Optional[Notification] = None
    if persist_notification and company_id:
        notif = Notification(
            company_id=company_id,
            user_id=target_user_id,
            category=category,
            title=title[:255],
            description=description[:1024],
            is_read=False,
            reference_type=reference_type,
            reference_id=str(reference_id) if reference_id is not None else None,
            action_url=action_url,
        )
        db.add(notif)
        await db.flush()

    ws_envelope = {
        "type": event_type,
        "category": category.value if hasattr(category, "value") else str(category),
        "title": title,
        "description": description,
        "notification_id": notif.id if notif else None,
        "reference_type": reference_type,
        "reference_id": str(reference_id) if reference_id is not None else None,
        "action_url": action_url,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "data": payload or {},
    }

    # 1. Notify Owner / Web Dashboards in company
    if company_id:
        try:
            await owner_ws_manager.broadcast_to_company(company_id, ws_envelope)
        except Exception as exc:
            logger.debug(f"Owner WS broadcast skipped: {exc}")

    # 2. Notify specific Driver WS if applicable
    resolved_driver_id = target_driver_id
    fcm_tokens: list[str] = []

    try:
        if resolved_driver_id is not None:
            drv = await db.get(Driver, resolved_driver_id)
            if drv and drv.fcm_token:
                fcm_tokens.append(drv.fcm_token)
            try:
                await ws_manager.send_personal_message(ws_envelope, resolved_driver_id)
            except Exception as exc:
                logger.debug(f"Driver WS send skipped: {exc}")

        if target_user_id is not None:
            usr = await db.get(User, target_user_id)
            if usr and getattr(usr, "fcm_token", None):
                fcm_tokens.append(usr.fcm_token)
            if resolved_driver_id is None:
                drv_res = await db.execute(select(Driver).where(Driver.user_id == target_user_id))
                drv = drv_res.scalar_one_or_none()
                if drv:
                    if drv.fcm_token:
                        fcm_tokens.append(drv.fcm_token)
                    try:
                        await ws_manager.send_personal_message(ws_envelope, drv.id)
                    except Exception:
                        pass
        elif company_id and target_driver_id is None:
            # Broadcast FCM to company owner/admin users who registered a device token
            u_res = await db.execute(
                select(User.fcm_token).where(
                    User.company_id == company_id,
                    User.fcm_token.isnot(None),
                )
            )
            fcm_tokens.extend([row[0] for row in u_res.all() if row[0]])
    except Exception as exc:
        logger.debug(f"Token resolution notice: {exc}")

    if fcm_tokens:
        await _send_fcm_push_if_configured(
            tokens=fcm_tokens,
            title=title,
            body=description,
            data={
                "event_type": event_type,
                "reference_type": reference_type,
                "reference_id": reference_id,
                "action_url": action_url,
            },
        )

    return notif
