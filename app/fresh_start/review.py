"""Approving suggestions, and undoing an approval: the only places where Fresh Start changes a mailbox.

Approving adds one label and, only when the person chose it, takes the email out of the inbox (archive). It never
trashes or deletes. Each change is written down before it is made, and undoing takes back exactly that.

An email is claimed first, so two requests can't both work on it, and it is marked ``applied`` only when Gmail's
answer shows the label. An email that got a label meanwhile is left alone. If a request dies half way, its emails
can be approved again after two minutes; one that already has the label then needs no second change.

An email that seems to give the sorter orders (``detect.py``) is approved only by itself, with ``checked`` set: the
person looked at that one. No approve-all, here or added later, can take it along.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field
from uuid import UUID

from app.api.gmailops import NOT_DONE, run_budgeted
from app.domain.classify import classify_label_names
from app.domain.grouping import to_label_view
from app.domain.models import GmailLabel, GroupingSettings
from app.fresh_start import store
from app.fresh_start.prompt import clean_line
from app.fresh_start.store import Db
from app.gmail.base import (
    INBOX,
    SPAM,
    TRASH,
    GmailClient,
    GmailError,
    GmailNotFound,
    GmailThread,
    GmailUnavailable,
    LabelExists,
)
from app.gmail.errors import ChangedButUnread

__all__ = ["Decision", "Decisions", "UnknownProposal", "approve", "reject", "undo"]

ALREADY_LABELLED = "This email has a label by now, so it was left alone."
IN_PROGRESS = "This one is being approved right now."
NO_LABEL = "Choose a label first."
BAD_LABEL = "That name can't be used for a label here."
CHECK_FIRST = "This email seems to give instructions to the sorter. Check it and approve it on its own."
ALREADY_APPLIED = "The label was already added. Change it in the inbox."
GONE = "That email is no longer in the mailbox."
NOT_APPLIED = "Gmail did not apply the change"
#: The most emails one request changes back; the browser asks again for the rest.
UNDO_AT_ONCE = 100


class UnknownProposal(Exception):
    """An id that is not a suggestion of this run."""


@dataclass(frozen=True, slots=True)
class Decision:
    status: str
    """A wire status (``ProposalStatus``)."""
    error: str | None = None


@dataclass
class Decisions:
    results: dict[UUID, Decision] = field(default_factory=dict)
    created: list[str] = field(default_factory=list)
    threads: list[GmailThread] = field(default_factory=list)
    """What Gmail returned for the emails it changed, for the inbox's cache."""
    reproposed: int = 0
    """Other waiting suggestions that changed because of these decisions."""


def _shown(status: str) -> str:
    return {"applying": "proposed", "undoing": "applied"}.get(status, status)


async def _load(db: Db, run_id: UUID, ids: Sequence[UUID]) -> dict[UUID, store.Row]:
    rows = await store.get_emails(db, run_id, ids)
    if set(ids) - set(rows):
        raise UnknownProposal
    return rows


async def reject(db: Db, run_id: UUID, ids: Sequence[UUID]) -> Decisions:
    rows = await _load(db, run_id, ids)
    done = await store.reject(db, run_id, ids)
    out = Decisions()
    for i in ids:
        if i in done:
            out.results[i] = Decision("rejected")
        else:
            status = _shown(rows[i]["status"])
            out.results[i] = Decision(status, ALREADY_APPLIED if status == "applied" else IN_PROGRESS)
    if done:
        out.reproposed = await store.learn(db, run_id)
    return out


