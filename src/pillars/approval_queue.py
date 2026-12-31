"""Approval queue state for human-reviewed pillar upgrades.

Tracks pending approval packets and their classification without any secrets.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from src.pillars.hybrid_upgrader import list_pending, staging_dir

PENDING_KEY = "pending_approval_packets"


def pending_count(root: Path) -> int:
    """Return the number of pending approval packets."""
    return len(list_pending(root))


def pending_packets(root: Path) -> list[dict[str, Any]]:
    """Return the list of pending approval packet summaries."""
    return list_pending(root)


def clear_pending(root: Path) -> int:
    """Remove processed packets. Returns count removed."""
    staging = staging_dir(root)
    count = 0
    if staging.exists():
        for path in staging.glob("*.upgrade.json"):
            try:
                path.unlink()
                count += 1
            except Exception:  # noqa
                continue
    return count
