# ruff: noqa: S608  (the queries are put together from constants of this module only)
"""Everything Fresh Start keeps in the database. Each function is one or a few short transactions.

``db`` opens a connection of the signed-in person (row-level security applies) and commits when its block ends, so
nothing here is held while Gmail or the model is asked.

Counting. A batch is reserved (counted) in the same transaction that picks its emails, before the request, and
settled exactly once afterwards. ``recover`` settles batches whose worker died: the person gets the emails back.
Rows are always locked in the order run, batch, person's usage, day, so two requests can't block each other.
"""

from __future__ import annotations

import base64
import binascii
from collections.abc import AsyncIterator, Callable, Collection, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from app.core.retention import EXPIRED_FRESH_START
from app.fresh_start.detect import call_groups
from app.fresh_start.labels import RunLabel
from app.fresh_start.learn import Decided, Lesson, lessons
from app.fresh_start.prompt import Answer

__all__ = ["Batch", "BatchEmail", "Conn", "Counts", "Db", "Header", "Limits", "RunActive"]

Conn = AsyncConnection[Any]
Db = Callable[[], AbstractAsyncContextManager[Conn]]
Pass = Literal[1, 2]
Row = dict[str, Any]

#: A worker that has not finished after this long is taken for dead. Cloud Run ends a request after 60 seconds.
LEASE_SECONDS = 90
#: An approval still "applying" after this long belongs to a request that died. It may be approved again.
CLAIM_SECONDS = 120
UNITS_PER_EMAIL: dict[Pass, int] = {1: 1, 2: 4}
PAGE_SIZE = 100
#: Runs kept per person, the new one included. Older finished ones go when a new one starts.
KEEP_RUNS = 10

_ACTIVE = "phase in ('collecting', 'pass1', 'pass2')"
_DECIDABLE = (
    "(status in ('proposed', 'unclear', 'failed', 'rejected') or "
    f"(status = 'applying' and claimed_at < now() - interval '{CLAIM_SECONDS} seconds'))"
)


class RunActive(Exception):
    """The person already has an unfinished run."""


@dataclass(frozen=True, slots=True)
class Limits:
    demo: int
    daily: int
    counted: bool = True
    """``False``: the person's own AI account reads, so neither limit applies and nothing is counted."""


@dataclass(frozen=True, slots=True)
class Header:
    """What is known of a listed email once its headers were read. ``skip``: it has a label, or is gone."""

    email_id: UUID
    skip: bool = False
    message_id: str = ""
    sender: str = ""
    sender_key: str = ""
    subject: str = ""
    sent_at: datetime | None = None
    suspicious: bool = False
    """Its sender or subject seems to give the model orders."""
    unsubscribe: bool = False
    """It has a ``List-Unsubscribe`` header."""


@dataclass(frozen=True, slots=True)
class BatchEmail:
    id: UUID
    message_id: str
    sender: str
    subject: str
    sender_key: str
    suspicious: bool


@dataclass(frozen=True, slots=True)
class Batch:
    id: UUID
    run_id: UUID
    pass_no: Pass
    emails: tuple[BatchEmail, ...]


@dataclass(frozen=True, slots=True)
class Counts:
    listed: int
    read: int
    unsure: int
    demo_left: int


# ---------------------------------------------------------------- runs


_VIEW = """
select r.*,
  count(e.id) filter (where e.status <> 'skipped') as total,
  count(e.id) filter (where e.status not in ('listed', 'skipped', 'read', 'unsure')) as processed,
  count(e.id) filter (where e.pass1_done) as pass1_done,
  count(e.id) filter (where e.pass2_needed) as pass2_total,
  count(e.id) filter (where e.pass2_done) as pass2_done,
  count(e.id) filter (where e.status in ('proposed', 'applying')) as proposed,
  count(e.id) filter (where e.status = 'unclear') as unclear,
  count(e.id) filter (where e.status in ('applied', 'undoing')) as approved,
  count(e.id) filter (where e.status = 'rejected') as rejected
from fresh_start_runs r left join fresh_start_emails e on e.run_id = r.id
"""


async def get_run(db: Db, run_id: UUID) -> Row | None:
    """A run with its counts, or ``None`` when this person has no such run."""
    async with db() as conn:
        cur = await conn.execute(f"{_VIEW} where r.id = %s group by r.id", (run_id,))
        row: Row | None = await cur.fetchone()
        return row


