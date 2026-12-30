"""``FakeGmail``: an in-memory mailbox that behaves like Gmail where it matters (guide section 14.1).

Copied behaviour: label IDs differ from names; a thread's labels are the union of its
messages' labels; ``modify_thread`` is atomic; a sent message gets ``SENT`` and joins the
thread it is sent into; a message sent to the owner's own address also lands in the inbox;
trashing a thread takes it out of the inbox and never deletes it; history IDs only grow.

Not modelled: attachments, drafts, spam filtering, Gmail's subject matching for threading.
Everything is in memory and shared by nobody, so it needs no locking. ``bounded`` limits how much can be added.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from email import message_from_bytes, policy

from app.gmail._parse import message_from_raw, split_addresses
from app.gmail.base import (
    DRAFT,
    INBOX,
    SENT,
    SPAM,
    TRASH,
    GmailAuthError,
    GmailError,
    GmailFailure,
    GmailLabel,
    GmailMessage,
    GmailNotFound,
    GmailOp,
    GmailRateLimited,
    GmailThread,
    GmailUnavailable,
    HistoryDelta,
    HistoryExpired,
    LabelExists,
    MailScope,
    Profile,
)
from app.gmail.fixtures import (
    INLINE_IMAGES,
    OWNER_ADDRESS,
    fixture_labels,
    fixture_threads,
)

_UNREAD = "UNREAD"

# A stranger's sample mailbox (``bounded``) lives in the memory that everyone shares, so it can't grow without end.
MAX_SENT_CHARS = 200_000
MAX_SENT_MESSAGES = 200
MAX_SENT_TOTAL_CHARS = 1_000_000
MAX_LABELS = 200
MAX_LOG = 500


class FakeGmail:
    """In-memory ``GmailClient`` plus ``FakeGmailControls``. ``clock`` supplies the time for new messages."""

    def __init__(
        self, *, owner_address: str = OWNER_ADDRESS, clock: Callable[[], datetime], bounded: bool = False
    ) -> None:
        self.owner_address = owner_address
        self._clock = clock
        self._counter = 0  # history ID; survives reset() so IDs only grow
        self._serial = 0
        self._floor = 0
        self._failures: list[tuple[GmailOp, GmailFailure]] = []
        self._calls: list[GmailOp] = []
        self._bounded = bounded
        self._load()

    # ------------------------------------------------------------ setup and controls

    def _load(self) -> None:
        self._added_chars = 0
        self._added_messages = 0
        self._labels: list[GmailLabel] = fixture_labels()
        self._threads: dict[str, list[GmailMessage]] = {}
        self._thread_history: dict[str, str] = {}
        self._log: list[tuple[int, str, bool]] = []  # (history id, thread id, deleted)
        for thread in fixture_threads():
            self._threads[thread.id] = list(thread.messages)
            self._thread_history[thread.id] = thread.history_id
            self._counter = max(self._counter, int(thread.history_id))
        self._floor = self._counter  # IDs from before a reset are expired

    def reset(self) -> None:
        """Back to the fixture mailbox; clears injected failures. History IDs keep growing."""
        self._failures.clear()
        self._calls.clear()
        self._load()
        self._counter += 1
        self._floor = self._counter

    def fail_next(self, op: GmailOp, error: GmailFailure) -> None:
        """The next call of ``op`` raises ``error`` once."""
        self._failures.append((op, error))

    def calls(self) -> list[GmailOp]:
        """Operations called since the last reset, in order (for tests)."""
        return list(self._calls)

    def expire_history(self) -> None:
        """Make every history ID issued so far too old (the next ``history_since`` of one raises)."""
        self._counter += 1
        self._floor = self._counter

    def drop_thread(self, thread_id: str) -> None:
        """Remove a thread entirely, as if it was deleted in Gmail (tests only; the app never does this)."""
        if thread_id not in self._threads:
            raise GmailNotFound("thread not found")
        del self._threads[thread_id]
        del self._thread_history[thread_id]
        self._bump(thread_id, deleted=True)

    def add_message(
        self,
        thread_id: str,
        *,
        from_owner: bool,
        text: str,
        subject: str | None = None,
        label_names: list[str] | None = None,
    ) -> GmailMessage:
        """Add a plain-text message; creates the thread, in the inbox, if the ID is unknown."""
        existing = self._threads.get(thread_id)
        label_ids: list[str] = []
        for name in label_names or []:
            label_ids.append(self._label_id_for_name(name))
        if existing is None:
            sender = f"Demo Owner <{self.owner_address}>" if from_owner else "Sender <sender@example.com>"
            to = ("Other <other@example.com>",) if from_owner else (f"Demo Owner <{self.owner_address}>",)
            ids = [INBOX, *label_ids, *((SENT,) if from_owner else ())]
            references = ""
            subj = subject if subject is not None else "(fake)"
        else:
            first_other = next((m.from_ for m in existing if not m.sent_by_owner), "Sender <sender@example.com>")
            sender = f"Demo Owner <{self.owner_address}>" if from_owner else first_other
            to = (first_other,) if from_owner else (f"Demo Owner <{self.owner_address}>",)
            ids = [SENT, *label_ids] if from_owner else [INBOX, _UNREAD, *label_ids]
            references = " ".join(m.rfc_message_id for m in existing)
            subj = subject if subject is not None else f"Re: {existing[0].subject}"
        self._serial += 1
        message = GmailMessage(
            id=f"fm_{self._serial}",
            thread_id=thread_id,
            label_ids=tuple(dict.fromkeys(ids)),
            from_=sender,
            to=to,
            cc=(),
            reply_to=None,
            subject=subj,
            date=self._clock(),
            rfc_message_id=f"<fm_{self._serial}@mail.example.com>",
            references=references,
            plain=text,
            html=None,
        )
        self._threads.setdefault(thread_id, []).append(message)
        self._bump(thread_id)
        return replace(_with_snippet(message), plain=None)

    # ------------------------------------------------------------ helpers

    def _check(self, op: GmailOp) -> None:
        if self._bounded:
            del self._calls[:-MAX_LOG], self._log[: -MAX_LOG * 10]
        self._calls.append(op)
        for i, (name, error) in enumerate(self._failures):
            if name == op:
                del self._failures[i]
                raise self._error(error)

    @staticmethod
    def _error(kind: GmailFailure) -> GmailError:
        match kind:
            case "auth":
                return GmailAuthError("fake: token refused")
            case "rate_limited":
                return GmailRateLimited("fake: rate limited", retry_after=1.0)
            case "not_found":
                return GmailNotFound("fake: not found")
            case "unavailable":
                return GmailUnavailable("fake: unavailable")
            case "label_exists":
                return LabelExists("fake: label exists")
            case "history_expired":
                return HistoryExpired("fake: history expired")

    def _bump(self, thread_id: str, *, deleted: bool = False) -> str:
        self._counter += 1
        self._log.append((self._counter, thread_id, deleted))
        if not deleted:
            self._thread_history[thread_id] = str(self._counter)
        return str(self._counter)

    def _label_id_for_name(self, name: str) -> str:
        for label in self._labels:
            if label.name.lower() == name.lower():
                return label.id
        return self._new_user_label(name).id

    def _new_user_label(self, name: str) -> GmailLabel:
        numbers = [int(x.id.split("_")[1]) for x in self._labels if x.id.startswith("Label_")]
        label = GmailLabel(f"Label_{max(numbers, default=0) + 1}", name, "user")
        self._labels.append(label)
        return label

    def _thread(self, thread_id: str, *, full: bool) -> GmailThread:
        messages = self._threads.get(thread_id)
        if not messages:
            raise GmailNotFound("thread not found")
        shown = tuple(
            _with_snippet(m) if full else replace(_with_snippet(m), plain=None, html=None, attachments=())
            for m in messages
        )
        return GmailThread(id=thread_id, history_id=self._thread_history[thread_id], messages=shown)

    def _known_label(self, label_id: str) -> bool:
        return any(label.id == label_id for label in self._labels)

    # ------------------------------------------------------------ GmailClient

    async def profile(self) -> Profile:
        self._check("profile")
        return Profile(address=self.owner_address, history_id=str(self._counter))

    async def list_labels(self) -> list[GmailLabel]:
        self._check("list_labels")
        return list(self._labels)

    async def create_label(self, name: str) -> GmailLabel:
        self._check("create_label")
        if any(label.name.lower() == name.lower() for label in self._labels):
            raise LabelExists("label name taken")
        if self._bounded and len(self._labels) >= MAX_LABELS:
            raise GmailUnavailable("fake: the sample mailbox has too many labels")
        return self._new_user_label(name)

    async def rename_label(self, label_id: str, name: str) -> GmailLabel:
        self._check("rename_label")
        for i, label in enumerate(self._labels):
            if label.id == label_id:
                if label.type == "system":
                    raise GmailError("system labels cannot be renamed")
                if any(o.id != label_id and o.name.lower() == name.lower() for o in self._labels):
                    raise LabelExists("label name taken")
                self._labels[i] = replace(label, name=name)
                return self._labels[i]
        raise GmailNotFound("label not found")

    async def delete_label(self, label_id: str) -> None:
        self._check("delete_label")
        label = next((x for x in self._labels if x.id == label_id), None)
        if label is None:
            raise GmailNotFound("label not found")
        if label.type == "system":
            raise GmailError("system labels cannot be deleted")
        self._labels.remove(label)
        for thread_id, messages in self._threads.items():
            if any(label_id in m.label_ids for m in messages):
                self._threads[thread_id] = [
                    replace(m, label_ids=tuple(x for x in m.label_ids if x != label_id)) for m in messages
                ]
                self._bump(thread_id)

    async def list_inbox_thread_ids(self, limit: int) -> list[str]:
        self._check("list_inbox_thread_ids")
        rows = [(msgs[-1].date, tid) for tid, msgs in self._threads.items() if any(INBOX in m.label_ids for m in msgs)]
        rows.sort(key=lambda r: (r[0], r[1]), reverse=True)
        return [tid for _, tid in rows[: max(0, limit)]]

    async def list_unlabelled_thread_ids(self, scope: MailScope, limit: int) -> list[str]:
        self._check("list_unlabelled_thread_ids")
        users = {x.id for x in self._labels if x.type == "user"}
        never = {SENT, DRAFT, SPAM, TRASH, "CHAT"}
        rows = []
        for tid, messages in self._threads.items():
            for m in messages:
                ids = set(m.label_ids)
                if not ids & (users | never) and (scope == "all_mail" or INBOX in ids):
                    rows.append((messages[-1].date, tid))
                    break
        rows.sort(reverse=True)
        return [tid for _, tid in rows[: max(0, limit)]]

    async def get_thread(self, thread_id: str, *, full: bool) -> GmailThread:
        self._check("get_thread")
        return self._thread(thread_id, full=full)

    async def get_message(self, message_id: str) -> GmailMessage:
        self._check("get_message")
        for messages in self._threads.values():
            for message in messages:
                if message.id == message_id:
                    return _with_snippet(message)
        raise GmailNotFound("message not found")

    async def inline_image(self, message_id: str, content_id: str) -> tuple[str, bytes]:
        self._check("inline_image")
        found = INLINE_IMAGES.get(content_id)
        message = next((m for ms in self._threads.values() for m in ms if m.id == message_id), None)
        if found is None or message is None or f"cid:{content_id}" not in (message.html or ""):
            raise GmailNotFound("image not found")
        return found

    async def modify_thread(self, thread_id: str, add: list[str], remove: list[str]) -> GmailThread:
        self._check("modify_thread")
        messages = self._threads.get(thread_id)
        if not messages:
            raise GmailNotFound("thread not found")
        unknown = [x for x in (*add, *remove) if not self._known_label(x)]
        if unknown:  # validate first so the change is all or nothing
            raise GmailNotFound("label not found")
        changed = False
        updated: list[GmailMessage] = []
        for m in messages:
            ids = [x for x in m.label_ids if x not in remove]
            ids += [x for x in add if x not in ids]
            if tuple(ids) != m.label_ids:
                changed = True
                m = replace(m, label_ids=tuple(ids))
            updated.append(m)
        if changed:
            self._threads[thread_id] = updated
            self._bump(thread_id)
        return self._thread(thread_id, full=False)

    async def trash_thread(self, thread_id: str) -> None:
        self._check("trash_thread")
        messages = self._threads.get(thread_id)
        if not messages:
            raise GmailNotFound("thread not found")
        self._threads[thread_id] = [
            replace(m, label_ids=tuple(dict.fromkeys([*(x for x in m.label_ids if x != INBOX), TRASH])))
            for m in messages
        ]
        self._bump(thread_id)

    async def send(self, raw_message: bytes, thread_id: str | None) -> GmailMessage:
        self._check("send")
        if thread_id is not None and thread_id not in self._threads:
            raise GmailNotFound("thread not found")
        self._serial += 1
        message_id = f"fm_{self._serial}"
        target = thread_id or f"ft_{self._serial}"
        parsed = message_from_raw(
            raw_message,
            message_id=message_id,
            thread_id=target,
            label_ids=(SENT,),
            fallback_date=self._clock(),
            fallback_from=self.owner_address,
            with_body=True,
        )
        recipients = {a.lower() for a in _bare(parsed.to + parsed.cc + _bcc(raw_message))}
        if self._bounded:
            size = len(raw_message)
            if (
                size > MAX_SENT_CHARS
                or self._added_messages >= MAX_SENT_MESSAGES
                or self._added_chars + size > MAX_SENT_TOTAL_CHARS
            ):
                raise GmailUnavailable("fake: the sample mailbox is full")
            self._added_messages += 1
            self._added_chars += size
        labels = (SENT, INBOX, _UNREAD) if self.owner_address.lower() in recipients else (SENT,)
        message = replace(parsed, label_ids=labels, date=self._clock())
        self._threads.setdefault(target, []).append(message)
        self._bump(target)
        return replace(_with_snippet(message), plain=None, html=None)

    async def history_since(self, history_id: str) -> HistoryDelta:
        self._check("history_since")
        try:
            start = int(history_id)
        except ValueError:
            raise HistoryExpired("history id not understood") from None
        if start < self._floor or start > self._counter:
            raise HistoryExpired("history id too old")
        changed: dict[str, None] = {}
        deleted: dict[str, None] = {}
        for hid, tid, gone in self._log:
            if hid <= start:
                continue
            if gone:
                changed.pop(tid, None)
                deleted[tid] = None
            elif tid not in deleted:
                changed[tid] = None
        return HistoryDelta(str(self._counter), tuple(changed), tuple(deleted))


def _with_snippet(message: GmailMessage) -> GmailMessage:
    """Fill ``snippet`` like Gmail: the text with whitespace collapsed, about 200 characters."""
    text = message.plain if message.plain is not None else re.sub(r"<[^>]+>", " ", message.html or "")
    return replace(message, snippet=" ".join(text.split())[:200])


def _bare(addresses: tuple[str, ...]) -> list[str]:
    out = []
    for a in addresses:
        out.append(a[a.rfind("<") + 1 :].rstrip(">").strip() if "<" in a else a.strip())
    return out


def _bcc(raw: bytes) -> tuple[str, ...]:
    value = message_from_bytes(raw, policy=policy.default)["Bcc"]
    return split_addresses(None if value is None else str(value))
