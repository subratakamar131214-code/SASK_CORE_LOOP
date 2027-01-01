"""Pillar policy for hybrid delivery and SMTP notifications.

Classifies upgrade packets as AUTO_APPLY | HUMAN_APPROVAL_REQUIRED | REJECTED,
writes JSON + MD packets to the human-approved staging directory, and dispatches
SMTP TLS emails only from runtime environment variables with a safe dry-run/queued
fallback when credentials are absent.
"""

from __future__ import annotations

import os
import smtplib
from dataclasses import dataclass, field
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from src.core.io import write_json_atomic
from src.core.timeutil import iso_now
from src.pillars.base import UpgradeSpec
from src.pillars.gmail_notifier import (
    normalize_app_password,
    normalize_owner_address,
    sanitize_smtp_error,
)


class Classification:
    AUTO_APPLY = "AUTO_APPLY"
    HUMAN_APPROVAL_REQUIRED = "HUMAN_APPROVAL_REQUIRED"
    REJECTED = "REJECTED"


def _default_approval_fields() -> list[str]:
    return [
        "hard_invariant_locked",
        "live_trading_enabled",
        "live_investing_enabled",
        "owner_vault_usd",
        "capital_required_usd",
        "unlock_mode",
    ]


@dataclass(frozen=True)
class ApprovalPolicy:
    human_approval_required_pillars: list[str] = field(default_factory=list)
    human_approval_required_fields: list[str] = field(default_factory=_default_approval_fields)


def classify(spec: UpgradeSpec, pillar_id: str, policy: ApprovalPolicy | None = None) -> str:
    if policy is None:
        policy = ApprovalPolicy()
    if pillar_id in policy.human_approval_required_pillars:
        return Classification.HUMAN_APPROVAL_REQUIRED
    overrides = dict(spec.param_overrides)
    for f in policy.human_approval_required_fields:
        if f in overrides:
            return Classification.HUMAN_APPROVAL_REQUIRED
    if not spec.target_version or not spec.reason.strip():
        return Classification.REJECTED
    return Classification.AUTO_APPLY


def write_approval_packet(
    pillar_id: str,
    spec: UpgradeSpec,
    classification: str,
    staging_dir: Path,
) -> Path:
    staging_dir.mkdir(parents=True, exist_ok=True)
    packet: dict[str, Any] = {
        "pillar_id": pillar_id,
        "target_version": spec.target_version,
        "reason": spec.reason,
        "param_overrides": dict(spec.param_overrides),
        "classification": classification,
        "requires_verification": spec.requires_verification,
        "created_at_utc": iso_now(),
    }
    json_path = staging_dir / f"{pillar_id}.{spec.target_version}.upgrade.json"
    md_path = staging_dir / f"{pillar_id}.{spec.target_version}.upgrade.md"
    write_json_atomic(json_path, packet)
    lines: list[str] = [
        f"# Upgrade packet: {pillar_id}",
        "",
        f"- target_version: {spec.target_version}",
        f"- classification: {classification}",
        f"- reason: {spec.reason}",
        f"- created_at_utc: {packet['created_at_utc']}",
        "",
        "## Parameter overrides",
        "",
    ]
    if packet["param_overrides"]:
        for key, value in packet["param_overrides"].items():
            lines.append(f"- {key}: {value}")
    else:
        lines.append("- (none)")
    lines.append("")
    write_json_atomic(json_path, packet)
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return json_path


def dispatch_approval_email(
    pillar_id: str,
    classification: str,
    staging_path: Path,
    *,
    to_address: str | None = None,
    from_address: str | None = None,
    smtp_host: str | None = None,
    smtp_port: int | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Dispatch an approval notification via SMTP TLS.

    Uses env-var credentials (OWNER_GMAIL_ADDRESS, GMAIL_SMTP_APP_PASSWORD)
    when available; otherwise returns a dry_run/queued result without sending.
    """
    if dry_run or to_address is None or from_address is None:
        return {
            "pillar_id": pillar_id,
            "classification": classification,
            "staging_path": str(staging_path),
            "delivered": False,
            "mode": "dry_run_queue",
            "timestamp_utc": iso_now(),
        }
    host = smtp_host or "smtp.gmail.com"
    port = int(smtp_port or 587)
    password = normalize_app_password(os.environ.get("GMAIL_SMTP_APP_PASSWORD"))
    if not password:
        return {
            "pillar_id": pillar_id,
            "classification": classification,
            "staging_path": str(staging_path),
            "delivered": False,
            "mode": "queued_no_credentials",
            "timestamp_utc": iso_now(),
        }
    owner_from = normalize_owner_address(from_address)
    owner_to = normalize_owner_address(to_address) or owner_from
    message = EmailMessage()
    message["Subject"] = f"Pillar upgrade approval: {pillar_id}"
    message["From"] = owner_from
    message["To"] = owner_to
    message.set_content(
        f"Classification: {classification}\n"
        f"Pillar: {pillar_id}\n"
        f"Staging: {staging_path}\n"
        f"Timestamp: {iso_now()}\n"
    )
    try:
        with smtplib.SMTP(host, port, timeout=30) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(owner_from, password)
            server.send_message(message)
        return {
            "pillar_id": pillar_id,
            "classification": classification,
            "staging_path": str(staging_path),
            "delivered": True,
            "mode": "smtp_tls",
            "timestamp_utc": iso_now(),
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "pillar_id": pillar_id,
            "classification": classification,
            "staging_path": str(staging_path),
            "delivered": False,
            "mode": "smtp_error",
            "error": sanitize_smtp_error(exc, owner_from, owner_to, password),
            "timestamp_utc": iso_now(),
        }
