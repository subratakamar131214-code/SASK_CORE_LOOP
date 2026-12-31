"""Pillar 6: concrete inbound/outbound funnel routing tailored to the five channels.

Tracks channel-specific conversion readiness and rejects generic funnel advice.
"""

from __future__ import annotations

from typing import Any

from src.pillars.base import PillarContext, PillarMechanism, PillarResult, UpgradeSpec

CHANNEL_KINDS = frozenset(
    {"marketplace", "bounty", "paid_template", "custom_audit", "recurring_saas"}
)


class Mechanism(PillarMechanism):
    pillar_id: str = "distribution_sales"
    version: str = "1.0.0"
    enabled: bool = True
    hard_invariant_locked: bool = False

    def evaluate(self, ctx: PillarContext) -> PillarResult:
        metadata = ctx.metadata
        inbound_required = bool(metadata.get("inbound_funnel_routes_required", True))
        outbound_required = bool(metadata.get("outbound_funnel_routes_required", True))
        conversion_readiness = bool(metadata.get("channel_conversion_readiness_required", True))

        kind = ctx.channel
        channels = metadata.get("supported_channels", [])
        channel_list = [c for c in channels if c in CHANNEL_KINDS]

        reasons = [
            "inbound funnel routes must be concrete per channel",
            "outbound funnel routes must be concrete per channel",
            "channel-specific conversion readiness must be tracked",
        ]
        handoff_items = [
            "map inbound sources for each supported channel",
            "map outbound actions for each supported channel",
            "set conversion readiness signals and checkpoints",
            "avoid generic funnel advice; tie each route to a channel",
        ]
        metrics: dict[str, Any] = {
            "inbound_funnel_routes_required": inbound_required,
            "outbound_funnel_routes_required": outbound_required,
            "channel_conversion_readiness_required": conversion_readiness,
            "supported_channels": channel_list,
            "primary_channel": kind,
            "channels_covered": len(channel_list),
        }
        score = 0.85
        passed: bool | list[Any] = (
            inbound_required
            and outbound_required
            and conversion_readiness
            and channel_list
        )
        passed = bool(passed)
        if not channel_list:
            reasons.append("no supported channels configured")
            score = min(score, 0.4)
            passed = False
        if not inbound_required:

            reasons.append("inbound funnel routes not required")
            score = min(score, 0.5)
            passed = False
        if not outbound_required:
            reasons.append("outbound funnel routes not required")
            score = min(score, 0.5)
            passed = False
        if not conversion_readiness:
            reasons.append("channel conversion readiness not tracked")
            score = min(score, 0.5)
            passed = False
        passed = bool(passed)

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
