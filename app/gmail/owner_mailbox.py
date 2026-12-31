"""The deployment's own mailbox: what is stored from it goes when the owner disconnects it, or says that another one
has taken its place.

The key is in the secret ``winnowbox-gmail`` (scripts/gmail_connect.py), which the app can't change. So two settings of
the owner say what happened to it:

- ``gmail_mailbox``: a hash of the address that what is stored came from, and how often that mailbox was let go.
- ``gmail_disconnected``: a hash of the refresh token the owner disconnected, in Settings. While the secret still holds
  that token the app doesn't use it. A new token (the script again, then a deploy) connects again.

When the app starts with ANOTHER address in the secret, nothing is deleted: an address can be renamed, and a secret can
be put back. The app uses no mailbox until the owner answers in Settings: delete what was saved, or keep it because it
is the same mailbox. No start and no deploy ever deletes anything because of an address. The one deletion at a start is
after a disconnect, while the secret still holds the disconnected token. A token Google refuses, a missing secret and
demo mode delete nothing either.
"""

from __future__ import annotations

import asyncio
import hashlib
from typing import Any

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from app.core import gmail_oauth
from app.core.config import Config, GmailSecrets
from app.core.db import OWNER_ID, Database
from app.gmail.connections import forget_mail, plain_address
from app.gmail.headerstore import forget_memory

__all__ = ["OwnerMailbox"]

MAILBOX = "gmail_mailbox"
DISCONNECTED = "gmail_disconnected"


def _hash(kind: str, value: str) -> str:
    return hashlib.sha256(f"winnowbox-owner-{kind}:{value}".encode()).hexdigest()


async def _get(conn: AsyncConnection[Any], key: str) -> Any:
    cur = await conn.execute("select value from settings where key = %s for update", (key,))
    row = await cur.fetchone()
    return None if row is None else row["value"]


async def _put(conn: AsyncConnection[Any], key: str, value: Any) -> None:
    await conn.execute(
        "insert into settings (key, value) values (%s, %s) "
        "on conflict (user_id, key) do update set value = excluded.value, updated_at = now()",
        (key, Jsonb(value)),
    )


class OwnerMailbox:
    """One per app (``app.state.owner_mailbox``). ``start`` comes before the Gmail client is made."""

    def __init__(self, db: Database, config: Config) -> None:
        self._db = db
        self._config = config
        self._lock = asyncio.Lock()
        #: The owner disconnected the mailbox whose key the secret still holds.
        self.disconnected = False
        #: The secret is for another address than what is stored came from, and the owner hasn't answered yet.
        self.different = False
        #: How often a mailbox was let go. Browsers drop the mail they saved when it changes (``mailbox_id``).
        self.changes = 0

    @property
    def secrets(self) -> GmailSecrets | None:
        """The real mailbox's key, or ``None`` in demo mode and when there is none."""
        return self._config.gmail_secrets if self._config.gmail_mode == "real" else None

    @property
    def usable(self) -> bool:
        """Whether the app may use the key in the secret."""
        return not (self.disconnected or self.different)

    async def start(self) -> None:
        secrets = self.secrets
        if secrets is None:
            return
        address = _hash("address", plain_address(secrets.address))
        async with self._db.connection(OWNER_ID) as conn:
            known = await _get(conn, MAILBOX) or {"hash": None, "changes": 0}
            self.changes = known["changes"]
            gone = await _get(conn, DISCONNECTED)
            if gone == _hash("token", secrets.refresh_token):
                self.disconnected = True
                await forget_mail(conn)  # again: nothing may be left, whatever was still at work then
                return
            if gone is not None:  # a new key: connected again
                await conn.execute("delete from settings where key = %s", (DISCONNECTED,))
            if known["hash"] is None:  # the first start, or the first after a disconnect
                await _put(conn, MAILBOX, {"hash": address, "changes": self.changes})
            else:
                self.different = known["hash"] != address

    async def answer(self, *, delete: bool) -> bool:
        """The owner's answer about an address that changed: ``delete`` what was saved, or keep it (the same mailbox
        with a new address). ``False``, with nothing changed: no question is open (answered already, say in another
        tab)."""
        async with self._lock:
            secrets = self.secrets
            if secrets is None or not self.different:
                return False
            address = _hash("address", plain_address(secrets.address))
            async with self._db.connection(OWNER_ID) as conn:
                known = await _get(conn, MAILBOX) or {"hash": None, "changes": 0}
                open_question: bool = known["hash"] != address  # not answered meanwhile, by another copy of the app
                self.changes = known["changes"]
                if open_question:
                    self.changes += int(delete)
                    if delete:
                        await forget_mail(conn)
                    await _put(conn, MAILBOX, {"hash": address, "changes": self.changes})
            forget_memory(OWNER_ID)
            self.different = False
            return open_question

    async def disconnect(self) -> bool:
        """End the permission at Google, delete what is stored of the mailbox and stop using the key. ``False``: Google
        couldn't be reached, and all the rest was done. Doing it twice is harmless."""
        async with self._lock:
            secrets = self.secrets
            if secrets is None or self.disconnected:
                return True
            revoked = await gmail_oauth.revoke(self._config, secrets.refresh_token)
            async with self._db.connection(OWNER_ID) as conn:
                await _put(conn, DISCONNECTED, _hash("token", secrets.refresh_token))
                await _put(conn, MAILBOX, {"hash": None, "changes": self.changes + 1})
                await forget_mail(conn)
            self.changes += 1
            self.disconnected, self.different = True, False
            forget_memory(OWNER_ID)
            return revoked
