"""Human-approval queue for 19-pillar hybrid upgrades.

Creates and manages timestamped JSON + Markdown packet pairs under
``pillars_upgrade_human_approved_messages/`` for upgrades that require human
approval. Packets never contain secrets or personal data.
"""

from __future__ import annotations

import contextlib
import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from src.compliance.secretscan import scan_text
from src.core.io import read_json, write_json_atomic
from src.core.timeutil import iso_now, utc_now
from src.core.yamlutil import load_yaml_mapping

STAGING_DIR_NAME = "pillars_upgrade_human_approved_messages"
DEFAULT_ROOT = Path(__file__).resolve().parents[2]

STATUS_PENDING = "PENDING_HUMAN_APPROVAL"
STATUS_SENT = "SENT"
STATUS_APPROVED = "APPROVED"
STATUS_REJECTED = "REJECTED"
PROCESSED_STATUSES = frozenset({STATUS_SENT, STATUS_APPROVED, STATUS_REJECTED})

PRECHECK_PASSED = "PRECHECK_PASSED"
PRECHECK_FAILED = "PRECHECK_FAILED"
PROPOSED_PILLAR_PACKET_TYPE = "PROPOSED_PILLAR"
LOCKED_PENDING_CAPABILITY = "LOCKED_PENDING_CAPABILITY"
_PROPOSED_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_SELF_APPROVED_STATUSES = frozenset({"APPROVED", "ACTIVE", "AUTO_APPROVED", "ENABLED"})
_FORBIDDEN_INVARIANT_KEYS = frozenset(
    {
        "invariant_changes",
        "invariant_edits",
        "invariant_overrides",
        "invariant_patch",
        "invariants_override",
        "bypass_invariants",
        "disable_invariants",
        "modify_invariants",
        "mutate_invariants",
        "override_invariants",
        "weaken_invariants",
    }
)
_INVARIANT_TARGET_KEYS = frozenset(
    {
        "target_file",
        "target_files",
        "target_path",
        "target_paths",
        "files_changed",
        "touched_files",
        "write_files",
        "mutated_files",
    }
)
_INVARIANT_PATHS = ("config/invariants.yaml", "src/core/invariants.py")


def staging_dir(root: Path | None = None) -> Path:
    """Return the staging directory path for a repository root."""
    return (root or DEFAULT_ROOT) / STAGING_DIR_NAME


def _live_pillar_ids(root: Path | None = None) -> set[str]:
    path = (root or DEFAULT_ROOT) / "config" / "pillars.yaml"
    document = load_yaml_mapping(path)
    items = document.get("pillars", [])
    ids: set[str] = set()
    if isinstance(items, list):
        for item in items:
            if isinstance(item, dict):
                pillar_id = item.get("id")
                if isinstance(pillar_id, str) and pillar_id:
                    ids.add(pillar_id)
    return ids


def _non_empty_text_list(value: Any) -> bool:
    return (
        isinstance(value, list)
        and len(value) > 0
        and all(isinstance(item, str) and item.strip() for item in value)
    )


def _collect_invariant_attempts(value: Any, found: set[str]) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str):
                lowered = key.lower()
                if lowered in _FORBIDDEN_INVARIANT_KEYS and bool(item):
                    found.add(f"invariant_weakening_forbidden:{lowered}")
                if lowered in _INVARIANT_TARGET_KEYS:
                    rendered = json.dumps(item, sort_keys=True, default=str)
                    if any(path in rendered for path in _INVARIANT_PATHS):
                        found.add("invariant_file_mutation_forbidden")
            _collect_invariant_attempts(item, found)
    elif isinstance(value, list):
        for item in value:
            _collect_invariant_attempts(item, found)


