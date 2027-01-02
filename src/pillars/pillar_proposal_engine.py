"""Proposal-only pillar expansion engine.

Drafts capability-locked ``PROPOSED_PILLAR`` packets from discovery signals or
explicit candidate specs. This module never edits ``config/pillars.yaml``,
never creates modules under ``src/pillars/``, and never auto-approves a
proposal. Drafted packets stay locked until a human approves an unlock.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from src.core.io import write_json_atomic
from src.core.timeutil import iso_now, utc_now
from src.core.yamlutil import load_yaml_mapping
from src.pillars import approval_queue

DEFAULT_ROOT = Path(__file__).resolve().parents[2]
PACKET_TYPE = "PROPOSED_PILLAR"
STATUS_LOCKED = "LOCKED_PENDING_CAPABILITY"
APPROVAL_PENDING = "PENDING_HUMAN_APPROVAL"
UPGRADE_CONTRACT_VERSION = 1

DEFAULT_UNLOCK_CRITERIA: tuple[str, ...] = (
    "required_capability_available == true",
    "human_approval_flag == APPROVED",
    "pytest_pass_threshold >= 1.0",
)
DEFAULT_TESTS_REQUIRED: tuple[str, ...] = (
    "test_proposal_defaults_locked_pending_capability",
    "test_proposal_inherits_hard_guardrails",
    "test_validate_pillar_proposal_guardrails",
    "test_check_pillar_ids_remains_19",
)
REQUIRED_GUARDRAILS: dict[str, Any] = {
    "hard_invariant_locked": True,
    "live_trading_enabled": False,
    "live_investing_enabled": False,
    "owner_vault_isolated": True,
    "bootstrap_spend_usd": 0.0,
}
UPGRADE_CONTRACT: dict[str, Any] = {
    "schema_version": UPGRADE_CONTRACT_VERSION,
    "upgradeable": True,
    "dry_run_default": True,
}
_SNAKE_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_NON_SNAKE_RE = re.compile(r"[^a-z0-9]+")
_MAX_SIGNAL_TEXT = 200


def live_pillar_ids(root: Path | None = None) -> list[str]:
    """Return the ordered live pillar IDs from ``config/pillars.yaml``."""
    path = (root or DEFAULT_ROOT) / "config" / "pillars.yaml"
    document = load_yaml_mapping(path)
    items = document.get("pillars", [])
    ids: list[str] = []
    if isinstance(items, list):
        for item in items:
            if isinstance(item, dict):
                pillar_id = item.get("id")
                if isinstance(pillar_id, str) and pillar_id:
                    ids.append(pillar_id)
    return ids


def to_snake_case(value: str) -> str:
    """Normalize a candidate identifier to strict snake_case."""
    normalized = _NON_SNAKE_RE.sub("_", value.strip().lower()).strip("_")
    normalized = re.sub(r"_+", "_", normalized)
    if normalized and normalized[0].isdigit():
        normalized = f"pillar_{normalized}"
    return normalized


def _normalize_signal(signal: Any) -> dict[str, Any]:
    allowed = ("source", "source_module", "category", "pillar_id", "capability", "summary")
    if isinstance(signal, Mapping):
        mapping: Mapping[str, Any] = signal
        normalized: dict[str, Any] = {}
        for key in allowed:
            raw = mapping.get(key)
            if isinstance(raw, (str, int, float, bool)) and raw not in ("", None):
                text = str(raw)
                normalized[key] = text[:_MAX_SIGNAL_TEXT]
        return normalized
    text = str(signal).strip()
    return {"summary": text[:_MAX_SIGNAL_TEXT]} if text else {}


def _normalize_text_list(
    values: Sequence[str] | None, default: tuple[str, ...]
) -> list[str]:
    source = values if values is not None else default
    return [str(item).strip() for item in source if str(item).strip()]


def draft_pillar_proposal(
    *,
    proposed_id: str,
    display_name: str | None = None,
    rationale: str = "",
    signals: Sequence[Any] | None = None,
    unlock_criteria: Sequence[str] | None = None,
    tests_required: Sequence[str] | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    """Draft a capability-locked ``PROPOSED_PILLAR`` packet in memory.

    Raises ``ValueError`` when ``proposed_id`` is not valid snake_case or
    collides with any live pillar ID in ``config/pillars.yaml``.
    """
    normalized_id = to_snake_case(proposed_id)
    if not _SNAKE_RE.fullmatch(normalized_id):
        raise ValueError(f"proposed_id must be snake_case: {proposed_id!r}")
    existing = set(live_pillar_ids(root))
    if normalized_id in existing:
        raise ValueError(f"proposed_id collides with live pillar: {normalized_id}")
    resolved_name = (display_name or normalized_id.replace("_", " ").title()).strip()
    signal_rows = [_normalize_signal(item) for item in (signals or [])]
    return {
        "packet_type": PACKET_TYPE,
        "proposed_id": normalized_id,
        "display_name": resolved_name,
        "rationale": str(rationale).strip(),
        "status": STATUS_LOCKED,
        "approval_status": APPROVAL_PENDING,
        "unlock_criteria": _normalize_text_list(unlock_criteria, DEFAULT_UNLOCK_CRITERIA),
        "required_guardrails": dict(REQUIRED_GUARDRAILS),
        "upgrade_contract": dict(UPGRADE_CONTRACT),
        "tests_required": _normalize_text_list(tests_required, DEFAULT_TESTS_REQUIRED),
        "source_signals": signal_rows,
        "created_at_utc": iso_now(),
    }


def _render_markdown(packet: Mapping[str, Any]) -> str:
    lines: list[str] = [
        f"# Proposed pillar: {packet.get('proposed_id', '')}",
        "",
        f"- packet_type: {packet.get('packet_type', '')}",
        f"- status: {packet.get('status', '')}",
        f"- approval_status: {packet.get('approval_status', '')}",
        f"- created_at_utc: {packet.get('created_at_utc', '')}",
        "",
        "## Unlock criteria",
        "",
    ]
    criteria = packet.get("unlock_criteria", [])
    if isinstance(criteria, list) and criteria:
        lines.extend(f"- {item}" for item in criteria)
    else:
        lines.append("- (none)")
    lines.extend(["", "## Required guardrails", ""])
    guardrails = packet.get("required_guardrails", {})
    if isinstance(guardrails, Mapping) and guardrails:
        for key in sorted(guardrails):
            lines.append(f"- {key}: {guardrails[key]!r}")
    else:
        lines.append("- (none)")
    lines.extend(["", "## Tests required", ""])
    tests = packet.get("tests_required", [])
    if isinstance(tests, list) and tests:
        lines.extend(f"- {item}" for item in tests)
    else:
        lines.append("- (none)")
    lines.append("")
    return "\n".join(lines)


def stage_pillar_proposal(
    packet: dict[str, Any], *, root: Path | None = None
) -> dict[str, Any]:
    """Write a validated proposal artifact into the staging directory.

    Only JSON and Markdown files are written. The live registry and pillar
    source modules are never touched. Raises ``ValueError`` when pre-check
    validation fails.
    """
    precheck = approval_queue.validate_pillar_proposal(packet, root=root)
    if precheck["precheck_status"] != approval_queue.PRECHECK_PASSED:
        reasons = "; ".join(str(item) for item in precheck["precheck_reasons"])
        raise ValueError(f"proposal failed pre-check: {reasons}")
    proposed_id = str(packet["proposed_id"])
    staging = approval_queue.staging_dir(root)
    staging.mkdir(parents=True, exist_ok=True)
    stamp = utc_now().strftime("%Y%m%dT%H%M%SZ")
    base_id = f"{stamp}_PROPOSED_PILLAR_{proposed_id}"
    message_id = base_id
    counter = 2
    while (
        (staging / f"{message_id}.json").exists()
        or (staging / f"{message_id}.md").exists()
    ):
        message_id = f"{base_id}_{counter}"
        counter += 1
    staged: dict[str, Any] = dict(packet)
    staged["message_id"] = message_id
    staged["pillar_id"] = proposed_id
    staged["current_version"] = "0.0.0"
    staged["target_version"] = "0.1.0"
    staged["classification"] = "HUMAN_APPROVAL_REQUIRED"
    staged["reasons"] = [str(packet.get("rationale", "")) or "proposed pillar capability"]
    staged["param_diff"] = {}
    staged["risk_summary"] = "proposal-only; live 19-pillar registry unchanged"
    staged["recommended_action"] = "human review required before unlock"
    staged["precheck_status"] = precheck["precheck_status"]
    json_path = staging / f"{message_id}.json"
    md_path = staging / f"{message_id}.md"
    write_json_atomic(json_path, staged)
    md_path.write_text(_render_markdown(staged), encoding="utf-8")
    return {
        "message_id": message_id,
        "json_path": json_path,
        "md_path": md_path,
        "packet": staged,
    }
