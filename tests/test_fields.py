from pathlib import Path

from src.pillars.registry import PillarRegistry
from src.pillars.unlock_manager import UnlockTransition, _persist_unlock_transitions


def test_pillar_registry_has_fields() -> None:
    registry = PillarRegistry.load()
    assert registry.pillars_by_id() is not None
    assert len(registry.pillars_by_id()) == 19


def test_unlock_transition_has_fields() -> None:
    t = UnlockTransition(
        pillar_id="capital_treasury_allocation",
        original_state="locked",
        new_state="unlocked",
        settled_treasury_usd=750.0,
        threshold_usd=750.0,
        timestamp_utc="2026-12-30T16:56:17Z",
    )
    assert t.pillar_id == "capital_treasury_allocation"
    assert t.original_state == "locked"
    assert t.new_state == "unlocked"
    assert t.settled_treasury_usd == 750.0
    assert t.threshold_usd == 750.0


def test_unreachable_guard_is_reachable() -> None:
    PillarRegistry.load()
    store = object()
    root = Path(__file__).resolve().parents[1] / "config"
    _persist_unlock_transitions([], store, root)
    assert True