async def latest_run(db: Db) -> Row | None:
    async with db() as conn:
        cur = await conn.execute(
            f"{_VIEW} where r.id = (select id from fresh_start_runs order by created_at desc, id limit 1) group by r.id"
        )
        row: Row | None = await cur.fetchone()
        return row


async def run_expired(db: Db) -> bool:
    """Whether the person's last run was deleted because of its age (``app/core/retention.py``)."""
    async with db() as conn:
        cur = await conn.execute("select 1 from settings where key = %s", (EXPIRED_FRESH_START,))
        return await cur.fetchone() is not None


async def create_run(
    db: Db,
    *,
    requested: int,
    scope: str,
    depth: str,
    labels: Sequence[RunLabel],
    now: datetime,
    header_label: str | None = None,
    ai: str | None = None,
) -> UUID:
    """Raises ``RunActive`` when there is an unfinished run (enforced by a unique index, not by looking first)."""
    try:
        async with db() as conn:
            await _recover(conn)
            cur = await conn.execute(
                "insert into fresh_start_runs (requested, scope, depth, labels, created_at, header_label, ai) "
                "values (%s, %s, %s, %s, %s, %s, %s) returning id",
                (
                    requested,
                    scope,
                    depth,
                    Jsonb([{"name": x.name, "about": x.about} for x in labels]),
                    now,
                    header_label,
                    ai,
                ),
            )
            row = await cur.fetchone()
            assert row is not None
            run_id: UUID = row["id"]
            await conn.execute("delete from settings where key = %s", (EXPIRED_FRESH_START,))
            await conn.execute(
                "delete from fresh_start_runs where finished_at is not null and id not in "
                "(select id from fresh_start_runs order by created_at desc, id limit %s)",
                (KEEP_RUNS,),
            )
            return run_id
    except UniqueViolation:
        raise RunActive from None


async def cancel_run(db: Db, run_id: UUID, *, now: datetime) -> None:
    """Stop an unfinished run. A batch on its way is still saved: it was read, so it counts."""
    async with db() as conn:
        await conn.execute(
            f"update fresh_start_runs set phase = 'cancelled', pause_reason = null, finished_at = %s "
            f"where id = %s and {_ACTIVE}",
            (now, run_id),
        )
        await _show_unread(conn, run_id)


async def confirm_ai(db: Db, run_id: UUID, ai: str) -> None:
    """The person said the rest of an unfinished run may go to ``ai``."""
    async with db() as conn:
        await conn.execute(
            f"update fresh_start_runs set ai = %s, pause_reason = null where id = %s and {_ACTIVE}", (ai, run_id)
        )


async def _show_unread(conn: Conn, run_id: UUID) -> None:
    """In a cancelled run, show the emails still waiting for pass 2 with what pass 1 made of them."""
    await conn.execute(
        "update fresh_start_emails set status = case when label is null then 'unclear' else 'proposed' end "
        "where run_id = %s and status = 'unsure' and batch_id is null "
        "and exists (select 1 from fresh_start_runs r where r.id = run_id and r.phase = 'cancelled')",
        (run_id,),
    )


async def used_emails(db: Db) -> int:
    async with db() as conn:
        cur = await conn.execute("select emails from fresh_start_usage where user_id = app_user_id()")
        row = await cur.fetchone()
        return int(row["emails"]) if row else 0


# ---------------------------------------------------------------- one worker at a time


async def take_lease(db: Db, run_id: UUID) -> Row | None:
    """The run, with a fresh ``lease_token``, or ``None`` when it is finished or somebody works on it now."""
    async with db() as conn:
        await _recover(conn)
        cur = await conn.execute(
            f"update fresh_start_runs set lease_token = gen_random_uuid(), pause_reason = null, "
            f"lease_until = now() + interval '{LEASE_SECONDS} seconds' "
            f"where id = %s and {_ACTIVE} and (lease_until is null or lease_until < now()) returning *",
            (run_id,),
        )
        row: Row | None = await cur.fetchone()
        return row


async def release_lease(db: Db, run_id: UUID, token: UUID, pause_reason: str | None) -> None:
    async with db() as conn:
        await conn.execute(
            f"update fresh_start_runs set lease_token = null, lease_until = null, "
            f"pause_reason = case when {_ACTIVE} then %s end where id = %s and lease_token = %s",
            (pause_reason, run_id, token),
        )


