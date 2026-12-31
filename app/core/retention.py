"""How long runs are kept, and deleting the ones that are older.

A run is deleted ``RUN_RETENTION`` after it was STARTED, finished or not: what it holds (subjects, senders, job
postings, suggested labels) was read or written from then on, so nothing of it is ever older. With it go the rows that
hang on it (the database's cascades: ``run_threads``; Fresh Start's emails, batches and approvals). Settings, labels,
actions, rules and counts are not runs and stay.

Clearing for everybody happens when the app starts and, while it has the processor, every quarter of an hour
(``app/core/lifecycle.py``). A sleeping server does neither, so a person's own expired runs are also deleted before
any request of theirs is answered (``expire_for``): nothing expired is shown or used.

With separate logins the clearing for everybody is the database function ``winnowbox_purge``
(scripts/db_logins.sql and migration 0026): keep them in step with ``delete_expired_runs``.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID
from weakref import WeakKeyDictionary

from psycopg import AsyncConnection

from app.core.db import Database

__all__ = ["EXPIRED_FRESH_START", "RUN_RETENTION", "delete_expired_runs", "expire_for"]

RUN_RETENTION = timedelta(days=30)
#: A setting that says "your last Fresh Start run was deleted because of its age", so that the page can say so. It
#: holds nothing of the run. Removed when a new run starts.
EXPIRED_FRESH_START = "fresh_start_expired"


async def delete_expired_runs(conn: AsyncConnection[Any], *, now: datetime) -> None:
    """Delete the expired runs the connection can see: one person's, or everybody's on a system connection.
    Doesn't commit."""
    old = {"cutoff": now - RUN_RETENTION, "key": EXPIRED_FRESH_START}
    await conn.execute("select 1 from fresh_start_runs where created_at < %(cutoff)s for update", old)
    await conn.execute(  # only where no newer run is left to be shown
        "insert into settings (user_id, key, value) "
        "select distinct r.user_id, %(key)s, 'true'::jsonb from fresh_start_runs r where r.created_at < %(cutoff)s "
        "and not exists (select 1 from fresh_start_runs n where n.user_id = r.user_id and n.created_at >= %(cutoff)s) "
        "on conflict (user_id, key) do update set updated_at = now()",
        old,
    )
    await conn.execute(  # emails counted for a request that never ended are given back, as ``_recover`` would
        "update fresh_start_usage u set emails = greatest(0, u.emails - x.n) from "
        "(select b.user_id, sum(b.emails) as n from fresh_start_batches b "
        "join fresh_start_runs r on r.id = b.run_id where b.state = 'reserved' and r.created_at < %(cutoff)s "
        "group by b.user_id) x where u.user_id = x.user_id",
        old,
    )
    await conn.execute("delete from fresh_start_runs where created_at < %(cutoff)s", old)
    await conn.execute("delete from runs where created_at < %(cutoff)s", old)


#: Per database and person: until when nothing of theirs can have expired.
_due: WeakKeyDictionary[Database, dict[UUID, datetime]] = WeakKeyDictionary()


async def expire_for(db: Database, user_id: UUID, *, now: datetime) -> None:
    """Delete this person's expired runs, before a request of theirs reads anything.

    It remembers when their oldest run will expire, so most requests cost nothing: a run made later expires later."""
    due = _due.setdefault(db, {})
    if user_id in due and now < due[user_id]:
        return
    async with db.connection(user_id) as conn:
        await delete_expired_runs(conn, now=now)
        cur = await conn.execute(
            "select least((select min(created_at) from runs), (select min(created_at) from fresh_start_runs)) as oldest"
        )
        row = await cur.fetchone()
    oldest = row["oldest"] if row else None
    due[user_id] = min(oldest or now, now) + RUN_RETENTION
