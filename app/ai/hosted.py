"""Winnowbox's hosted AI: the deployment's model, for people who chose it and agreed to the text, with its cost
counted and limited (docs/plans/ai-accounts.md, section 5).

Money is whole millionths of a US dollar. A request is first counted at the most it can cost (``most_tokens_in``
and the answer's ``max_tokens``), in one step in the database (migration 0023), and corrected to the tokens the
provider reports. When nobody knows whether it was charged, the most stays counted. A model with no price here is
never offered: it would look free.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection

from app import skill_library
from app.ai.base import LlmBusy, LlmDailyLimit, LlmError, LlmNotConfigured, LlmProvider, LlmRefused, LlmReply
from app.core import alerts, clock
from app.core.config import Config
from app.core.db import Database

__all__ = [
    "PRICES",
    "HostedProvider",
    "Price",
    "agreement",
    "cost",
    "terms_version",
    "typical_action_cost",
]

logger = logging.getLogger("winnowbox.hosted")

MICRO = 1_000_000


@dataclass(frozen=True)
class Price:
    input: int
    """Millionths of a dollar per million tokens (so $0.03 per million is 30_000)."""
    output: int
    company: str
    """Who runs the model: they are sent the text, through Hugging Face."""


#: The only models the hosted AI may use. The host is part of the name, so the price and who reads are known.
PRICES: dict[str, Price] = {"openai/gpt-oss-20b:deepinfra": Price(30_000, 140_000, "DeepInfra")}

#: Change this with ``statement``'s meaning: everybody is then asked again. The model is part of the version, so
#: another company running it asks again too.
TEXT_VERSION = "2026-12-31"

#: Bounds of one request, whatever asks. Skills send at most 20 emails and 40,000 characters of text
#: (``app.skill_library``), Fresh Start 25 senders and subjects or 5 texts of 2,000 characters.
MAX_INPUT_BYTES = 300_000
MAX_OUTPUT_TOKENS = 4000
#: Requests of one person under way at once (Fresh Start reads three batches side by side). Not for the owner.
AT_ONCE = 4
#: Added to the input's bytes for what the provider puts around the messages.
_AROUND_TOKENS = 500

#: What "about N actions" is worked out from: a skill on 10 emails of 2,000 characters, 4 characters a token, and
#: an answer of 80 tokens per email.
TYPICAL_EMAILS = 10
TYPICAL_EMAIL_CHARS = 2000
_CHARS_PER_TOKEN = 4
_TYPICAL_ANSWER_TOKENS = 80 * TYPICAL_EMAILS


def statement(company: str) -> str:
    return (
        "Turning this on sends the emails you use it on through Winnowbox's servers to our model provider, "
        f"Hugging Face, and on to {company}, the company that runs the AI model. That is the subject and text of the "
        "emails a skill runs on, and for Fresh Start the sender, subject and, if you ask for it, the start of the "
        "text of the emails in the run. Winnowbox pays for it, within a daily limit."
    )


def terms_version(model: str) -> str:
    return f"{TEXT_VERSION} {model}"


def cost(price: Price, input_tokens: int, output_tokens: int) -> int:
    """Rounded up."""
    return -(-(input_tokens * price.input + output_tokens * price.output) // MICRO)


def most_tokens_in(system: str, user: str, schema: dict[str, Any]) -> int:
    """No fewer than the provider will count: a token is at least one byte."""
    return len((system + user + json.dumps(schema)).encode("utf-8", "replace")) + _AROUND_TOKENS


def typical_action_cost(price: Price) -> int:
    instructions = [len(k.instructions) for k in skill_library.LIBRARY.values()]
    chars = sum(instructions) // len(instructions) + TYPICAL_EMAILS * TYPICAL_EMAIL_CHARS
    return cost(price, chars // _CHARS_PER_TOKEN, _TYPICAL_ANSWER_TOKENS)


def micro(dollars: Any) -> int:
    return int(dollars * MICRO)


def resets_at(now: datetime) -> datetime:
    return datetime.combine(now.date() + timedelta(days=1), time(), UTC)


async def agreement(conn: AsyncConnection[Any]) -> tuple[str, datetime] | None:
    """``(version, when)`` of what this person last agreed to."""
    cur = await conn.execute("select version, agreed_at from ai_agreements where user_id = app_user_id()")
    row = await cur.fetchone()
    return None if row is None else (row["version"], row["agreed_at"])


@dataclass(frozen=True)
class _Hold:
    id: UUID
    amount: int
    day: date


class HostedProvider:
    """The deployment's model for one person, with every request counted. ``version``: what they must have agreed
    to, with the hosted AI chosen (checked by the database at each request, so switching off counts at once).
    ``None``: the owner's own deployment, counted only."""

    def __init__(
        self, inner: LlmProvider, *, price: Price, db: Database, user_id: UUID, config: Config, version: str | None
    ) -> None:
        self.inner = inner
        self.price = price
        self.name = inner.name
        self.model = inner.model
        self._db = db
        self._user_id = user_id
        self._cap = micro(config.hosted_ai_daily_usd)
        self._cap_everyone = micro(config.hosted_ai_daily_usd_all)
        self.version = version
        """The text the person agreed to (the hosted AI), or ``None`` (the owner's own deployment)."""
        self._ready: tuple[_Hold, int] | None = None

    @property
    def available(self) -> bool:
        return self.inner.available

    def _most(self, system: str, user: str, schema: dict[str, Any], max_tokens: int) -> int:
        tokens = most_tokens_in(system, user, schema)
        if tokens > MAX_INPUT_BYTES + _AROUND_TOKENS or not 0 < max_tokens <= MAX_OUTPUT_TOKENS:
            raise LlmRefused
        return cost(self.price, tokens, max_tokens)

    async def reserve(
        self, conn: AsyncConnection[Any], *, system: str, user: str, schema: dict[str, Any], max_tokens: int
    ) -> str | None:
        """Count the next ``complete`` in the caller's transaction, so that a run is only recorded with its money.
        ``None`` when done, else why not: ``off``, ``person``, ``everyone`` or ``busy``."""
        most = self._most(system, user, schema, max_tokens)
        found = await self._take(conn, most)
        if isinstance(found, str):
            return found
        self._ready = (found, most)
        return None

    async def _take(self, conn: AsyncConnection[Any], most: int) -> _Hold | str:
        now = clock.now()
        cur = await conn.execute(
            "select hold, refused from hosted_reserve(%s, %s, %s, %s, %s, %s, %s)",
            (now.date(), now, most, self._cap, self._cap_everyone, self.version, AT_ONCE),
        )
        row = await cur.fetchone()
        assert row is not None
        if row["refused"] is not None:
            return str(row["refused"])
        return _Hold(row["hold"], most, now.date())

    async def refused(self, why: str) -> LlmError:
        """The error for a refusal, after telling the owner when it is everyone's limit."""
        if why == "everyone":
            await alerts.hosted_limit(self._db, cap=self._cap_everyone, total=0, now=clock.now(), refused=True)
        if why in ("person", "everyone"):
            return LlmDailyLimit()
        return LlmBusy() if why == "busy" else LlmNotConfigured()

    async def complete(
        self, *, system: str, user: str, schema: dict[str, Any], max_tokens: int, seconds: float
    ) -> LlmReply:
        ready, self._ready = self._ready, None
        most = self._most(system, user, schema, max_tokens)
        if ready is not None and ready[1] >= most:
            hold = ready[0]
        else:
            async with self._db.connection(self._user_id) as conn:
                found = await self._take(conn, most)
            if isinstance(found, str):
                raise await self.refused(found)
            hold = found
        try:
            reply = await self.inner.complete(
                system=system, user=user, schema=schema, max_tokens=max_tokens, seconds=seconds
            )
        except LlmError as exc:
            await self._settle(hold, hold.amount if exc.maybe_spent else 0)
            raise
        except BaseException:  # cancelled or broken: nobody knows what was done
            await asyncio.shield(self._settle(hold, hold.amount))
            raise
        counted = reply.input_tokens or reply.output_tokens  # none reported: the most stays
        actual = cost(self.price, reply.input_tokens, reply.output_tokens) if counted else hold.amount
        await self._settle(hold, actual)
        return reply

    async def release(self) -> None:
        """Give back a reservation that no request was made for."""
        ready, self._ready = self._ready, None
        if ready is not None:
            await self._settle(ready[0], 0)

    async def _settle(self, hold: _Hold, actual: int) -> None:
        """A failure here leaves the reservation counted at the most, which is safe: the answer still counts."""
        try:
            async with self._db.connection(self._user_id) as conn:
                cur = await conn.execute("select hosted_settle(%s, %s) as total", (hold.id, actual))
                row = await cur.fetchone()
        except Exception as exc:
            logger.warning("hosted cost not settled: %s", type(exc).__name__)
            return
        total = None if row is None else row["total"]
        if total is not None:
            await alerts.hosted_limit(self._db, cap=self._cap_everyone, total=total, now=clock.now(), refused=False)
