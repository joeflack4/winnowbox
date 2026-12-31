"""Domain types shared by every package (guide sections 7, 9, 10 and 12).

Plain frozen dataclasses with no behaviour beyond tiny helpers and no I/O. Pure
domain functions (``app.domain.*``, owner WP3) take and return these. Routes
(WP5) convert them to the pydantic wire models in ``app.api.schemas``.
``docs/INTERNAL_INTERFACES.md`` lists the functions that use them.

Gmail types (``GmailLabel``, ``GmailThread``) come from ``app.gmail.base`` and
runner types (``Posting``, ``ClassifyItem``) from ``app.runner.base``; they are
re-exported here so domain code needs one import.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from email.utils import parseaddr
from typing import Any, Literal
from uuid import UUID

from app.gmail.base import GmailLabel, GmailMessage, GmailThread
from app.runner.base import ClassifyItem, JobSpec, Posting, RunKind

__all__ = [
    "AI_PREFIX",
    "DEFAULT_ROW_BUTTONS",
    "MAX_CONCURRENT_RUNS",
    "MAX_FIRES_PER_HOUR",
    "MAX_ROW_BUTTONS",
    "MIN_CONCURRENT_RUNS",
    "MIN_FIRES_PER_HOUR",
    "MIN_ROW_BUTTONS",
    "ActionDef",
    "ActionHandler",
    "ActionKind",
    "Category",
    "ClassificationRules",
    "ClassifyItem",
    "ClassifyPartition",
    "ClassifyValidation",
    "ConfirmPlan",
    "GmailLabel",
    "GmailMessage",
    "GmailThread",
    "GroupingSettings",
    "InboxSnapshot",
    "InputMode",
    "JobArgs",
    "JobDecision",
    "JobSpec",
    "MessageText",
    "OrganizeInfo",
    "OrganizeStage",
    "Posting",
    "Run",
    "RunOutcome",
    "RunStatus",
    "Section",
    "SectionKind",
    "SenderKind",
    "SyncOutcome",
    "ThreadHeader",
    "Visibility",
    "address_key",
    "counterpart_for",
    "header_from_thread",
]

#: Default AI-label prefix. The live value is ``GroupingSettings.ai_prefix`` (seeded setting).
AI_PREFIX = "?"

#: Default and limits of the "Buttons on each row" setting.
DEFAULT_ROW_BUTTONS = 5
MIN_ROW_BUTTONS = 1
MAX_ROW_BUTTONS = 10

#: Limits of the "Claude runs per hour" setting (its default, 600, is ``Config.runner_max_fires_per_hour``).
MIN_FIRES_PER_HOUR = 1
MAX_FIRES_PER_HOUR = 10000
#: Limits of the "Claude runs at once" setting (its default, 5, is ``Config.runner_max_concurrent_runs``).
MIN_CONCURRENT_RUNS = 1
MAX_CONCURRENT_RUNS = 100

SectionKind = Literal["uncategorized", "base", "ai", "ignored"]
OrganizeStage = Literal["run", "copy"]
SenderKind = Literal["you_and", "to", "you"]
ActionKind = Literal["builtin", "skill"]
ActionHandler = Literal[
    "confirm_classification",
    "classify",
    "classify_all",
    "apply_to_jobs",
    "organize_hierarchy",
    "archive",
    "trash",
    "reply",
    "forward",
]
InputMode = Literal["ref", "last_message", "full_thread"]
RunStatus = Literal[
    "queued", "firing", "running", "needs_input", "applying", "completed", "failed", "unknown", "cancelled"
]
#: Run statuses that count as active (they match the partial index ``runs_active``).
ACTIVE_RUN_STATUSES: frozenset[str] = frozenset({"queued", "firing", "running", "applying", "needs_input"})

# ---------------------------------------------------------------- settings


@dataclass(frozen=True, slots=True)
class GroupingSettings:
    """The seeded settings that decide sections (section 7.3). ``label_order`` holds base label names."""

    label_order: tuple[str, ...] = ()
    non_group_prefixes: tuple[str, ...] = ("priority:",)
    non_group_names: tuple[str, ...] = (
        "priority:very-high",
        "priority:high",
        "priority:mid-high",
        "priority:mid",
        "priority:mid-low",
        "priority:low",
        "hierarchified-to-archive",
    )
    ai_prefix: str = AI_PREFIX
    row_buttons: int = DEFAULT_ROW_BUTTONS
    """Buttons on each inbox row (1 to 10): Move to group, Label, Archive and the actions. The browser splits them."""


# ---------------------------------------------------------------- threads and sections


@dataclass(frozen=True, slots=True)
class ThreadHeader:
    """A thread's header data: what ``threads_cache`` stores, never a body.

    ``last_from_owner`` is true when the newest message has Gmail's ``SENT`` label.
    ``marker`` is ``"organized"`` when the organize stage is ``copy``, else ``None``.
    ``sender_kind`` and ``counterpart`` say whom a row shows when the owner wrote last (header data only):
    ``"you_and"`` (``counterpart`` is the newest other sender), ``"to"`` (``counterpart`` is the first
    recipient) or ``"you"`` (nobody else). Both are ``None`` when someone else wrote last, and also for rows
    cached before the 0002 migration (a missing kind with ``last_from_owner`` reads as ``"you"``).
    """

    id: str
    subject: str
    sender: str
    last_date: datetime
    label_ids: frozenset[str]
    last_message_id: str
    last_from_owner: bool
    history_id: str
    marker: str | None = None
    counterpart: str | None = None
    sender_kind: SenderKind | None = None


def address_key(value: str) -> str:
    """An address for comparing: lower case, no ``+tag``, no display name (``""`` when there is none)."""
    addr = parseaddr(value)[1].strip().lower()
    local, at, domain = addr.rpartition("@")
    return f"{local.split('+', 1)[0]}@{domain}" if at else addr


def counterpart_for(thread: GmailThread, owner_address: str | None = None) -> tuple[SenderKind | None, str | None]:
    """Whom an inbox row shows when the owner wrote the newest message: ``(kind, address)``.

    The owner is the ``SENT`` label first; ``owner_address`` (the mailbox address, also the ``From`` of
    every ``SENT`` message) is how recipients and unlabelled senders are recognised. Newest other sender
    wins; with none, the first recipient of the newest owner message that has one; else the owner only
    wrote to themselves. Reads headers only.
    """
    if not thread.last_message.sent_by_owner:
        return None, None
    mine = {address_key(m.from_) for m in thread.messages if m.sent_by_owner}
    if owner_address:
        mine.add(address_key(owner_address))
    mine.discard("")
    for m in reversed(thread.messages):
        if not m.sent_by_owner and address_key(m.from_) not in mine and address_key(m.from_):
            return "you_and", m.from_
    for m in reversed(thread.messages):
        if m.sent_by_owner:
            for r in (*m.to, *m.cc):
                if address_key(r) and address_key(r) not in mine:
                    return "to", r
    return "you", None


def header_from_thread(
    thread: GmailThread, *, marker: str | None = None, owner_address: str | None = None
) -> ThreadHeader:
    """Build a ``ThreadHeader`` from a Gmail thread read with ``full=False`` or ``True``."""
    last = thread.last_message
    kind, counterpart = counterpart_for(thread, owner_address)
    return ThreadHeader(
        id=thread.id,
        subject=thread.subject,
        sender=last.from_,
        last_date=last.date,
        label_ids=thread.label_ids,
        last_message_id=last.id,
        last_from_owner=last.sent_by_owner,
        history_id=thread.history_id,
        marker=marker,
        counterpart=counterpart,
        sender_kind=kind,
    )


@dataclass(frozen=True, slots=True)
class Section:
    """One section of the inbox (section 9.1).

    ``key`` is ``"uncategorized"`` or the label ID. ``thread_ids`` are newest first.
    ``base_name`` is the base label name (without the AI prefix) for ``base`` and ``ai``
    sections and ``None`` for Uncategorized. ``action_ids`` is filled by ``build_sections``.
    """

    key: str
    kind: SectionKind
    label_id: str | None
    title: str
    thread_ids: tuple[str, ...]
    base_name: str | None = None
    action_ids: tuple[UUID, ...] = ()


# ---------------------------------------------------------------- actions


@dataclass(frozen=True, slots=True)
class Visibility:
    """Where an action shows (``actions.visibility`` jsonb).

    ``type`` is ``all`` (every section, Uncategorized included), ``uncategorized``,
    ``label_prefix`` (base and AI sections whose base name starts with ``prefix``, ignoring
    case; never Uncategorized), ``ai`` (AI sections only) or ``top_bar`` (not a row action).
    """

    type: Literal["all", "uncategorized", "label_prefix", "ai", "top_bar"] = "all"
    prefix: str | None = None

    def to_json(self) -> dict[str, str]:
        return {"type": self.type} if self.prefix is None else {"type": self.type, "prefix": self.prefix}

    @classmethod
    def from_json(cls, data: dict[str, str]) -> Visibility:
        return cls(type=data["type"], prefix=data.get("prefix"))  # type: ignore[arg-type]


@dataclass(frozen=True, slots=True)
class ActionDef:
    """An ``actions`` row. ``deleted`` is true when ``deleted_at`` is set; such rows are never shown.

    ``forced`` is derived from code, not stored: true for ``confirm_classification``,
    ``classify``, ``apply_to_jobs`` and ``classify_all``. Forced actions are not part of the
    owner's order. ``handler`` is what the server does for a locked or built-in action.
    """

    id: UUID
    key: str | None
    label: str
    icon: str
    kind: ActionKind
    handler: ActionHandler | None
    skill: str | None
    extra_prompt: str
    input_mode: InputMode
    visibility: Visibility
    locked: bool
    draft: bool
    forced: bool
    position: int
    deleted: bool = False
    runner: str = "default"
    together: bool = True
    """Several emails may share one AI call. See ``app.domain.actions.emails_per_call``."""


# ---------------------------------------------------------------- confirm


@dataclass(frozen=True, slots=True)
class ConfirmPlan:
    """What to do to confirm thread T in AI section ``?x`` (section 10.6), decided without I/O.

    ``outcome`` is ``modify`` (make one Gmail call adding ``add`` and removing ``remove``),
    ``already_confirmed`` (thread has ``x`` and not ``?x``: do nothing) or ``not_applicable``
    (``?x`` is gone and ``x`` absent: do nothing, sync the thread). When ``create_base`` is
    true the base label ``base_name`` does not exist yet: the caller creates it first (and on
    ``LabelExists`` re-reads labels), then replaces the ``None`` in ``add`` with its ID.
    """

    outcome: Literal["modify", "already_confirmed", "not_applicable"]
    base_name: str
    add: tuple[str | None, ...] = ()
    remove: tuple[str, ...] = ()
    create_base: bool = False


# ---------------------------------------------------------------- classification


@dataclass(frozen=True, slots=True)
class Category:
    label: str
    description: str = ""
    keywords: tuple[str, ...] = ()
    examples: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ClassificationRules:
    """The single ``classification_rules`` row."""

    version: int
    skill_synced_version: int
    general: str
    categories: tuple[Category, ...]
    archive_done: bool = True
    allow_new_labels: bool = False


@dataclass(frozen=True, slots=True)
class ClassifyPartition:
    """Result of the ``done`` rule over Uncategorized threads (section 10.3 step 2).

    ``to_archive`` are thread IDs the app archives itself; ``to_classify`` go to a run.
    """

    to_archive: tuple[str, ...]
    to_classify: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ClassifyValidation:
    """Result of checking a classify result against the app's rules (section 10.3 step 4).

    ``accepted`` are ``(thread_id, base_label_name)`` pairs to apply as ``?label``.
    ``create_base`` are accepted names that do not exist yet (allowed only with
    ``allow_new_labels``). ``rejected`` are ``(thread_id, reason_code)`` pairs: unknown thread,
    unknown label, duplicate. Nothing in a rejected item is applied.
    """

    accepted: tuple[tuple[str, str], ...]
    rejected: tuple[tuple[str, str], ...]
    create_base: tuple[str, ...] = ()


# ---------------------------------------------------------------- jobs


@dataclass(frozen=True, slots=True)
class JobArgs:
    """Internal form of the ``JobArgs`` wire model."""

    mode: Literal["full", "step"]
    step: str | None = None
    jobs: tuple[str, ...] | None = None
    threshold: int | None = None


@dataclass(frozen=True, slots=True)
class JobDecision:
    """Answer of ``validate_job_request`` (section 10.7 table).

    ``allowed`` false means refuse with 422 ``job_request_invalid`` and ``message``.
    ``max_jobs`` goes into ``JobSpec.limits``. ``on_multiple`` is ``"stop_and_ask"`` when the
    number of postings is unknown, else ``None``; it is added to the job args.
    """

    allowed: bool
    message: str | None = None
    max_jobs: int = 10
    on_multiple: Literal["stop_and_ask"] | None = None


# ---------------------------------------------------------------- runs


@dataclass(frozen=True, slots=True)
class RunOutcome:
    """Counts only. Stored in ``runs.result`` and returned as ``Run.outcome``."""

    applied: int = 0
    failed: int = 0
    skipped: int = 0


@dataclass(frozen=True, slots=True)
class Run:
    """A ``runs`` row.

    ``runs.result`` (jsonb) holds exactly the keys ``question``, ``postings``, ``outcome``
    (``{applied, failed, skipped}``) and ``error_message``; never message text. ``skill`` is not
    stored: it is the action's skill, ``None`` for ``list_skills`` and ``propose_skill_update``.
    ``args`` holds the ``JobArgs`` as JSON (job names and numbers, never email text).
    """

    id: str
    """``run_`` plus a 26-character ULID."""
    action_id: UUID | None
    kind: RunKind
    status: RunStatus
    thread_ids: tuple[str, ...]
    args: dict[str, object]
    nonce_hash: str
    created_at: datetime
    updated_at: datetime
    session_url: str | None = None
    thread_subjects: tuple[str, ...] = ()
    """Each email's subject when the run started, same order as ``thread_ids`` (``""`` when unknown)."""
    skill: str | None = None
    question: str | None = None
    postings: tuple[Posting, ...] | None = None
    outcome: RunOutcome | None = None
    error_code: str | None = None
    error_message: str | None = None
    finished_at: datetime | None = None
    started_at: datetime | None = None
    """When the run left the queue. ``None`` while it waits."""
    answer: dict[str, Any] | None = None
    """A library skill's checked answer. Stored only for made-up mail, from the stand-in."""
    answer_not_kept: bool = False

    @property
    def active(self) -> bool:
        return self.status in ACTIVE_RUN_STATUSES


# ---------------------------------------------------------------- text, organize, sync


@dataclass(frozen=True, slots=True)
class MessageText:
    """A message body as shown: ``text`` is the new part, ``quoted_text`` the folded history.

    The signature is removed from ``text`` when the caller asks (classification and the
    ``done`` rule); the thread view keeps it.
    """

    text: str
    quoted_text: str = ""


@dataclass(frozen=True, slots=True)
class OrganizeInfo:
    """Organize-hierarchy stage of a thread (section 10.4). ``text`` is the snippet after the
    ``Organized hierarchy:`` marker line, set only in the ``copy`` stage."""

    stage: OrganizeStage
    text: str | None = None


@dataclass(frozen=True, slots=True)
class InboxSnapshot:
    """What the inbox is built from: the cache (real mode) or the fake mailbox (demo mode).

    ``synced_at`` is ``None`` before the first sync. ``headers`` are inbox threads only.
    """

    labels: tuple[GmailLabel, ...]
    headers: tuple[ThreadHeader, ...]
    synced_at: datetime | None
    complete: bool


@dataclass(frozen=True, slots=True)
class SyncOutcome:
    """Result of one bounded sync chunk. When ``complete`` is false the client asks again."""

    complete: bool
    done: int
    total: int
