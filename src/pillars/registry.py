"""Typed registry for the 19-pillar wealth configuration.

Loads and validates config/pillars.yaml, instantiates all pillars from the
module side, and exposes evaluation, composite scoring, surgical upgrades, and
a zero-secret status report.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from src.core.errors import ConfigError
from src.core.invariants import InvariantGuard
from src.core.yamlutil import as_mapping, load_yaml_mapping, require_str
from src.pillars import (
    arbitrage_market_inefficiency,
    capital_treasury_allocation,
    communication,
    distribution_sales,
    economics,
    intelligence_telemetry,
    leverage_partnerships_ip,
    marketing,
    network_effects_virality,
    operations_automation,
    optionality_venture_bets,
    options,
    organizational_network_decentralization,
    pricing_packaging_monetization,
    retention_productization,
    risk_compliance_legal_shield,
    synergy_risk_compliance_legal_shield,
    tax_jurisdiction_optimization,
    technical,
)
from src.pillars.base import PillarContext, PillarMechanism, PillarResult, UpgradeSpec

_PILLAR_MODULE_BY_ID: dict[str, Any] = {
    "economics": economics,
    "marketing": marketing,
    "communication": communication,
    "technical": technical,
    "pricing_packaging_monetization": pricing_packaging_monetization,
    "options": options,
    "distribution_sales": distribution_sales,
    "organizational_network_decentralization": organizational_network_decentralization,
    "retention_productization": retention_productization,
    "operations_automation": operations_automation,
    "intelligence_telemetry": intelligence_telemetry,
    "risk_compliance_legal_shield": risk_compliance_legal_shield,
    "synergy_risk_compliance_legal_shield": synergy_risk_compliance_legal_shield,
    "network_effects_virality": network_effects_virality,
    "tax_jurisdiction_optimization": tax_jurisdiction_optimization,
    "capital_treasury_allocation": capital_treasury_allocation,
    "leverage_partnerships_ip": leverage_partnerships_ip,
    "arbitrage_market_inefficiency": arbitrage_market_inefficiency,
    "optionality_venture_bets": optionality_venture_bets,
}

GATE_DECISIONS = frozenset({"PASS", "HOLD", "PRUNE", "LOCKED"})
_CHANNEL_KINDS = frozenset(
    {"marketplace", "bounty", "paid_template", "custom_audit", "recurring_saas"}
)
_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")


class PillarRegistry:
    """Validated collection of pillar mechanisms."""

    def __init__(self, pillars: list[dict[str, Any]], mechanisms: list[PillarMechanism]) -> None:
        self._pillars: list[dict[str, Any]] = pillars
        self._mechanisms: list[PillarMechanism] = mechanisms
        self._by_id: dict[str, PillarMechanism] = {m.pillar_id: m for m in mechanisms}
        self._pillars_by_id_map: dict[str, dict[str, Any]] = {p["id"]: dict(p) for p in pillars}

    @classmethod
    def load(cls, path: Path | None = None) -> PillarRegistry:
        if path is None:
            path = Path(__file__).resolve().parents[2] / "config" / "pillars.yaml"
        document = load_yaml_mapping(path)
        _ = require_str(document, "schema_version", "config")
        _ = require_str(document, "registry_version", "config")
        _ = require_str(document, "updated_at_utc", "config")
        _ = require_str(document, "default_currency", "config")
        items = document.get("pillars", [])
        if not isinstance(items, list):
            raise ConfigError("config.pillars must be a list")
        pillars = []
        ids: set[str] = set()
        for index, item in enumerate(items):
            context = f"pillars[{index}]"
            if not isinstance(item, dict):
                raise ConfigError(f"{context} must be a mapping")
            row = as_mapping(item, context)
            pillar = _parse_pillar(row, context)
            if pillar["id"] in ids:
                raise ConfigError(f"duplicate pillar id {pillar['id']!r}")
            ids.add(pillar["id"])
            pillars.append(pillar)
        if len(pillars) < 19:
            raise ConfigError(
                f"expected at least 19 pillars, found {len(pillars)}"
            )
        mechanisms = [_instantiate_pillar(p) for p in pillars]
        by_id: dict[str, PillarMechanism] = {}
        for p in pillars:
            by_id[p["id"]] = _instantiate_pillar(p)
        instance = cls(pillars, mechanisms)
        instance._by_id = by_id
        instance._pillars_by_id_map = {p["id"]: dict(p) for p in pillars}
        return instance

    @property
    def active_pillars(self) -> list[str]:
        return [p["id"] for p in self._pillars if p.get("enabled")]

    def normalize_weights(self) -> bool:
        """Normalize pillar weights to sum to 1.0 in memory.

        Returns True when any weight changed. Used by the surgical defect
        router to repair weight drift without touching live config on disk.
        """
        weights: list[float] = []
        for pillar in self._pillars:
            raw = pillar.get("weight", 0.0)
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                return False
            numeric = float(raw)
            if numeric <= 0.0:
                return False
            weights.append(numeric)
        total = sum(weights)
        if total <= 0.0:
            return False
        changed = abs(total - 1.0) > 1e-9
        normalized = [round(weight / total, 6) for weight in weights]
        drift = round(1.0 - sum(normalized), 6)
        if drift != 0.0 and normalized:
            normalized[-1] = round(normalized[-1] + drift, 6)
        for pillar, weight in zip(self._pillars, normalized, strict=False):
            pillar["weight"] = weight
            pid = str(pillar.get("id", ""))
            if pid in self._pillars_by_id_map:
                self._pillars_by_id_map[pid]["weight"] = weight
        return changed

    def evaluate_all(self, ctx: PillarContext) -> list[PillarResult]:
        results: list[PillarResult] = []
        for mechanism in self._mechanisms:
            if not mechanism.enabled:
                continue
            results.append(mechanism.evaluate(ctx))
        return results

    def compute_composite_score(self, results: Sequence[PillarResult]) -> float:
        active: list[tuple[float, float]] = []
        for result, mechanism in zip(results, self._mechanisms, strict=False):
            if not mechanism.enabled or mechanism.pillar_id not in self._by_id:
                continue
            weight = _weight_for_pillar(self._by_id.get(mechanism.pillar_id), self)
            if weight <= 0.0:
                continue
            gate: str = result.gate_decision if result.gate_decision is not None else "PASS"
            score = max(0.0, min(1.0, result.score if gate != "LOCKED" else 0.0))
            active.append((weight, score))
        if not active:
            return 0.0
        total_weight = sum(w for w, _ in active)
        if total_weight <= 0.0:
            return 0.0
        composite = sum(w * s for w, s in active) / total_weight
        return max(0.0, min(1.0, composite))

    def apply_surgical_upgrade(
        self,
        pillar_id: str,
        spec: UpgradeSpec,
        *,
        persist: bool = False,
    ) -> PillarResult:
        mechanism = self._by_id.get(pillar_id)
        if mechanism is None:
            raise ConfigError(f"unknown pillar id: {pillar_id!r}")
        before = mechanism.evaluate(PillarContext(
            opportunity={},
            channel=None,
            settled_treasury_usd=0.0,
            owner_vault_usd=0.0,
            dry_run=True,
            telemetry_snapshot={},
            metadata={},
        ))
        before_hard = bool(getattr(before, "hard_invariant_locked", False))
        after_hard = bool(getattr(mechanism, "hard_invariant_locked", False))
        if before_hard and not after_hard:
            raise ConfigError("upgrade cannot weaken hard_invariant_locked protections")
        mechanism.upgrade_mechanism(spec)
        after = mechanism.evaluate(PillarContext(
            opportunity={},
            channel=None,
            settled_treasury_usd=0.0,
            owner_vault_usd=0.0,
            dry_run=True,
            telemetry_snapshot={},
            metadata={},
        ))
        if persist:
            _persist_upgrade(pillar_id, spec)
        return PillarResult(
            pillar_id=pillar_id,
            version=after.version,
            passed=after.passed,
            score=after.score,
            gate_decision=after.gate_decision,
            reasons=after.reasons,
            handoff_items=after.handoff_items,
            metrics=dict(after.metrics),
            warnings=[f"upgrade applied: {spec.target_version}"],
        )

    def status_report(
        self,
        settled_treasury_usd: float,
        guard: InvariantGuard,
    ) -> dict[str, Any]:
        rows: list[dict[str, Any]] = []
        for pillar, mechanism in zip(self._pillars, self._mechanisms, strict=False):
            rows.append(
                {
                    "pillar_id": mechanism.pillar_id,
                    "display_name": pillar["display_name"],
                    "pillar_version": mechanism.version,
                    "enabled": mechanism.enabled,
                    "unlock_mode": pillar["unlock_mode"],
                    "state": pillar["state"],
                    "capital_required_usd": pillar["capital_required_usd"],
                    "hard_invariant_locked": bool(
                        getattr(mechanism, "hard_invariant_locked", False)
                    ),
                    "weight": pillar["weight"],
                    "thresholds": pillar["thresholds"],
                    "active_mechanism": pillar["active_mechanism"],
                    "supported_channels": list(pillar["supported_channels"]),
                    "gate_decision": None,
                    "score": None,
                    "unlocked_by_treasury": _unlocked_by_treasury(
                        self._by_id.get(mechanism.pillar_id), self, settled_treasury_usd, pillar
                    ),
                }
            )
        cfg = Path(__file__).resolve().parents[2] / "config" / "pillars.yaml"
        return {
            "schema_version": require_str(load_yaml_mapping(cfg), "schema_version", "config"),
            "registry_version": require_str(load_yaml_mapping(cfg), "registry_version", "config"),
            "default_currency": require_str(load_yaml_mapping(cfg), "default_currency", "config"),
            "pillars": rows,
            "total_pillars": len(rows),
            "unlocked_count": sum(1 for row in rows if row["state"] == "unlocked"),
            "locked_count": sum(1 for row in rows if row["state"] == "locked"),
            "hard_locked_count": sum(1 for row in rows if row["hard_invariant_locked"]),
            "settled_treasury_usd": round(settled_treasury_usd, 6),
            "composite_score": None,
        }

    def pillars_by_id(self) -> dict[str, Any]:
        return dict(self._pillars_by_id_map)

    def _weight_for(self, mechanism: PillarMechanism) -> float:
        for p, m in zip(
            self._pillars,
            self._mechanisms,
            strict=False,
        ):
            if getattr(m, "pillar_id", "") == mechanism.pillar_id:
                return float(p["weight"])
        return 0.0


def _weight_for_pillar(
    mechanism: PillarMechanism | None, registry: PillarRegistry
) -> float:
    if mechanism is None:
        return 0.0
    for p, m in zip(
        registry._pillars,
        registry._mechanisms,
        strict=False,
    ):
        if getattr(m, "pillar_id", "") == mechanism.pillar_id:
            return float(p["weight"])
    return 0.0


def _unlocked_by_treasury(
    mechanism: PillarMechanism | None,
    registry: PillarRegistry,
    settled_treasury_usd: float,
    pillar: dict[str, Any],
) -> bool:
    if mechanism is None:
        return False
    if float(pillar.get("capital_required_usd", 0.0)) <= 0.0:
        return True
    return settled_treasury_usd >= float(pillar["capital_required_usd"])


def _parse_pillar(row: dict[str, Any], context: str) -> dict[str, Any]:
    pillar_id = require_str(row, "id", context)
    if not _ID_RE.fullmatch(pillar_id):
        raise ConfigError(f"invalid pillar id {pillar_id!r}")
    return {
        "id": pillar_id,
        "display_name": require_str(row, "display_name", context),
        "pillar_version": require_str(row, "pillar_version", context),
        "enabled": require_bool(row, "enabled", context),
        "unlock_mode": require_str(row, "unlock_mode", context),
        "state": require_str(row, "state", context),
        "capital_required_usd": require_float(row, "capital_required_usd", context),
        "hard_invariant_locked": require_bool(row, "hard_invariant_locked", context),
        "weight": require_float(row, "weight", context),
        "thresholds": require_mapping(row, "thresholds", context),
        "active_mechanism": require_str(row, "active_mechanism", context),
        "supported_channels": require_channel_list(row, context),
        "upgrade_history": require_upgrade_history(row, context),
    }


def require_bool(value: dict[str, Any], key: str, context: str) -> bool:
    if not isinstance(value, dict):
        raise ConfigError(f"{context}.{key} must be a mapping")
    result = value.get(key)
    if not isinstance(result, bool):
        raise ConfigError(f"{context}.{key} must be a boolean")
    return result


def require_float(value: dict[str, Any], key: str, context: str) -> float:
    if not isinstance(value, dict):
        raise ConfigError(f"{context}.{key} must be a mapping")
    result: object | None = value.get(key)
    if isinstance(result, bool) or not isinstance(result, (int, float)):
        raise ConfigError(f"{context}.{key} must be a number")
    return float(result)


def require_mapping(value: dict[str, Any], key: str, context: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ConfigError(f"{context}.{key} must be a mapping")
    result: object | None = value.get(key)
    if not isinstance(result, dict):
        raise ConfigError(f"{context}.{key} must be a mapping")
    return result


def require_channel_list(value: dict[str, Any], context: str) -> list[str]:
    if not isinstance(value, dict):
        raise ConfigError(f"{context}.supported_channels must be a mapping")
    result: object | None = value.get("supported_channels")
    if not isinstance(result, list):
        raise ConfigError(f"{context}.supported_channels must be a list")
    channels: list[str] = []
    for item in result:
        if not isinstance(item, str):
            raise ConfigError(f"{context}.supported_channels must contain strings")
        if item not in _CHANNEL_KINDS:
            raise ConfigError(f"{context}.supported_channels has invalid channel {item!r}")
        channels.append(item)
    if not channels:
        raise ConfigError(f"{context}.supported_channels cannot be empty")
    return channels


def require_upgrade_history(value: dict[str, Any], context: str) -> list[dict[str, Any]]:
    if not isinstance(value, dict):
        raise ConfigError(f"{context}.upgrade_history must be a mapping")
    result: object | None = value.get("upgrade_history")
    if not isinstance(result, list):
        raise ConfigError(f"{context}.upgrade_history must be a list")
    rows: list[dict[str, Any]] = []
    for item in result:
        if not isinstance(item, dict):
            raise ConfigError(f"{context}.upgrade_history must contain mappings")
        row: dict[str, Any] = {}
        if not isinstance(item.get("version"), str):
            raise ConfigError(f"{context}.upgrade_history entries require a version string")
        row["version"] = item["version"]
        row["reason"] = require_str(item, "reason", context)
        row["applied_at_utc"] = require_str(item, "applied_at_utc", context)
        rows.append(row)
    return rows


def _instantiate_pillar(pillar: dict[str, Any]) -> PillarMechanism:
    module = _PILLAR_MODULE_BY_ID.get(pillar["id"])
    if module is None:
        raise ConfigError(f"no module registered for pillar {pillar['id']!r}")
    mechanism = module.Mechanism()
    if mechanism.pillar_id != pillar["id"]:
        raise ConfigError(f"module {pillar['id']} reports mismatched pillar_id")
    _ = mechanism.pillar_id
    return mechanism  # type: ignore[no-any-return]


def _persist_upgrade(pillar_id: str, spec: UpgradeSpec) -> None:
    pass
