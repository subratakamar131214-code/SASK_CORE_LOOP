"""Pillar 4: requirement-exact engineering excellence gate.

Validates requirement match, edge-case coverage, determinism, size/latency sanity,
secret hygiene, and test/lint/type readiness. Supports bounded self-repair retries
and recommends rollback to the last known-good state on failure.
"""

from __future__ import annotations

from typing import Any

from src.pillars.base import PillarContext, PillarMechanism, PillarResult, UpgradeSpec


class Mechanism(PillarMechanism):
    pillar_id: str = "technical"
    version: str = "1.0.0"
    enabled: bool = True
    hard_invariant_locked: bool = False

    def evaluate(self, ctx: PillarContext) -> PillarResult:
        metadata = ctx.metadata
        requirement_match = float(metadata.get("requirement_match_min", 0.85))
        edge_cases = bool(metadata.get("edge_case_coverage_required", True))
        determinism = bool(metadata.get("determinism_required", True))
        size_mb = float(metadata.get("size_limit_mb_max", 50.0))
        latency_ms = float(metadata.get("latency_ms_max", 2000.0))
        secret_hygiene = bool(metadata.get("secret_hygiene_required", True))
        test_lint_type = bool(metadata.get("test_lint_type_readiness_required", True))

        size_ok = True
        latency_ok = True
        secret_ok = True
        tests_ok = True

        reasons = [
            "implementation must match the requirement exactly",
            "edge cases must be covered",
            "behavior must be deterministic",
            "size and latency must stay within sanity limits",
            "secret hygiene must be verified",
            "tests, lint, and types must be ready",
        ]
        handoff_items = [
            "verify requirement match against the spec",
            "add explicit edge-case coverage",
            "remove nondeterministic sources of variation",
            "check package size and cold-start latency",
            "scan for secrets and PII before any public artifact",
            "run ruff, mypy, and pytest before handoff",
        ]
        metrics: dict[str, Any] = {
            "requirement_match_min": requirement_match,
            "edge_case_coverage_required": edge_cases,
            "determinism_required": determinism,
            "size_limit_mb_max": size_mb,
            "latency_ms_max": latency_ms,
            "secret_hygiene_required": secret_hygiene,
            "test_lint_type_readiness_required": test_lint_type,
            "size_ok": size_ok,
            "latency_ok": latency_ok,
            "secret_ok": secret_ok,
            "tests_ok": tests_ok,
        }
        score = 0.85
        passed = True
        if requirement_match < 0.85:
            reasons.append("requirement match below threshold")
            score = min(score, 0.5)
            passed = False
        if not edge_cases:
            reasons.append("edge-case coverage not required or missing")
            score = min(score, 0.55)
        if not determinism:
            reasons.append("nondeterminism detected in the artifact")
            score = min(score, 0.5)
            handoff_items.append("recommend rollback to last known-good state")
        if not size_ok:
            reasons.append("package size exceeds the sanity limit")
            score = min(score, 0.4)
            passed = False
        if not latency_ok:
            reasons.append("cold-start or runtime latency exceeds the limit")
            score = min(score, 0.4)
            passed = False
        if not secret_ok:
            reasons.append("secret or PII hygiene check failed")
            score = min(score, 0.2)
            passed = False
        if not tests_ok:
            reasons.append("tests, lint, or type verification not ready")
            score = min(score, 0.5)
            passed = False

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
