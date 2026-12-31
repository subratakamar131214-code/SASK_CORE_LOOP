"""Real-time system insider for 19-pillar defect inspection.

Deterministic, zero-secret inspection of messages, solve items, pillar
integrity, approval queue hygiene, and per-pillar boundary saturation. Every
finding is a frozen ``DefectSignal`` with a SHA-256 fingerprint so repeats
collapse into accurate occurrence counts.
"""

from __future__ import annotations

import contextlib
import json
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

from src.core.io import read_json, sha256_hex
from src.core.timeutil import hours_since, iso_now

if TYPE_CHECKING:
    from src.pillars.base import PillarResult
    from src.pillars.registry import PillarRegistry

DefectCategory = Literal[
    "bad_header",
    "malformed_message",
    "duplicate_solve_item",
    "schema_drift",
    "pillar_contract",
    "queue_hygiene",
    "runtime_exception",
    "verification_failure",
    "boundary_saturation",
    "invariant_boundary",
]
DefectSeverity = Literal["low", "medium", "high", "invariant"]

ALLOWED_ROLES = frozenset({"system", "user", "assistant", "tool"})
REQUIRED_HARD_LOCKED = frozenset(
    {
        "risk_compliance_legal_shield",
        "synergy_risk_compliance_legal_shield",
        "tax_jurisdiction_optimization",
        "capital_treasury_allocation",
        "arbitrage_market_inefficiency",
    }
)
REQUIRED_PACKET_FIELDS = (
    "message_id",
    "pillar_id",
    "current_version",
    "target_version",
    "classification",
    "reasons",
    "param_diff",
    "risk_summary",
    "recommended_action",
    "status",
    "created_at_utc",
)
_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")
_STALE_PENDING_HOURS = 14.0 * 24.0
_SEVERITY_RANK = {"invariant": 0, "high": 1, "medium": 2, "low": 3}


@dataclass(frozen=True)
class DefectSignal:
    """Immutable, non-sensitive defect record."""

    defect_id: str
    category: DefectCategory
    severity: DefectSeverity
    source_module: str
    pillar_id: str
    summary: str
    occurrences: int
    auto_repairable: bool
    detected_at_utc: str
    evidence: str

    @classmethod
    def build(
        cls,
        *,
        category: DefectCategory,
        severity: DefectSeverity,
        source_module: str, pillar_id: str = "",
        summary: str,
        occurrences: int = 1,
        auto_repairable: bool = True,
        evidence: str = "",
        signature: str | None = None,
    ) -> DefectSignal:
        normalized = " ".join((signature or summary).strip().lower().split())
        fingerprint = sha256_hex(f"{category}::{source_module}::{normalized}")
        return cls(
            defect_id=fingerprint,
            category=category,
            severity=severity,
            source_module=source_module,
            pillar_id=pillar_id,
            summary=summary,
            occurrences=max(1, int(occurrences)),
            auto_repairable=auto_repairable,
            detected_at_utc=iso_now(),
            evidence=evidence,
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "defect_id": self.defect_id,
            "category": self.category,
            "severity": self.severity,
            "source_module": self.source_module,
            "pillar_id": self.pillar_id,
            "summary": self.summary,
            "occurrences": self.occurrences,
            "auto_repairable": self.auto_repairable,
            "detected_at_utc": self.detected_at_utc,
            "evidence": self.evidence,
        }


# ---------------------------------------------------------------------------
# Message / header inspection
# ---------------------------------------------------------------------------


def _message_content(message: dict[str, Any]) -> Any:
    for key in ("content", "body", "payload"):
        if key in message:
            return message[key]
    return None


