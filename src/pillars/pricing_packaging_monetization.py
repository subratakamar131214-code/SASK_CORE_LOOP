"""Pillar 5: pricing architecture, tier framing, open-core vs paid boundary,
value anchoring, and frictionless checkout/handoff checklist across all 5 channels.
"""

from __future__ import annotations

from typing import Any

from src.pillars.base import PillarContext, PillarMechanism, PillarResult, UpgradeSpec

CHANNEL_KINDS = frozenset(
    {"marketplace", "bounty", "paid_template", "custom_audit", "recurring_saas"}
)


class Mechanism(PillarMechanism):
    pillar_id: str = "pricing_packaging_monetization"
    version: str = "1.0.0"
    enabled: bool = True
    hard_invariant_locked: bool = False

    def evaluate(self, ctx: PillarContext) -> PillarResult:
        metadata = ctx.metadata
        channels = metadata.get("supported_channels", [])
        channel_count = int(metadata.get("channel_count_min", 1))
        open_core_boundary = bool(metadata.get("open_core_paid_boundary_required", True))
        value_anchor = bool(metadata.get("value_anchor_required", True))
        checkout_checklist = bool(
            metadata.get(
                "checkout_handoff_friction_checklist_required",
                True,
            )
        )

        has_channels = len(channels) >= channel_count
        channel_list = [c for c in channels if c in CHANNEL_KINDS]

        reasons = [
            "pricing architecture must be explicit",
            "tier framing and open-core vs paid boundary must be clear",
            "value anchoring must be concrete",
            "checkout and handoff friction must be addressed",
        ]
        handoff_items = [
            "define the paid boundary against the free core",
            "frame pricing tiers around value, not cost",
            "anchor the price to a concrete buyer outcome",
            "document checkout, invoicing, and handoff steps per channel",
        ]
        metrics: dict[str, Any] = {
            "channel_count_min": channel_count,
            "supported_channels": channel_list,
            "open_core_boundary_required": open_core_boundary,
            "value_anchor_required": value_anchor,
            "checkout_checklist_required": checkout_checklist,
            "channels_covered": len(channel_list),
        }
        score = 0.85
        passed = has_channels and open_core_boundary and value_anchor and checkout_checklist
        if not has_channels:
            reasons.append("too few supported monetization channels")
            score = min(score, 0.5)
            passed = False
        if not open_core_boundary:
            reasons.append("open-core vs paid boundary not defined")
            score = min(score, 0.45)
        if not value_anchor:
            reasons.append("value anchoring missing or vague")
            score = min(score, 0.45)
        if not checkout_checklist:
            reasons.append("checkout or handoff friction not addressed")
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
