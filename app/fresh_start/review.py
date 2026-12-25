"""Approving suggestions, and undoing an approval: the only places where Fresh Start changes a mailbox.

Approving adds one label and, only when the person chose it, takes the email out of the inbox (archive). It never
trashes or deletes. Each change is written down before it is made, and only for an email still claimed by this
request; when Gmail fails, the thread is read again, and what did not happen is forgotten. Undoing takes back what
is written down.

An email is claimed first, so two requests can't both work on it, and it is marked ``applied`` only when Gmail's
answer shows the label. An email that got a label meanwhile is left alone. If a request dies half way, its emails
can be approved again after two minutes; one that already has the label then needs no second change.

An email that seems to give the sorter orders (``detect.py``) is approved only by itself, with ``checked`` set: the
person looked at that one. No approve-all, here or added later, can take it along.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field
from datetime import datetime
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
#: One change of one email, the adapter's own retries included. Far below ``store.CLAIM_SECONDS``, so that nobody
#: takes an email over, or undoes it, while its change may still arrive.
CHANGE_SECONDS = 30.0
#: The most emails one request changes back; the browser asks again for the rest.
UNDO_AT_ONCE = 100


TAKEN_OVER = "Not changed: this took too long. Try again."
WENT_WRONG = "Something went wrong. Try again."
NEW_MAIL = "Labelled, but left in your inbox: a newer message arrived in this conversation."

logger = logging.getLogger("winnowbox.fresh_start")


class UnknownProposal(Exception):
    """An id that is not a suggestion of this run."""


@dataclass(frozen=True, slots=True)
class Decision:
    status: str
    """A wire status (``ProposalStatus``)."""
    error: str | None = None
    note: str | None = None
    """Done, but not all that was asked."""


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
        # Nothing may get out of here: the other emails go on, and each must be saved as what happened to it.
        try:
            row = rows[i]
            return await _add_label(db, gmail, (i, approval_id), row, wanted[i][0], labels, archive)
        except GmailError as exc:
            return Decision("failed", failure_text(exc)), None
        except Exception as exc:
            logger.error("approval failed: %s", type(exc).__name__)
            return Decision("failed", WENT_WRONG), None

    # A request that is cut off here saves nothing: its emails stay claimed, can be approved again after two
    # minutes, and what was written down for them can be undone.
    finished = await run_budgeted(todo, one)
    save: list[tuple[UUID, str, str | None]] = []
    for i, result in zip(todo, finished, strict=True):
        if result is None:  # out of time: as it was before
            out.results[i] = Decision(_shown(rows[i]["status"]), NOT_DONE)
            # Left over from a request that died: "failed", so that what it may have changed can still be undone.
            before = "failed" if rows[i]["status"] == "applying" else _shown(rows[i]["status"])
            save.append((i, before, rows[i]["label"]))
            continue
        decision, thread = result
        out.results[i] = decision
        save.append((i, decision.status, wanted[i][0]))
        if thread is not None:
            out.threads.append(thread)
    if save:
        await store.save_decisions(db, approval_id, save)
    if any(d.status == "applied" for d in out.results.values()):
        out.reproposed = await store.learn(db, run_id)
    out.created = labels.created
    return out


async def _add_label(
    db: Db,
    gmail: GmailClient,
    claim: tuple[UUID, UUID],
    row: store.Row,
    name: str,
    labels: _Labels,
    archive: bool,
) -> tuple[Decision, GmailThread | None]:
    """``claim``: the email's id and the approval that holds it."""
    email_id, approval_id = claim
    thread_id: str = row["thread_id"]
    thread = await gmail.get_thread(thread_id, full=False)
    has = thread.label_ids & labels.user_ids
    if has and has != {labels.known_id(name)}:
        await store.record_change(db, email_id, approval_id, None, thread.label_ids, False)
        return Decision("failed", ALREADY_LABELLED), None
    # Already there: added before, by a request that died or by hand.
    add = [] if has else [await labels.id_of(name)]
    # Never out of the inbox with a message the run has not seen.
    read_up_to: datetime = row["sent_at"]
    newer = any(m.date > read_up_to for m in thread.messages)
    in_inbox = INBOX in thread.label_ids
    remove = [INBOX] if archive and in_inbox and not newer else []
    done = Decision("applied", note=NEW_MAIL if archive and in_inbox and newer else None)
    if not await store.record_change(
        db, email_id, approval_id, add[0] if add else None, thread.label_ids, bool(remove)
    ):
        return Decision("failed", TAKEN_OVER), None
    if not add and not remove:
        return done, None
    failure: GmailError | None = None
    now: GmailThread | None = None
    try:
        async with asyncio.timeout(CHANGE_SECONDS):
            now = await gmail.modify_thread(thread_id, add, remove)
    except ChangedButUnread:
        return done, None
    except (GmailError, TimeoutError) as exc:
        failure = exc if isinstance(exc, GmailError) else GmailUnavailable("the change took too long")
        # Whatever the last error says, an earlier try inside the adapter may have got through (a timeout, then
        # "too many requests"). Only the thread itself can tell.
        try:
            async with asyncio.timeout(CHANGE_SECONDS):
                now = await gmail.get_thread(thread_id, full=False)
        except (GmailError, TimeoutError):
            raise failure from None  # nobody knows: what was written down stays
    assert now is not None
    # Each part by itself: a message that arrived meanwhile brings its own INBOX, which says nothing about ours.
    labelled = bool(add) and all(x in now.label_ids for x in add)
    archived = bool(remove) and _left_the_inbox(thread, now)
    # It is one call to Gmail, so the label being there means the whole change landed.
    if labelled or (archived and not add):
        return done, now
    await store.forget_change(db, email_id, approval_id, label=bool(add), archive=bool(remove) and not archived)
    if failure is not None:
        raise failure
    return Decision("failed", NOT_APPLIED), None


