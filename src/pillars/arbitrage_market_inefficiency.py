"""Pillar 14: risk-free arbitrage / market inefficiency.

Reward direct, no-upfront-cost discovery of tolerated utility arbitrage and
asymmetry when the core is free. This pillar is hard_invariant_locked: any
upgrade must not weaken its protective invariants and must leave live trading
and live investing disabled.
"""

from __future__ import annotations

from typing import Any

from src.pillars.base import PillarContext, PillarMechanism, PillarResult, UpgradeSpec


class Mechanism(PillarMechanism):
    pillar_id: str = "arbitrage_market_inefficiency"
    version: str = "1.0.0"
    enabled: bool = True
    hard_invariant_locked: bool = True

    def evaluate(self, ctx: PillarContext) -> PillarResult:
        metadata = ctx.metadata
        asymmetry_required = bool(metadata.get("asymmetry_required", True))
        watchlist_required = bool(metadata.get("watchlist_required", True))
        no_cost_discovery = bool(metadata.get("no_upfront_cost_discovery_accepted", True))

        reasons = [
            "asymmetry must be tolerated and concrete",
            "a watchlist or monitoring surface must exist",
            "discovery must be no-upfront-cost or tolerated",
        ]
        handoff_items = [
            "identify concrete asymmetry or inefficiency",
            "maintain a watchlist or monitoring surface",
            "keep discovery no-upfront-cost",
            "document the tolerated gap and the repricing path",
        ]
        metrics: dict[str, Any] = {
            "asymmetry_required": asymmetry_required,
            "watchlist_required": watchlist_required,
            "no_upfront_cost_discovery_accepted": no_cost_discovery,
            "hard_invariant_locked": self.hard_invariant_locked,
        }
        score = 0.85
        passed = asymmetry_required and watchlist_required and no_cost_discovery
        if not asymmetry_required:
            reasons.append("asymmetry or inefficiency not concrete")
            score = min(score, 0.45)
            passed = False
        if not watchlist_required:
            reasons.append("no watchlist or monitoring surface")
            score = min(score, 0.5)
        if not no_cost_discovery:
            reasons.append("discovery is not no-upfront-cost")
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
        if self.hard_invariant_locked:
            raise ValueError(
                "upgrade rejected: hard_invariant_locked pillar "
                "cannot be surgically upgraded "
                "without bounds validation"
            )  # noqa: E501
        if not self._accept_upgrade(spec):
            raise ValueError("upgrade rejected")
        return super().upgrade_mechanism(spec)
