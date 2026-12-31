"""Winnowbox's hosted AI: the deployment's model, for people who chose it and agreed to the text, with its cost
counted and limited (docs/plans/ai-accounts.md, section 5).

Money is whole millionths of a US dollar. A request is first counted at the most it can cost (``most_tokens_in``
and the answer's ``max_tokens``), in one step in the database (migration 0023), and corrected to the tokens the
provider reports. When nobody knows whether it was charged, the most stays counted. A model with no price here is
never offered: it would look free.
"""

from __future__ import annotations

import asyncio
import hashlib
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

#: Change this with the meaning of anything a person agrees to. The text is derived from what the skills send, so a
#: listing that starts sending something new changes the text, and with it the version: everybody is asked again.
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


def _buttons(names: list[str]) -> str:
    quoted = [f'"{n}"' for n in sorted(names)]
    return quoted[0] if len(quoted) == 1 else f"{', '.join(quoted[:-1])} and {quoted[-1]}"


def statement(company: str) -> str:
    """What a person agrees to. What a skill is handed comes from the listings themselves (``reads`` and ``with``);
    what Fresh Start sends is ``app.fresh_start.prompt.build_prompt``. ``tests/api/test_hosted_ai.py`` holds both
    to it."""
    skills = list(skill_library.LIBRARY.values())
    parts = [
        "Turning this on sends the emails you use it on through Winnowbox's servers to our model provider, "
        f"Hugging Face, and on to {company}, the company that runs the AI model.",
        "A skill sends the subject and text of the emails you run it on, its instructions and any extra text you "
        "gave the button.",
    ]
    whole = [k.button for k in skills if k.whole_conversation]
    if whole:
        parts.append(
            f"{_buttons(whole)} send the whole conversation, including older messages that other people wrote."
        )
    for detail, words in skill_library.WITH.items():
        sending = [k.button for k in skills if detail in k.details]
        if sending:
            parts.append(f"{_buttons(sending)} also send, for each message, {words}.")
    parts.append(
        "Classify and Classify all send the sender and subject of each email, the start of its newest message, the "
        "names of your labels and what you wrote on the Classification page: your general instructions, and each "
        "label's description, keywords and examples."
    )
    parts.append(
        "Fresh Start sends the sender and subject of each email in the run, the start of its text if you ask for it, "
        "the names of your labels and what you wrote about them, and which labels you turned down or picked for a "
        "sender. Attachments are never sent. Winnowbox pays for it, within a daily limit."
    )
    return " ".join(parts)


def terms_version(model: str, *, connected: bool = False) -> str:
    """The model (another company may run it), the text itself, and whose mail: agreeing on the sample mailbox
    says nothing about one's own Gmail."""
    company = PRICES[model].company if model in PRICES else ""
    text = hashlib.sha256(statement(company).encode()).hexdigest()[:8]
    return f"{TEXT_VERSION} {model} {text}{' gmail' if connected else ''}"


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
class _Most:
    """The most a request can use, and cost."""

    tokens_in: int
    tokens_out: int
    amount: int


@dataclass(frozen=True)
class _Hold:
    id: UUID
    most: _Most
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
        self._ready: _Hold | None = None

    @property
    def available(self) -> bool:
        return self.inner.available

    def _most(self, system: str, user: str, schema: dict[str, Any], max_tokens: int) -> _Most:
        tokens = most_tokens_in(system, user, schema)
        if tokens > MAX_INPUT_BYTES + _AROUND_TOKENS or not 0 < max_tokens <= MAX_OUTPUT_TOKENS:
            raise LlmRefused
        return _Most(tokens, max_tokens, cost(self.price, tokens, max_tokens))

    async def reserve(
        self, conn: AsyncConnection[Any], *, system: str, user: str, schema: dict[str, Any], max_tokens: int
    ) -> str | None:
        """Count the next ``complete`` in the caller's transaction, so that a run is only recorded with its money.
        ``None`` when done, else why not: ``off``, ``person``, ``everyone`` or ``busy``. ``LlmRefused``: too big."""
        found = await self._take(conn, self._most(system, user, schema, max_tokens))
        if isinstance(found, str):
            return found
        self._ready = found
        return None

    async def _take(self, conn: AsyncConnection[Any], most: _Most) -> _Hold | str:
        now = clock.now()
        cur = await conn.execute(
            "select hold, refused from hosted_reserve(%s, %s, %s, %s, %s, %s, %s)",
            (now.date(), now, most.amount, self._cap, self._cap_everyone, self.version, AT_ONCE),
        )
        row = await cur.fetchone()
        assert row is not None
        if row["refused"] is not None:
            return str(row["refused"])
        return _Hold(row["hold"], most, now.date())

    async def refused(self, why: str) -> LlmError:
        """The error for a refusal, after telling the owner when it is everyone's limit."""
        if why == "everyone":
            now = clock.now()
            await alerts.hosted_limit(self._db, cap=self._cap_everyone, total=0, day=now.date(), now=now, refused=True)
        if why in ("person", "everyone"):
            return LlmDailyLimit()
        return LlmBusy() if why == "busy" else LlmNotConfigured()

    async def complete(
        self, *, system: str, user: str, schema: dict[str, Any], max_tokens: int, seconds: float
    ) -> LlmReply:
        hold, self._ready = self._ready, None
        most = self._most(system, user, schema, max_tokens)
        if hold is None or hold.most.amount < most.amount:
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
            await self._settle(hold, hold.most.amount if exc.maybe_spent else 0)
            raise
        except BaseException:  # cancelled or broken: nobody knows what was done
            await asyncio.shield(self._settle(hold, hold.most.amount))
            raise
        # A count that is missing (or 0) is charged at the most that part could be.
        actual = cost(
            self.price, reply.input_tokens or hold.most.tokens_in, reply.output_tokens or hold.most.tokens_out
        )
        await self._settle(hold, actual)
        return reply

    async def release(self) -> None:
        """Give back a reservation that no request was made for."""
        hold, self._ready = self._ready, None
        if hold is not None:
            await self._settle(hold, 0)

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
            await alerts.hosted_limit(  # for the day it was reserved on, which may be over
                self._db, cap=self._cap_everyone, total=total, day=hold.day, now=clock.now(), refused=False
            )