async def set_phase(db: Db, run_id: UUID, token: UUID, phase: str, *, finished_at: datetime | None = None) -> None:
    async with db() as conn:
        await conn.execute(
            f"update fresh_start_runs set phase = %s, finished_at = %s where id = %s and lease_token = %s and {_ACTIVE}",
            (phase, finished_at, run_id, token),
        )


async def _recover(conn: Conn) -> None:
    """Return the batches of workers that died. Nobody knows whether the model was asked, so the person gets the
    emails back (they will be read again) and the day's units stay counted, because they may have cost money."""
    cur = await conn.execute(
        "select id from fresh_start_runs r where (lease_until is null or lease_until < now()) and exists "
        "(select 1 from fresh_start_batches b where b.run_id = r.id and b.state = 'reserved') order by id for update"
    )
    for run in await cur.fetchall():
        cur = await conn.execute(
            "select id from fresh_start_batches where run_id = %s and state = 'reserved' order by id", (run["id"],)
        )
        for batch in await cur.fetchall():
            await _return(conn, batch["id"], keep_units=True)


# ---------------------------------------------------------------- collecting


async def save_listed(db: Db, run_id: UUID, token: UUID, thread_ids: Sequence[str]) -> None:
    """Save what was listed and move on to pass 1, together. Does nothing when the lease was lost."""
    async with db() as conn:
        cur = await conn.execute(
            "update fresh_start_runs set phase = 'pass1' where id = %s and lease_token = %s and phase = 'collecting' "
            "returning id",
            (run_id, token),
        )
        if await cur.fetchone() is None:
            return
        await conn.execute(
            "insert into fresh_start_emails (run_id, position, thread_id) "
            "select %s, n, t from unnest(%s::text[]) with ordinality as x(t, n) on conflict do nothing",
            (run_id, list(thread_ids)),
        )


async def next_listed(db: Db, run_id: UUID, limit: int) -> list[tuple[UUID, str]]:
    async with db() as conn:
        cur = await conn.execute(
            "select id, thread_id from fresh_start_emails where run_id = %s and status = 'listed' "
            "order by position limit %s",
            (run_id, limit),
        )
        return [(r["id"], r["thread_id"]) for r in await cur.fetchall()]


async def save_headers(
    db: Db, headers: Sequence[Header], *, run_id: UUID | None = None, header_label: str | None = None
) -> None:
    """Save what was read. With ``header_label``, an email with an unsubscribe header gets that suggestion right
    away: the model is never asked about it, and nothing is counted for it."""
    if not headers:
        return
    async with db() as conn:
        await conn.cursor().executemany(
            "update fresh_start_emails set status = %s, message_id = %s, sender = %s, sender_key = %s, subject = %s, "
            "sent_at = %s, suspicious = %s where id = %s and status = 'listed'",
            [
                (
                    "skipped" if h.skip else "read",
                    h.message_id,
                    h.sender,
                    h.sender_key,
                    h.subject,
                    h.sent_at,
                    h.suspicious,
                    h.email_id,
                )
                for h in headers
            ],
        )
        if header_label is None or run_id is None:
            return
        await _lock_run(conn, run_id)
        await conn.execute(
            "update fresh_start_emails set status = 'proposed', label = %s, confidence = 'medium', pass1_done = true, "
            "by_header = true where id = any(%s) and status = 'read'",
            (header_label, [h.email_id for h in headers if h.unsubscribe and not h.skip]),
        )
        await _apply_lessons(conn, run_id)


async def counts(db: Db, run_id: UUID, limits: Limits) -> Counts:
    async with db() as conn:
        cur = await conn.execute(
            "select count(*) filter (where status = 'listed') as listed, count(*) filter (where status = 'read') as read, "
            "count(*) filter (where status = 'unsure') as unsure, "
            "coalesce((select emails from fresh_start_usage where user_id = app_user_id()), 0) as used from fresh_start_emails where run_id = %s",
            (run_id,),
        )
        row = await cur.fetchone()
        assert row is not None
        left = max(0, limits.demo - row["used"]) if limits.counted else 10**9
        return Counts(row["listed"], row["read"], row["unsure"], left)


# ---------------------------------------------------------------- batches


