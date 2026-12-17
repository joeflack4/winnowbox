"""Token bucket and backoff, tested with a fake clock (no real waiting)."""

from __future__ import annotations

import asyncio

import pytest

from app.gmail.ratelimit import UNITS_PER_MINUTE, TokenBucket, backoff_delay


class FakeTime:
    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def make(t: FakeTime) -> TokenBucket:
    return TokenBucket(clock=t.clock, sleep=t.sleep)


async def test_holds_the_app_to_4000_units_a_minute() -> None:
    t = FakeTime()
    bucket = make(t)
    assert bucket.capacity == UNITS_PER_MINUTE == 4000
    for _ in range(100):  # 100 metadata reads = 4,000 units, all at once
        await bucket.acquire(40)
    assert t.slept == []
    await bucket.acquire(40)  # the 101st waits for 40 units: 40 / (4000/60) = 0.6 s
    assert t.slept == [pytest.approx(0.6)]


async def test_sustained_rate_is_4000_a_minute() -> None:
    t = FakeTime()
    bucket = make(t)
    start = t.now
    for _ in range(300):  # a 300-thread header sync = 12,000 units
        await bucket.acquire(40)
    assert t.now - start == pytest.approx((12_000 - 4000) / 4000 * 60)  # first 4,000 are free


async def test_refills_with_time_up_to_capacity() -> None:
    t = FakeTime()
    bucket = make(t)
    await bucket.acquire(4000)
    t.now += 30
    assert bucket.available == pytest.approx(2000)
    t.now += 3600
    assert bucket.available == 4000


async def test_cost_above_capacity_is_clamped() -> None:
    t = FakeTime()
    bucket = make(t)
    await bucket.acquire(10_000)
    assert bucket.available == 0


async def test_callers_are_served_without_overdraw() -> None:
    t = FakeTime()
    bucket = make(t)
    await bucket.acquire(4000)
    await asyncio.gather(*(bucket.acquire(400) for _ in range(5)))
    assert t.now - 1000.0 == pytest.approx(2000 / (4000 / 60))
    assert bucket.available == pytest.approx(0, abs=1e-6)


def test_backoff_is_exponential_with_jitter_and_honours_retry_after() -> None:
    assert [backoff_delay(n, retry_after=None, jitter=0.0) for n in (1, 2, 3)] == [1, 2, 4]
    assert backoff_delay(2, retry_after=None, jitter=0.5) == 3.0
    assert backoff_delay(1, retry_after=7.0, jitter=0.0) == 7.0
    assert backoff_delay(3, retry_after=1.0, jitter=0.0) == 4.0