def scan_headers_and_messages(messages: Sequence[Any]) -> list[DefectSignal]:
    """Find bad headers, malformed messages, and schema drift signals."""
    signals: list[DefectSignal] = []
    for index, raw in enumerate(messages):
        if not isinstance(raw, dict):
            signals.append(
                DefectSignal.build(
                    category="malformed_message",
                    severity="high",
                    source_module="messages",
                    summary="message is not a mapping",
                    signature="message_not_mapping",
                    evidence=f"index={index}",
                )
            )
            continue
        message = cast(dict[str, Any], raw)
        headers = message.get("headers")
        if "headers" in message and not isinstance(headers, dict):
            signals.append(
                DefectSignal.build(
                    category="bad_header",
                    severity="low",
                    source_module="messages",
                    summary="headers field is not a mapping",
                    signature="headers_not_mapping",
                    evidence=f"index={index}",
                )
            )
        elif isinstance(headers, dict):
            bad_key = any(
                not isinstance(key, str) or not key.strip() for key in headers
            )
            bad_value = any(
                not isinstance(value, (str, int, float, bool))
                for value in headers.values()
            )
            if bad_key or bad_value:
                signals.append(
                    DefectSignal.build(
                        category="bad_header",
                        severity="low",
                        source_module="messages",
                        summary="header keys or values have invalid types",
                        signature="header_type_mismatch",
                        evidence=f"index={index}",
                    )
                )
        role = message.get("role")
        if role is not None and (not isinstance(role, str) or role not in ALLOWED_ROLES):
            signals.append(
                DefectSignal.build(
                    category="bad_header",
                    severity="low",
                    source_module="messages",
                    summary="message role is invalid",
                    signature="invalid_role",
                    evidence=f"index={index}",
                )
            )
        if "role" not in message and not isinstance(headers, dict):
            signals.append(
                DefectSignal.build(
                    category="bad_header",
                    severity="low",
                    source_module="messages",
                    summary="message is missing role and headers",
                    signature="missing_role_and_headers",
                    evidence=f"index={index}",
                )
            )
        content = _message_content(message)
        if isinstance(content, bytes):
            signals.append(
                DefectSignal.build(
                    category="malformed_message",
                    severity="medium",
                    source_module="messages",
                    summary="message content is raw bytes",
                    signature="content_bytes",
                    evidence=f"index={index}",
                )
            )
        elif content is None or (isinstance(content, str) and not content.strip()):
            signals.append(
                DefectSignal.build(
                    category="malformed_message",
                    severity="high",
                    source_module="messages",
                    summary="message content is missing or empty",
                    signature="content_missing_or_empty",
                    evidence=f"index={index}",
                )
            )
        elif not isinstance(content, (str, list, dict)):
            signals.append(
                DefectSignal.build(
                    category="malformed_message",
                    severity="medium",
                    source_module="messages",
                    summary="message content has unsupported type",
                    signature="content_type_unsupported",
                    evidence=f"index={index}",
                )
            )
        if "schema_version" in message:
            schema_version = message.get("schema_version")
            if not isinstance(schema_version, str) or not _SEMVER_RE.fullmatch(
                schema_version.strip()
            ):
                signals.append(
                    DefectSignal.build(
                        category="schema_drift",
                        severity="medium",
                        source_module="messages",
                        summary="message schema_version is invalid",
                        signature="schema_version_invalid",
                        evidence=f"index={index}",
                    )
                )
        if "schema" in message and not isinstance(message.get("schema"), dict):
            signals.append(
                DefectSignal.build(
                    category="schema_drift",
                    severity="medium",
                    source_module="messages",
                    summary="message schema is not a mapping",
                    signature="schema_not_mapping",
                    evidence=f"index={index}",
                )
            )
        if "encoding" in message and not isinstance(message.get("encoding"), str):
            signals.append(
                DefectSignal.build(
                    category="schema_drift",
                    severity="low",
                    source_module="messages",
                    summary="message encoding is not a string",
                    signature="encoding_not_string",
                    evidence=f"index={index}",
                )
            )
    return deduplicate(signals)


