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
_MAX_ERROR_CHARS = 160


def normalize_app_password(value: str | None) -> str:
    """Normalize a Google App Password.

    Google displays 16-character App Passwords grouped with spaces
    (for example ``abcd efgh ijkl mnop``). Remove spaces and hyphens so the
    login uses the exact 16 characters.
    """
    if not value:
        return ""
    return value.replace(" ", "").replace("-", "").strip()


def normalize_owner_address(value: str | None) -> str:
    """Strip accidental whitespace from the owner Gmail address."""
    if not value:
        return ""
    return value.strip()


def _credentials() -> tuple[str | None, str | None]:
    """Read sender address and app password from env, never logging values."""
    address = normalize_owner_address(os.environ.get("OWNER_GMAIL_ADDRESS"))
    password = normalize_app_password(os.environ.get("GMAIL_SMTP_APP_PASSWORD"))
    if not address or not password:
        return None, None
    return address, password


def sanitize_smtp_error(
    exc: BaseException, *secrets: str | None
) -> str:
    """Return a short error reason that never echoes addresses or passwords."""
    text = f"{type(exc).__name__}: {exc}"
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[redacted]")
    text = " ".join(text.split())
    if len(text) > _MAX_ERROR_CHARS:
        text = text[: _MAX_ERROR_CHARS - 3] + "..."
    return text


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
            "timestamp_utc": iso_now(),
        }
    if sender is None or password is None:
        return {
            "sent": False,
            "delivered": False,
            "mode": "queued_no_credentials",
            "message_id": message_id,
            "subject": subject,
            "timestamp_utc": iso_now(),
        }
    recipient = normalize_owner_address(to_address) or sender
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = recipient
    message.set_content(body)
    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(sender, password)
            server.send_message(message)
    except (smtplib.SMTPException, OSError) as exc:
        return {
            "sent": False,
            "delivered": False,
            "mode": "smtp_error",
            "error": sanitize_smtp_error(exc, sender, recipient, password),
            "message_id": message_id,
            "subject": subject,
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
        "timestamp_utc": iso_now(),
    }
