"""Pillar 16: optionality ceilings, venturing, speculations, spend limits,
expansion hooks, and realistic option-value checks.

Rewards venture-scale optionality only where there is a small, bounded,
tolerated spend path and a real option-value ceiling. No fake spend or fake
revenue optimizations.
"""

from __future__ import annotations

from typing import Any

from src.pillars.base import PillarContext, PillarMechanism, PillarResult, UpgradeSpec

OPTIONALITY_LIMIT = 0.15


class Mechanism(PillarMechanism):
    pillar_id: str = "optionality_venture_bets"
    version: str = "1.0.0"
    enabled: bool = True
    hard_invariant_locked: bool = False

    def evaluate(self, ctx: PillarContext) -> PillarResult:
        metadata = ctx.metadata
        ceiling_required = bool(metadata.get("optionality_ceiling_required", True))
        spend_limit_required = bool(
            metadata.get("tolerated_spend_limit_required", True)
        )
        expansion_required = bool(
            metadata.get("expansion_hooks_required", True)
        )
        real_option_value = bool(metadata.get("real_option_value_check_required", True))

        reasons = [
            "option-value ceiling must exist",
            "tolerated spend limit must be bounded",
            "expansion hooks must be real and bounded",
            "option value must be checked realistically",
        ]
        handoff_items = [
            "set the option-value ceiling and expected loss",
            "define the tolerated spend limit for real optionality",
            "design bounded expansion hooks, not infinite runway",
            "check real option value, not a fake upside",
        ]
        metrics: dict[str, Any] = {
            "optionality_ceiling_required": ceiling_required,
            "tolerated_spend_limit_required": spend_limit_required,
            "expansion_hooks_required": expansion_required,
            "real_option_value_check_required": real_option_value,
            "optionality_limit": OPTIONALITY_LIMIT,
            "no_fake_spend_or_revenue": True,
        }
        score = 0.85
        passed = (
            ceiling_required
            and spend_limit_required
            and expansion_required
            and real_option_value
        )
        if not ceiling_required:
            reasons.append("option-value ceiling missing")
            score = min(score, 0.45)
            passed = False
        if not spend_limit_required:
            reasons.append("tolerated spend limit missing")
            score = min(score, 0.45)
        if not expansion_required:
            reasons.append("expansion hooks missing")
            score = min(score, 0.5)
        if not real_option_value:
            reasons.append("option value not checked realistically")
            score = min(score, 0.45)

        gate = "PRUNE" if not passed else "PASS"
        return PillarResult(
            pillar_id=self.pillar_id,
            version=self.version,
            passed=passed,
            score=score,
            gate_decision=gate,
            reasons=reasons,
            handoff_items=handoff_items,
            metrics=metrics,
        )

    def upgrade_mechanism(self, spec: UpgradeSpec) -> dict[str, Any]:
        if not self._accept_upgrade(spec):
            raise ValueError("upgrade rejected")
        return super().upgrade_mechanism(spec)
