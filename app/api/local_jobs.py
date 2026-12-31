"""Jobs for a model on the person's own computer: writing them, using them up, dropping them.

A job is one row for one person: which run it is for and which emails, never anything an email says. The prompt goes
out in the response that made it and nowhere else. A job ends at ``expires_at`` (the page says it is still working
to push that on, up to ``LONGEST``), and its answer is taken once. Every function takes the person's own connection,
so row-level security decides whose jobs exist at all.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from app.runner.dispatch import lock_queue
from app.runner.store import transition

__all__ = [
    "FULL",
    "JOB_FOR",
    "LONGEST",
    "MAX_ANSWERS",
    "MAX_OPEN",
    "UNHEARD_FOR",
    "Job",
    "add",
    "attempt",
    "clear_expired",
    "drop_skill_jobs",
    "extend",
    "full",
    "take",
]

Kind = Literal["skill", "fresh_start"]

#: How long a job waits to be answered, or to be told that the model is still at work.
JOB_FOR = timedelta(minutes=5)
#: However often it is told, it ends this long after it was made.
LONGEST = timedelta(minutes=20)
#: A Classify job waits only this long until the page says it has it: a page that never got it can't answer it.
UNHEARD_FOR = timedelta(minutes=2)
#: Answers that are looked at: the first and one retry.
MAX_ANSWERS = 2
#: Jobs one person can have waiting. A page asks its model one thing at a time; this is for many tabs, or a script.
MAX_OPEN = 20
FULL = f"Your computer already has {MAX_OPEN} requests waiting. Let some finish, or cancel them."


@dataclass(frozen=True)
class Job:
    id: UUID
    kind: Kind
    run_id: str
    data: dict[str, Any]
    attempts: int


def _job(row: dict[str, Any]) -> Job:
    return Job(row["id"], row["kind"], row["run_id"], row["data"], row["attempts"])


_COLUMNS = "id, kind, run_id, data, attempts"


async def clear_expired(conn: AsyncConnection[Any], *, now: datetime) -> None:
    """Delete the person's expired jobs and end their runs, so that their emails aren't held for a job that is gone.
    Does not commit."""
    cur = await conn.execute(
        "delete from local_ai_jobs where user_id = app_user_id() and expires_at <= %s returning run_id", (now,)
    )
    for row in await cur.fetchall():
        await transition(
            conn, row["run_id"], from_statuses=("applying",), to_status="failed", now=now,
            error_code="local_ai_failed", finish=True,
        )  # fmt: skip


async def full(conn: AsyncConnection[Any], *, now: datetime) -> bool:
    """Has the person as many jobs waiting as they may? Their expired ones are cleared away first."""
    await clear_expired(conn, now=now)
    cur = await conn.execute("select count(*) as n from local_ai_jobs where user_id = app_user_id()")
    row: Any = await cur.fetchone()
    return bool(row["n"] >= MAX_OPEN)


async def add(
    conn: AsyncConnection[Any],
    kind: Kind,
    run_id: str,
    data: dict[str, Any],
    *,
    now: datetime,
    lasts: timedelta = JOB_FOR,
) -> UUID | None:
    """A new job, or ``None`` when the person has ``MAX_OPEN`` waiting. Counted and written under the person's
    queue lock, so that two requests at once can't both fill the last place. Does not commit."""
    await lock_queue(conn)
    if await full(conn, now=now):
        return None
    cur = await conn.execute(
        "insert into local_ai_jobs (kind, run_id, data, created_at, expires_at) values (%s, %s, %s, %s, %s) "
        "returning id",
        (kind, run_id, Jsonb(data), now, now + lasts),
    )
    row: Any = await cur.fetchone()
    job_id: UUID = row["id"]
    return job_id


async def attempt(conn: AsyncConnection[Any], job_id: UUID, *, now: datetime) -> Job | None:
    """Count one answer against a live job of this person. ``None``: no such job, expired, or answered too often."""
    cur = await conn.execute(
        f"update local_ai_jobs set attempts = attempts + 1 where id = %s and user_id = app_user_id() "  # noqa: S608
        f"and expires_at > %s and attempts < %s returning {_COLUMNS}",
        (job_id, now, MAX_ANSWERS),
    )
    row = await cur.fetchone()
    return None if row is None else _job(row)


async def take(conn: AsyncConnection[Any], job_id: UUID) -> Job | None:
    """Use a job up. Of two requests, one gets it: the other is told there is no such job."""
    cur = await conn.execute(
        f"delete from local_ai_jobs where id = %s and user_id = app_user_id() returning {_COLUMNS}",  # noqa: S608
        (job_id,),
    )
    row = await cur.fetchone()
    return None if row is None else _job(row)


async def extend(conn: AsyncConnection[Any], job_id: UUID, *, now: datetime) -> Job | None:
    cur = await conn.execute(
        f"update local_ai_jobs set expires_at = least(%s, created_at + %s) where id = %s "  # noqa: S608
        f"and user_id = app_user_id() and expires_at > %s returning {_COLUMNS}",
        (now + JOB_FOR, LONGEST, job_id, now),
    )
    row = await cur.fetchone()
    return None if row is None else _job(row)


async def drop_skill_jobs(conn: AsyncConnection[Any], action_id: UUID, thread_ids: Sequence[str]) -> list[str]:
    """Drop the jobs still waiting for this skill on any of these emails: the person asked again (the page that
    had the old job was closed or reloaded). Returns their runs' ids."""
    cur = await conn.execute(
        "delete from local_ai_jobs where user_id = app_user_id() and kind = 'skill' and run_id in "
        "(select run_id from run_threads where active and action_id = %s and thread_id = any(%s)) returning run_id",
        (action_id, list(thread_ids)),
    )
    return [row["run_id"] for row in await cur.fetchall()]