def normalize_messages(messages: Sequence[Any]) -> list[dict[str, Any]]:
    """Return a repaired copy of messages with bad headers and payloads fixed."""
    repaired: list[dict[str, Any]] = []
    for raw in messages:
        if not isinstance(raw, dict):
            text = str(raw).strip()
            if text:
                repaired.append({"role": "user", "content": text})
            continue
        message = dict(cast(dict[str, Any], raw))
        headers = message.get("headers")
        if "headers" in message:
            if isinstance(headers, dict):
                clean_headers: dict[str, Any] = {}
                for key, value in headers.items():
                    if isinstance(key, str) and key.strip() and isinstance(
                        value, (str, int, float, bool)
                    ):
                        clean_headers[key] = value
                message["headers"] = clean_headers
            else:
                message["headers"] = {}
        role = message.get("role")
        if role is not None and (not isinstance(role, str) or role not in ALLOWED_ROLES):
            message["role"] = "user"
        if "role" not in message and not isinstance(message.get("headers"), dict):
            message["role"] = "user"
        content = _message_content(message)
        if isinstance(content, bytes):
            content = content.decode("utf-8", errors="ignore")
        elif content is None:
            content = ""
        elif not isinstance(content, (str, list, dict)):
            content = str(content)
        if isinstance(content, str) and not content.strip():
            continue
        message["content"] = content
        if "schema_version" in message:
            schema_version = message.get("schema_version")
            if not isinstance(schema_version, str) or not _SEMVER_RE.fullmatch(
                schema_version.strip()
            ):
                message["schema_version"] = "1.0.0"
        if "schema" in message and not isinstance(message.get("schema"), dict):
            message["schema"] = {}
        if "encoding" in message and not isinstance(message.get("encoding"), str):
            message["encoding"] = "utf-8"
        repaired.append(message)
    return repaired


# ---------------------------------------------------------------------------
# Duplicate solve items
# ---------------------------------------------------------------------------


def _item_canonical(item: Any) -> str:
    if isinstance(item, dict):
        mapping = cast(dict[str, Any], item)
        for key in ("intent", "title", "problem", "content", "body", "description"):
            value = mapping.get(key)
            if isinstance(value, str) and value.strip():
                return " ".join(value.lower().split())
        return json.dumps(mapping, sort_keys=True, default=str, separators=(",", ":"))
    if isinstance(item, str):
        return " ".join(item.lower().split())
    return json.dumps(item, sort_keys=True, default=str, separators=(",", ":"))


def deduplicate_solve_items(items: Sequence[Any]) -> tuple[list[Any], list[DefectSignal]]:
    """Collapse repeated work items by canonical content/intent hash."""
    seen: dict[str, Any] = {}
    duplicate_counts: dict[str, int] = {}
    for item in items:
        digest = sha256_hex(_item_canonical(item))
        if digest in seen:
            duplicate_counts[digest] = duplicate_counts.get(digest, 0) + 1
        else:
            seen[digest] = item
    signals: list[DefectSignal] = []
    for digest, duplicates in sorted(duplicate_counts.items()):
        signals.append(
            DefectSignal.build(
                category="duplicate_solve_item",
                severity="low",
                source_module="solve_items",
                summary="duplicate solve items collapsed",
                occurrences=duplicates,
                auto_repairable=True,
                evidence=f"canonical_hash={digest[:16]};duplicates={duplicates}",
                signature=f"duplicate_solve_item::{digest[:16]}",
            )
        )
    return list(seen.values()), signals


def detect_duplicate_solve_items(items: Sequence[Any]) -> list[DefectSignal]:
    """Return duplicate solve-item defect signals."""
    _, signals = deduplicate_solve_items(items)
    return deduplicate(signals)


# ---------------------------------------------------------------------------
# Pillar integrity and boundary limits
# ---------------------------------------------------------------------------


def _pillar_metadata(pillar: dict[str, Any]) -> dict[str, Any]:
    metadata: dict[str, Any] = {}
    thresholds = pillar.get("thresholds", {})
    if isinstance(thresholds, dict):
        metadata.update(cast(dict[str, Any], thresholds))
    return metadata


def _evaluate_pillar_handoffs(registry: PillarRegistry, pillar: dict[str, Any]) -> list[str]:
    from src.pillars.base import PillarContext

    mechanism = registry._by_id.get(str(pillar.get("id", "")))
    if mechanism is None:
        return []
    ctx = PillarContext(
        opportunity={},
        channel=None,
        settled_treasury_usd=0.0,
        owner_vault_usd=0.0,
        dry_run=True,
        telemetry_snapshot={},
        metadata=_pillar_metadata(pillar),
    )
    try:
        result = mechanism.evaluate(ctx)
    except Exception:  # noqa: BLE001
        return []
    return list(result.handoff_items)


