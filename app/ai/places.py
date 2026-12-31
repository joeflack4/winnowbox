"""How much of the app one person, and everyone together, may take for requests to people's own AI accounts.

The app is one instance with one CPU, 40 request slots and 10 database connections. A request to a provider can
take most of a minute. So each person has one under way at a time, and everybody together a few; the owner is only
held to their own one. No database connection is held during any of them. Keys being added or tested are also
counted per ten minutes. All in memory: the app runs as one process.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from uuid import UUID

from app.core.db import OWNER_ID
from app.core.errors import ApiError

__all__ = ["ATTEMPTS_EVERYONE", "ATTEMPTS_PER_PERSON", "OWN_AT_ONCE", "Places"]

OWN_AT_ONCE = 6
#: A person's share is small beside everyone's: it takes 60 accounts at full tilt to use up what all have.
ATTEMPTS_PER_PERSON = 5
ATTEMPTS_EVERYONE = 300
WINDOW_SECONDS = 600.0


class Places:
    def __init__(self, *, monotonic: Callable[[], float] = time.monotonic) -> None:
        self._monotonic = monotonic
        self.busy: set[UUID] = set()
        self._attempts: dict[UUID, deque[float]] = {}
        self._all: deque[float] = deque()

    @contextmanager
    def one(self, user_id: UUID) -> Iterator[None]:
        """Holds this person's one place, or refuses."""
        if user_id in self.busy:
            raise ApiError(429, "rate_limited", "Your AI is still answering. Try again when it has finished.")
        if user_id != OWNER_ID and len(self.busy - {OWNER_ID}) >= OWN_AT_ONCE:
            raise ApiError(429, "rate_limited", "Winnowbox is busy. Try again in a moment.")
        self.busy.add(user_id)
        try:
            yield
        finally:
            self.busy.discard(user_id)

    def attempt(self, user_id: UUID) -> None:
        """Count one try at a key (adding, testing, signing in), or refuse it."""
        now = self._monotonic()
        for times in (self._all, *self._attempts.values()):
            while times and now - times[0] >= WINDOW_SECONDS:
                times.popleft()
        self._attempts = {k: v for k, v in self._attempts.items() if v}
        mine = self._attempts.setdefault(user_id, deque())
        if len(mine) >= ATTEMPTS_PER_PERSON or (user_id != OWNER_ID and len(self._all) >= ATTEMPTS_EVERYONE):
            raise ApiError(
                429,
                "rate_limited",
                "Too many tries. Wait a few minutes.",
                headers={"Retry-After": str(int(WINDOW_SECONDS))},
            )
        mine.append(now)
        self._all.append(now)
