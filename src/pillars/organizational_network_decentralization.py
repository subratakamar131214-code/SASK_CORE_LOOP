"""Pillar 10: organizational network effects and decentralization.

Evaluates contributor incentives, small-agent or small-team contribution hooks,
distributed ops readiness, and governance handover readiness without owners
or secret contact info.
"""

from __future__ import annotations

from typing import Any

from src.pillars.base import PillarContext, PillarMechanism, PillarResult, UpgradeSpec


class Mechanism(PillarMechanism):
    pillar_id: str = "organizational_network_decentralization"
    version: str = "1.0.0"
    enabled: bool = True
    hard_invariant_locked: bool = False

    def evaluate(self, ctx: PillarContext) -> PillarResult:
        metadata = ctx.metadata
        incentives_required = bool(metadata.get("contributor_incentives_required", True))
        small_contributor = bool(metadata.get("small_contributor_hooks_required", True))
        distributed_ops = bool(metadata.get("distributed_ops_readiness_required", True))
        governance = bool(metadata.get("governance_handover_readiness_required", True))

        reasons = [
            "contributor incentives must exist",
            "small-contributor contribution hooks must be clear",
            "distributed ops must be ready",
            "governance handover must be possible without owner-only knowledge",
        ]
        handoff_items = [
            "design contributor incentives and reward hooks",
            "add low-friction small-contributor contribution paths",
            "prepare distributed ops and on-call handoff",
            "document governance so it does not depend on owner-only knowledge",
        ]
        metrics: dict[str, Any] = {
            "contributor_incentives_required": incentives_required,
            "small_contributor_hooks_required": small_contributor,
            "distributed_ops_readiness_required": distributed_ops,
            "governance_handover_readiness_required": governance,
            "no_owners_or_secrets": True,
        }
        score = 0.85
        passed = incentives_required and small_contributor and distributed_ops and governance
        if not incentives_required:
            reasons.append("contributor incentives missing")
            score = min(score, 0.5)
            passed = False
        if not small_contributor:
            reasons.append("small-contributor hooks missing")
            score = min(score, 0.5)
        if not distributed_ops:
            reasons.append("distributed ops readiness missing")
            score = min(score, 0.5)
        if not governance:
            reasons.append("governance handover not ready")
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
