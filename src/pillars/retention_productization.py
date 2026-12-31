"""Pillar 7: retention and productization.

Turns one-off buyers into recurring value through repeat-usage hooks, upgrade
paths, changelog/doc completeness, onboarding speed, and churn-risk flags.
"""

from __future__ import annotations

from typing import Any

from src.pillars.base import PillarContext, PillarMechanism, PillarResult, UpgradeSpec


class Mechanism(PillarMechanism):
    pillar_id: str = "retention_productization"
    version: str = "1.0.0"
    enabled: bool = True
    hard_invariant_locked: bool = False

    def evaluate(self, ctx: PillarContext) -> PillarResult:
        metadata = ctx.metadata
        repeat_hooks = bool(metadata.get("repeat_usage_hooks_required", True))
        onboarding_days = float(metadata.get("onboarding_speed_days_max", 14.0))
        docs_complete = bool(metadata.get("changelog_completeness_required", True))
        churn_flags = bool(metadata.get("churn_risk_flags_required", True))

        reasons = [
            "repeat-usage hooks must exist",
            "upgrade paths must be clear",
            "changelog and docs must be complete",
            "onboarding must be fast enough",
            "churn-risk flags must be tracked",
        ]
        handoff_items = [
            "add repeat-usage hooks and upgrade paths",
            "complete changelog and quickstart docs",
            "measure onboarding time and cut unnecessary steps",
            "track churn-risk signals and retention metrics",
        ]
        metrics: dict[str, Any] = {
            "repeat_usage_hooks_required": repeat_hooks,
            "onboarding_speed_days_max": onboarding_days,
            "changelog_completeness_required": docs_complete,
            "churn_risk_flags_required": churn_flags,
            "onboarding_days_ok": onboarding_days <= 14.0,
        }
        score = 0.85
        passed = repeat_hooks and docs_complete and churn_flags and onboarding_days <= 14.0
        if not repeat_hooks:
            reasons.append("repeat-usage hooks missing")
            score = min(score, 0.5)
            passed = False
        if not docs_complete:
            reasons.append("changelog or docs incomplete")
            score = min(score, 0.5)
        if not churn_flags:
            reasons.append("churn-risk flags missing")
            score = min(score, 0.5)
        if onboarding_days > 14.0:
            reasons.append("onboarding is too slow")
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
