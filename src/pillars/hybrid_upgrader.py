"""Hybrid upgrade engine for the 19-pillar architecture.

Classifies every upgrade request as AUTO_APPLY, HUMAN_APPROVAL_REQUIRED, or
REJECTED against hard invariants and the configured upgrade policy.

* AUTO_APPLY: bounded, reversible tuning inside hard invariants.
* HUMAN_APPROVAL_REQUIRED: queued into ``pillars_upgrade_human_approved_messages/``
  and routed to Gmail when runtime credentials exist.
* REJECTED: attempts to disable secret redaction or hard invariants, or
  requests missing a target version or reason.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from src.core.errors import ConfigError
from src.core.yamlutil import load_yaml_mapping
from src.pillars import approval_queue, gmail_notifier
from src.pillars.base import UpgradeSpec

if TYPE_CHECKING:
    from src.pillars.registry import PillarRegistry

UpgradeClassification = Literal["AUTO_APPLY", "HUMAN_APPROVAL_REQUIRED", "REJECTED"]

AUTO_APPLY: UpgradeClassification = "AUTO_APPLY"
HUMAN_APPROVAL_REQUIRED: UpgradeClassification = "HUMAN_APPROVAL_REQUIRED"
REJECTED: UpgradeClassification = "REJECTED"

DEFAULT_MAX_DELTA_PCT = 0.15
DEFAULT_HUMAN_APPROVAL_PILLARS = (
    "risk_compliance_legal_shield",
    "synergy_risk_compliance_legal_shield",
    "tax_jurisdiction_optimization",
    "capital_treasury_allocation",
    "arbitrage_market_inefficiency",
    "pricing_packaging_monetization",
)
DEFAULT_HUMAN_APPROVAL_FIELDS = (
    "hard_invariant_locked",
    "live_trading_enabled",
    "live_investing_enabled",
    "owner_vault_usd",
    "capital_required_usd",
    "unlock_mode",
)
_FORBIDDEN_FALSE_KEYS = (
    "secret_redaction_required",
    "owner_vault_untouchable",
    "owner_vault_isolation_required",
    "guardian_payout_gating_required",
    "redact_before_write",
)
_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "pillars.yaml"


def staging_dir(root: Path | None = None) -> Path:
    """Return the human-approval staging directory for a repository root."""
    return approval_queue.staging_dir(root)


def _load_default_policy() -> dict[str, Any]:
    try:
        document = load_yaml_mapping(_CONFIG_PATH)
    except Exception:  # noqa: BLE001
        document = {}
    policy = document.get("hybrid_upgrade_policy", {})
    if not isinstance(policy, dict):
        policy = {}
    return policy


def _policy_value(
    pillar_config: dict[str, Any], key: str, fallback: Any
) -> Any:
    if key in pillar_config:
        return pillar_config[key]
    defaults = _load_default_policy()
    return defaults.get(key, fallback)


def _major(version: str) -> str:
    return version.strip().split(".", 1)[0]


def _parse_version(version: str) -> tuple[int, int, int] | None:
    parts = version.strip().split(".")
    if len(parts) != 3:
        return None
    try:
        return (int(parts[0]), int(parts[1]), int(parts[2]))
    except ValueError:
        return None


def _param_diff(
    pillar_config: dict[str, Any], overrides: dict[str, Any]
) -> dict[str, Any]:
    thresholds = pillar_config.get("thresholds", {})
    diff: dict[str, Any] = {}
    for key, value in overrides.items():
        current: Any = None
        if isinstance(thresholds, dict) and key in thresholds:
            current = thresholds[key]
        elif key in pillar_config:
            current = pillar_config[key]
        diff[key] = {"from": current, "to": value}
    return diff


def classify_upgrade(
    pillar_id: str,
    spec: UpgradeSpec,
    pillar_config: dict[str, Any],
) -> tuple[UpgradeClassification, list[str]]:
    """Classify one upgrade request for a pillar.

    Returns ``(classification, reasons)``. Reasons are short, non-sensitive
    human-readable strings.
    """
    overrides = dict(spec.param_overrides)
    if not spec.target_version or not spec.reason.strip():
        return REJECTED, ["target_version and a non-empty reason are required"]

    for key in _FORBIDDEN_FALSE_KEYS:
        if key in overrides and overrides[key] is False:
            return REJECTED, [f"attempt to disable {key} is forbidden"]
    if overrides.get("hard_invariant_locked") is False:
        return REJECTED, ["attempt to disable hard_invariant_locked is forbidden"]
    if overrides.get("live_trading_enabled") is True:
        return REJECTED, ["live_trading_enabled must remain false"]
    if overrides.get("live_investing_enabled") is True:
        return REJECTED, ["live_investing_enabled must remain false"]

    reasons: list[str] = []
    protected_pillars = _policy_value(
        pillar_config,
        "human_approval_required_pillars",
        list(DEFAULT_HUMAN_APPROVAL_PILLARS),
    )
    if pillar_id in protected_pillars:
        reasons.append(f"pillar {pillar_id} requires human approval")
    if bool(pillar_config.get("hard_invariant_locked", False)):
        reasons.append(f"pillar {pillar_id} is hard_invariant_locked")

    protected_fields = _policy_value(
        pillar_config,
        "human_approval_required_fields",
        list(DEFAULT_HUMAN_APPROVAL_FIELDS),
    )
    for field in protected_fields:
        if field in overrides:
            reasons.append(f"protected field {field} cannot change automatically")

    current_version = str(
        pillar_config.get("pillar_version")
        or pillar_config.get("current_version")
        or "1.0.0"
    )
    current_parsed = _parse_version(current_version)
    target_parsed = _parse_version(spec.target_version)
    if target_parsed is None:
        reasons.append(f"target_version {spec.target_version!r} is not valid semver")
    elif current_parsed is not None and _major(spec.target_version) != _major(
        current_version
    ):
        reasons.append(
            f"breaking major version bump {current_version} -> {spec.target_version}"
        )

    max_delta_raw = _policy_value(
        pillar_config, "max_delta_pct", DEFAULT_MAX_DELTA_PCT
    )
    max_delta = (
        float(max_delta_raw)
        if isinstance(max_delta_raw, (int, float))
        else DEFAULT_MAX_DELTA_PCT
    )
    thresholds = pillar_config.get("thresholds", {})
    for key, value in overrides.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        baseline: Any = None
        if isinstance(thresholds, dict) and key in thresholds:
            baseline = thresholds[key]
        elif key in pillar_config:
            baseline = pillar_config[key]
        if isinstance(baseline, bool) or not isinstance(baseline, (int, float)):
            continue
        if baseline == 0:
            if value != 0:
                reasons.append(f"parameter {key} moves away from zero baseline")
            continue
        delta_pct = abs(float(value) - float(baseline)) / abs(float(baseline))
        if delta_pct > max_delta:
            reasons.append(
                f"parameter {key} delta {delta_pct:.3f} exceeds max_delta_pct {max_delta:.3f}"
            )

    if reasons:
        return HUMAN_APPROVAL_REQUIRED, reasons
    return AUTO_APPLY, []


def process_upgrade(
    registry: PillarRegistry,
    pillar_id: str,
    spec: UpgradeSpec,
    dry_run: bool = False,
    *,
    root: Path | None = None,
) -> dict[str, Any]:
    """Process one pillar upgrade through classification and routing."""
    pillars = registry.pillars_by_id()
    if pillar_id not in pillars:
        raise ConfigError(f"unknown pillar id: {pillar_id!r}")
    pillar_config = pillars[pillar_id]
    classification, reasons = classify_upgrade(pillar_id, spec, pillar_config)
    current_version = str(pillar_config.get("pillar_version", "1.0.0"))

    if classification == REJECTED:
        return {
            "pillar_id": pillar_id,
            "target_version": spec.target_version,
            "classification": classification,
            "reasons": reasons,
            "applied": False,
            "queued": False,
            "dry_run": dry_run,
            "dispatch_mode": "rejected",
        }

    if classification == AUTO_APPLY:
        applied = False
        audit: dict[str, Any] = {
            "pillar_id": pillar_id,
            "current_version": current_version,
            "target_version": spec.target_version,
            "reason": spec.reason,
            "param_overrides": list(spec.param_overrides.keys()),
        }
        if not dry_run:
            registry.apply_surgical_upgrade(pillar_id, spec, persist=True)
            applied = True
        return {
            "pillar_id": pillar_id,
            "target_version": spec.target_version,
            "classification": classification,
            "reasons": reasons,
            "applied": applied,
            "queued": False,
            "dry_run": dry_run,
            "dispatch_mode": "auto_apply" if applied else "dry_run_auto",
            "audit": audit,
        }

    param_diff = _param_diff(pillar_config, dict(spec.param_overrides))
    risk_summary = (
        "High-impact or protected upgrade. No automatic changes were applied: "
        + "; ".join(reasons)
    )
    recommended_action = (
        "Review the packet, approve or reject it manually, then apply the "
        "change through a human-reviewed commit."
    )
    packet_info = approval_queue.write_packet(
        pillar_id=pillar_id,
        current_version=current_version,
        target_version=spec.target_version,
        classification=classification,
        reasons=reasons,
        param_diff=param_diff,
        risk_summary=risk_summary,
        recommended_action=recommended_action,
        root=root,
    )
    message_id = str(packet_info["message_id"])
    body = (
        f"Classification: {classification}\n"
        f"Pillar: {pillar_id}\n"
        f"Version: {current_version} -> {spec.target_version}\n"
        f"Reasons: {'; '.join(reasons)}\n"
        f"Message ID: {message_id}\n"
    )
    email_result = gmail_notifier.dispatch(
        to_address=os.environ.get("OWNER_GMAIL_ADDRESS"),
        subject=f"Pillar upgrade approval: {pillar_id} {spec.target_version}",
        body=body,
        dry_run=dry_run,
        message_id=message_id,
        root=root,
    )
    return {
        "pillar_id": pillar_id,
        "target_version": spec.target_version,
        "classification": classification,
        "reasons": reasons,
        "applied": False,
        "queued": True,
        "dry_run": dry_run,
        "message_id": message_id,
        "packet_path": str(packet_info["json_path"]),
        "markdown_path": str(packet_info["md_path"]),
        "dispatch_mode": email_result.get("mode", "none"),
        "dispatch": email_result,
    }


def list_pending(root: Path | None = None) -> list[dict[str, Any]]:
    """Return all approval packets from the staging directory."""
    return approval_queue.list_pending(root)