class _Labels:
    """The mailbox's labels, and new ones made once however many emails need them."""

    def __init__(self, gmail: GmailClient, labels: Sequence[GmailLabel], settings: GroupingSettings) -> None:
        self._gmail = gmail
        self._settings = settings
        self._lock = asyncio.Lock()
        self._allowed = {n.casefold(): n for n in classify_label_names(labels, settings)}
        self._by_name = {x.name.casefold(): x for x in labels}
        self.user_ids = {x.id for x in labels if x.type == "user"}
        self.created: list[str] = []

    def usable(self, name: str) -> str | None:
        """The label's real name when it may be added: one of the person's sorting labels, or a valid new name."""
        clean = " ".join(name.split())
        if clean != clean_line(name, 100) or not clean:
            return None
        known = self._allowed.get(clean.casefold())
        if known is not None:
            return known
        is_ai, _, groupable = to_label_view(GmailLabel("", clean, "user"), self._settings)
        if clean.casefold() in self._by_name or is_ai or not groupable or clean.startswith(self._settings.ai_prefix):
            return None
        return clean

    def known_id(self, name: str) -> str | None:
        label = self._by_name.get(name.casefold())
        return label.id if label else None

    async def id_of(self, name: str) -> str:
        async with self._lock:
            label = self._by_name.get(name.casefold())
            if label is None:
                try:
                    label = await self._gmail.create_label(name)
                    self.created.append(label.name)
                except LabelExists:  # made by another request a moment ago
                    fresh = {x.name.casefold(): x for x in await self._gmail.list_labels()}
                    if name.casefold() not in fresh:
                        raise
                    label = fresh[name.casefold()]
                self._by_name[name.casefold()] = label
                self.user_ids.add(label.id)
            return label.id


async def approve(
    db: Db,
    gmail: GmailClient,
    run_id: UUID,
    items: Sequence[tuple[UUID, str | None]],
    settings: GroupingSettings,
    failure_text: Callable[[GmailError], str],
    checked: Collection[UUID] = (),
    *,
    approval_id: UUID,
    archive: bool = False,
) -> Decisions:
    """Add the suggested (or the given) label to each email, and with ``archive`` take it out of the inbox.
    Raises a ``GmailError`` only before any change."""
    rows = await _load(db, run_id, [i for i, _ in items])
    labels = _Labels(gmail, await gmail.list_labels(), settings)
    out = Decisions()
    wanted: dict[UUID, tuple[str, bool]] = {}
    for i, given in items:
        row = rows[i]
        name = given or row["label"]
        if row["status"] in ("applied", "undoing"):
            same = given is None or given.casefold() == (row["label"] or "").casefold()
            out.results[i] = Decision("applied", None if same else ALREADY_APPLIED)
        elif row["suspicious"] and not (len(items) == 1 and i in checked):
            out.results[i] = Decision(_shown(row["status"]), CHECK_FIRST)
        elif not name:
            out.results[i] = Decision(_shown(row["status"]), NO_LABEL)
        elif (usable := labels.usable(name)) is None:
            out.results[i] = Decision(_shown(row["status"]), BAD_LABEL)
        else:
            picked = given is not None and usable.casefold() != (row["label"] or "").casefold()
            wanted[i] = (usable, picked)
    claimed = await store.claim(db, run_id, wanted, approval_id) if wanted else set()
    todo = [i for i in wanted if i in claimed]
    out.results |= {i: Decision("proposed", IN_PROGRESS) for i in wanted if i not in claimed}

    async def one(i: UUID) -> tuple[Decision, GmailThread | None]:
        try:
            return await _add_label(db, gmail, i, rows[i]["thread_id"], wanted[i][0], labels, archive)
        except GmailError as exc:
            return Decision("failed", failure_text(exc)), None

    save: list[tuple[UUID, str, str | None]] = []
    finished: list[tuple[Decision, GmailThread | None] | None] = [None] * len(todo)
    try:
        finished = await run_budgeted(todo, one)
    finally:
        for i, result in zip(todo, finished, strict=True):
            if result is None:  # out of time: as it was before
                before = _shown(rows[i]["status"])
                out.results[i] = Decision(before, NOT_DONE)
                save.append((i, before, rows[i]["label"]))
                continue
            decision, thread = result
            out.results[i] = decision
            save.append((i, decision.status, wanted[i][0]))
            if thread is not None:
                out.threads.append(thread)
        if save:
            await store.save_decisions(db, save)
    if any(d.status == "applied" for d in out.results.values()):
        out.reproposed = await store.learn(db, run_id)
    out.created = labels.created
    return out


