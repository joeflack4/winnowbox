"""What is stored about people's AI accounts, and the adapter for one.

``AiAccounts`` is one per app (``app.state.ai``). Every database function takes a connection of the person
(``Database.connection``), so row-level security decides which key can be read at all; the key is also sealed for
that person and provider only (``keys.py``). A caller commits and closes the connection BEFORE it asks a provider
anything: none is held while one is waited for.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal
from uuid import UUID

import httpx
from psycopg import AsyncConnection

from app.ai.adapters import HttpProvider, adapter
from app.ai.keys import KeyBox, KeyBoxError
from app.ai.places import Places
from app.ai.providers import PROVIDERS, valid_model
from app.core.config import Config

__all__ = ["KEY_PATTERN", "STATE_FOR", "AiAccounts", "AiMode", "Connection"]

AiMode = Literal["none", "own", "local", "hosted"]

#: Printable ASCII without spaces: nothing that could add a header of its own.
KEY_PATTERN = re.compile(r"[\x21-\x7e]{8,400}")
STATE_FOR = timedelta(minutes=10)
STATES_PER_PERSON = 5


@dataclass(frozen=True)
class Connection:
    """One stored connection, without its key."""

    provider: str
    last4: str
    model: str
    state: str
    confirmed_at: datetime | None
    created_at: datetime


class AiAccounts:
    def __init__(self, config: Config) -> None:
        secrets = config.gmail_connect_secrets
        #: ``None``: the deployment has no secret to seal keys with, so nothing can be connected.
        self.box = None if secrets is None else KeyBox(secrets.token_key)
        self.standin = config.ai_standin_url
        #: Tests set this to answer in place of the providers.
        self.transport: httpx.AsyncBaseTransport | None = None
        self.places = Places()
        self.hosted_places = Places()  # the same shares, apart, for skills on the hosted AI

    def __repr__(self) -> str:
        return "AiAccounts(<redacted>)"

    def adapter(self, provider: str, key: str | None, model: str) -> HttpProvider:
        return adapter(provider, key, model, transport=self.transport, standin=self.standin)

    # ------------------------------------------------------------ connections

    async def connections(self, conn: AsyncConnection[Any]) -> list[Connection]:
        cur = await conn.execute(
            "select provider, last4, model, state, confirmed_at, created_at from ai_connections "
            "where user_id = app_user_id() order by provider"
        )
        return [Connection(**row) for row in await cur.fetchall() if row["provider"] in PROVIDERS]

    async def open(self, conn: AsyncConnection[Any], user_id: UUID, provider: str) -> HttpProvider | None:
        """The adapter with this person's key, or ``None``: not connected. A key that can't be opened (or no secret,
        or a model no longer allowed) gives an adapter that is not available."""
        cur = await conn.execute(
            "select sealed, model from ai_connections where user_id = app_user_id() and provider = %s", (provider,)
        )
        row = await cur.fetchone()
        if row is None or provider not in PROVIDERS:
            return None
        key = None
        if self.box is not None and valid_model(PROVIDERS[provider], row["model"]):
            try:
                key = self.box.open(user_id, provider, bytes(row["sealed"]))
            except KeyBoxError:
                key = None
        return self.adapter(provider, key, row["model"])

    async def save(
        self,
        conn: AsyncConnection[Any],
        user_id: UUID,
        provider: str,
        key: str,
        model: str,
        *,
        confirmed: bool,
        now: datetime,
    ) -> None:
        """Add or replace. The choice of who answers is not changed."""
        assert self.box is not None
        # A new key may be another account: the owner's Classify switch doesn't carry over to it.
        await conn.execute(
            "update ai_choice set classify = false where user_id = app_user_id() and provider = %s", (provider,)
        )
        await conn.execute(
            "insert into ai_connections (provider, sealed, last4, model, confirmed_at, created_at, updated_at) "
            "values (%s, %s, %s, %s, %s, %s, %s) on conflict (user_id, provider) do update set "
            "sealed = excluded.sealed, last4 = excluded.last4, model = excluded.model, state = 'ok', "
            "confirmed_at = excluded.confirmed_at, updated_at = excluded.updated_at",
            (
                provider,
                self.box.seal(user_id, provider, key),
                key[-4:],
                model,
                now if confirmed else None,
                now,
                now,
            ),
        )

    async def set_model(self, conn: AsyncConnection[Any], provider: str, model: str, *, now: datetime) -> bool:
        cur = await conn.execute(
            "update ai_connections set model = %s, updated_at = %s where user_id = app_user_id() and provider = %s",
            (model, now, provider),
        )
        return cur.rowcount == 1

    async def set_state(self, conn: AsyncConnection[Any], provider: str, *, refused: bool) -> None:
        await conn.execute(
            "update ai_connections set state = %s where user_id = app_user_id() and provider = %s",
            ("refused" if refused else "ok", provider),
        )

    async def remove(self, conn: AsyncConnection[Any], provider: str) -> None:
        """When it was the chosen one, the database takes the choice back to nobody."""
        await conn.execute("delete from ai_connections where user_id = app_user_id() and provider = %s", (provider,))

    # ------------------------------------------------------------ the choice

    async def choice(self, conn: AsyncConnection[Any]) -> tuple[AiMode, str | None]:
        cur = await conn.execute("select mode, provider from ai_choice where user_id = app_user_id()")
        row = await cur.fetchone()
        return ("none", None) if row is None else (row["mode"], row["provider"])

    async def classify_choice(self, conn: AsyncConnection[Any]) -> bool:
        """Did the owner say their chosen AI is to do Classify too (instead of Claude)? Off unless they did."""
        cur = await conn.execute("select classify from ai_choice where user_id = app_user_id()")
        row = await cur.fetchone()
        return row is not None and bool(row["classify"])

    async def set_classify(self, conn: AsyncConnection[Any], on: bool, *, now: datetime) -> bool:
        """``False``: there is no choice of AI to hang it on."""
        cur = await conn.execute(
            "update ai_choice set classify = %s, updated_at = %s where user_id = app_user_id() and mode <> 'none'",
            (on, now),
        )
        return cur.rowcount == 1

    async def choose(self, conn: AsyncConnection[Any], mode: AiMode, provider: str | None, *, now: datetime) -> None:
        await conn.execute(
            "insert into ai_choice (mode, provider, updated_at) values (%s, %s, %s) on conflict (user_id) "
            "do update set mode = excluded.mode, provider = excluded.provider, updated_at = excluded.updated_at, "
            # the owner's Classify switch holds only for the account it was turned on for
            "classify = ai_choice.classify and excluded.mode = ai_choice.mode "
            "and excluded.provider is not distinct from ai_choice.provider",
            (mode, provider, now),
        )

    # ------------------------------------------------------------ sign-in trips

    @staticmethod
    def _state_hash(state: str) -> str:
        return hashlib.sha256(b"winnowbox-ai-accounts:" + state.encode()).hexdigest()

    async def start_trip(self, conn: AsyncConnection[Any], state: str, verifier: str, *, now: datetime) -> None:
        await conn.execute("delete from ai_oauth_states where expires_at <= %s", (now,))
        await conn.execute(
            "delete from ai_oauth_states where state_hash not in (select state_hash from ai_oauth_states "
            "order by expires_at desc, state_hash limit %s)",
            (STATES_PER_PERSON - 1,),
        )
        await conn.execute(
            "insert into ai_oauth_states (state_hash, verifier, expires_at) values (%s, %s, %s)",
            (self._state_hash(state), verifier, now + STATE_FOR),
        )

    async def take_trip(self, conn: AsyncConnection[Any], state: str, *, now: datetime) -> str | None:
        """The verifier of a trip that THIS person started, removed so that it can't be used again."""
        if not re.fullmatch(r"[A-Za-z0-9_-]{20,100}", state):
            return None
        cur = await conn.execute(
            "delete from ai_oauth_states where state_hash = %s and user_id = app_user_id() "
            "returning verifier, expires_at",
            (self._state_hash(state),),
        )
        row = await cur.fetchone()
        return None if row is None or row["expires_at"] <= now else str(row["verifier"])