def scan_pillar_integrity(registry: PillarRegistry) -> list[DefectSignal]:
    """Check 19/19 ID parity, weight normalization, threshold bounds, and locks."""
    signals: list[DefectSignal] = []
    pillars = registry.pillars_by_id()
    if len(pillars) != 19:
        signals.append(
            DefectSignal.build(
                category="pillar_contract",
                severity="high",
                source_module="pillar_registry",
                summary=f"expected 19 pillars, found {len(pillars)}",
                auto_repairable=False,
                evidence=f"pillar_count={len(pillars)}",
                signature="pillar_count_mismatch",
            )
        )
    weight_sum = 0.0
    for pillar_id, pillar in pillars.items():
        weight_raw = pillar.get("weight")
        if isinstance(weight_raw, bool) or not isinstance(weight_raw, (int, float)):
            signals.append(
                DefectSignal.build(
                    category="pillar_contract",
                    severity="medium",
                    source_module="pillar_registry",
                    pillar_id=pillar_id,
                    summary="pillar weight is not numeric",
                    auto_repairable=False,
                    evidence=f"pillar_id={pillar_id}",
                    signature=f"weight_not_numeric::{pillar_id}",
                )
            )
            continue
        weight = float(weight_raw)
        weight_sum += weight
        if weight <= 0.0 or weight > 1.0:
            signals.append(
                DefectSignal.build(
                    category="pillar_contract",
                    severity="medium",
                    source_module="pillar_registry",
                    pillar_id=pillar_id,
                    summary="pillar weight is outside (0, 1]",
                    auto_repairable=False,
                    evidence=f"pillar_id={pillar_id};weight={weight}",
                    signature=f"weight_out_of_bounds::{pillar_id}",
                )
            )
        if str(pillar_id) in REQUIRED_HARD_LOCKED and (
            pillar.get("hard_invariant_locked") is not True
        ):
            signals.append(
                DefectSignal.build(
                    category="invariant_boundary",
                    severity="invariant",
                    source_module="pillar_registry",
                    pillar_id=pillar_id,
                    summary="required hard_invariant_locked pillar is not locked",
                    auto_repairable=False,
                    evidence=f"pillar_id={pillar_id}",
                    signature=f"missing_hard_lock::{pillar_id}",
                )
            )
        thresholds = pillar.get("thresholds", {})
        if not isinstance(thresholds, dict):
            signals.append(
                DefectSignal.build(
                    category="pillar_contract",
                    severity="medium",
                    source_module="pillar_registry",
                    pillar_id=pillar_id,
                    summary="pillar thresholds is not a mapping",
                    auto_repairable=False,
                    evidence=f"pillar_id={pillar_id}",
                    signature=f"thresholds_not_mapping::{pillar_id}",
                )
            )
        else:
            for key, value in cast(dict[str, Any], thresholds).items():
                is_number = isinstance(value, (int, float)) and not isinstance(
                    value, bool
                )
                if is_number and not math.isfinite(float(value)):
                    signals.append(
                        DefectSignal.build(
                            category="pillar_contract",
                            severity="medium",
                            source_module="pillar_registry",
                            pillar_id=pillar_id,
                            summary="pillar threshold is not finite",
                            auto_repairable=False,
                            evidence=f"pillar_id={pillar_id};key={key}",
                            signature=f"threshold_not_finite::{pillar_id}::{key}",
                        )
                    )
        if not _evaluate_pillar_handoffs(registry, pillar):
            signals.append(
                DefectSignal.build(
                    category="pillar_contract",
                    severity="low",
                    source_module="pillar_registry",
                    pillar_id=pillar_id,
                    summary="pillar emits no handoff items",
                    auto_repairable=False,
                    evidence=f"pillar_id={pillar_id}",
                    signature=f"missing_handoffs::{pillar_id}",
                )
            )
        mechanism = registry._by_id.get(str(pillar_id))
        if mechanism is not None:
            locked_cfg = pillar.get("hard_invariant_locked") is True
            locked_mech = bool(getattr(mechanism, "hard_invariant_locked", False))
            if locked_cfg != locked_mech:
                signals.append(
                    DefectSignal.build(
                        category=(
                            "invariant_boundary"
                            if locked_cfg
                            else "pillar_contract"
                        ),
                        severity="invariant" if locked_cfg else "medium",
                        source_module="pillar_registry",
                        pillar_id=str(pillar_id),
                        summary="pillar invariant lock differs between config and module",
                        auto_repairable=False,
                        evidence=f"pillar_id={pillar_id}",
                        signature=f"invariant_lock_mismatch::{pillar_id}",
                    )
                )
    if abs(weight_sum - 1.0) > 1e-6:
        signals.append(
            DefectSignal.build(
                category="pillar_contract",
                severity="medium",
                source_module="pillar_registry",
                summary="pillar weights are not normalized to 1.0",
                auto_repairable=True,
                evidence=f"weight_sum={weight_sum:.6f}",
                signature="weight_sum_not_normalized",
            )
        )
    return deduplicate(signals)


