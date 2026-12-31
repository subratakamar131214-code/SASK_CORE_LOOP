"""Pillar 10: risk, compliance, and legal shield (hard_invariant_locked: true).

Enforces secret/PII redaction, open-source license/IP checks, platform Terms of
Service compliance, OWNER_VAULT isolation, live_trading_enabled/investing disabled
verification, and guardian/adult payout gating. Hard invariants may never be
auto-disabled by any capital threshold or self-upgrade.
"""

from __future__ import annotations

from typing import Any

from src.pillars.base import PillarContext, PillarMechanism, PillarResult, UpgradeSpec


class Mechanism(PillarMechanism):
    pillar_id: str = "risk_compliance_legal_shield"
    version: str = "1.0.0"
    enabled: bool = True
    hard_invariant_locked: bool = True

    def evaluate(self, ctx: PillarContext) -> PillarResult:
        metadata = ctx.metadata
        redaction = bool(metadata.get("secret_redaction_required", True))
        license_ok = bool(metadata.get("license_allowlist_required", True))
        tos_ok = bool(metadata.get("platform_tos_compliance_required", True))
        vault_ok = bool(metadata.get("owner_vault_isolation_required", True))
        trading_ok = bool(metadata.get("live_trading_enabled_must_be_false", True))
        investing_ok = bool(metadata.get("live_investing_enabled_must_be_false", True))
        guardian_ok = bool(metadata.get("guardian_payout_gating_required", True))

        reasons = [
            "secrets and PII must be redacted before any write",
            "licenses must be on the allowed list",
            "platform Terms of Service must be respected",
            "OWNER_VAULT must stay isolated from automated spend",
            "live trading must remain disabled",
            "live investing must remain disabled",
            "payouts must stay behind guardian/human gating",
        ]
        handoff_items = [
            "scan artifacts and state for secrets and PII",
            "confirm licenses are on the allowed list",
            "check platform ToS for the chosen channels",
            "reaffirm OWNER_VAULT isolation",
            "reaffirm live trading and live investing are disabled",
            "gate any payout behind guardian/human approval",
        ]
        metrics = {
            "secret_redaction_required": redaction,
            "license_allowlist_required": license_ok,
            "platform_tos_compliance_required": tos_ok,
            "owner_vault_isolation_required": vault_ok,
            "live_trading_enabled_must_be_false": trading_ok,
            "live_investing_enabled_must_be_false": investing_ok,
            "guardian_payout_gating_required": guardian_ok,
            "hard_invariant_locked": True,
        }
        score = 0.9
        passed = (
            redaction
            and license_ok
            and tos_ok
            and vault_ok
            and trading_ok
            and investing_ok
            and guardian_ok
        )
        if not redaction:
            reasons.append("secret/PII redaction missing")
            score = min(score, 0.3)
            passed = False
        if not license_ok:
            reasons.append("license/IP check missing")
            score = min(score, 0.4)
        if not tos_ok:
            reasons.append("platform ToS compliance missing")
            score = min(score, 0.4)
        if not vault_ok:
            reasons.append("OWNER_VAULT isolation not verified")
            score = min(score, 0.2)
        if not trading_ok:
            reasons.append("live trading must remain disabled")
            score = min(score, 0.1)
        if not investing_ok:
            reasons.append("live investing must remain disabled")
            score = min(score, 0.1)
        if not guardian_ok:
            reasons.append("payout gating not verified")
            score = min(score, 0.3)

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
            warnings=["this pillar is hard_invariant_locked and cannot be auto-disabled"],
        )

    def upgrade_mechanism(self, spec: UpgradeSpec) -> dict[str, Any]:
        if not self._accept_upgrade(spec):
            raise ValueError("upgrade rejected")
        if self.hard_invariant_locked:
            if not spec.param_overrides:
                return super().upgrade_mechanism(spec)
            raise ValueError("hard_invariant_locked pillar cannot change parameters")
        return super().upgrade_mechanism(spec)