def validate_pillar_proposal(
    packet: Any,
    *,
    live_ids: Sequence[str] | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    """Deterministic pre-approval validation for a ``PROPOSED_PILLAR`` packet.

    Never approves, never writes files, and never sends email. Returns only
    observable pre-check telemetry. ``approval_status`` always stays
    ``PENDING_HUMAN_APPROVAL`` so a passing pre-check cannot self-approve.
    """
    reasons: list[str] = []
    if not isinstance(packet, dict):
        return {
            "precheck_status": PRECHECK_FAILED,
            "precheck_reasons": ["packet_must_be_mapping"],
            "approval_status": STATUS_PENDING,
        }
    if packet.get("packet_type") != PROPOSED_PILLAR_PACKET_TYPE:
        reasons.append("packet_type_must_be_PROPOSED_PILLAR")
    proposed_id = packet.get("proposed_id")
    if not isinstance(proposed_id, str) or not _PROPOSED_ID_RE.fullmatch(proposed_id):
        reasons.append("proposed_id_must_be_snake_case")
    else:
        existing = set(live_ids) if live_ids is not None else _live_pillar_ids(root)
        if proposed_id in existing:
            reasons.append(f"proposed_id_collides_with_live_pillar:{proposed_id}")
    status = packet.get("status")
    if status != LOCKED_PENDING_CAPABILITY:
        if isinstance(status, str) and status.upper() in _SELF_APPROVED_STATUSES:
            reasons.append("status_must_not_be_self_approved")
        else:
            reasons.append("status_must_be_LOCKED_PENDING_CAPABILITY")
    if "approval_status" in packet and packet.get("approval_status") != STATUS_PENDING:
        reasons.append("approval_status_must_be_PENDING_HUMAN_APPROVAL")
    guardrails = packet.get("required_guardrails")
    if not isinstance(guardrails, dict):
        reasons.append("required_guardrails_missing")
    else:
        if guardrails.get("hard_invariant_locked") is not True:
            reasons.append("guardrail_hard_invariant_locked_must_be_true")
        if guardrails.get("live_trading_enabled") is not False:
            reasons.append("guardrail_live_trading_enabled_must_be_false")
        if guardrails.get("live_investing_enabled") is not False:
            reasons.append("guardrail_live_investing_enabled_must_be_false")
        if guardrails.get("owner_vault_isolated") is not True:
            reasons.append("guardrail_owner_vault_isolated_must_be_true")
        bootstrap = guardrails.get("bootstrap_spend_usd")
        if (
            isinstance(bootstrap, bool)
            or not isinstance(bootstrap, (int, float))
            or float(bootstrap) != 0.0
        ):
            reasons.append("guardrail_bootstrap_spend_usd_must_be_zero")
    if not _non_empty_text_list(packet.get("unlock_criteria")):
        reasons.append("unlock_criteria_required")
    contract = packet.get("upgrade_contract")
    if not isinstance(contract, dict):
        reasons.append("upgrade_contract_required")
    else:
        schema_version = contract.get("schema_version")
        if (
            isinstance(schema_version, bool)
            or not isinstance(schema_version, int)
            or schema_version != 1
        ):
            reasons.append("upgrade_contract_schema_version_must_be_1")
        if contract.get("upgradeable") is not True:
            reasons.append("upgrade_contract_upgradeable_must_be_true")
        if contract.get("dry_run_default") is not True:
            reasons.append("upgrade_contract_dry_run_default_must_be_true")
    if not _non_empty_text_list(packet.get("tests_required")):
        reasons.append("tests_required_missing")
    invariant_attempts: set[str] = set()
    _collect_invariant_attempts(packet, invariant_attempts)
    reasons.extend(sorted(invariant_attempts))
    try:
        serialized = json.dumps(packet, sort_keys=True, default=str)
    except (TypeError, ValueError):
        serialized = ""
        reasons.append("packet_not_serializable")
    if serialized:
        kinds = sorted({finding.kind for finding in scan_text(serialized)})
        reasons.extend(f"secret_or_pii_detected:{kind}" for kind in kinds)
    return {
        "precheck_status": PRECHECK_FAILED if reasons else PRECHECK_PASSED,
        "precheck_reasons": reasons,
        "approval_status": STATUS_PENDING,
    }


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
