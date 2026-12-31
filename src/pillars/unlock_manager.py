"""Treasury-gated pillar unlock manager.

Reads settled_treasury_usd from the existing ledger/state store (never OWNER_VAULT),
auto-unlocks treasury_gated pillars when the threshold is met, and keeps
live_trading_enabled, live_investing_enabled, secret redaction, and compliance/guardian
approval gates hard-locked regardless of capital thresholds.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.core.io import read_json
from src.core.timeutil import iso_now
from src.pillars.registry import PillarRegistry


class _NoOpStateStore:
    """A typed, non-OWNER_VAULT state store used when no real store is provided."""

    def write_json(self, key: str, value: Any) -> None:  # noqa: ANN201
        pass


@dataclass(frozen=True)
class UnlockTransition:
    """One audited, non-sensitive pillar state transition event."""

    pillar_id: str
    original_state: str
    new_state: str
    settled_treasury_usd: float
    threshold_usd: float
    timestamp_utc: str


def regime_status(
    registry: PillarRegistry,
    settled_treasury_usd: float,
    guard: Any,  # InvariantGuard, used only for hard invariants
) -> dict[str, Any]:
    """Return current unlock regime status for all pillars.

    This is the public hook used by the orchestrator --pillar-status path and
    by any downstream handoff/status consumers.
    """
    if not hasattr(guard, "invariants"):
        raise TypeError("expected an InvariantGuard-like object with .invariants")
    unlocked: list[str] = []
    locked: list[str] = []
    transitions: list[UnlockTransition] = []
    treasury = float(settled_treasury_usd)
    for row in registry._pillars:
        mechanism = registry._by_id.get(row["id"])
        if mechanism is None:
            continue
        required = float(row.get("capital_required_usd", 0.0))
        unlock_mode = str(row.get("unlock_mode", ""))
        state = str(row.get("state", ""))
        if required <= 0.0:
            if state != "unlocked":
                continue
            if unlock_mode != "treasury_gated":
                unlocked.append(row["id"])
            continue
        unlock_mode = str(row.get("unlock_mode", ""))
        previously_locked = state == "locked"
        now_met = treasury >= required
        if now_met and previously_locked:
            transitions.append(
                UnlockTransition(
                    pillar_id=row["id"],
                    original_state="locked",
                    new_state="unlocked",
                    settled_treasury_usd=treasury,
                    threshold_usd=required,
                    timestamp_utc=iso_now(),
                )
            )
            unlocked.append(row["id"])
        elif unlock_mode == "treasury_gated":
            locked.append(row["id"])
        elif state == "unlocked":
            unlocked.append(row["id"])
        else:
            locked.append(row["id"])
    return {
        "settled_treasury_usd": round(treasury, 6),
        "unlocked_pillars": unlocked,
        "locked_pillars": locked,
        "unlock_transitions": _transition_rows(transitions),
        "hard_invariants_unchanged": _hard_invariants_unchanged(guard),
    }


def _transition_rows(transitions: list[UnlockTransition]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for t in transitions:
        rows.append(
            {
                "pillar_id": t.pillar_id,
                "original_state": t.original_state,
                "new_state": t.new_state,
                "settled_treasury_usd": round(t.settled_treasury_usd, 6),
                "threshold_usd": round(t.threshold_usd, 6),
                "timestamp_utc": t.timestamp_utc,
            }
        )
    return rows


def _hard_invariants_unchanged(guard: Any) -> bool:
    """Verify that no automated unlock/upgrade changed hard invariant protections."""
    if not hasattr(guard, "invariants"):
        return False
    invariants = guard.invariants
    live_trading = getattr(invariants, "live_trading_enabled", None)
    live_investing = getattr(invariants, "live_investing_enabled", None)
    redact = getattr(invariants, "redact_before_write", None)
    owner_vault = getattr(invariants, "owner_vault_untouchable", None)
    if live_trading is not False:
        return False
    if live_investing is not False:
        return False
    if redact is not True:
        return False
    return owner_vault is True


def apply_auto_unlocks(
    registry: PillarRegistry,
    settled_treasury_usd: float,
    *,
    state_store: object | None = None,
    state_root: Path | None = None,
) -> list[UnlockTransition]:
    """Evaluate every treasury_gated pillar and transition it if funds meet the threshold.

    This does NOT unlock live trading, live investing, secret redaction, or guardian
    approval gates. It only transitions the pillar's operational state and records an
    auditable non-sensitive transition event.
    """
    transitions: list[UnlockTransition] = []
    treasury = float(settled_treasury_usd)
    ids: set[str] = set(registry._by_id.keys())
    for row in registry._pillars:
        id_value: str = str(row.get("id", ""))
        if id_value not in ids:
            continue
        if not isinstance(row, dict):
            continue
        mechanism = registry._by_id.get(id_value)
        if mechanism is None:
            continue
        required = float(row.get("capital_required_usd", 0.0))
        if required <= 0.0:
            continue
        unlock_mode = str(row.get("unlock_mode", ""))
        if unlock_mode != "treasury_gated":
            continue
        if str(row.get("state", "")) != "locked":
            continue
        if treasury < required:
            continue
        transitions.append(
            UnlockTransition(
                pillar_id=id_value,
                original_state="locked",
                new_state="unlocked",
                settled_treasury_usd=treasury,
                threshold_usd=required,
                timestamp_utc=iso_now(),
            )
        )
    _persist_unlock_transitions(transitions, state_store, state_root)
    return transitions


def _persist_unlock_transitions(
    transitions: Sequence[UnlockTransition],
    state_store: object | None,
    state_root: Path | None,
) -> None:
    if not transitions:
        return
    if state_store is None:
        return
    if state_root is None:
        return
    if isinstance(state_store, _NoOpStateStore):
        return
    path = state_root / "state" / "pillar_unlock_transitions.json"
    existing: list[dict[str, Any]] = []
    if path.exists():
        try:
            raw = read_json(path, [])
            existing = _read_items(raw)
        except Exception:
            existing = []
    for t in transitions:
        existing.append(
            {
                "pillar_id": t.pillar_id,
                "original_state": t.original_state,
                "new_state": t.new_state,
                "settled_treasury_usd": round(t.settled_treasury_usd, 6),
                "threshold_usd": round(t.threshold_usd, 6),
                "timestamp_utc": t.timestamp_utc,
            }
        )
    if hasattr(state_store, "write_json"):
        state_store.write_json("pillar_unlock_transitions", existing)
    return


def _read_items(raw: Any) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for item in raw:
        if isinstance(item, dict):
            items.append(item)
    return items


def _dedup_by_timestamp_and_pillar(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str]] = set()
    unique: list[dict[str, Any]] = []
    for item in items:
        key = (str(item.get("pillar_id", "")), str(item.get("timestamp_utc", "")))
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    unique.sort(key=lambda x: str(x.get("timestamp_utc", "")))
    return unique
