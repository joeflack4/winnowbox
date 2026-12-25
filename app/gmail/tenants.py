"""Which mailbox belongs to whom. The deployed Gmail connection is the owner's, and nobody else's.

Everyone else gets their own sample mailbox. A few are kept in memory; the rest are made again when needed.
"""

from __future__ import annotations

from collections import OrderedDict
from uuid import UUID

from app.core.db import Database
from app.gmail.base import GmailClient

__all__ = ["SampleMailboxes", "make_sample_gmail"]


def make_sample_gmail(user_id: UUID, db: Database) -> GmailClient:
    """One person's sample mailbox. What they changed is read from the database, so it survives a restart."""
    from app.core import clock
    from app.fresh_start.store import SampleDb
    from app.gmail.sample import SampleGmail

    return SampleGmail(SampleDb(lambda: db.connection(user_id)), clock=clock.now)


class SampleMailboxes:
    """The sample mailboxes in memory, one for each person, the least recently used dropped first."""

    def __init__(self, db: Database, keep: int = 50) -> None:
        self._db = db
        self._keep = keep
        self._items: OrderedDict[UUID, GmailClient] = OrderedDict()

    def get(self, user_id: UUID) -> GmailClient:
        client = self._items.get(user_id)
        if client is None:
            client = make_sample_gmail(user_id, self._db)
            self._items[user_id] = client
            while len(self._items) > self._keep:
                self._items.popitem(last=False)
        self._items.move_to_end(user_id)
        return client

    def drop(self, user_id: UUID) -> None:
        self._items.pop(user_id, None)

    def clear(self) -> None:
        self._items.clear()
