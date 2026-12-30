"""Quota accounting for Gmail (guide section 5.7).

Gmail allows 6,000 quota units per user per minute. ``TokenBucket`` holds the app
to 4,000 units a minute, and ``backoff_delay`` gives the wait before a retry.
Both take an injectable clock or random source so tests need no real time.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

#: Units a minute the adapter allows itself (Gmail's own limit is 6,000).
UNITS_PER_MINUTE = 4000
#: Tries (first attempt included) for a retryable request.
MAX_TRIES = 3

#: Quota units per call, from https://developers.google.com/workspace/gmail/api/reference/quota
_EPSILON = 1e-6  # float slack, so a wait that ends a hair short does not loop

COST_THREADS_GET_METADATA = 40
COST_THREADS_GET_FULL = 120
COST_MESSAGES_GET_FULL = 20
COST_ATTACHMENTS_GET = 5
COST_THREADS_LIST = 10
COST_THREADS_MODIFY = 10
COST_THREADS_TRASH = 20
COST_MESSAGES_SEND = 100
COST_HISTORY_LIST = 2
COST_LABELS_LIST = 1
COST_LABELS_WRITE = 5
COST_PROFILE = 1


class TokenBucket:
    """A token bucket measured in quota units.

    Starts full. ``acquire(cost)`` waits (through the injected ``sleep``) until
    the units are available. Callers are served in order. A cost above the
    capacity is clamped to it, so a request can never wait forever.
    """

    def __init__(
        self,
        *,
        units_per_minute: float = UNITS_PER_MINUTE,
        clock: Callable[[], float],
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.capacity = float(units_per_minute)
        self._rate = self.capacity / 60.0  # units per second
        self._clock = clock
        self._sleep = sleep
        self._tokens = self.capacity
        self._stamp = clock()
        self._lock = asyncio.Lock()

    def _refill(self) -> None:
        now = self._clock()
        elapsed = max(0.0, now - self._stamp)
        self._stamp = now
        self._tokens = min(self.capacity, self._tokens + elapsed * self._rate)

    @property
    def available(self) -> float:
        """Units available now (after refilling)."""
        self._refill()
        return self._tokens

    async def acquire(self, cost: float) -> None:
        """Take ``cost`` units, waiting if the bucket is short."""
        cost = min(float(cost), self.capacity)
        async with self._lock:
            self._refill()
            while self._tokens < cost - _EPSILON:
                await self._sleep((cost - self._tokens) / self._rate)
                self._refill()
            self._tokens = max(0.0, self._tokens - cost)


def backoff_delay(attempt: int, *, retry_after: float | None, jitter: float) -> float:
    """Seconds to wait before retry number ``attempt`` (1 for the first retry).

    Exponential from one second (1, 2, 4) plus ``jitter`` (0 to 1, a fraction of
    the step added on top). A ``Retry-After`` value is a floor.
    """
    step = float(2 ** (attempt - 1))
    delay = step + step * jitter
    if retry_after is not None:
        delay = max(delay, retry_after)
    return delay