def scan_all_19_pillar_limits(
    registry: PillarRegistry,
    results: Sequence[PillarResult] | dict[str, PillarResult],
) -> list[DefectSignal]:
    """Detect boundary saturation and emit bounded frontier signals per pillar."""
    signals: list[DefectSignal] = []
    if isinstance(results, dict):
        by_id: dict[str, PillarResult] = {
            str(key): value for key, value in results.items()
        }
    else:
        by_id = {result.pillar_id: result for result in results}
    for pillar_id, pillar in registry.pillars_by_id().items():
        if pillar.get("hard_invariant_locked") is True:
            continue
        result = by_id.get(str(pillar_id))
        reasons: list[str] = []
        gate = "MISSING"
        if result is None:
            reasons.append("missing_evaluation_result")
        else:
            gate = result.gate_decision
            if gate in ("HOLD", "PRUNE"):
                reasons.append(f"gate={gate}")
        weight_raw = pillar.get("weight", 0.0)
        weight = float(weight_raw) if isinstance(weight_raw, (int, float)) else 0.0
        if 0.0 < weight < 0.05:
            reasons.append("under_utilized_weight")
        channels = pillar.get("supported_channels", [])
        channel_count = len(channels) if isinstance(channels, list) else 0
        if channel_count < 5:
            reasons.append("channel_routing_gap")
        if not reasons:
            reasons.append("frontier_tuning_available")
        severity: DefectSeverity = (
            "medium" if any(item.startswith("gate=") for item in reasons) else "low"
        )
        signals.append(
            DefectSignal.build(
                category="boundary_saturation",
                severity=severity,
                source_module="pillar_limits",
                pillar_id=str(pillar_id),
                summary=(
                    f"pillar {pillar_id} boundary signal: " + ", ".join(reasons)
                ),
                auto_repairable=True,
                evidence=(
                    f"gate={gate};weight={weight:.3f};channels={channel_count}"
                ),
                signature=f"boundary::{pillar_id}",
            )
        )
    return deduplicate(signals)


# ---------------------------------------------------------------------------
# Approval queue hygiene
# ---------------------------------------------------------------------------