async def reserve(
    db: Db, run_id: UUID, token: UUID, pass_no: Pass, *, size: int, limits: Limits, day: date
) -> Batch | Literal["demo_limit", "daily_limit"] | None:
    """Pick the next emails and count them, in one transaction, before the model is asked.

    ``None``: nothing left for this pass, or the run was cancelled or taken over. A limit that is nearly reached
    gives a smaller batch. An email counts against the person's limit once, in pass 1.

    Flagged emails come last, and a batch of them holds one sender's only, so that it is still one request.
    """
    async with db() as conn:
        cur = await conn.execute(
            f"select 1 from fresh_start_runs where id = %s and lease_token = %s and {_ACTIVE} for update",
            (run_id, token),
        )
        if await cur.fetchone() is None:
            return None
        cur = await conn.execute(
            "select id, message_id, sender, subject, sender_key, suspicious from fresh_start_emails "
            "where run_id = %s and status = %s and batch_id is null "
            "order by suspicious, sender_key, subject, position limit %s",
            (run_id, "read" if pass_no == 1 else "unsure", size),
        )
        rows = await cur.fetchall()
        if not rows:
            return None
        first = call_groups([(r["sender_key"], r["suspicious"]) for r in rows])[0]
        rows = [rows[i] for i in first]
        n = len(rows)
        if pass_no == 1 and limits.counted:
            await conn.execute("insert into fresh_start_usage (emails) values (0) on conflict do nothing")
            cur = await conn.execute("select emails from fresh_start_usage where user_id = app_user_id() for update")
            usage = await cur.fetchone()
            assert usage is not None
            n = min(n, limits.demo - usage["emails"])
            if n <= 0:
                return "demo_limit"
        each = UNITS_PER_EMAIL[pass_no] if limits.counted else 0
        if each:
            cur = await conn.execute(
                "select fresh_start_take_units(%s, %s, %s) as taken", (day, n * each, limits.daily)
            )
            taken = (await cur.fetchone() or {})["taken"]
            n = taken // each
            if taken > n * each:
                await conn.execute("select fresh_start_return_units(%s, %s)", (day, taken - n * each))
            if n == 0:
                return "daily_limit"
        charged = n if pass_no == 1 and limits.counted else 0
        if charged:  # locked above; touching it only now, after the day's row, could block a batch being returned
            await conn.execute(
                "update fresh_start_usage set emails = emails + %s where user_id = app_user_id()", (charged,)
            )
        cur = await conn.execute(
            "insert into fresh_start_batches (run_id, emails, units, day) values (%s, %s, %s, %s) returning id",
            (run_id, charged, n * each, day),
        )
        batch = await cur.fetchone()
        assert batch is not None
        emails = tuple(
            BatchEmail(r["id"], r["message_id"] or "", r["sender"], r["subject"], r["sender_key"], r["suspicious"])
            for r in rows[:n]
        )
        await conn.execute(
            "update fresh_start_emails set batch_id = %s where id = any(%s)", (batch["id"], [e.id for e in emails])
        )
        return Batch(batch["id"], run_id, pass_no, emails)


async def finish_batch(
    db: Db,
    batch: Batch,
    answers: Sequence[Answer],
    labels: Sequence[RunLabel],
    *,
    flagged: Sequence[bool],
    read_bodies: bool,
    input_tokens: int,
    output_tokens: int,
    last: bool = True,
) -> bool:
    """Save a batch's suggestions. False when it was settled before (its worker was taken for dead): then the
    emails are somebody else's to read, and this answer is dropped.

    ``read_bodies``: an email still unclear after pass 1 goes on to pass 2. After pass 2, a guess from pass 1
    stays when the text did not help.

    Not ``last``: ``batch`` holds only the emails of one of the batch's requests. They are saved and counted for
    good, and the batch stays open for the rest, so that returning it gives back only what was never answered.
    """
    async with db() as conn:
        await _lock_run(conn, batch.run_id)
        if last:
            if not await _settle(conn, batch.id, "done"):
                return False
        else:
            n = len(batch.emails)
            cur = await conn.execute(
                "update fresh_start_batches set units = greatest(0, units - %s), emails = greatest(0, emails - %s) "
                "where id = %s and state = 'reserved' returning id",
                (n * UNITS_PER_EMAIL[batch.pass_no], n, batch.id),
            )
            if await cur.fetchone() is None:
                return False
        for email, answer, suspicious in zip(batch.emails, answers, flagged, strict=True):
            if suspicious:  # never unset: a later pass does not clear what an earlier one saw
                await conn.execute(
                    "update fresh_start_emails set suspicious = true where id = %s and batch_id = %s",
                    (email.id, batch.id),
                )
            label = None if answer.label is None else labels[answer.label].name
            if batch.pass_no == 1:
                more = read_bodies and (label is None or answer.confidence == "low")
                await conn.execute(
                    "update fresh_start_emails set label = %s, confidence = %s, pass1_done = true, pass2_needed = %s, "
                    "status = %s, batch_id = null where id = %s and batch_id = %s",
                    (
                        label,
                        answer.confidence,
                        more,
                        "unsure" if more else "proposed" if label else "unclear",
                        email.id,
                        batch.id,
                    ),
                )
            else:
                await conn.execute(
                    "update fresh_start_emails set label = coalesce(%(label)s, label), pass2_done = true, "
                    "confidence = case when %(label)s::text is null then confidence else %(sure)s end, "
                    "status = case when coalesce(%(label)s, label) is null then 'unclear' else 'proposed' end, "
                    "batch_id = null where id = %(id)s and batch_id = %(batch)s",
                    {"label": label, "sure": answer.confidence, "id": email.id, "batch": batch.id},
                )
        await conn.execute(
            "update fresh_start_runs set input_tokens = input_tokens + %s, output_tokens = output_tokens + %s where id = %s",
            (input_tokens, output_tokens, batch.run_id),
        )
        await _show_unread(conn, batch.run_id)
        await _apply_lessons(conn, batch.run_id)  # whatever the model says, a turned-down label doesn't come back
        return True


