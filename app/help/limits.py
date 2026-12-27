"""How often one account or address may use the help assistant (in memory), and one account and everyone together
may ask it in a day.

The day's counts are kept in the database, because the app sleeps when nobody uses it and would forget.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

__all__ = ["DAILY_PER_ACCOUNT", "DAILY_QUESTIONS", "EVERYONE", "Limiter", "take_daily"]

#: Questions (and drafts) a day for everyone together: each one costs money at the help service.
DAILY_QUESTIONS = 300
#: Of those, one account's share, so that a few accounts can't use up the day.
DAILY_PER_ACCOUNT = 60
#: The name the count for everyone is kept under. No account's made-up id looks like it.
EVERYONE = "everyone"
#: ``(how many, in how many seconds)``, each for the account and for the address.
RULES = {"ask": ((10, 60), (60, 3600)), "read": ((120, 60),)}
MAX_KEYS = 5000


class Limiter:
    def __init__(self, now: Callable[[], float] = time.monotonic) -> None:
        self._now = now
        self._seen: dict[tuple[str, str], deque[float]] = {}

    def take(self, kind: str, *who: str) -> int:
        """0, and counted, when nobody named is over ``kind``'s limits. Otherwise the seconds to wait."""
        now = self._now()
        rules = RULES[kind]
        longest = max(window for _, window in rules)
        if len(self._seen) >= MAX_KEYS:  # many made-up addresses can't fill the memory
            self._seen.clear()
        seen = [self._seen.setdefault((kind, name), deque()) for name in who]
        wait = 0.0
        for times in seen:
            while times and now - times[0] >= longest:
                times.popleft()
            for most, window in rules:
                recent = [t for t in times if now - t < window]
                if len(recent) >= most:
                    wait = max(wait, recent[-most] + window - now)
        if wait > 0:
            return int(wait) + 1
        for times in seen:
            times.append(now)
        return 0


async def take_daily(conn: Any, day: date, who: str, most: int) -> bool:
    """Count one question of ``day`` for ``who``; ``False`` when ``who`` has had ``most``. ``conn`` is the database's
    ``admin()`` connection."""
    await conn.execute("delete from help_daily where day < %s", (day - timedelta(days=1),))
    cur = await conn.execute(
        "insert into help_daily as h (day, who, questions) values (%s, %s, 1) on conflict (day, who) do update "
        "set questions = h.questions + 1 where h.questions < %s returning questions",
        (day, who, most),
    )
    return await cur.fetchone() is not None
