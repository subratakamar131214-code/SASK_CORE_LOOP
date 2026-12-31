"""Gmail SMTP TLS notifier for pillar approval packets.

Dispatches SMTP TLS emails only from runtime environment variables
(OWNER_GMAIL_ADDRESS, GMAIL_SMTP_APP_PASSWORD) with a safe dry-run/queued
fallback when credentials are absent. Never logs or stores secrets.
"""

from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage
from typing import Any

from src.core.timeutil import iso_now

SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587


def _credentials() -> tuple[str | None, str | None]:
    """Read sender and app-password from env, never logging values."""
    address = os.environ.get("OWNER_GMAIL_ADDRESS")
    password = os.environ.get("GMAIL_SMTP_APP_PASSWORD")
    if not address or not password:
        return None, None
    return address, password


def dispatch(
    to_address: str,
    subject: str,
    body: str,
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Send an approval notification via Gmail SMTP TLS.

    Returns a non-sensitive result dict. In dry_run mode or when credentials
    are absent, returns a queued/dry_run result without sending.
    """
    if dry_run:
        return {
            "delivered": False,
            "mode": "dry_run",
            "subject": subject,
            "to_address": to_address,
            "timestamp_utc": iso_now(),
        }
    sender, password = _credentials()
    if sender is None or password is None:
        return {
            "delivered": False,
            "mode": "queued_no_credentials",
            "subject": subject,
            "to_address": to_address,
            "timestamp_utc": iso_now(),
        }
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = to_address
    message.set_content(body)
    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as server:
            server.starttls()
            server.login(sender, password)
            server.send_message(message)
        return {
            "delivered": True,
            "mode": "smtp_tls",
            "subject": subject,
            "to_address": to_address,
            "timestamp_utc": iso_now(),
        }
    except Exception:
        return {
            "delivered": False,
            "mode": "smtp_failed",
            "subject": subject,
            "to_address": to_address,
            "timestamp_utc": iso_now(),
        }
