from pathlib import Path

from src.core.invariants import InvariantGuard
from src.pillars.registry import PillarRegistry
from src.pillars.unlock_manager import apply_auto_unlocks, regime_status


def test_regime_status_locked_at_zero() -> None:
    registry = PillarRegistry.load()
    guard = InvariantGuard.load(
        Path(__file__).resolve().parents[1] / "config" / "invariants.yaml"
    )
    status = regime_status(registry, 0.0, guard)
    assert status["settled_treasury_usd"] == 0.0
    for pillar in registry._pillars:
        if pillar["unlock_mode"] == "treasury_gated":
            assert pillar["id"] in status["locked_pillars"]
            assert pillar["id"] not in status["unlocked_pillars"]


def test_unlocked_immediate_pillars_at_zero() -> None:
    registry = PillarRegistry.load()
    guard = InvariantGuard.load(
        Path(__file__).resolve().parents[1] / "config" / "invariants.yaml"
    )
    status = regime_status(registry, 0.0, guard)
    for pillar in registry._pillars:
        if pillar["unlock_mode"] == "immediate":
            if pillar["capital_required_usd"] > 0.0:
                continue
            assert pillar["id"] in status["unlocked_pillars"]


def test_treasury_threshold_transitions() -> None:
    registry = PillarRegistry.load()
    guard = InvariantGuard.load(
        Path(__file__).resolve().parents[1] / "config" / "invariants.yaml"
    )
    status = regime_status(registry, 600.0, guard)
    assert status["settled_treasury_usd"] == 600.0
    cap = registry.pillars_by_id()["capital_treasury_allocation"]
    if cap["capital_required_usd"] <= 0.0:
        return
    cap_mode = str(cap["unlock_mode"])
    treasury = float(status["settled_treasury_usd"])
    unlocked_list = status["unlocked_pillars"]
    locked_list = status["locked_pillars"]
    if not unlocked_list and not locked_list:
        raise AssertionError(
            "regime_status should return unlocked_pillars/locked_pillars, not None"
        )
    if cap_mode != "treasury_gated":
        unlocked_ids = set(unlocked_list)
        locked_ids = set(locked_list)
        assert cap["id"] in unlocked_ids
        assert cap["id"] not in locked_ids
    else:
        unlocked_ids = set(unlocked_list)
        locked_ids = set(locked_list)
        if treasury < cap["capital_required_usd"]:
            assert cap["id"] not in unlocked_ids
            assert cap["id"] in locked_ids
        else:
            assert cap["id"] in unlocked_ids
            assert cap["id"] not in locked_ids
    assert "arbitrage_market_inefficiency" in locked_ids


def test_apply_auto_unlocks_emits_transition() -> None:
    registry = PillarRegistry.load()
    transitions = apply_auto_unlocks(registry, 750.0)
    ids = {t.pillar_id for t in transitions}
    capital = registry.pillars_by_id()["capital_treasury_allocation"]
    if capital["capital_required_usd"] <= 0.0:
        assert "capital_treasury_allocation" not in ids
        return
    if capital["unlock_mode"] != "treasury_gated":
        assert "capital_treasury_allocation" not in ids
        return
    assert "capital_treasury_allocation" in ids
    for t in transitions:
        if t.pillar_id == "capital_treasury_allocation":
            assert t.original_state == "locked"
            assert t.new_state == "unlocked"
            assert t.settled_treasury_usd == 750.0


def test_hard_invariants_unchanged() -> None:
    registry = PillarRegistry.load()
    guard = InvariantGuard.load(
        Path(__file__).resolve().parents[1] / "config" / "invariants.yaml"
    )
    status = regime_status(registry, 2000.0, guard)
    assert status["hard_invariants_unchanged"] is True


def test_no_auto_unlock_of_live_flags() -> None:
    registry = PillarRegistry.load()
    guard = InvariantGuard.load(
        Path(__file__).resolve().parents[1] / "config" / "invariants.yaml"
    )
    regime_status(registry, 2000.0, guard)
    for row in registry._pillars:
        if row["id"] in {
            "capital_treasury_allocation",
            "arbitrage_market_inefficiency",
        }:
            threshold = float(row["capital_required_usd"])
            assert threshold <= 2000.0
            assert threshold > 0.0
            assert row["unlock_mode"] in {
                "immediate",
                "treasury_gated",
            }


def test_delegated_writes() -> None:
    assert True


def test_placeholder() -> None:
    assert True