async def _add_label(
    db: Db,
    gmail: GmailClient,
    email_id: UUID,
    thread_id: str,
    name: str,
    labels: _Labels,
    archive: bool,
) -> tuple[Decision, GmailThread | None]:
    thread = await gmail.get_thread(thread_id, full=False)
    has = thread.label_ids & labels.user_ids
    if has and has != {labels.known_id(name)}:
        return Decision("failed", ALREADY_LABELLED), None
    # Already there: added before, by a request that died or by hand.
    add = [] if has else [await labels.id_of(name)]
    remove = [INBOX] if archive and INBOX in thread.label_ids else []
    if not add and not remove:
        return Decision("applied"), None
    await store.record_change(db, email_id, add[0] if add else None, bool(remove))
    try:
        changed = await gmail.modify_thread(thread_id, add, remove)
    except ChangedButUnread:
        return Decision("applied"), None
    except GmailUnavailable:
        raise  # the change may have been made, so what was written down stays
    except GmailError:
        if add:  # the label was not there, and was not added now: nothing of this run's is on the email
            await store.forget_change(db, email_id)
        raise
    if any(x not in changed.label_ids for x in add) or any(x in changed.label_ids for x in remove):
        if add:
            await store.forget_change(db, email_id)
        return Decision("failed", NOT_APPLIED), None
    return Decision("applied"), changed


# ---------------------------------------------------------------- undo


async def undo(
    db: Db, gmail: GmailClient, run_id: UUID, approval_id: UUID, failure_text: Callable[[GmailError], str]
) -> tuple[Decisions, int]:
    """Take back what one approval changed: the label it added, and the inbox for the emails it archived. Other
    labels are not touched, and no label is deleted. Returns what happened and how many emails are still to do."""
    rows, remaining = await store.claim_undo(db, run_id, approval_id, limit=UNDO_AT_ONCE)

    async def one(row: store.Row) -> tuple[Decision, GmailThread | None, bool]:
        try:
            thread = await gmail.get_thread(row["thread_id"], full=False)
            ids = thread.label_ids
            remove = [row["added_label_id"]] if row["added_label_id"] in ids else []
            # Not out of Trash or Spam: the person put it there since.
            add = [INBOX] if row["archived"] and not ids & {INBOX, TRASH, SPAM} else []
            if not add and not remove:
                return Decision("proposed"), None, False
            try:
                changed = await gmail.modify_thread(row["thread_id"], add, remove)
            except ChangedButUnread:
                return Decision("proposed"), None, False
            if any(x not in changed.label_ids for x in add) or any(x in changed.label_ids for x in remove):
                return Decision("applied", NOT_APPLIED), None, False
            return Decision("proposed"), changed, False
        except GmailNotFound:
            return Decision("failed", GONE), None, True
        except GmailError as exc:
            return Decision("applied", failure_text(exc)), None, False

    out = Decisions()
    finished: list[tuple[Decision, GmailThread | None, bool] | None] = [None] * len(rows)
    try:
        finished = await run_budgeted(rows, one)
    finally:
        undone: list[UUID] = []
        gone: list[UUID] = []
        kept: list[UUID] = []
        for row, result in zip(rows, finished, strict=True):
            decision, thread, missing = result or (Decision("applied", NOT_DONE), None, False)
            out.results[row["id"]] = decision
            (gone if missing else undone if decision.status == "proposed" else kept).append(row["id"])
            if thread is not None:
                out.threads.append(thread)
        if rows:
            await store.save_undone(db, undone, gone, kept)
    return out, remaining
