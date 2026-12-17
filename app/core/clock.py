"""The app's clock. ``now()`` is real UTC time unless the test hook froze it.

Routes call ``now()`` and pass the value down; domain, runner and gmail code never read the
system clock (INTERNAL_INTERFACES conventions).
"""

from __future__ import annotations

from datetime import UTC, datetime

__all__ = ["now", "set_now"]

_frozen: datetime | None = None


def now() -> datetime:
    """The current time, timezone-aware UTC. Frozen at the value given to ``set_now`` if one was."""
    return _frozen if _frozen is not None else datetime.now(UTC)


def set_now(value: datetime | None) -> None:
    """Test hook only: freeze the clock at ``value`` (timezone-aware), or ``None`` to use real time."""
    global _frozen
    if value is None:
        _frozen = None
        return
    if value.tzinfo is None:
        raise ValueError("the test clock needs a timezone-aware time")
    _frozen = value.astimezone(UTC)
