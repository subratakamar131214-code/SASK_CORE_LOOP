"""Pillar 12: multiplier bets, partnerships, IP, and licensing.

Requires concrete leverage from existing community, audience, or existing IP,
partner/talent economics, and a license/terms if any new IP or content is
offered. Rejects vague partnership advice.
"""

from __future__ import annotations

from typing import Any

from src.pillars.base import PillarContext, PillarMechanism, PillarResult, UpgradeSpec


class Mechanism(PillarMechanism):
    pillar_id: str = "leverage_partnerships_ip"
    version: str = "1.0.0"
    enabled: bool = True
    hard_invariant_locked: bool = False

    def evaluate(self, ctx: PillarContext) -> PillarResult:
        metadata = ctx.metadata
        leverage_required = bool(metadata.get("partnership_leverage_required", True))
        concrete_leverage = bool(metadata.get("concrete_leverage_hooks", False))
        economics_required = bool(metadata.get("partner_economics_required", True))
        license_required = bool(metadata.get("license_terms_required_if_new_ip", True))

        reasons = [
            "leverage must be concrete, not vague",
            "partner and talent economics must be clear",
            "license or terms must exist if new IP or content is offered",
        ]
        handoff_items = [
            "identify concrete leverage from audience or community",
            "make underlying IP or content available selectively",
            "define partner economics and terms",
            "add license or terms for any new IP or content",
        ]
        metrics: dict[str, Any] = {
            "partnership_leverage_required": leverage_required,
            "concrete_leverage_hooks": concrete_leverage,
            "partner_economics_required": economics_required,
            "license_terms_required_if_new_ip": license_required,
            "leverage_is_concrete": concrete_leverage,
        }
        score = 0.85
        passed = concrete_leverage and economics_required and license_required
        if not concrete_leverage:
            reasons.append("leverage is vague or missing")
            score = min(score, 0.35)
            passed = False
            handoff_items.append(
                "replace vague partnership advice with concrete leverage hooks"
            )
        if not economics_required:
            reasons.append("partner economics not defined")
            score = min(score, 0.5)
        if not license_required:
            reasons.append("license or terms missing for new IP")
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