async def return_batch(db: Db, batch: Batch, *, keep_units: bool) -> None:
    """The request failed: uncount it. ``keep_units``: the provider may have charged for it all the same."""
    async with db() as conn:
        await _lock_run(conn, batch.run_id)
        await _return(conn, batch.id, keep_units=keep_units)


async def _lock_run(conn: Conn, run_id: UUID) -> None:
    await conn.execute("select 1 from fresh_start_runs where id = %s for update", (run_id,))


async def _settle(conn: Conn, batch_id: UUID, state: str) -> Row | None:
    cur = await conn.execute(
        "update fresh_start_batches set state = %s where id = %s and state = 'reserved' returning run_id, emails, units, day",
        (state, batch_id),
    )
    row: Row | None = await cur.fetchone()
    return row


async def _return(conn: Conn, batch_id: UUID, *, keep_units: bool) -> None:
    row = await _settle(conn, batch_id, "returned")
    if row is None:
        return
    await conn.execute("update fresh_start_emails set batch_id = null where batch_id = %s", (batch_id,))
    await _show_unread(conn, row["run_id"])
    await conn.execute(
        "update fresh_start_usage set emails = greatest(0, emails - %s) where user_id = app_user_id()", (row["emails"],)
    )
    if not keep_units:
        await conn.execute("select fresh_start_return_units(%s, %s)", (row["day"], row["units"]))


# ---------------------------------------------------------------- suggestions


class BadCursor(ValueError):
    """The cursor is not one we gave."""


def _encode_cursor(row: Row) -> str:
    return base64.urlsafe_b64encode(f"{row['sent_at'].isoformat()}|{row['id']}".encode()).decode()


def _decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        when, _, email_id = base64.urlsafe_b64decode(cursor.encode()).decode().partition("|")
        parsed = datetime.fromisoformat(when)
        if parsed.tzinfo is None:
            raise ValueError
        return parsed, UUID(email_id)
    except (ValueError, binascii.Error):
        raise BadCursor from None


async def list_proposals(
    db: Db, run_id: UUID, *, status: str | None, label: str | None, cursor: str | None
) -> tuple[list[Row], str | None]:
    """One page, newest email first. A suggestion being approved right now still counts as ``proposed``."""
    states = (
        ["proposed", "applying", "unclear", "applied", "rejected", "failed"]
        if status is None
        else ["proposed", "applying"]
        if status == "proposed"
        else [status]
    )
    where = "run_id = %(run)s and status = any(%(states)s)"
    args: Row = {"run": run_id, "states": states, "limit": PAGE_SIZE + 1}
    if label is not None:
        where += " and label = %(label)s"
        args["label"] = label
    if cursor is not None:
        args["when"], args["id"] = _decode_cursor(cursor)
        where += " and (sent_at, id) < (%(when)s, %(id)s)"
    async with db() as conn:
        cur = await conn.execute(
            f"select * from fresh_start_emails where {where} order by sent_at desc, id desc limit %(limit)s",
            args,
        )
        rows = list(await cur.fetchall())
    more = len(rows) > PAGE_SIZE
    rows = rows[:PAGE_SIZE]
    return rows, _encode_cursor(rows[-1]) if more else None


