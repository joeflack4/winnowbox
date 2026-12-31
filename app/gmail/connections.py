"""The mailboxes that people connected themselves: connecting, finding, and disconnecting one.

Everything is done on the person's own database connection, so row-level security decides which token can be read at
all; the token is also encrypted for that person only (``app/core/token_box.py``). The deployed connection of the
owner (``app.state.gmail``) has nothing to do with this and is never touched here.

A person is in one of three states: nothing connected (``current`` is ``None``: they work on the sample mailbox),
connected, or connected but refused by Google (expired, or removed in their Google account). In the last state they
get an error and an offer to reconnect, never the sample mailbox.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID
from weakref import WeakValueDictionary

import httpx
from psycopg import AsyncConnection
from psycopg.errors import UniqueViolation

from app.core import gmail_oauth
from app.core.config import Config
from app.core.db import OWNER_ID, Database
from app.core.gmail_oauth import GmailConnectError
from app.core.idempotency import forget_answers
from app.core.retention import EXPIRED_FRESH_START, see_expired
from app.core.token_box import MailboxKey, TokenBox, TokenBoxError
from app.gmail.headerstore import IDLE, DbStore, clear_database, forget_memory
from app.gmail.real import RealGmail

__all__ = ["ConnectedMailbox", "GmailConnections", "forget_mail", "plain_address"]

logger = logging.getLogger("winnowbox.gmail_connect")

STATE_FOR = timedelta(minutes=10)
#: Trips to Google one person may have under way. A further one replaces the oldest.
STATES_PER_PERSON = 5
#: How long an answer is remembered. The app runs as one process, so this only matters while a deploy replaces it.
REMEMBER_SECONDS = 30.0
KEPT = 200


@dataclass
class ConnectedMailbox:
    """One person's connected Gmail. ``client`` is ``None`` when the stored key can't be opened."""

    id: UUID
    connected_at: datetime
    address: str | None
    client: RealGmail | None
    refused: bool = False

    def __repr__(self) -> str:
        return "ConnectedMailbox(<redacted>)"


def _state_hash(state: str) -> str:
    return hashlib.sha256(b"winnowbox-gmail-connect:" + state.encode()).hexdigest()


def plain_address(address: str) -> str:
    """One spelling of an address. Gmail ignores dots, and what follows a plus, in its own addresses."""
    name, _, domain = address.strip().lower().rpartition("@")
    if domain in ("gmail.com", "googlemail.com"):
        return name.partition("+")[0].replace(".", "") + "@gmail.com"
    return f"{name}@{domain}"


def _same_mailbox(a: str, b: str) -> bool:
    return plain_address(a) == plain_address(b)


#: In place of a saved answer to a repeated click: the key stays, so that nothing is done or sent twice.
_FORGOTTEN = '{"error": {"code": "internal_error", "message": "The outcome is unknown. Check before trying again."}}'


async def forget_mail(conn: AsyncConnection[Any]) -> None:
    """Remove what the database holds about the mailbox the person had until now: subjects, labels, sync position, the
    history of actions and runs, Fresh Start runs and what saved answers hold. Settings, labels, actions, rules and
    counts stay. ONLY on a person's own connection: row-level security is what keeps other people's rows.

    Rows are locked in the order the clearing of old rows uses (app/core/retention.py and ``winnowbox_purge``): saved
    answers, Fresh Start runs, the setting, runs. Another order can deadlock with it."""
    await see_expired(conn)  # expired rows not yet deleted go too
    await conn.execute(
        "update idempotency_keys set response_code = 500, response = %s::jsonb "
        "where status = 'done' and response is not null",
        (_FORGOTTEN,),
    )
    forget_answers(getattr(conn, "user_id", None))
    await clear_database(conn)
    await DbStore(conn).state()  # makes the row if it is missing
    await DbStore(conn).update(**IDLE)
    await DbStore(conn).release()
    await conn.execute("delete from fresh_start_runs")
    await conn.execute("delete from settings where key = %s", (EXPIRED_FRESH_START,))
    await conn.execute("delete from runs")
    await conn.execute("delete from local_ai_jobs")
    await conn.execute("delete from ai_agreements")  # agreeing about one mailbox says nothing about another


class GmailConnections:
    """One per app (``app.state.gmail_connections``), only when the secret is there."""

    def __init__(self, db: Database, config: Config, *, monotonic: Callable[[], float] = time.monotonic) -> None:
        assert config.gmail_connect_secrets is not None
        self._db = db
        self._config = config
        self._box = TokenBox(config.gmail_connect_secrets.token_key)
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0))  # one for everybody: no cookies used
        self._monotonic = monotonic
        #: Counts every change of a person's connection, so that an answer read before one isn't remembered after it.
        self._changes: dict[UUID, int] = {}
        self._locks: WeakValueDictionary[UUID, asyncio.Lock] = WeakValueDictionary()
        self._known: OrderedDict[UUID, tuple[float, ConnectedMailbox | None]] = OrderedDict()

    def __repr__(self) -> str:
        return "GmailConnections(<redacted>)"

    async def aclose(self) -> None:
        self._known.clear()
        await self._http.aclose()

    # ------------------------------------------------------------ finding

    async def current(self, user_id: UUID) -> ConnectedMailbox | None:
        """This person's connected mailbox, or ``None``."""
        while True:
            found = self._known.get(user_id)
            if found is not None and self._monotonic() - found[0] < REMEMBER_SECONDS:
                self._known.move_to_end(user_id)
                return found[1]
            changes = self._changes.get(user_id, 0)
            async with self._db.connection(user_id) as conn:
                cur = await conn.execute(
                    "select id, sealed, connected_at from gmail_connections where user_id = %s", (user_id,)
                )
                row = await cur.fetchone()
            if self._changes.get(user_id, 0) != changes:
                continue  # connected or disconnected meanwhile: what was read may be the state before that
            old = found[1] if found is not None else None
            if row is None:
                mailbox = None
            elif old is not None and old.id == row["id"]:
                mailbox = old  # the same connection: keep its access token, and that Google refused it
            else:
                mailbox = self._open(user_id, row)
            self._remember(user_id, mailbox)
            return mailbox

    def _remember(self, user_id: UUID, mailbox: ConnectedMailbox | None) -> None:
        self._known[user_id] = (self._monotonic(), mailbox)
        self._known.move_to_end(user_id)
        while len(self._known) > KEPT:
            self._known.popitem(last=False)

    def _open(self, user_id: UUID, row: dict[str, Any]) -> ConnectedMailbox:
        try:
            key = self._box.open(user_id, bytes(row["sealed"]))
        except TokenBoxError:
            logger.warning("a stored gmail connection can't be opened")
            return ConnectedMailbox(row["id"], row["connected_at"], None, None, refused=True)
        secrets = self._config.gmail_connect_secrets
        assert secrets is not None
        client = RealGmail(
            client_id=secrets.client_id,
            client_secret=secrets.client_secret,
            refresh_token=key.refresh_token,
            address=key.address,
            http=self._http,
            base_url=gmail_oauth.endpoints(self._config).gmail,
            token_refresher=gmail_oauth.refresher(self._config, key.refresh_token),
        )
        return ConnectedMailbox(row["id"], row["connected_at"], key.address, client)

    def drop(self, user_id: UUID) -> None:
        """Forget the client and the headers in memory. The next request reads the database again."""
        self._changes[user_id] = self._changes.get(user_id, 0) + 1
        self._known.pop(user_id, None)
        forget_memory(user_id)

    def lock(self, user_id: UUID) -> asyncio.Lock:
        """Held while a person's connection is made, ended, or deleted with the account: one of these at a time. (The
        app runs as one process.)"""
        return self._locks.setdefault(user_id, asyncio.Lock())

    # ------------------------------------------------------------ connecting

    async def start(self, user_id: UUID, *, now: datetime) -> str:
        """Begin a trip to Google. Returns the address to send the browser to."""
        if user_id == OWNER_ID:
            raise GmailConnectError("unavailable")
        state, verifier = gmail_oauth.random_value(), gmail_oauth.random_value()
        url = gmail_oauth.consent_url(self._config, state=state, verifier=verifier)
        async with self._db.connection(user_id) as conn:
            await conn.execute("delete from gmail_connect_states where expires_at <= %s", (now,))
            await conn.execute(
                "delete from gmail_connect_states where state_hash not in (select state_hash from gmail_connect_states "
                "order by expires_at desc, state_hash limit %s)",
                (STATES_PER_PERSON - 1,),
            )
            await conn.execute(
                "insert into gmail_connect_states (state_hash, verifier, expires_at) values (%s, %s, %s)",
                (_state_hash(state), verifier, now + STATE_FOR),
            )
        return url

    async def _take_verifier(self, user_id: UUID, state: str, now: datetime) -> str:
        """The verifier of a trip that THIS person started, removed so that it can't be used again."""
        if not re.fullmatch(r"[A-Za-z0-9_-]{20,100}", state):
            raise GmailConnectError("expired")
        async with self._db.connection(user_id) as conn:
            cur = await conn.execute(
                "delete from gmail_connect_states where state_hash = %s and user_id = %s returning verifier, expires_at",
                (_state_hash(state), user_id),
            )
            row = await cur.fetchone()
        if row is None or row["expires_at"] <= now:
            raise GmailConnectError("expired")
        return str(row["verifier"])

    async def finish(
        self, user_id: UUID, *, state: str, code: str | None, error: str | None, now: datetime
    ) -> ConnectedMailbox:
        """The browser is back from Google. Connects the mailbox, or raises ``GmailConnectError``."""
        async with self.lock(user_id):
            return await self._finish(user_id, state=state, code=code, error=error, now=now)

    async def _finish(
        self, user_id: UUID, *, state: str, code: str | None, error: str | None, now: datetime
    ) -> ConnectedMailbox:
        verifier = await self._take_verifier(user_id, state, now)  # used up, whatever follows
        if error or not code:
            raise GmailConnectError("refused")
        tokens = await gmail_oauth.exchange_code(self._config, code=code, verifier=verifier)
        try:
            address = await gmail_oauth.read_address(self._config, tokens.access_token)
        except GmailConnectError:
            # Not keeping the token means ending it, or the permission would stay at Google with nobody to end it. But
            # with a mailbox connected already it may be the same one, and that one would be ended too.
            if await self.key_of(user_id) is None:
                await gmail_oauth.revoke(self._config, tokens.refresh_token)
            raise
        owners = self._config.gmail_secrets
        if owners is not None and _same_mailbox(owners.address, address):
            raise GmailConnectError("in_use")
        try:
            replaced = await self._save(user_id, MailboxKey(tokens.refresh_token, address), now)
        except GmailConnectError:
            raise
        except Exception:
            await gmail_oauth.revoke(self._config, tokens.refresh_token)  # not stored, so nobody could end it later
            raise
        self.drop(user_id)
        if replaced is not None:  # another mailbox than before: end the permission nobody uses any more
            await gmail_oauth.revoke(self._config, replaced.refresh_token)
        mailbox = await self.current(user_id)
        if mailbox is None:  # disconnected in another window in this very moment
            raise GmailConnectError("expired")
        return mailbox

    async def _save(self, user_id: UUID, key: MailboxKey, now: datetime) -> MailboxKey | None:
        """Store the connection. Returns what it replaced when that was ANOTHER mailbox. For the same mailbox the old
        token is only overwritten: revoking it would end the new one too."""
        digest = self._box.address_hash(key.address)
        try:
            async with self._db.connection(user_id) as conn:
                cur = await conn.execute(
                    "select sealed, mailbox_hash from gmail_connections where user_id = %s for update", (user_id,)
                )
                old = await cur.fetchone()
                await conn.execute(
                    "insert into gmail_connections (sealed, mailbox_hash, connected_at) values (%s, %s, %s) "
                    "on conflict (user_id) do update set id = gen_random_uuid(), sealed = excluded.sealed, "
                    "mailbox_hash = excluded.mailbox_hash, connected_at = excluded.connected_at",
                    (self._box.seal(user_id, key), digest, now),
                )
                if old is None or old["mailbox_hash"] != digest:
                    await forget_mail(conn)
        except UniqueViolation:
            # Not revoked: it is the same permission that the other account's connection uses.
            raise GmailConnectError("in_use") from None
        if old is None or old["mailbox_hash"] == digest:
            return None
        try:
            return self._box.open(user_id, bytes(old["sealed"]))
        except TokenBoxError:
            return None

    # ------------------------------------------------------------ disconnecting

    async def key_of(self, user_id: UUID) -> tuple[UUID, MailboxKey | None] | None:
        """The stored connection's id and its opened key (``None`` if it can't be opened)."""
        async with self._db.connection(user_id) as conn:
            cur = await conn.execute("select id, sealed from gmail_connections where user_id = %s", (user_id,))
            row = await cur.fetchone()
        if row is None:
            return None
        try:
            return row["id"], self._box.open(user_id, bytes(row["sealed"]))
        except TokenBoxError:
            return row["id"], None

    async def revoke(self, key: MailboxKey | None) -> bool:
        return key is not None and await gmail_oauth.revoke(self._config, key.refresh_token)

    async def disconnect(self, user_id: UUID) -> bool:
        """Revoke the token at Google, then delete it and what is kept of the mailbox. Google first: if this stops in
        between, the person can simply do it again. When Google can't be reached our copy is deleted all the same,
        and the answer is ``False``. Nothing connected: ``True``."""
        async with self.lock(user_id):
            return await self._disconnect(user_id)

    async def _disconnect(self, user_id: UUID) -> bool:
        found = await self.key_of(user_id)
        revoked = True if found is None else await self.revoke(found[1])
        async with self._db.connection(user_id) as conn:
            if found is not None:
                await conn.execute("delete from gmail_connections where user_id = %s", (user_id,))
                await forget_mail(conn)
            await conn.execute("delete from gmail_connect_states")  # a trip under way must not connect it again
        self.drop(user_id)
        return revoked
