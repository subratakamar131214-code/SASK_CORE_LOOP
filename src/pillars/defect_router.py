"""Self-updating surgical defect router for the 19-pillar system.

Three deterministic lanes:
* AUTO_SURGICAL_REPAIR: repair internal software defects and push non-locked
  pillars toward their bounded frontier, then persist verified lessons.
* HUMAN_APPROVAL_QUEUE: route invariant, vault, live-execution, and secret
  boundary findings to the approval queue and Gmail notifier.
* QUARANTINED: hold external or unrepairable failures with bounded backoff.
"""

from __future__ import annotations

import contextlib
import os
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any, cast

from src.core.io import read_json, write_json_atomic
from src.core.timeutil import add_hours, iso_now
from src.core.types import JsonValue
from src.pillars.approval_queue import staging_dir, write_packet
from src.pillars.base import PillarContext, UpgradeSpec
from src.pillars.gmail_notifier import dispatch as gmail_dispatch
from src.pillars.hybrid_upgrader import (
    AUTO_APPLY,
    HUMAN_APPROVAL_REQUIRED,
    process_upgrade,
)
from src.pillars.registry import PillarRegistry
from src.pillars.system_insider import (
    DefectSignal,
    SystemInsider,
    deduplicate_solve_items,
    detect_duplicate_solve_items,
    normalize_messages,
    scan_approval_queue,
    scan_headers_and_messages,
    scan_pillar_integrity,
)

LESSONS_REL_PATH = Path("state") / "surgical_lessons.json"
QUARANTINE_REL_PATH = Path("state") / "defect_quarantine.json"
MAX_BACKOFF_SECONDS = 300
_INVARIANT_KEYWORDS = (
    "invariant",
    "live_trading",
    "live_investing",
    "owner_vault",
    "secret",
    "redaction",
    "guardian",
    "payout",
)


def _is_invariant_signal(signal: DefectSignal) -> bool:
    if signal.severity == "invariant" or signal.category == "invariant_boundary":
        return True
    lowered = signal.summary.lower()
    return any(keyword in lowered for keyword in _INVARIANT_KEYWORDS)


def _evaluation_context(registry: PillarRegistry) -> PillarContext:
    metadata: dict[str, Any] = {}
    for pillar in registry.pillars_by_id().values():
        thresholds = pillar.get("thresholds", {})
        if isinstance(thresholds, dict):
            metadata.update(cast(dict[str, Any], thresholds))
    metadata.update(
        {
            "secret_redaction_required": True,
            "license_allowlist_required": True,
            "platform_tos_compliance_required": True,
            "owner_vault_isolation_required": True,
            "live_trading_enabled_must_be_false": True,
            "live_investing_enabled_must_be_false": True,
            "guardian_payout_gating_required": True,
            "live_trading_enabled": False,
            "live_investing_enabled": False,
        }
    )
    return PillarContext(
        opportunity={},
        channel=None,
        settled_treasury_usd=0.0,
        owner_vault_usd=0.0,
        dry_run=True,
        telemetry_snapshot={},
        metadata=metadata,
    )