def _left_the_inbox(before: GmailThread, now: GmailThread) -> bool:
    """Every message that was in the inbox is out of it."""
    were = {m.id for m in before.messages if INBOX in m.label_ids}
    return not any(m.id in were and INBOX in m.label_ids for m in now.messages)


def _shows(thread: GmailThread, add: Sequence[str], remove: Sequence[str]) -> bool:
    return all(x in thread.label_ids for x in add) and not any(x in thread.label_ids for x in remove)


# ---------------------------------------------------------------- undo


async def undo(
    db: Db, gmail: GmailClient, run_id: UUID, approval_id: UUID, failure_text: Callable[[GmailError], str]
) -> tuple[Decisions, int]:
    """Take back what one approval changed: the label it added, and the inbox for the emails it archived. Other
    labels are not touched, and no label is deleted. Returns what happened and how many emails are still to do."""
    rows, remaining = await store.claim_undo(db, run_id, approval_id, limit=UNDO_AT_ONCE)

    async def one(row: store.Row) -> tuple[Decision, GmailThread | None, bool]:
        # What the email is when it is taken back, and what it stays when it can't be.
        then = "rejected" if row["status"] == "rejected" else "proposed"
        kept = row["status"] if row["status"] in ("failed", "rejected") else "applied"
        try:
            thread = await gmail.get_thread(row["thread_id"], full=False)
            ids = thread.label_ids
            remove = [row["added_label_id"]] if row["added_label_id"] in ids else []
            # Not out of Trash or Spam: the person put it there since.
            # By message: one that arrived since is in the inbox, and the archived ones still are not.
            out_of_inbox = any(INBOX not in m.label_ids for m in thread.messages)
            add = [INBOX] if row["archived"] and out_of_inbox and not ids & {TRASH, SPAM} else []
            if not add and not remove:
                return Decision(then), None, False
            try:
                async with asyncio.timeout(CHANGE_SECONDS):
                    changed = await gmail.modify_thread(row["thread_id"], add, remove)
            except ChangedButUnread:
                return Decision(then), None, False
            if not _shows(changed, add, remove):
                return Decision(kept, NOT_APPLIED), None, False
            return Decision(then), changed, False
        except GmailNotFound:
            return Decision("failed", GONE), None, True
        except GmailError as exc:
            return Decision(kept, failure_text(exc)), None, False
        except Exception as exc:  # a time-out included: it stays undoable
            logger.error("undo failed: %s", type(exc).__name__)
            return Decision(kept, WENT_WRONG), None, False

    out = Decisions()
    finished = await run_budgeted(rows, one)  # cut off: the emails can be undone again after two minutes
    save: list[tuple[UUID, str, bool]] = []
    gone: list[UUID] = []
    for row, result in zip(rows, finished, strict=True):
        if result is None:  # out of time
            kept = row["status"] if row["status"] in ("failed", "rejected") else "applied"
            result = Decision(kept, NOT_DONE), None, False
        decision, thread, missing = result
        out.results[row["id"]] = decision
        if missing:
            gone.append(row["id"])
        else:
            save.append((row["id"], decision.status, decision.error is None))
        if thread is not None:
            out.threads.append(thread)
    if rows:
        await store.save_undone(db, save, gone)
    return out, remaining