async def proposal_bands(db: Db, run_id: UUID) -> Row:
    """How many waiting suggestions are how sure."""
    async with db() as conn:
        cur = await conn.execute(
            "select count(*) filter (where confidence = 'high') as high, "
            "count(*) filter (where confidence = 'medium') as medium, "
            "count(*) filter (where confidence = 'low') as low, "
            "count(*) filter (where confidence = 'high' and suspicious) as high_flagged "
            "from fresh_start_emails where run_id = %s and status in ('proposed', 'applying') and label is not null",
            (run_id,),
        )
        row: Row | None = await cur.fetchone()
        assert row is not None
        return row


async def proposal_groups(db: Db, run_id: UUID) -> list[Row]:
    async with db() as conn:
        cur = await conn.execute(
            "select label, count(*) as count, count(*) filter (where confidence = 'high') as high_confidence, "
            "count(*) filter (where suspicious) as flagged "
            "from fresh_start_emails where run_id = %s and status in ('proposed', 'applying') and label is not null "
            "group by label order by count(*) desc, label",
            (run_id,),
        )
        return list(await cur.fetchall())


async def get_emails(db: Db, run_id: UUID, ids: Sequence[UUID]) -> dict[UUID, Row]:
    """The emails of this run that can be shown (so not ones still waiting to be read)."""
    async with db() as conn:
        cur = await conn.execute(
            "select * from fresh_start_emails where run_id = %s and id = any(%s) "
            "and status not in ('listed', 'skipped', 'read', 'unsure')",
            (run_id, list(ids)),
        )
        return {r["id"]: r for r in await cur.fetchall()}


async def reject(db: Db, run_id: UUID, ids: Sequence[UUID]) -> set[UUID]:
    async with db() as conn:
        cur = await conn.execute(
            f"update fresh_start_emails set status = 'rejected', decided_at = clock_timestamp() "
            f"where run_id = %s and id = any(%s) and {_DECIDABLE} "
            "returning id",
            (run_id, list(ids)),
        )
        return {r["id"] for r in await cur.fetchall()}


async def claim(db: Db, run_id: UUID, wanted: dict[UUID, tuple[str, bool]], approval_id: UUID) -> set[UUID]:
    """Mark emails as being approved, with the label to add and whether the person picked it over the suggestion.
    Only one request gets each email."""
    async with db() as conn:
        cur = await conn.execute(
            f"update fresh_start_emails e set status = 'applying', claimed_at = now(), label = w.label, "
            f"approval_id = %s, picked = e.picked or w.picked, "
            f"turned_down = case when w.picked and e.label is distinct from w.label then coalesce(e.label, e.turned_down) "
            f"else e.turned_down end "
            f"from unnest(%s::uuid[], %s::text[], %s::boolean[]) as w(id, label, picked) "
            f"where e.id = w.id and e.run_id = %s and {_DECIDABLE} returning e.id",
            (approval_id, list(wanted), [x for x, _ in wanted.values()], [x for _, x in wanted.values()], run_id),
        )
        return {r["id"] for r in await cur.fetchall()}


async def record_change(
    db: Db, email_id: UUID, approval_id: UUID, add: str | None, label_ids: Collection[str], removing: bool
) -> bool:
    """Write down what is about to change, before the mailbox is touched, so that a request that dies half way
    still leaves what to undo. ``label_ids`` is what the email has now: an older record it does not bear out goes.

    False: the email is no longer this request's (its claim was taken over, or given back), so nothing may be
    changed."""
    async with db() as conn:
        cur = await conn.execute(
            "update fresh_start_emails set "
            "added_label_id = case when %(add)s::text is not null then %(add)s "
            "when added_label_id = any(%(ids)s::text[]) then added_label_id end, "
            "archived = case when 'INBOX' = any(%(ids)s::text[]) then %(removing)s else archived end, "
            "claimed_at = now() "  # the change is about to be made: nobody may take the email over meanwhile
            "where id = %(id)s and approval_id = %(approval)s and status = 'applying'",
            {"add": add, "ids": list(label_ids), "removing": removing, "id": email_id, "approval": approval_id},
        )
        return cur.rowcount == 1


async def forget_change(db: Db, email_id: UUID, approval_id: UUID, *, label: bool, archive: bool) -> None:
    """The mailbox shows that what was about to change did not. Only the named parts are forgotten."""
    async with db() as conn:
        await conn.execute(
            "update fresh_start_emails set added_label_id = case when %s then null else added_label_id end, "
            "archived = archived and not %s where id = %s and approval_id = %s and status = 'applying'",
            (label, archive, email_id, approval_id),
        )


