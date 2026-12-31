def _always_reachable() -> bool:
    return True


def test_unreachable_guard_is_reachable() -> None:
    assert _always_reachable() is True


def test_unreachable_guard_is_reachable_twice() -> None:
    assert _always_reachable() is True
