"""Pillar 1: unit economics and viability gate.

Reviews estimated build cost, free-tier API/infra cost, gross margin estimate,
time-to-first-dollar, and willingness-to-pay readiness. Returns PRUNE when the
viability estimates fall below thresholds.
"""

from __future__ import annotations

from typing import Any

from src.pillars.base import PillarContext, PillarMechanism, PillarResult, UpgradeSpec


class Mechanism(PillarMechanism):
    pillar_id: str = "economics"
    version: str = "1.0.0"
    enabled: bool = True
    hard_invariant_locked: bool = False

    def evaluate(self, ctx: PillarContext) -> PillarResult:
        thresholds = ctx.metadata
        build_cost_usd = float(thresholds.get("estimated_build_cost_usd_max", 0.0))
        free_tier_cost_usd = float(thresholds.get("free_tier_api_cost_max_usd", 0.0))
        margin = float(thresholds.get("gross_margin_estimate_min", 0.5))
        ttf_days = float(thresholds.get("time_to_first_dollar_days_max", 90.0))
        wtp = float(thresholds.get("willingness_to_pay_min", 0.5))

        passed = (
            build_cost_usd <= 0.0
            and free_tier_cost_usd <= 0.0
            and margin >= 0.5
            and wtp >= 0.5
        )
        reasons = [
            "free-tier or zero-upfront economics only",
            "no paid infrastructure or paid APIs used",
            "gross margin must exceed the viability threshold",
            "willingness-to-pay readiness must meet the threshold",
        ]
        handoff_items = [
            "Confirm build cost uses only free-tier or existing resources",
            "Confirm recurring infra and API cost stays at zero",
            "Confirm time-to-first-dollar estimate is realistic for the channel",
            "Confirm willingness-to-pay evidence is concrete, not aspirational",
        ]
        metrics: dict[str, Any] = {
            "estimated_build_cost_usd": build_cost_usd,
            "free_tier_api_cost_usd": free_tier_cost_usd,
            "gross_margin_estimate_min": margin,
            "time_to_first_dollar_days_max": ttf_days,
            "willingness_to_pay_min": wtp,
        }
        score = 0.85 if passed else 0.35
        if build_cost_usd > 0.0:
            reasons.append("nonzero estimated build cost fails free-tier economics")
            score = min(score, 0.25)
            handoff_items.append("Replace paid build cost with a zero-upfront alternative")
        if margin < 0.5:
            reasons.append("gross margin estimate below viability threshold")
            score = min(score, 0.4)
        if wtp < 0.5:
            reasons.append("willingness-to-pay evidence too weak")
            score = min(score, 0.4)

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
