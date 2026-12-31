"""Pillar 8: operations and automation hygiene.

Enforces idempotency, workflow concurrency safety, retry/backoff bounds,
deterministic fallback when free-tier LLMs fail or rate-limit, and
60-day GitHub Actions inactivity hygiene.
"""

from __future__ import annotations

from typing import Any

from src.pillars.base import PillarContext, PillarMechanism, PillarResult, UpgradeSpec


class Mechanism(PillarMechanism):
    pillar_id: str = "operations_automation"
    version: str = "1.0.0"
    enabled: bool = True
    hard_invariant_locked: bool = False

    def evaluate(self, ctx: PillarContext) -> PillarResult:
        metadata = ctx.metadata
        idempotency = bool(metadata.get("idempotency_required", True))
        concurrency = bool(metadata.get("workflow_concurrency_safety_required", True))
        backoff_max = float(metadata.get("retry_backoff_max_seconds", 20.0))
        deterministic_fallback = bool(metadata.get("deterministic_fallback_required", True))
        heartbeat_days = float(metadata.get("heartbeat_inactivity_days_max", 60.0))

        backoff_ok = backoff_max <= 20.0
        heartbeat_ok = heartbeat_days <= 60.0

        backtrack_budget = float(metadata.get("backtrack_budget_max_seconds", 300.0))
        backtrack_ok = backtrack_budget <= 300.0

        reasons = [
            "workflows must be idempotent",
            "concurrency must be safe",
            "retry and backoff must stay within bounds",
            "deterministic fallback must exist for LLM failures or rate limits",
            "heartbeat must not go stale for more than 60 days",
        ]
        handoff_items = [
            "make workflow steps idempotent",
            "guard concurrent runs and state transitions",
            "bound retries and backoff to avoid runaway calls",
            "add deterministic fallback paths",
            "keep GitHub Actions heartbeat fresh within 60 days",
        ]
        metrics: dict[str, Any] = {
            "idempotency_required": idempotency,
            "workflow_concurrency_safety_required": concurrency,
            "retry_backoff_max_seconds": backoff_max,
            "deterministic_fallback_required": deterministic_fallback,
            "heartbeat_inactivity_days_max": heartbeat_days,
            "backtrack_budget_max_seconds": backtrack_budget,
            "backoff_ok": backoff_ok,
            "heartbeat_ok": heartbeat_ok,
            "backtrack_ok": backtrack_ok,
        }
        score = 0.85
        passed = (
            idempotency
            and concurrency
            and backoff_ok
            and deterministic_fallback
            and heartbeat_ok
        )
        if not idempotency:
            reasons.append("idempotency not enforced")
            score = min(score, 0.5)
            passed = False
        if not concurrency:
            reasons.append("workflow concurrency safety missing")
            score = min(score, 0.5)
        if not backoff_ok:
            reasons.append("retry backoff exceeds the allowed bound")
            score = min(score, 0.5)
        if not deterministic_fallback:
            reasons.append("no deterministic fallback for LLM outages")
            score = min(score, 0.45)
        if not heartbeat_ok:
            reasons.append("heartbeat may go stale beyond 60 days")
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
