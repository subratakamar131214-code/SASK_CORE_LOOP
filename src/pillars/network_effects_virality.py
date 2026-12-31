"""Pillar 11: network effects and virality.

Plans referral loops, embeddable and shareable proof artifacts, integration
surface area, and contributor/buyer compounding hooks.
"""

from __future__ import annotations

from typing import Any

from src.pillars.base import PillarContext, PillarMechanism, PillarResult, UpgradeSpec


class Mechanism(PillarMechanism):
    pillar_id: str = "network_effects_virality"
    version: str = "1.0.0"
    enabled: bool = True
    hard_invariant_locked: bool = False

    def evaluate(self, ctx: PillarContext) -> PillarResult:
        metadata = ctx.metadata
        referral = bool(metadata.get("referral_loop_required", True))
        proof = bool(metadata.get("shareable_proof_artifact_required", True))
        integration = bool(metadata.get("integration_surface_area_required", True))
        compounding = bool(metadata.get("contributor_compounding_hooks_required", True))

        reasons = [
            "referral loops must exist",
            "proof artifacts must be shareable or embeddable",
            "integration surface must be expandable",
            "contributor and buyer compounding hooks must exist",
        ]
        handoff_items = [
            "design referral or word-of-mouth hooks",
            "create shareable proof, benchmarks, or demo artifacts",
            "expand integration points and surfaces",
            "add contributor and buyer compounding hooks",
        ]
        metrics: dict[str, Any] = {
            "referral_loop_required": referral,
            "shareable_proof_artifact_required": proof,
            "integration_surface_area_required": integration,
            "contributor_compounding_hooks_required": compounding,
        }
        score = 0.85
        passed = referral and proof and integration and compounding
        if not referral:
            reasons.append("referral loop missing")
            score = min(score, 0.5)
            passed = False
        if not proof:
            reasons.append("shareable proof artifact missing")
            score = min(score, 0.5)
        if not integration:
            reasons.append("integration surface not addressed")
            score = min(score, 0.5)
        if not compounding:
            reasons.append("compounding hooks missing")
            score = min(score, 0.5)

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