def scan_approval_queue(queue_dir: Path) -> list[DefectSignal]:
    """Detect malformed, orphaned, or stale packets in the approval queue."""
    signals: list[DefectSignal] = []
    if not queue_dir.exists():
        return signals
    json_files = {path.stem: path for path in queue_dir.glob("*.json")}
    md_files = {path.stem: path for path in queue_dir.glob("*.md")}
    for stem, path in sorted(json_files.items()):
        raw: Any = None
        try:
            raw = read_json(path, None)
        except Exception:  # noqa: BLE001
            raw = None
        if not isinstance(raw, dict):
            signals.append(
                DefectSignal.build(
                    category="queue_hygiene",
                    severity="high",
                    source_module="approval_queue",
                    summary="approval packet JSON is malformed",
                    auto_repairable=True,
                    evidence=f"file={path.name}",
                    signature=f"malformed_packet::{stem}",
                )
            )
            continue
        packet = cast(dict[str, Any], raw)
        missing = [field for field in REQUIRED_PACKET_FIELDS if field not in packet]
        if missing:
            signals.append(
                DefectSignal.build(
                    category="queue_hygiene",
                    severity="medium",
                    source_module="approval_queue",
                    pillar_id=str(packet.get("pillar_id", "")),
                    summary="approval packet is missing required fields",
                    auto_repairable=True,
                    evidence=f"file={path.name};missing={','.join(missing)}",
                    signature=f"packet_missing_fields::{stem}",
                )
            )
        if stem not in md_files:
            signals.append(
                DefectSignal.build(
                    category="queue_hygiene",
                    severity="medium",
                    source_module="approval_queue",
                    pillar_id=str(packet.get("pillar_id", "")),
                    summary="approval packet is missing its Markdown pair",
                    auto_repairable=True,
                    evidence=f"file={path.name}",
                    signature=f"orphan_json::{stem}",
                )
            )
        if str(packet.get("status", "")) == "PENDING_HUMAN_APPROVAL":
            created = packet.get("created_at_utc")
            if isinstance(created, str):
                try:
                    age_hours = hours_since(created)
                except Exception:  # noqa: BLE001
                    age_hours = 0.0
                if age_hours > _STALE_PENDING_HOURS:
                    signals.append(
                        DefectSignal.build(
                            category="queue_hygiene",
                            severity="low",
                            source_module="approval_queue",
                            pillar_id=str(packet.get("pillar_id", "")),
                            summary="approval packet is stale and still pending",
                            auto_repairable=False,
                            evidence=f"file={path.name};age_hours={age_hours:.1f}",
                            signature=f"stale_pending::{stem}",
                        )
                    )
    for stem, path in sorted(md_files.items()):
        if stem not in json_files:
            signals.append(
                DefectSignal.build(
                    category="queue_hygiene",
                    severity="medium",
                    source_module="approval_queue",
                    summary="orphaned Markdown packet without JSON pair",
                    auto_repairable=True,
                    evidence=f"file={path.name}",
                    signature=f"orphan_md::{stem}",
                )
            )
    return deduplicate(signals)


# ---------------------------------------------------------------------------
# Deduplication and convenience class
# ---------------------------------------------------------------------------


def deduplicate(signals: Sequence[DefectSignal]) -> list[DefectSignal]:
    """Collapse repeated signals by defect_id and sum occurrences."""
    merged: dict[str, DefectSignal] = {}
    for signal in signals:
        existing = merged.get(signal.defect_id)
        if existing is None:
            merged[signal.defect_id] = signal
        else:
            merged[signal.defect_id] = replace(
                existing,
                occurrences=existing.occurrences + signal.occurrences,
            )
    return sorted(
        merged.values(),
        key=lambda item: (
            _SEVERITY_RANK.get(item.severity, 99),
            item.defect_id,
        ),
    )


class SystemInsider:
    """Object wrapper around the deterministic insider detectors."""

    def scan_headers_and_messages(self, messages: Sequence[Any]) -> list[DefectSignal]:
        return scan_headers_and_messages(messages)

    def detect_duplicate_solve_items(self, items: Sequence[Any]) -> list[DefectSignal]:
        return detect_duplicate_solve_items(items)

    def scan_pillar_integrity(self, registry: PillarRegistry) -> list[DefectSignal]:
        return scan_pillar_integrity(registry)

    def scan_approval_queue(self, queue_dir: Path) -> list[DefectSignal]:
        return scan_approval_queue(queue_dir)

    def scan_all_19_pillar_limits(
        self,
        registry: PillarRegistry,
        results: Sequence[PillarResult] | dict[str, PillarResult],
    ) -> list[DefectSignal]:
        return scan_all_19_pillar_limits(registry, results)

    def deduplicate(self, signals: Sequence[DefectSignal]) -> list[DefectSignal]:
        return deduplicate(signals)


def repair_queue_file(path: Path) -> bool:
    """Best-effort cleanup helper for malformed or orphaned queue files."""
    removed = False
    with contextlib.suppress(OSError):
        if path.exists():
            path.unlink()
            removed = True
    return removed
