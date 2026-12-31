"""Pillar 2: exact buyer-reach gate.

Requires concrete distribution hooks such as specific GitHub issues or bounties,
marketplace categories, README/search intent, or targeted dev communities.
Rejects vague advice like "post on social media."
"""

from __future__ import annotations

from typing import Any

from src.pillars.base import PillarContext, PillarMechanism, PillarResult, UpgradeSpec


class Mechanism(PillarMechanism):
    pillar_id: str = "marketing"
    version: str = "1.0.0"
    enabled: bool = True
    hard_invariant_locked: bool = False

    def evaluate(self, ctx: PillarContext) -> PillarResult:
        opportunity = ctx.opportunity
        evidence_ids = opportunity.get("evidence_ids", []) if isinstance(opportunity, dict) else []
        hints = opportunity.get("matched_hints", []) if isinstance(opportunity, dict) else []

        concrete_hooks = bool(hints) or bool(evidence_ids)
        vague_only = ctx.metadata.get("vague_social_media_only", False) or False

        reasons = [
            "buyer reach must come from concrete distribution hooks",
            "specific issues, bounties, marketplace categories, or search intent",
            "vague social media advice is rejected",
        ]
        handoff_items = [
            "Identify specific issues, bounties, or marketplace listings",
            "Document README and search-intent hooks",
            "list targeted dev communities, not generic posting",
            "Avoid vague 'post on social media' guidance",
        ]
        metrics: dict[str, Any] = {
            "concrete_hooks_present": concrete_hooks,
            "evidence_count": len(evidence_ids) if isinstance(evidence_ids, list) else 0,
            "matched_hints": list(hints) if isinstance(hints, list) else [],
            "vague_only_rejected": bool(vague_only),
        }
        score = 0.85 if concrete_hooks else 0.35
        passed = concrete_hooks and not vague_only
        if vague_only:
            reasons.append("marketing plan is vague and lacks concrete distribution hooks")
            score = min(score, 0.2)
            handoff_items.append("replace vague marketing advice with concrete hooks")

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