def _load_lessons(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    try:
        raw = read_json(path, None)
    except Exception:  # noqa: BLE001
        return {}
    if not isinstance(raw, dict):
        return {}
    lessons: dict[str, dict[str, Any]] = {}
    for key, value in cast(dict[Any, Any], raw).items():
        if isinstance(key, str) and isinstance(value, dict):
            lessons[key] = cast(dict[str, Any], value)
    return lessons


def _save_lessons(path: Path, lessons: dict[str, dict[str, Any]]) -> None:
    write_json_atomic(path, cast(JsonValue, lessons))


def _record_lesson(
    lessons: dict[str, dict[str, Any]],
    fingerprint: str,
    strategy: str,
    pillar_id: str,
    param_delta: dict[str, Any],
    verification_status: str = "VERIFIED",
) -> None:
    lessons[fingerprint] = {
        "defect_fingerprint": fingerprint,
        "repair_strategy": strategy,
        "pillar_id": pillar_id,
        "param_delta": dict(param_delta),
        "verification_status": verification_status,
        "recorded_at_utc": iso_now(),
    }


def _quarantine_record(signal: DefectSignal, attempts: int = 1) -> dict[str, Any]:
    bounded_attempts = max(1, min(attempts, 6))
    backoff = min(MAX_BACKOFF_SECONDS, 5 * (2 ** bounded_attempts))
    return {
        "defect_id": signal.defect_id,
        "category": signal.category,
        "severity": signal.severity,
        "pillar_id": signal.pillar_id,
        "summary": signal.summary,
        "evidence": signal.evidence,
        "auto_repairable": signal.auto_repairable,
        "attempts": bounded_attempts,
        "backoff_seconds": backoff,
        "next_retry_at_utc": add_hours(iso_now(), backoff / 3600.0),
    }


def _next_minor(version: str) -> str:
    parts = version.strip().split(".")
    if len(parts) == 3:
        try:
            major, minor = int(parts[0]), int(parts[1])
        except ValueError:
            return "1.1.0"
        return f"{major}.{minor + 1}.0"
    return "1.1.0"


def _frontier_spec(
    pillar_id: str, pillar_config: dict[str, Any]
) -> tuple[UpgradeSpec | None, dict[str, Any]]:
    thresholds = pillar_config.get("thresholds", {})
    if isinstance(thresholds, dict):
        for key in sorted(cast(dict[str, Any], thresholds)):
            value = thresholds[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            numeric = float(value)
            candidate: float | None = None
            if key.endswith("_max") and numeric > 0.0:
                candidate = round(numeric * 0.95, 6)
            elif key.endswith("_min") and 0.0 <= numeric < 1.0:
                candidate = round(min(1.0, numeric * 1.05), 6)
            if candidate is None or candidate == numeric:
                continue
            spec = UpgradeSpec(
                target_version=_next_minor(
                    str(pillar_config.get("pillar_version", "1.0.0"))
                ),
                param_overrides={key: candidate},
                reason=f"bounded frontier push for {pillar_id}",
                requires_verification=True,
            )
            return spec, {key: {"from": numeric, "to": candidate}}
    weight_raw = pillar_config.get("weight")
    if isinstance(weight_raw, (int, float)) and not isinstance(weight_raw, bool):
        weight = float(weight_raw)
        if weight > 0.0:
            candidate_weight = round(weight * 1.05, 6)
            if candidate_weight == weight:
                candidate_weight = round(weight * 0.95, 6)
            spec = UpgradeSpec(
                target_version=_next_minor(
                    str(pillar_config.get("pillar_version", "1.0.0"))
                ),
                param_overrides={"weight": candidate_weight},
                reason=f"bounded frontier push for {pillar_id}",
                requires_verification=True,
            )
            return spec, {"weight": {"from": weight, "to": candidate_weight}}
    return None, {}


class DefectRouter:
    """Closed-loop repair router wired into the hybrid approval queue."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or Path(__file__).resolve().parents[2]
        self.lessons_path = self.root / LESSONS_REL_PATH
        self.quarantine_path = self.root / QUARANTINE_REL_PATH

    def route_human(self, signal: DefectSignal, dry_run: bool) -> dict[str, Any]:
        reasons = [signal.summary]
        if signal.evidence:
            reasons.append(signal.evidence)
        packet = write_packet(
            pillar_id=signal.pillar_id or "system",
            current_version="1.0.0",
            target_version="1.1.0",
            classification=HUMAN_APPROVAL_REQUIRED,
            reasons=reasons,
            param_diff={},
            risk_summary=(
                "Invariant or external boundary defect. No automatic repair was "
                "applied. " + signal.summary
            ),
            recommended_action=(
                "Review this defect and approve or reject any change manually."
            ),
            root=self.root,
        )
        message_id = str(packet["message_id"])
        body = (
            f"Classification: {HUMAN_APPROVAL_REQUIRED}\n"
            f"Defect ID: {signal.defect_id}\n"
            f"Pillar: {signal.pillar_id or 'system'}\n"
            f"Summary: {signal.summary}\n"
            f"Message ID: {message_id}\n"
        )
        dispatch = gmail_dispatch(
            to_address=os.environ.get("OWNER_GMAIL_ADDRESS"),
            subject=f"Pillar defect approval: {signal.pillar_id or 'system'}",
            body=body,
            dry_run=dry_run,
            message_id=message_id,
            root=self.root,
        )
        return {
            "defect_id": signal.defect_id,
            "message_id": message_id,
            "packet_path": str(packet["json_path"]),
            "mode": str(dispatch.get("mode", "none")),
            "pillar_id": signal.pillar_id,
            "summary": signal.summary,
        }

    def _repair_queue_signal(self, signal: DefectSignal) -> bool:
        staging = staging_dir(self.root)
        match = re.search(r"file=([^;]+)", signal.evidence)
        if match is None:
            return False
        path = staging / match.group(1).strip()
        stem = path.stem
        summary = signal.summary
        if "malformed" in summary:
            with contextlib.suppress(OSError):
                path.unlink()
            md_path = staging / f"{stem}.md"
            with contextlib.suppress(OSError):
                md_path.unlink()
            return True
        if "orphaned Markdown" in summary:
            with contextlib.suppress(OSError):
                path.unlink()
            return True
        try:
            raw = read_json(path, None)
        except Exception:  # noqa: BLE001
            return False
        if not isinstance(raw, dict):
            return False
        packet = cast(dict[str, Any], raw)
        if "missing its Markdown" in summary:
            self._write_markdown(staging / f"{stem}.md", packet)
            return True
        if "missing required fields" in summary:
            defaults: dict[str, Any] = {
                "message_id": stem,
                "pillar_id": str(packet.get("pillar_id", "system")),
                "current_version": str(packet.get("current_version", "1.0.0")),
                "target_version": str(packet.get("target_version", "1.1.0")),
                "classification": str(
                    packet.get("classification", HUMAN_APPROVAL_REQUIRED)
                ),
                "reasons": list(packet.get("reasons", []))
                if isinstance(packet.get("reasons"), list)
                else [],
                "param_diff": dict(packet.get("param_diff", {}))
                if isinstance(packet.get("param_diff"), dict)
                else {},
                "risk_summary": str(packet.get("risk_summary", "")),
                "recommended_action": str(packet.get("recommended_action", "")),
                "status": "PENDING_HUMAN_APPROVAL",
                "created_at_utc": iso_now(),
            }
            for key, value in defaults.items():
                if key not in packet:
                    packet[key] = value
            write_json_atomic(path, cast(JsonValue, packet))
            md_path = staging / f"{stem}.md"
            if not md_path.exists():
                self._write_markdown(md_path, packet)
            return True
        return False

    @staticmethod
    def _write_markdown(md_path: Path, packet: dict[str, Any]) -> None:
        lines = [
            f"# Pillar upgrade approval: {packet.get('pillar_id', 'system')}",
            "",
            f"- message_id: {packet.get('message_id', '')}",
            f"- status: {packet.get('status', '')}",
            f"- classification: {packet.get('classification', '')}",
            f"- target_version: {packet.get('target_version', '')}",
            "",
            "## Reasons",
            "",
        ]
        reasons = packet.get("reasons", [])
        if isinstance(reasons, list) and reasons:
            lines.extend(f"- {reason}" for reason in reasons)
        else:
            lines.append("- (none)")
        lines.append("")
        md_path.write_text("\n".join(lines), encoding="utf-8")

    def push_pillar_frontiers(
        self,
        registry: PillarRegistry,
        dry_run: bool,
    ) -> tuple[list[dict[str, Any]], int, dict[str, dict[str, Any]]]:
        entries: list[dict[str, Any]] = []
        human_count = 0
        by_pillar: dict[str, dict[str, Any]] = {}
        for pillar_id, cfg in sorted(registry.pillars_by_id().items()):
            if cfg.get("hard_invariant_locked") is True:
                entry: dict[str, Any] = {
                    "pillar_id": pillar_id,
                    "action": "skipped_hard_invariant_locked",
                    "classification": "PROTECTED_HARD_INVARIANT_LOCKED",
                    "param_delta": {},
                    "verification_status": "NOT_APPLIED",
                }
                entries.append(entry)
                by_pillar[pillar_id] = entry
                continue
            spec, param_delta = _frontier_spec(pillar_id, cfg)
            if spec is None:
                entry = {
                    "pillar_id": pillar_id,
                    "action": "skipped_no_bounded_parameter",
                    "classification": "NO_CHANGE",
                    "param_delta": {},
                    "verification_status": "NOT_APPLIED",
                }
                entries.append(entry)
                by_pillar[pillar_id] = entry
                continue
            result = process_upgrade(
                registry, pillar_id, spec, dry_run=dry_run, root=self.root
            )
            classification = str(result["classification"])
            if classification == AUTO_APPLY:
                verification = "DRY_RUN_VERIFIED" if dry_run else "VERIFIED"
                action = "dry_run_auto" if dry_run else "applied"
                entry = {
                    "pillar_id": pillar_id,
                    "action": action,
                    "classification": classification,
                    "param_delta": param_delta,
                    "verification_status": verification,
                }
            elif classification == HUMAN_APPROVAL_REQUIRED:
                human_count += 1
                entry = {
                    "pillar_id": pillar_id,
                    "action": "queued_human",
                    "classification": classification,
                    "param_delta": param_delta,
                    "verification_status": "PENDING_HUMAN_APPROVAL",
                    "message_id": result.get("message_id"),
                }
            else:
                entry = {
                    "pillar_id": pillar_id,
                    "action": "rejected",
                    "classification": classification,
                    "param_delta": param_delta,
                    "verification_status": "REJECTED",
                }
            entries.append(entry)
            by_pillar[pillar_id] = entry
        return entries, human_count, by_pillar

    def run_closed_loop(
        self,
        registry: PillarRegistry,
        messages: Sequence[Any],
        items: Sequence[Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        insider = SystemInsider()
        lessons = _load_lessons(self.lessons_path)
        messages_list = list(messages)
        items_list = list(items)
        staging = staging_dir(self.root)

        initial_signals: list[DefectSignal] = []
        initial_signals.extend(insider.scan_headers_and_messages(messages_list))
        kept_items, dup_signals = deduplicate_solve_items(items_list)
        initial_signals.extend(dup_signals)
        initial_signals.extend(insider.scan_pillar_integrity(registry))
        initial_signals.extend(insider.scan_approval_queue(staging))
        initial_signals = insider.deduplicate(initial_signals)

        resolved = 0
        human_tasks = 0
        quarantined = 0
        open_auto = 0
        human_records: list[dict[str, Any]] = []
        quarantine_records: list[dict[str, Any]] = []
        repaired_messages: list[dict[str, Any]] | None = None

        for signal in initial_signals:
            if _is_invariant_signal(signal):
                human_records.append(self.route_human(signal, dry_run))
                human_tasks += 1
                continue
            if not signal.auto_repairable:
                quarantine_records.append(_quarantine_record(signal))
                quarantined += 1
                continue
            if signal.category in ("bad_header", "malformed_message", "schema_drift"):
                if repaired_messages is None:
                    repaired_messages = normalize_messages(messages_list)
                remaining = scan_headers_and_messages(repaired_messages)
                if any(item.defect_id == signal.defect_id for item in remaining):
                    quarantine_records.append(_quarantine_record(signal))
                    quarantined += 1
                    open_auto += 1
                else:
                    resolved += 1
                    _record_lesson(
                        lessons,
                        signal.defect_id,
                        "normalize_message_headers_payload",
                        signal.pillar_id,
                        {},
                    )
                continue
            if signal.category == "duplicate_solve_item":
                remaining = detect_duplicate_solve_items(kept_items)
                if any(item.defect_id == signal.defect_id for item in remaining):
                    quarantine_records.append(_quarantine_record(signal))
                    quarantined += 1
                    open_auto += 1
                else:
                    resolved += 1
                    _record_lesson(
                        lessons,
                        signal.defect_id,
                        "deduplicate_solve_items",
                        "",
                        {"removed_duplicates": signal.occurrences},
                    )
                continue
            if signal.category == "pillar_contract":
                if "weights are not normalized" in signal.summary:
                    registry.normalize_weights()
                    remaining = scan_pillar_integrity(registry)
                    if any(item.defect_id == signal.defect_id for item in remaining):
                        quarantine_records.append(_quarantine_record(signal))
                        quarantined += 1
                        open_auto += 1
                    else:
                        resolved += 1
                        _record_lesson(
                            lessons,
                            signal.defect_id,
                            "normalize_pillar_weights",
                            "",
                            {},
                        )
                else:
                    quarantine_records.append(_quarantine_record(signal))
                    quarantined += 1
                    open_auto += 1
                continue
            if signal.category == "queue_hygiene":
                repaired = self._repair_queue_signal(signal)
                remaining = scan_approval_queue(staging)
                if not repaired or any(
                    item.defect_id == signal.defect_id for item in remaining
                ):
                    quarantine_records.append(_quarantine_record(signal))
                    quarantined += 1
                    open_auto += 1
                else:
                    resolved += 1
                    _record_lesson(
                        lessons,
                        signal.defect_id,
                        "repair_approval_queue",
                        signal.pillar_id,
                        {},
                    )
                continue
            quarantine_records.append(_quarantine_record(signal))
            quarantined += 1
            open_auto += 1

        results = registry.evaluate_all(_evaluation_context(registry))
        limit_signals = insider.scan_all_19_pillar_limits(registry, results)
        frontier_entries, frontier_human, frontier_by_pillar = (
            self.push_pillar_frontiers(registry, dry_run)
        )
        human_tasks += frontier_human
        for signal in limit_signals:
            entry = frontier_by_pillar.get(signal.pillar_id)
            action = str(entry.get("action", "")) if entry is not None else ""
            if entry is not None and action in (
                "applied",
                "dry_run_auto",
                "queued_human",
            ):
                resolved += 1
                if action != "queued_human":
                    _record_lesson(
                        lessons,
                        signal.defect_id,
                        "bounded_frontier_upgrade",
                        signal.pillar_id,
                        cast(dict[str, Any], entry.get("param_delta", {})),
                        str(entry.get("verification_status", "VERIFIED")),
                    )
            else:
                quarantine_records.append(_quarantine_record(signal))
                quarantined += 1
                open_auto += 1

        if lessons:
            _save_lessons(self.lessons_path, lessons)
        if quarantine_records:
            write_json_atomic(
                self.quarantine_path,
                cast(JsonValue, {"quarantined": quarantine_records}),
            )

        return {
            "open_defects_count": open_auto,
            "resolved_defects_count": resolved,
            "human_tasks_count": human_tasks,
            "quarantined_count": quarantined,
            "lessons_learned_count": len(lessons),
            "pillar_frontier_upgrades": frontier_entries,
            "duplicate_items_removed": max(0, len(items_list) - len(kept_items)),
            "repaired_messages_count": (
                len(repaired_messages) if repaired_messages is not None else 0
            ),
            "human_tasks": human_records,
            "quarantined": quarantine_records,
        }


def run_closed_loop(
    registry: PillarRegistry,
    messages: Sequence[Any],
    items: Sequence[Any],
    dry_run: bool = False,
    *,
    root: Path | None = None,
) -> dict[str, Any]:
    """Run the full insider + surgical router closed loop."""
    return DefectRouter(root).run_closed_loop(
        registry, messages, items, dry_run=dry_run
    )


def default_lessons_path(root: Path | None = None) -> Path:
    return (root or Path(__file__).resolve().parents[2]) / LESSONS_REL_PATH
