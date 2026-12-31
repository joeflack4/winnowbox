"""How long runs are kept, and deleting the ones that are older.

A run is deleted ``RUN_RETENTION`` after it was STARTED, finished or not: what it holds (subjects, senders, job
postings, suggested labels) was read or written from then on, so nothing of it is ever older. With it go the rows that
hang on it (the database's cascades: ``run_threads``; Fresh Start's emails, batches and approvals). Settings, labels,
actions, rules and counts are not runs and stay.

Age goes by the database's clock. Nothing expired is shown or used, whether or not it has been deleted yet: the
row-level security of these tables (migration 0026) leaves expired rows out of everything read on a person's
connection. Deleting happens for everybody when the app starts and, while it has the processor, every quarter of an
hour (``app/core/lifecycle.py``), and a person's own before a request of theirs (``expire_for``), since a sleeping
server does neither.

With separate logins the clearing for everybody is the database function ``winnowbox_purge``
(scripts/db_logins.sql and migration 0026): keep them in step with ``delete_expired_runs``.
"""

from __future__ import annotations

import logging
import time
from datetime import timedelta
from typing import Any
from uuid import UUID
from weakref import WeakKeyDictionary

from psycopg import AsyncConnection

from app.core.db import Database

__all__ = ["EXPIRED_FRESH_START", "RUN_RETENTION", "delete_expired_runs", "expire_for", "see_expired"]

logger = logging.getLogger("winnowbox.retention")

#: The same figure is written in migration 0026 and scripts/db_logins.sql: change them together.
RUN_RETENTION = timedelta(days=30)
#: A clean-up before a request gives up rather than keep the person waiting for another transaction's rows.
LOCK_WAIT = "500ms"
#: A setting that says "your last Fresh Start run was deleted because of its age", so that the page can say so. It
#: holds nothing of the run. Removed when a new run starts.
EXPIRED_FRESH_START = "fresh_start_expired"


async def see_expired(conn: AsyncConnection[Any]) -> None:
    """For the rest of this transaction, expired rows can be seen, so that they can be deleted."""
    await conn.execute("select set_config('app.see_expired', 'on', true)")


async def delete_expired_runs(conn: AsyncConnection[Any]) -> None:
    """Delete the expired runs the connection can reach: one person's, or everybody's on a system connection.
    Doesn't commit. Rows are locked in the order ``forget_mail`` uses: Fresh Start runs, the setting, runs."""
    old = {"age": RUN_RETENTION, "key": EXPIRED_FRESH_START}
    await see_expired(conn)
    await conn.execute("select 1 from fresh_start_runs where created_at < now() - %(age)s for update", old)
    await conn.execute(  # only where no newer run is left to be shown
        "insert into settings (user_id, key, value) "
        "select distinct r.user_id, %(key)s, 'true'::jsonb from fresh_start_runs r where r.created_at < now() - %(age)s "
        "and not exists (select 1 from fresh_start_runs n where n.user_id = r.user_id and n.created_at >= now() - %(age)s) "
        "on conflict (user_id, key) do update set updated_at = now()",
        old,
    )
    await conn.execute(  # emails counted for a request that never ended are given back, as ``_recover`` would
        "update fresh_start_usage u set emails = greatest(0, u.emails - x.n) from "
        "(select b.user_id, sum(b.emails) as n from fresh_start_batches b "
        "join fresh_start_runs r on r.id = b.run_id where b.state = 'reserved' and r.created_at < now() - %(age)s "
        "group by b.user_id) x where u.user_id = x.user_id",
        old,
    )
    await conn.execute("delete from fresh_start_runs where created_at < now() - %(age)s", old)
    await conn.execute("delete from runs where created_at < now() - %(age)s", old)


#: Per database and person: until when (``time.monotonic``) nothing of theirs can have expired.
_due: WeakKeyDictionary[Database, dict[UUID, float]] = WeakKeyDictionary()


async def expire_for(db: Database, user_id: UUID) -> None:
    """Delete this person's expired runs, before a request of theirs reads anything.

    It remembers when their oldest run will expire, so most requests cost nothing: a run made later expires later.
    Never fails the request: what couldn't be deleted is left out of what is read all the same, and the next request
    tries again."""
    due = _due.setdefault(db, {})
    if time.monotonic() < due.get(user_id, 0.0):
        return
    try:
        async with db.connection(user_id) as conn:
            await conn.execute(f"set local lock_timeout = '{LOCK_WAIT}'")
            await delete_expired_runs(conn)
            cur = await conn.execute(
                "select extract(epoch from least((select min(created_at) from runs), "
                "(select min(created_at) from fresh_start_runs), now()) + %s - now()) as seconds",
                (RUN_RETENTION,),
            )
            row = await cur.fetchone()
    except Exception as exc:
        logger.warning("clearing a person's expired runs failed: %s", type(exc).__name__)
        return
    assert row is not None
    due[user_id] = time.monotonic() + float(row["seconds"])
