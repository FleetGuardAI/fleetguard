"""
FleetGuard — Admin Portal Email Delivery Service (SMTP with Honest Standby Fallback)

Sends activation & password-reset invitations for Super Admin Portal accounts when SMTP
is configured. Never fabricates email delivery when SMTP credentials are absent.
"""

from __future__ import annotations

import asyncio
import logging
import smtplib
from email.message import EmailMessage
from typing import Optional

from config import settings

logger = logging.getLogger("fleetguard.admin_email")


def is_smtp_configured() -> bool:
    return bool(
        (settings.SMTP_HOST or "").strip()
        and (settings.SMTP_FROM_EMAIL or settings.SMTP_USERNAME or "").strip()
    )


def _send_smtp_sync(to_email: str, subject: str, body_text: str) -> None:
    host = (settings.SMTP_HOST or "").strip()
    port = int(settings.SMTP_PORT or 587)
    username = (settings.SMTP_USERNAME or "").strip() or None
    password = (settings.SMTP_PASSWORD or "").strip() or None
    sender = (settings.SMTP_FROM_EMAIL or settings.SMTP_USERNAME or "").strip()

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = to_email
    msg.set_content(body_text)

    with smtplib.SMTP(host, port, timeout=10) as server:
        if settings.SMTP_USE_TLS:
            server.starttls()
        if username and password:
            server.login(username, password)
        server.send_message(msg)


async def send_admin_invitation_email(
    *,
    to_email: str,
    full_name: str,
    role_name: str,
    activation_url: str,
    invitation_type: str = "ACTIVATION",
) -> tuple[str, Optional[str]]:
    """
    Attempt SMTP delivery of an administrative portal activation/reset email.
    Returns (delivery_status, error_message) where delivery_status is one of:
      'SENT' | 'NOT_CONFIGURED' | 'FAILED'
    """
    if not is_smtp_configured():
        return (
            "NOT_CONFIGURED",
            "SMTP email delivery is not configured on the backend; share the one-time activation link manually or configure SMTP_HOST and SMTP_FROM_EMAIL.",
        )

    is_reset = invitation_type == "PASSWORD_RESET"
    subject = (
        "The Vahan Operations Portal — Password Reset Instructions"
        if is_reset
        else "The Vahan Operations Portal — Activate Your Administrative Account"
    )
    body = (
        f"Hello {full_name},\n\n"
        + (
            "A Super Admin has initiated a password reset for your The Vahan Operations Portal account.\n\n"
            if is_reset
            else f"You have been invited to The Vahan Operations Portal with the role: {role_name}.\n\n"
        )
        + f"Use this secure, single-use link to set your password and sign in:\n{activation_url}\n\n"
        + "If you did not expect this message, please contact your platform administrator immediately.\n"
    )

    try:
        await asyncio.to_thread(_send_smtp_sync, to_email, subject, body)
        return ("SENT", None)
    except Exception as exc:
        logger.warning("Admin email delivery failed for %s: %s", to_email, type(exc).__name__)
        return ("FAILED", f"Email delivery failed ({type(exc).__name__}).")
