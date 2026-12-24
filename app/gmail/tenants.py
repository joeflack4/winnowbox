"""Which mailbox belongs to whom. The deployed Gmail connection is the owner's, and nobody else's.

Everyone else gets their own sample mailbox. A few are kept in memory; the rest are made again when needed.
"""

from __future__ import annotations

from collections import OrderedDict
from uuid import UUID

from app.gmail.base import GmailClient

__all__ = ["SampleMailboxes", "make_sample_gmail"]


def make_sample_gmail(user_id: UUID) -> GmailClient:
    """A new sample mailbox for one person."""
    from app.core import clock
    from app.gmail.fake import FakeGmail

    return FakeGmail(clock=clock.now, bounded=True)


class SampleMailboxes:
    """The sample mailboxes in memory, one for each person, the least recently used dropped first."""

    def __init__(self, keep: int = 50) -> None:
        self._keep = keep
        self._items: OrderedDict[UUID, GmailClient] = OrderedDict()

    def get(self, user_id: UUID) -> GmailClient:
        client = self._items.get(user_id)
        if client is None:
            client = make_sample_gmail(user_id)
            self._items[user_id] = client
            while len(self._items) > self._keep:
                self._items.popitem(last=False)
        self._items.move_to_end(user_id)
        return client

    def clear(self) -> None:
        self._items.clear()