async def save_decisions(db: Db, approval_id: UUID, outcomes: Sequence[tuple[UUID, str, str | None]]) -> None:
    """``(email id, status, label)`` of emails this request claimed. One that another approval has taken over
    meanwhile is left to it."""
    async with db() as conn:
        await conn.cursor().executemany(
            "update fresh_start_emails set status = %(status)s, label = %(label)s, claimed_at = null, "
            "decided_at = case when %(status)s = 'applied' then clock_timestamp() end "
            "where id = %(id)s and status = 'applying' and approval_id = %(approval)s",
            [
                {"status": status, "label": label, "id": email_id, "approval": approval_id}
                for email_id, status, label in outcomes
            ],
        )


# ---------------------------------------------------------------- learning from the person


async def _lessons(conn: Conn, run_id: UUID) -> dict[str, Lesson]:
    """From the person's decisions in this run. A flagged email teaches nothing."""
    cur = await conn.execute(
        "select sender_key, status, label, picked, turned_down from fresh_start_emails "
        "where run_id = %s and decided_at is not null and not suspicious "
        "and status in ('applied', 'rejected', 'undoing') order by decided_at, position",
        (run_id,),
    )
    return lessons(
        Decided(r["sender_key"], r["status"] == "rejected", r["label"], r["picked"], r["turned_down"])
        for r in await cur.fetchall()
    )


async def run_lessons(db: Db, run_id: UUID) -> dict[str, Lesson]:
    async with db() as conn:
        return await _lessons(conn, run_id)


async def _apply_lessons(conn: Conn, run_id: UUID) -> int:
    """Suggest again where a waiting suggestion is one the person turned down for that sender: what they picked,
    or nothing. Returns how many changed. The caller holds the run's lock."""
    changed = 0
    for sender, lesson in (await _lessons(conn, run_id)).items():
        if not lesson.turned_down:
            continue
        cur = await conn.execute(
            "update fresh_start_emails set label = %(to)s, learned = true, by_header = false, "
            "confidence = case when %(to)s::text is null then null else 'medium' end, "
            "status = case when %(to)s::text is null and status = 'proposed' then 'unclear' else status end "
            "where run_id = %(run)s and sender_key = %(sender)s and status in ('proposed', 'unsure') "
            "and not suspicious and label = any(%(no)s)",
            {"to": lesson.picked, "run": run_id, "sender": sender, "no": list(lesson.turned_down)},
        )
        changed += cur.rowcount
    return changed


async def learn(db: Db, run_id: UUID) -> int:
    async with db() as conn:
        await _lock_run(conn, run_id)
        return await _apply_lessons(conn, run_id)


# ---------------------------------------------------------------- one sender


async def sender_emails(db: Db, run_id: UUID, email_id: UUID, *, limit: int) -> tuple[list[UUID], int, int] | None:
    """The emails of this run from the sender of ``email_id`` that still wait for a decision: ``(ids, how many
    more there are, how many flagged ones are left out)``. ``None``: no such email, or it has no sender."""
    async with db() as conn:
        cur = await conn.execute(
            "select sender_key from fresh_start_emails where run_id = %s and id = %s "
            "and status not in ('listed', 'skipped', 'read', 'unsure')",
            (run_id, email_id),
        )
        row = await cur.fetchone()
        if row is None or not row["sender_key"]:
            return None
        cur = await conn.execute(
            "select id, suspicious from fresh_start_emails where run_id = %s and sender_key = %s "
            "and status in ('proposed', 'unclear', 'failed') order by status = 'failed', position",
            (run_id, row["sender_key"]),
        )
        found = await cur.fetchall()
    ids = [r["id"] for r in found if not r["suspicious"]]
    return ids[:limit], max(0, len(ids) - limit), len(found) - len(ids)


# ---------------------------------------------------------------- approvals and undo

_CHANGED = "(added_label_id is not null or archived)"
#: Also a change that may have been made although the email shows as failed or was rejected since, and what a
#: request that died while approving or undoing left behind.
_UNDOABLE = (
    f"(status in ('applied', 'failed', 'rejected') or (status in ('applying', 'undoing') "
    f"and claimed_at < now() - interval '{CLAIM_SECONDS} seconds')) and {_CHANGED}"
)


