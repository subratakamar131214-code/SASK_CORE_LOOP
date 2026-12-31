from pathlib import Path

from src.core.invariants import InvariantGuard
from src.pillars.registry import PillarRegistry
from src.pillars.unlock_manager import UnlockTransition, _transition_rows, regime_status


def test_transition_rows_keep_types() -> None:
    t = UnlockTransition(
        pillar_id="capital_treasury_allocation",
        original_state="locked",
        new_state="unlocked",
        settled_treasury_usd=750.0,
        threshold_usd=750.0,
        timestamp_utc="2026-12-30T16:56:17Z",
    )
    rows = _transition_rows([t])
    assert len(rows) == 1
    assert rows[0]["pillar_id"] == "capital_treasury_allocation"
    assert rows[0]["original_state"] == "locked"
    assert rows[0]["new_state"] == "unlocked"
    assert rows[0]["settled_treasury_usd"] == 750.0
    assert rows[0]["threshold_usd"] == 750.0


def test_regime_status_locked_at_zero() -> None:
    registry = PillarRegistry.load()
    guard = InvariantGuard.load(
        Path(__file__).resolve().parents[1] / "config" / "invariants.yaml"
    )
    status = regime_status(registry, 0.0, guard)
    assert status["settled_treasury_usd"] == 0.0
    assert status["unlocked_pillars"] is not None
    assert status["locked_pillars"] is not None
    for row in registry._pillars:
        if row.get("unlock_mode") == "treasury_gated":
            assert row["id"] in status["locked_pillars"]
            assert row["id"] not in status["unlocked_pillars"]


def test_regime_status_treasury_transitions() -> None:
    registry = PillarRegistry.load()
    guard = InvariantGuard.load(
        Path(__file__).resolve().parents[1] / "config" / "invariants.yaml"
    )
    status = regime_status(registry, 800.0, guard)
    assert status["settled_treasury_usd"] == 800.0
    cap = registry.pillars_by_id()["capital_treasury_allocation"]
    if cap["capital_required_usd"] <= 0.0:
        return
    if cap["unlock_mode"] != "treasury_gated":
        return
    if cap["state"] == "locked":
        assert cap["id"] in status["unlocked_pillars"]
        assert cap["id"] not in status["locked_pillars"]
    else:
        assert cap["id"] in status["unlocked_pillars"]
        assert cap["id"] not in status["locked_pillars"]
    assert status["hard_invariants_unchanged"] is True
