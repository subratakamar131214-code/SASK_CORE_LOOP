"""Human-approval queue for 19-pillar hybrid upgrades.

Creates and manages timestamped JSON + Markdown packet pairs under
``pillars_upgrade_human_approved_messages/`` for upgrades that require human
approval. Packets never contain secrets or personal data.
"""

from __future__ import annotations

import contextlib
import json
from pathlib import Path
from typing import Any

from src.core.io import read_json, write_json_atomic
from src.core.timeutil import iso_now, utc_now

STAGING_DIR_NAME = "pillars_upgrade_human_approved_messages"
DEFAULT_ROOT = Path(__file__).resolve().parents[2]

STATUS_PENDING = "PENDING_HUMAN_APPROVAL"
STATUS_SENT = "SENT"
STATUS_APPROVED = "APPROVED"
STATUS_REJECTED = "REJECTED"
PROCESSED_STATUSES = frozenset({STATUS_SENT, STATUS_APPROVED, STATUS_REJECTED})


def staging_dir(root: Path | None = None) -> Path:
    """Return the staging directory path for a repository root."""
    return (root or DEFAULT_ROOT) / STAGING_DIR_NAME


def write_packet(
    *,
    pillar_id: str,
    current_version: str,
    target_version: str,
    classification: str,
    reasons: list[str],
    param_diff: dict[str, Any],
    risk_summary: str,
    recommended_action: str,
    root: Path | None = None,
) -> dict[str, Any]:
    """Write a timestamped JSON + Markdown approval packet pair.

    Returns a dict with ``message_id``, ``json_path``, ``md_path``, and
    ``packet``. No secrets or PII are accepted or written.
    """
    staging = staging_dir(root)
    staging.mkdir(parents=True, exist_ok=True)
    stamp = utc_now().strftime("%Y%m%dT%H%M%SZ")
    base_id = f"{stamp}_{pillar_id}_{target_version}"
    message_id = base_id
    counter = 2
    while (
        (staging / f"{message_id}.json").exists()
        or (staging / f"{message_id}.md").exists()
    ):
        message_id = f"{base_id}_{counter}"
        counter += 1
    packet: dict[str, Any] = {
        "message_id": message_id,
        "pillar_id": pillar_id,
        "current_version": current_version,
        "target_version": target_version,
        "classification": classification,
        "reasons": list(reasons),
        "param_diff": dict(param_diff),
        "risk_summary": risk_summary,
        "recommended_action": recommended_action,
        "status": STATUS_PENDING,
        "created_at_utc": iso_now(),
    }
    json_path = staging / f"{message_id}.json"
    md_path = staging / f"{message_id}.md"
    write_json_atomic(json_path, packet)
    md_path.write_text(_render_markdown(packet), encoding="utf-8")
    return {
        "message_id": message_id,
        "json_path": json_path,
        "md_path": md_path,
        "packet": packet,
    }


def _render_markdown(packet: dict[str, Any]) -> str:
    lines: list[str] = [
        f"# Pillar upgrade approval: {packet['pillar_id']}",
        "",
        f"- message_id: {packet['message_id']}",
        f"- current_version: {packet['current_version']}",
        f"- target_version: {packet['target_version']}",
        f"- classification: {packet['classification']}",
        f"- status: {packet['status']}",
        f"- created_at_utc: {packet['created_at_utc']}",
        "",
        "## Reasons",
        "",
    ]
    reasons = packet.get("reasons", [])
    if isinstance(reasons, list) and reasons:
        lines.extend(f"- {reason}" for reason in reasons)
    else:
        lines.append("- (none)")
    lines.extend(["", "## Parameter diff", ""])
    param_diff = packet.get("param_diff", {})
    if isinstance(param_diff, dict) and param_diff:
        for key, value in param_diff.items():
            lines.append(f"- {key}: {json.dumps(value, sort_keys=True)}")
    else:
        lines.append("- (none)")
    lines.extend(
        [
            "",
            "## Risk summary",
            "",
            str(packet.get("risk_summary", "")),
            "",
            "## Recommended action",
            "",
            str(packet.get("recommended_action", "")),
            "",
        ]
    )
    return "\n".join(lines)


def list_pending(root: Path | None = None) -> list[dict[str, Any]]:
    """Return all approval packets in the staging directory."""
    staging = staging_dir(root)
    if not staging.exists():
        return []
    packets: list[dict[str, Any]] = []
    for path in sorted(staging.glob("*.json")):
        try:
            raw = read_json(path, None)
        except Exception:  # noqa: BLE001
            raw = None
        if isinstance(raw, dict):
            packets.append(raw)
    return packets


def mark_sent(message_id: str, *, root: Path | None = None) -> bool:
    """Mark one queued packet as SENT. Returns True when updated."""
    staging = staging_dir(root)
    path = staging / f"{message_id}.json"
    if not path.exists():
        return False
    try:
        raw = read_json(path, None)
    except Exception:  # noqa: BLE001
        return False
    if not isinstance(raw, dict):
        return False
    raw["status"] = STATUS_SENT
    write_json_atomic(path, raw)
    return True


def cleanup_processed(root: Path | None = None) -> int:
    """Remove packet pairs that are no longer pending. Returns pairs removed."""
    staging = staging_dir(root)
    if not staging.exists():
        return 0
    removed = 0
    for path in sorted(staging.glob("*.json")):
        try:
            raw = read_json(path, None)
        except Exception:  # noqa: BLE001
            raw = None
        if not isinstance(raw, dict):
            continue
        if str(raw.get("status", STATUS_PENDING)) not in PROCESSED_STATUSES:
            continue
        message_id = str(raw.get("message_id", path.stem))
        with contextlib.suppress(OSError):
            path.unlink()
        md_path = staging / f"{message_id}.md"
        if md_path.exists():
            with contextlib.suppress(OSError):
                md_path.unlink()
        removed += 1
    return removed


def pending_count(root: Path | None = None) -> int:
    """Return the number of pending approval packets."""
    return sum(
        1
        for packet in list_pending(root)
        if str(packet.get("status", STATUS_PENDING)) == STATUS_PENDING
    )


def pending_packets(root: Path | None = None) -> list[dict[str, Any]]:
    """Return the list of pending approval packet summaries."""
    return list_pending(root)


def clear_pending(root: Path | None = None) -> int:
    """Remove all packets from the staging directory. Returns pairs removed."""
    staging = staging_dir(root)
    if not staging.exists():
        return 0
    removed = 0
    for path in sorted(staging.glob("*.json")):
        message_id = path.stem
        with contextlib.suppress(OSError):
            path.unlink()
        md_path = staging / f"{message_id}.md"
        if md_path.exists():
            with contextlib.suppress(OSError):
                md_path.unlink()
        removed += 1
    return removed
