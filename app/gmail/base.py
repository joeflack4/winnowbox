"""The Gmail adapter contract (guide section 14.1).

Domain and API code depend on ``GmailClient`` only. ``RealGmail`` (httpx) and
``FakeGmail`` (in memory) both implement it and both pass one shared contract
test suite. This module holds the Protocol, the data types that cross it and
the errors it may raise. It does no I/O and imports nothing from the app.

Privacy: message bodies live only in memory, in ``GmailMessage.plain`` and
``GmailMessage.html``. Nothing here is written to the database or to logs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol, runtime_checkable

# ---------------------------------------------------------------- constants

#: Gmail system label IDs the app relies on. System label IDs equal their names.
INBOX = "INBOX"
SENT = "SENT"
TRASH = "TRASH"
SPAM = "SPAM"
DRAFT = "DRAFT"

LabelType = Literal["user", "system"]

#: Names of the operations the fake can be told to fail (``/api/test/gmail/fail-next``).
GmailOp = Literal[
    "profile",
    "list_labels",
    "create_label",
    "rename_label",
    "delete_label",
    "list_inbox_thread_ids",
    "list_unlabelled_thread_ids",
    "get_thread",
    "get_message",
    "inline_image",
    "modify_thread",
    "trash_thread",
    "send",
    "history_since",
]

MailScope = Literal["inbox", "all_mail"]
"""Which emails ``list_unlabelled_thread_ids`` looks at."""

#: Error kinds the fake can be told to raise.
GmailFailure = Literal["auth", "rate_limited", "not_found", "unavailable", "label_exists", "history_expired"]

# ---------------------------------------------------------------- errors


class GmailError(Exception):
    """Base of every error an adapter raises. Messages never contain mail content."""


class GmailAuthError(GmailError):
    """The token was refused (``invalid_grant``) or no credentials exist. Real mode shows "Gmail is disconnected"."""


class GmailRateLimited(GmailError):
    """Gmail answered 429 (or 403 with a rate-limit reason) after the adapter's own retries."""

    def __init__(self, message: str = "Gmail rate limit", retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class GmailNotFound(GmailError):
    """A thread, message or label does not exist (any more)."""


class GmailUnavailable(GmailError):
    """Network error, timeout or a 5xx answer after retries."""


class LabelExists(GmailError):
    """``create_label`` or ``rename_label`` hit a name that is already taken."""


class HistoryExpired(GmailError):
    """The ``history_id`` is too old (Gmail answered 404). The caller does a full sync."""


# ---------------------------------------------------------------- data types


@dataclass(frozen=True, slots=True)
class Profile:
    """``users.getProfile``. ``address`` is the mailbox address, kept in memory only."""

    address: str
    history_id: str


@dataclass(frozen=True, slots=True)
class GmailLabel:
    """A Gmail label. ``id`` differs from ``name`` for user labels; system labels have ``id == name``."""

    id: str
    name: str
    type: LabelType


@dataclass(frozen=True, slots=True)
class GmailAttachment:
    """What an attached file is called, never its content."""

    name: str
    mime_type: str
    size: int


@dataclass(frozen=True, slots=True)
class GmailMessage:
    """One message.

    Header fields are always filled. ``plain`` and ``html`` are the decoded text
    parts and are filled only when the thread was read with ``full=True``
    (``None`` otherwise). A real message may have both, one or neither.
    Address fields are the raw header values, e.g. ``"Ada Example <ada@example.com>"``.
    """

    id: str
    thread_id: str
    label_ids: tuple[str, ...]
    from_: str
    to: tuple[str, ...]
    cc: tuple[str, ...]
    reply_to: str | None
    subject: str
    date: datetime
    """Timezone-aware UTC."""
    rfc_message_id: str
    """The ``Message-ID`` header, with angle brackets. Used for ``In-Reply-To`` and ``References``."""
    references: str
    """The ``References`` header (may be empty)."""
    plain: str | None = None
    html: str | None = None
    snippet: str = field(default="", repr=False)
    """Gmail's short text preview (about 200 characters, entity-decoded; ``""`` when unknown).
    Present even for header-only reads. Used only as a hint (see ``app.gmail.sync.organized_marker``);
    never stored."""
    unsubscribe: bool = False
    """It has a ``List-Unsubscribe`` header, as mailing lists do. Only that it is there: the address in it is
    never kept or opened."""
    attachments: tuple[GmailAttachment, ...] = ()
    """The attached files' names, types and sizes. Filled only for full reads."""
    from_raw: str = field(default="", repr=False)
    """The ``From`` header before encoded words are decoded (``""``: ``from_`` is as it arrived)."""
    authentication_results: str = field(default="", repr=False)
    """The first ``Authentication-Results`` header (Gmail's own goes on top). Filled only for full reads."""

    @property
    def sent_by_owner(self) -> bool:
        """True when the message carries Gmail's ``SENT`` label. The only proof the owner wrote it."""
        return SENT in self.label_ids


@dataclass(frozen=True, slots=True)
class GmailThread:
    """A thread. ``messages`` are oldest first. Labels are the union of the messages' labels."""

    id: str
    history_id: str
    messages: tuple[GmailMessage, ...]

    @property
    def label_ids(self) -> frozenset[str]:
        return frozenset(label for m in self.messages for label in m.label_ids)

    @property
    def last_message(self) -> GmailMessage:
        return self.messages[-1]

    @property
    def subject(self) -> str:
        """Subject of the first message (Gmail's thread subject)."""
        return self.messages[0].subject if self.messages else ""


@dataclass(frozen=True, slots=True)
class HistoryDelta:
    """What changed since a history ID. The caller re-fetches ``changed_thread_ids`` and drops ``deleted_thread_ids``."""

    history_id: str
    """The mailbox's newest history ID; store it for the next call."""
    changed_thread_ids: tuple[str, ...] = field(default_factory=tuple)
    deleted_thread_ids: tuple[str, ...] = field(default_factory=tuple)


# ---------------------------------------------------------------- the Protocol


@runtime_checkable
class GmailClient(Protocol):
    """Everything the app does with Gmail. Every method may raise ``GmailError`` subclasses.

    Behaviour both implementations must share (the contract suite checks it):

    - Label IDs differ from names. ``list_labels`` returns user and system labels.
    - A thread's labels are the union of its messages' labels.
    - ``modify_thread`` is atomic: add and remove happen together or not at all.
      Adding a label that is present, or removing one that is absent, is not an error.
      It returns the thread as Gmail reports it after the change.
    - ``send`` gives the new message the ``SENT`` label, and puts it in ``thread_id``
      when given. It returns the sent message (headers only, no body parts).
    - ``trash_thread`` moves the thread out of the inbox. It never deletes permanently.
    - History IDs only grow.
    """

    async def profile(self) -> Profile: ...

    async def list_labels(self) -> list[GmailLabel]: ...

    async def create_label(self, name: str) -> GmailLabel:
        """Raises ``LabelExists`` when the name is taken (compared ignoring case, as Gmail does)."""
        ...

    async def rename_label(self, label_id: str, name: str) -> GmailLabel: ...

    async def delete_label(self, label_id: str) -> None: ...

    async def list_inbox_thread_ids(self, limit: int) -> list[str]:
        """Newest first, at most ``limit`` IDs of threads that have the ``INBOX`` label."""
        ...

    async def list_unlabelled_thread_ids(self, scope: MailScope, limit: int) -> list[str]:
        """Newest first, at most ``limit`` IDs of threads with a message that has no user label.

        Never sent mail, chats, drafts, spam or trash. Gmail searches message by message, so a labelled thread
        can appear when only its newest message lacks the label: check ``GmailThread.label_ids`` before use.
        """
        ...

    async def get_thread(self, thread_id: str, *, full: bool) -> GmailThread:
        """``full=False`` reads headers only (``plain`` and ``html`` are ``None``). Raises ``GmailNotFound``."""
        ...

    async def get_message(self, message_id: str) -> GmailMessage:
        """One message with its bodies (``messages.get`` format full, 20 units): Gmail's own message ID,
        as found in ``ThreadHeader.last_message_id``. Raises ``GmailNotFound``. Classification reads only
        the last message this way instead of a whole thread."""
        ...

    async def inline_image(self, message_id: str, content_id: str) -> tuple[str, bytes]:
        """``(MIME type, bytes)`` of the image part with that ``Content-ID``. Raises ``GmailNotFound``."""
        ...

    async def modify_thread(self, thread_id: str, add: list[str], remove: list[str]) -> GmailThread:
        """Label IDs, not names. Returns the thread with headers only."""
        ...

    async def trash_thread(self, thread_id: str) -> None: ...

    async def send(self, raw_message: bytes, thread_id: str | None) -> GmailMessage:
        """``raw_message`` is an RFC 5322 message (the adapter base64url-encodes it)."""
        ...

    async def history_since(self, history_id: str) -> HistoryDelta:
        """Raises ``HistoryExpired`` for an ID Gmail no longer knows."""
        ...


@runtime_checkable
class FakeGmailControls(Protocol):
    """Extra controls only ``FakeGmail`` has, used by the test hooks (section 13.8) and tests."""

    def reset(self) -> None:
        """Back to the fixture mailbox (``app.gmail.fixtures``), clear injected failures."""
        ...

    def fail_next(self, op: GmailOp, error: GmailFailure) -> None:
        """The next call of ``op`` raises the matching error once, then behaviour returns to normal."""
        ...

    def add_message(
        self,
        thread_id: str,
        *,
        from_owner: bool,
        text: str,
        subject: str | None = None,
        label_names: list[str] | None = None,
    ) -> GmailMessage:
        """Add a plain-text message. Creates the thread, in the inbox, if the ID is unknown
        (``subject`` and ``label_names`` apply then; unknown label names become user labels)."""
        ...
