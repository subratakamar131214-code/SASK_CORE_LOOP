"""Options and flexibility envelope.

Maps optional paths, fallback variants, sequencing, and the cost or time of
changing minds, and recommends lower-regret stays and kills. Rejects fake
optionality and pacing theater.
"""

from __future__ import annotations

from typing import Any

from src.pillars.base import PillarContext, PillarMechanism, PillarResult, UpgradeSpec


class Mechanism(PillarMechanism):
    pillar_id: str = "options"
    version: str = "1.0.0"
    enabled: bool = True
    hard_invariant_locked: bool = False

    def evaluate(self, ctx: PillarContext) -> PillarResult:
        metadata = ctx.metadata
        real_options = bool(metadata.get("real_options_map_required", True))
        fallback_variants = bool(metadata.get("fallback_variants_required", True))
        sequencing = bool(metadata.get("sequencing_by_risk_required", True))
        regret_cost = bool(metadata.get("cost_of_changing_minds_required", True))
        no_pacing_theater = bool(metadata.get("no_pacing_theater_required", True))

        reasons = [
            "real options must be mapped",
            "fallback variants must exist",
            "sequencing must be by risk, not theater",
            "cost of changing minds must be real",
            "no pacing theater allowed",
        ]
        handoff_items = [
            "map real optional paths and their upside",
            "list concrete fallback variants",
            "sequence decisions by risk and irreversibility",
            "estimate realistic cost of changing minds",
            "avoid staging or pacing theater without real optionality",
        ]
        metrics: dict[str, Any] = {
            "real_options_map_required": real_options,
            "fallback_variants_required": fallback_variants,
            "sequencing_by_risk_required": sequencing,
            "cost_of_changing_minds_required": regret_cost,
            "no_pacing_theater_required": no_pacing_theater,
            "no_fake_staged_optionality": True,
        }
        score = 0.85
        passed = (
            real_options
            and fallback_variants
            and sequencing
            and regret_cost
            and no_pacing_theater
        )
        if not real_options:
            reasons.append("real optional paths not mapped")
            score = min(score, 0.45)
            passed = False
        if not fallback_variants:
            reasons.append("fallback variants missing")
            score = min(score, 0.5)
        if not sequencing:
            reasons.append("sequencing by risk missing")
            score = min(score, 0.5)
        if not regret_cost:
            reasons.append("cost of changing minds missing")
            score = min(score, 0.5)
        if not no_pacing_theater:
            reasons.append("pacing theater without real optionality detected")
            score = min(score, 0.3)
            handoff_items.append("replace pacing theater with real optional paths")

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
