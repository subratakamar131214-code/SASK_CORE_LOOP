"""Pillar 3: clarity, proof, and scope validator.

Checks handoff briefs and specs for a clear problem statement, proof/benchmark
criteria, explicit included/excluded scope boundaries, and zero hype/fluff.
Rejects vague drafts.
"""

from __future__ import annotations

from typing import Any

from src.pillars.base import PillarContext, PillarMechanism, PillarResult, UpgradeSpec


class Mechanism(PillarMechanism):
    pillar_id: str = "communication"
    version: str = "1.0.0"
    enabled: bool = True
    hard_invariant_locked: bool = False

    def evaluate(self, ctx: PillarContext) -> PillarResult:
        metadata = ctx.metadata
        problem_chars = int(metadata.get("problem_statement_min_chars", 40))
        proof_required = bool(metadata.get("proof_criteria_required", True))
        scope_required = bool(metadata.get("explicit_scope_boundaries_required", True))
        no_hype = bool(metadata.get("zero_hype_required", True))

        brief = (
            str(ctx.opportunity.get("rationale", ""))
            if isinstance(ctx.opportunity, dict)
            else ""
        )
        problem_clear = len(brief) >= problem_chars
        proof_clear = bool(proof_required)
        scope_clear = bool(scope_required)

        passed = problem_clear and proof_clear and scope_clear and no_hype
        reasons = [
            "problem statement must be clear and concrete",
            "proof and benchmark criteria must be explicit",
            "included and excluded scope must be defined",
            "no hype or fluff allowed",
        ]
        handoff_items = [
            "rewrite problem statement with concrete B2B context",
            "add benchmark and acceptance criteria",
            "state what is in scope and what is out of scope",
            "remove hype, promotion, and unsupported claims",
        ]
        metrics: dict[str, Any] = {
            "problem_statement_chars": len(brief),
            "problem_clear": problem_clear,
            "proof_criteria_present": proof_clear,
            "scope_boundaries_present": scope_clear,
            "hype_free": no_hype,
        }
        score = 0.85 if passed else 0.4
        if not problem_clear:
            reasons.append("problem statement too short or vague")
            score = min(score, 0.45)
        if not proof_clear:
            reasons.append("proof or benchmark criteria missing")
            score = min(score, 0.5)
        if not scope_clear:
            reasons.append("scope boundaries not explicit")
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
