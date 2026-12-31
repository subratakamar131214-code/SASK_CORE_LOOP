"""Pillar 13: capital allocation, treasury thresholds, and capital-gated regime.

Defines the treasury thresholds and capital-gated locking behavior for enabled
pillars. At zero treasury it is hard_invariant_locked and rejects any surgical
upgrade that would weaken its protective invariants.
"""

from __future__ import annotations

from typing import Any

from src.pillars.base import PillarContext, PillarMechanism, PillarResult, UpgradeSpec

THRESHOLDS = [250.0, 500.0, 750.0, 1000.0]


class Mechanism(PillarMechanism):
    pillar_id: str = "capital_treasury_allocation"
    version: str = "1.0.0"
    enabled: bool = True
    hard_invariant_locked: bool = True

    def evaluate(self, ctx: PillarContext) -> PillarResult:
        treasury = ctx.settled_treasury_usd
        next_threshold = next(
            (t for t in THRESHOLDS if treasury < t),
            max(THRESHOLDS),
        )
        reasons: list[str] = []
        handoff_items: list[str] = []
        metrics: dict[str, Any] = {
            "treasury_usd": treasury,
            "thresholds_usd": THRESHOLDS,
            "max_threshold_usd": max(THRESHOLDS),
            "hard_invariant_locked": self.hard_invariant_locked,
            "next_threshold_usd": next_threshold,
        }
        if treasury == 0.0:
            reasons.append(
                "regime starts locked with treasury below every threshold"
            )
            reasons.append("capital-gated pillars remain locked")
            handoff_items.append(
                "wait for treasury to cross the first threshold "
                "before gating lifts"
            )  # noqa: E501
            gate: str = "LOCKED"
            passed: bool = False
            score: float = 0.85
        else:
            reasons.append("treasury has crossed at least one threshold")
            reasons.append(
                "capital-gated regime can begin to transition"
            )
            handoff_items.append(
                "resume capital-gated contributor workflow"
            )
            gate = "PRUNE"
            passed = True
            score = 0.9
            if treasury >= max(THRESHOLDS):
                reasons.append("treasury has crossed all thresholds")
                handoff_items.append(
                    "all capital-gated pillars can be fully unlocked"
                )  # noqa: E501
        return PillarResult(
            pillar_id=self.pillar_id,
            version=self.version,
            passed=passed,
            score=score,
            gate_decision=gate,
            reasons=reasons,
            handoff_items=handoff_items,
            metrics=metrics,
            warnings=[
                "capital_treasury_allocation is hard_invariant_locked and "
                "protects treasury threshold gating"
            ],
        )

    def upgrade_mechanism(self, spec: UpgradeSpec) -> dict[str, Any]:
        if self.hard_invariant_locked:
            raise ValueError(
                "upgrade rejected: hard_invariant_locked pillar must "
                "preserve treasury thresholds and locking behavior"
            )  # noqa: E501
        if not self._accept_upgrade(spec):
            raise ValueError("upgrade rejected")
        return super().upgrade_mechanism(spec)
