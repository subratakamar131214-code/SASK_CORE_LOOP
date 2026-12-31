"""Hybrid upgrade pipeline: classify, queue, and dispatch pillar upgrade packets.

Classifies UpgradeSpec as AUTO_APPLY | HUMAN_APPROVAL_REQUIRED | REJECTED,
writes JSON + MD packets to the staging directory, and hands off to SMTP
dispatch only from runtime environment with a safe dry-run/queued fallback.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from src.pillars.approve import (
    ApprovalPolicy,
    Classification,
    classify,
    dispatch_approval_email,
    write_approval_packet,
)
from src.pillars.base import UpgradeSpec

STAGING_DIR_NAME = "pillars_upgrade_human_approved_messages"


def staging_dir(root: Path) -> Path:
    return root / STAGING_DIR_NAME


def process_upgrade(
    root: Path,
    spec: UpgradeSpec,
    pillar_id: str,
    policy: ApprovalPolicy,
    *,
    dispatch: bool = False,
) -> dict[str, Any]:
    """Classify one upgrade, write its packet, and optionally dispatch an email."""
    classification = classify(spec, pillar_id, policy)
    staging = staging_dir(root)
    packet_path = write_approval_packet(pillar_id, spec, classification, staging)
    result: dict[str, Any] = {
        "pillar_id": pillar_id,
        "target_version": spec.target_version,
        "classification": classification,
        "packet_path": str(packet_path),
        "dispatched": False,
        "dispatch_mode": "none",
    }
    if dispatch and classification == Classification.HUMAN_APPROVAL_REQUIRED:
        email_result = dispatch_approval_email(
            pillar_id=pillar_id,
            classification=classification,
            staging_path=packet_path,
            to_address=None,
            from_address=None,
            dry_run=True,
        )
        result["dispatched"] = email_result.get("delivered", False)
        result["dispatch_mode"] = email_result.get("mode", "none")
    return result


def list_pending(root: Path) -> list[dict[str, Any]]:
    """Return pending approval packets from the staging directory."""
    staging = staging_dir(root)
    if not staging.exists():
        return []
    packets: list[dict[str, Any]] = []
    for path in sorted(staging.glob("*.upgrade.json")):
        try:
            import json

            packet = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(packet, dict):
                packets.append(packet)
        except Exception:  # noqa
            continue
    return packets