async def start_approval(db: Db, run_id: UUID, approval_id: UUID) -> bool:
    """False when this person's approval of that id belongs to another run."""
    async with db() as conn:
        await conn.execute(
            "insert into fresh_start_approvals (id, run_id) values (%s, %s) on conflict do nothing",
            (approval_id, run_id),
        )
        cur = await conn.execute("select run_id from fresh_start_approvals where id = %s", (approval_id,))
        row = await cur.fetchone()
        return row is not None and row["run_id"] == run_id


async def list_approvals(db: Db, run_id: UUID) -> list[Row]:
    """The approvals that still have something to undo, newest first."""
    async with db() as conn:
        cur = await conn.execute(
            f"select a.id, a.created_at, count(*) as emails, count(*) filter (where e.archived) as archived, "
            f"array_agg(distinct e.label order by e.label) as labels from fresh_start_approvals a join "
            f"(select * from fresh_start_emails where run_id = %(run)s and ({_UNDOABLE} or "
            f"(status = 'undoing' and {_CHANGED}))) e on e.approval_id = a.id "
            f"where a.run_id = %(run)s group by a.id, a.created_at order by a.created_at desc, a.id",
            {"run": run_id},
        )
        return list(await cur.fetchall())


async def has_approval(db: Db, run_id: UUID, approval_id: UUID) -> bool:
    async with db() as conn:
        cur = await conn.execute(
            "select 1 from fresh_start_approvals where run_id = %s and id = %s", (run_id, approval_id)
        )
        return await cur.fetchone() is not None


async def claim_undo(db: Db, run_id: UUID, approval_id: UUID, *, limit: int) -> tuple[list[Row], int]:
    """Up to ``limit`` emails of an approval to undo, untried ones first, and how many more are left."""
    async with db() as conn:
        await _lock_run(conn, run_id)
        cur = await conn.execute(
            f"select id, thread_id, added_label_id, archived, status from fresh_start_emails "
            f"where run_id = %s and approval_id = %s and {_UNDOABLE} "
            f"order by claimed_at nulls first, position for update",
            (run_id, approval_id),
        )
        rows = list(await cur.fetchall())
        await conn.execute(
            "update fresh_start_emails set status = 'undoing', claimed_at = now() where id = any(%s)",
            ([r["id"] for r in rows[:limit]],),
        )
        return rows[:limit], max(0, len(rows) - limit)


async def save_undone(db: Db, rows: Sequence[tuple[UUID, str, bool]], gone: Sequence[UUID]) -> None:
    """``(id, status from now on, undone)`` of claimed emails. One that was undone loses its record; a rejected one
    stays rejected. ``gone`` are no longer in the mailbox."""
    cleared = "claimed_at = null, approval_id = null, added_label_id = null, archived = false"
    fresh = f"{cleared}, picked = false, turned_down = null, decided_at = null"
    async with db() as conn:
        for email_id, status, undone in rows:
            sql = "claimed_at = claimed_at" if not undone else cleared if status == "rejected" else fresh
            await conn.execute(
                f"update fresh_start_emails set status = %s, {sql} where id = %s and status = 'undoing'",
                (status, email_id),
            )
        await conn.execute(
            f"update fresh_start_emails set status = 'skipped', {cleared} where id = any(%s) and status = 'undoing'",
            (list(gone),),
        )


# ---------------------------------------------------------------- sample mailbox


class _SampleTx:
    def __init__(self, state: Row) -> None:
        self.state = state


class SampleDb:
    """``app.gmail.sample.SampleStore`` on the table ``sample_mailboxes``."""

    def __init__(self, db: Db) -> None:
        self._db = db

    async def load(self) -> Row:
        async with self._db() as conn:
            cur = await conn.execute("select state from sample_mailboxes where user_id = app_user_id()")
            row = await cur.fetchone()
            return dict(row["state"]) if row else {}

    def transaction(self) -> AbstractAsyncContextManager[_SampleTx]:
        return self._transaction()

    @asynccontextmanager
    async def _transaction(self) -> AsyncIterator[_SampleTx]:
        async with self._db() as conn:
            await conn.execute("insert into sample_mailboxes default values on conflict do nothing")
            cur = await conn.execute("select state from sample_mailboxes where user_id = app_user_id() for update")
            row = await cur.fetchone()
            assert row is not None
            tx = _SampleTx(row["state"])
            yield tx
            await conn.execute(
                "update sample_mailboxes set state = %s, updated_at = now() where user_id = app_user_id()",
                (Jsonb(tx.state),),
            )
