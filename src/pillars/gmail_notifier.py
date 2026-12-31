"""Gmail SMTP TLS notifier for pillar approval packets.

Reads credentials strictly from runtime environment variables
(OWNER_GMAIL_ADDRESS, GMAIL_SMTP_APP_PASSWORD). Never hardcodes, logs, or
stores secrets. Falls back to a queued result when credentials are absent or
when dry_run is set.
"""

from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from src.core.timeutil import iso_now
from src.pillars import approval_queue

SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587


def _credentials() -> tuple[str | None, str | None]:
    """Read sender address and app password from env, never logging values."""
    address = os.environ.get("OWNER_GMAIL_ADDRESS")
    password = os.environ.get("GMAIL_SMTP_APP_PASSWORD")
    if not address or not password:
        return None, None
    return address, password


def dispatch(
    to_address: str | None,
    subject: str,
    body: str,
    *,
    dry_run: bool = False,
    message_id: str | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    """Dispatch an approval notification via Gmail SMTP TLS.

    Returns a non-sensitive result dict with ``sent``, ``mode``, and
    ``message_id`` keys. In dry-run mode or when credentials are absent, no
    email is sent and no secret is exposed.
    """
    sender, password = _credentials()
    if dry_run:
        return {
            "sent": False,
            "delivered": False,
            "mode": "dry_run",
            "message_id": message_id,
            "subject": subject,
            "to_address": to_address or sender,
            "timestamp_utc": iso_now(),
        }
    if sender is None or password is None:
        return {
            "sent": False,
            "delivered": False,
            "mode": "queued_no_credentials",
            "message_id": message_id,
            "subject": subject,
            "to_address": to_address or sender,
            "timestamp_utc": iso_now(),
        }
    recipient = to_address or sender
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = recipient
    message.set_content(body)
    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as server:
            server.starttls()
            server.login(sender, password)
            server.send_message(message)
    except Exception:  # noqa: BLE001
        return {
            "sent": False,
            "delivered": False,
            "mode": "smtp_failed",
            "message_id": message_id,
            "subject": subject,
            "to_address": recipient,
            "timestamp_utc": iso_now(),
        }
    if message_id:
        approval_queue.mark_sent(message_id, root=root)
    return {
        "sent": True,
        "delivered": True,
        "mode": "smtp_tls",
        "message_id": message_id,
        "subject": subject,
        "to_address": recipient,
        "timestamp_utc": iso_now(),
    }
