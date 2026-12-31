"""Pillar primitive types and the abstract PillarMechanism contract.

Pillars score, gate, and emit handoff items for a single opportunity context.
They never touch OWNER_VAULT, never enable live trading/investing automatically,
and never emit real revenue or secrets.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from src.core.types import JsonValue


@dataclass(frozen=True)
class PillarContext:
    """The read-only, sanitized context each pillar evaluates."""

    opportunity: JsonValue
    channel: str | None
    settled_treasury_usd: float
    owner_vault_usd: float
    dry_run: bool
    telemetry_snapshot: dict[str, Any]
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PillarResult:
    """The output of one pillar evaluation."""

    pillar_id: str
    version: str
    passed: bool
    score: float
    gate_decision: str
    reasons: list[str]
    handoff_items: list[str]
    metrics: dict[str, Any]
    warnings: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {
            "pillar_id": self.pillar_id,
            "version": self.version,
            "passed": self.passed,
            "score": round(self.score, 4),
            "gate_decision": self.gate_decision,
            "reasons": list(self.reasons),
            "handoff_items": list(self.handoff_items),
            "metrics": dict(self.metrics),
            "warnings": list(self.warnings),
        }


@dataclass(frozen=True)
class UpgradeSpec:
    """A surgical, bounds-validated upgrade request for one pillar mechanism."""

    target_version: str
    param_overrides: dict[str, Any]
    reason: str
    requires_verification: bool = True


class PillarMechanism(ABC):
    """Base contract for a single pillar."""

    pillar_id: str = ""
    version: str = "1.0.0"
    enabled: bool = True
    hard_invariant_locked: bool = False

    @abstractmethod
    def evaluate(self, ctx: PillarContext) -> PillarResult:
        """Full evaluation returning score, gate decision, and handoff items."""

    def score(self, ctx: PillarContext) -> float:
        """Return a 0..1 score. Defaults to the evaluation output."""
        return self.evaluate(ctx).score

    def gate(self, ctx: PillarContext) -> str:
        """Return PASS, HOLD, PRUNE, or LOCKED. Defaults to the evaluation output."""
        return self.evaluate(ctx).gate_decision

    def emit_handoff(self, ctx: PillarContext) -> list[str]:
        """Return handoff items. Defaults to the evaluation output."""
        return list(self.evaluate(ctx).handoff_items)

    def upgrade_mechanism(self, spec: UpgradeSpec) -> dict[str, Any]:
        """Apply a surgical, bounded upgrade to this mechanism.

        Returns the updated mechanism snapshot as a dict. Implementations must
        refuse to weaken hard_invariant_locked protections and must validate the
        requested version and parameter bounds before applying.
        """
        if not self._accept_upgrade(spec):
            raise ValueError(f"upgrade rejected for pillar {self.pillar_id}")
        return self._apply_upgrade(spec)

    def _accept_upgrade(self, spec: UpgradeSpec) -> bool:
        return bool(spec.target_version)

    def _apply_upgrade(self, spec: UpgradeSpec) -> dict[str, Any]:
        return {
            "pillar_id": self.pillar_id,
            "old_version": self.version,
            "target_version": spec.target_version,
            "reason": spec.reason,
            "param_overrides_applied": list(spec.param_overrides.keys()),
            "hard_invariant_locked": self.hard_invariant_locked,
        }
