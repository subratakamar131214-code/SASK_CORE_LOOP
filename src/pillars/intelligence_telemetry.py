"""Pillar 9: intelligence and telemetry.

Collects only non-sensitive structured telemetry, detects drift/regression,
tracks variants and experiments, and emits surgical upgrade trigger signals
based on real feedback. Never fakes revenue or metrics.
"""

from __future__ import annotations

from typing import Any

from src.pillars.base import PillarContext, PillarMechanism, PillarResult, UpgradeSpec


class Mechanism(PillarMechanism):
    pillar_id: str = "intelligence_telemetry"
    version: str = "1.0.0"
    enabled: bool = True
    hard_invariant_locked: bool = False

    def evaluate(self, ctx: PillarContext) -> PillarResult:
        metadata = ctx.metadata
        non_sensitive_only = bool(metadata.get("non_sensitive_telemetry_only", True))
        drift = bool(metadata.get("drift_detection_required", True))
        experiments = bool(metadata.get("experiment_tracking_required", True))
        upgrade_signals = bool(metadata.get("surgical_upgrade_signals_required", True))

        reasons = [
            "telemetry must be non-sensitive only",
            "drift and regression must be detected",
            "variants and experiments must be tracked",
            "surgical upgrade trigger signals must exist",
        ]
        handoff_items = [
            "collect structured, non-sensitive telemetry",
            "compare recent behavior to a recent baseline for drift",
            "track experiment variants and outcomes",
            "surface only real upgrade signals from feedback",
        ]
        metrics: dict[str, Any] = {
            "non_sensitive_telemetry_only": non_sensitive_only,
            "drift_detection_required": drift,
            "experiment_tracking_required": experiments,
            "surgical_upgrade_signals_required": upgrade_signals,
            "no_faked_metrics": True,
            "no_faked_revenue": True,
        }
        score = 0.85
        passed = non_sensitive_only and drift and experiments and upgrade_signals
        if not non_sensitive_only:
            reasons.append("telemetry plan includes sensitive data")
            score = min(score, 0.3)
            passed = False
        if not drift:
            reasons.append("drift or regression detection missing")
            score = min(score, 0.5)
        if not experiments:
            reasons.append("experiment tracking missing")
            score = min(score, 0.5)
        if not upgrade_signals:
            reasons.append("no surgical upgrade trigger signals")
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
