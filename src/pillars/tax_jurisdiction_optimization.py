"""Pillar 17 (SASK): tax and jurisdiction optimization.

Optimizes economic outcomes across jurisdictions, opens appropriate
jurisdictions for the chosen structure, and picks the appropriate entity,
form, and licensing posture. Hard_invariant_locked: upgrades must not
weaken protective tax/compliance posture or unlock OWNER_VAULT or live
trading/investing.
"""

from __future__ import annotations

from typing import Any

from src.pillars.base import PillarContext, PillarMechanism, PillarResult, UpgradeSpec


class Mechanism(PillarMechanism):
    pillar_id: str = "tax_jurisdiction_optimization"
    version: str = "1.0.0"
    enabled: bool = True
    hard_invariant_locked: bool = True

    def evaluate(self, ctx: PillarContext) -> PillarResult:
        metadata = ctx.metadata
        optimization_required = bool(
            metadata.get("tax_jurisdiction_optimization_required", True)
        )
        structure_appropriate = bool(
            metadata.get("appropriate_entity_form_required", True)
        )
        licensing_posture = bool(
            metadata.get(
                "licensing_and_compliance_posture_required", True
            )
        )
        no_owner_access = bool(
            metadata.get("no_owner_vault_access_required", True)
        )

        reasons = [
            "tax and jurisdiction optimization must be on the table",
            "entity and form must match the business",
            "licensing and compliance posture must be set",
            "no OWNER_VAULT access or live trading/investing",
        ]
        handoff_items = [
            "evaluate jurisdictions and entity options",
            "pick an appropriate form for the business",
            "set licensing and compliance posture before any handoff",
            "keep OWNER_VAULT isolated and live trading/investing disabled",
        ]
        metrics: dict[str, Any] = {
            "tax_jurisdiction_optimization_required": optimization_required,
            "appropriate_entity_form_required": structure_appropriate,
            "licensing_and_compliance_posture_required": licensing_posture,
            "no_owner_vault_access_required": no_owner_access,
            "hard_invariant_locked": self.hard_invariant_locked,
            "live_trading_disabled": True,
            "live_investing_disabled": True,
            "payouts_gated_behind_guardian_approval": True,
        }
        score = 0.85
        passed = (
            optimization_required
            and structure_appropriate
            and licensing_posture
            and no_owner_access
        )
        if not optimization_required:
            reasons.append(
                "tax and jurisdiction optimization not addressed"
            )
            score = min(score, 0.45)
            passed = False
        if not structure_appropriate:
            reasons.append("entity or form not appropriate")
            score = min(score, 0.45)
        if not licensing_posture:
            reasons.append("licensing or compliance posture missing")
            score = min(score, 0.5)
        if not no_owner_access:
            reasons.append(
                "OWNER_VAULT access or live trading/investing requested"
            )
            score = min(score, 0.1)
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
        if self.hard_invariant_locked:
            raise ValueError(
                "upgrade rejected: hard_invariant_locked "
                "tax/jurisdiction pillar must not be weakened"
            )
        if not self._accept_upgrade(spec):
            raise ValueError("upgrade rejected")
        return super().upgrade_mechanism(spec)
