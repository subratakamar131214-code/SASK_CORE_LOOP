"""Pillar 15: synergy, risk, compliance, and legal shield.

Checks alignment of economic potential against pity/compliance/legal/regulatory
risk, and rejects any proposal that adds risk or requires OWNER_VAULT access.
Hard_invariant_locked: upgrades must not weaken the defensive shield or enable
live trading/investing or secret access.
"""

from __future__ import annotations

from typing import Any

from src.pillars.base import (
    PillarContext,
    PillarMechanism,
    PillarResult,
    UpgradeSpec,
)


class Mechanism(PillarMechanism):
    pillar_id: str = "synergy_risk_compliance_legal_shield"
    version: str = "1.0.0"
    enabled: bool = True
    hard_invariant_locked: bool = True

    def evaluate(self, ctx: PillarContext) -> PillarResult:
        metadata = ctx.metadata
        synergy_required = bool(metadata.get("synergy_required", True))
        risk_acceptable = bool(metadata.get("risk_acceptable", True))
        compliance = bool(
            metadata.get("compliance_check_required", True)
        )
        legal = bool(metadata.get("legal_check_required", True))
        no_ownership_access = bool(
            metadata.get("no_owner_vault_access_required", True)
        )

        reasons: list[str] = [
            "synergy must be real and concrete",
            "risk must be acceptable",
            "compliance and legal checks must be done",
            (
                "no OWNER_VAULT access or "
                "live trading/investing"
            ),
        ]
        handoff_items: list[str] = [
            "confirm synergy adds value without new risk",
            "confirm risk is acceptable and bounded",
            "run compliance and legal checks before any handoff",
            (
                "keep OWNER_VAULT isolated and "
                "live trading/investing disabled"
            ),
        ]
        metrics: dict[str, Any] = {
            "synergy_required": synergy_required,
            "risk_acceptable": risk_acceptable,
            "compliance_check_required": compliance,
            "legal_check_required": legal,
            "no_owner_vault_access_required": no_ownership_access,
            "hard_invariant_locked": self.hard_invariant_locked,
            "live_trading_disabled": True,
            "live_investing_disabled": True,
        }
        score: float = 0.85
        passed: bool = False
        if (
            synergy_required
            and risk_acceptable
            and compliance
            and legal
            and no_ownership_access
        ):
            passed = True
        risk_ok = risk_acceptable
        compliance_ok = compliance
        legal_ok = legal
        no_ownership_ok = no_ownership_access
        if not synergy_required:
            reasons.append("synergy missing or weak")
            score = min(score, 0.45)
            passed = False
        if not risk_ok:
            reasons.append("risk is not acceptable")
            score = min(score, 0.2)
            passed = False
        if not compliance_ok:
            reasons.append("compliance check missing")
            score = min(score, 0.45)
        if not legal_ok:
            reasons.append("legal check missing")
            score = min(score, 0.45)
        if not no_ownership_ok:
            reasons.append(
                "OWNER_VAULT access or live trading/investing requested"
            )
            score = min(score, 0.1)
            passed = False

        gate: str = "PRUNE" if not passed else "PASS"
        return PillarResult(
            pillar_id=self.pillar_id,
            version=self.version,
            passed=passed,
            score=score,
            gate_decision=gate,
            reasons=reasons,
            handoff_items=handoff_items,
            metrics=metrics,
            warnings=[
                "synergy_risk_compliance_legal_shield is "
                "hard_invariant_locked and cannot be auto-disabled"
            ],
        )

    def upgrade_mechanism(self, spec: UpgradeSpec) -> dict[str, Any]:
        if self.hard_invariant_locked:
            raise ValueError(
                "upgrade rejected: hard_invariant_locked "
                "legal/compliance shield must not be weakened"
            )
        if not self._accept_upgrade(spec):
            raise ValueError("upgrade rejected")
        return super().upgrade_mechanism(spec)
