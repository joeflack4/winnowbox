"""Reading and updating ``runs`` rows (private to the runner package).

``runs.result`` (jsonb) holds ``question``, ``postings``, ``outcome``, ``error_message`` and ``not_kept``;
never message text. The one exception: ``answer``, a stand-in's
library answer about made-up mail (``results._finish_library``). A model's answer is never written
(``app/api/skill_runs.py``); ``not_kept`` says there was one. ``Run.skill`` is joined from the action row, not stored on the run.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from app.domain.models import Run, RunOutcome, RunStatus
from app.runner.base import Posting

#: Joined with ``actions`` so a run knows its skill and handler without storing them.
RUN_SELECT = (
    "select r.id, r.action_id, r.kind, r.status, r.thread_ids, r.thread_subjects, r.args, r.nonce_hash, r.session_url, r.result,"
    " r.error_code, r.created_at, r.updated_at, r.finished_at, r.started_at, a.skill as action_skill, a.handler as action_handler"
    " from runs r left join actions a on a.id = r.action_id"
)


def postings_to_json(postings: tuple[Posting, ...] | None) -> list[dict[str, Any]] | None:
    if postings is None:
        return None
    return [{"number": p.number, "title": p.title, "company": p.company, "url": p.url} for p in postings]


def build_result_json(
    *,
    question: str | None = None,
    postings: tuple[Posting, ...] | None = None,
    outcome: RunOutcome | None = None,
    error_message: str | None = None,
    answer: dict[str, Any] | None = None,
    not_kept: bool = False,
) -> dict[str, Any]:
    """The only shape ever written to ``runs.result``. ``answer`` is for made-up mail only."""
    extra: dict[str, Any] = {} if answer is None else {"answer": answer}
    if not_kept:
        extra["not_kept"] = True
    return extra | {
        "question": question,
        "postings": postings_to_json(postings),
        "outcome": None
        if outcome is None
        else {"applied": outcome.applied, "failed": outcome.failed, "skipped": outcome.skipped},
        "error_message": error_message,
    }


def run_from_row(row: dict[str, Any]) -> Run:
    result: dict[str, Any] = row["result"] or {}
    raw_postings = result.get("postings")
    postings = (
        None
        if raw_postings is None
        else tuple(
            Posting(number=int(p["number"]), title=p["title"], url=p["url"], company=p.get("company"))
            for p in raw_postings
        )
    )
    raw_outcome = result.get("outcome")
    outcome = (
        None
        if raw_outcome is None
        else RunOutcome(
            applied=int(raw_outcome.get("applied", 0)),
            failed=int(raw_outcome.get("failed", 0)),
            skipped=int(raw_outcome.get("skipped", 0)),
        )
    )
    return Run(
        id=row["id"],
        action_id=row["action_id"],
        kind=row["kind"],
        status=row["status"],
        thread_ids=tuple(row["thread_ids"]),
        thread_subjects=tuple(row.get("thread_subjects") or ()),
        args=dict(row["args"] or {}),
        nonce_hash=row["nonce_hash"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        session_url=row["session_url"],
        skill=row.get("action_skill"),
        question=result.get("question"),
        postings=postings,
        outcome=outcome,
        error_code=row["error_code"],
        error_message=result.get("error_message"),
        finished_at=row["finished_at"],
        answer=result.get("answer"),
        answer_not_kept=bool(result.get("not_kept")),
        started_at=row.get("started_at"),
    )


async def fetch_run(conn: AsyncConnection[Any], run_id: str) -> Run | None:
    cur = await conn.execute(RUN_SELECT + " where r.id = %s", (run_id,))
    row = await cur.fetchone()
    return None if row is None else run_from_row(row)


async def action_handler(conn: AsyncConnection[Any], action_id: Any) -> tuple[str | None, str | None]:
    """``(handler, skill)`` of an action row, ``(None, None)`` when there is none."""
    if action_id is None:
        return None, None
    cur = await conn.execute("select handler, skill from actions where id = %s", (action_id,))
    row = await cur.fetchone()
    return (None, None) if row is None else (row["handler"], row["skill"])


async def transition(
    conn: AsyncConnection[Any],
    run_id: str,
    *,
    from_statuses: tuple[str, ...],
    to_status: RunStatus,
    now: datetime,
    result: dict[str, Any] | None = None,
    error_code: str | None = None,
    session_url: str | None = None,
    finish: bool = False,
) -> Run | None:
    """Atomic compare-and-set of a run's status. Returns the run, or ``None`` when the run was
    not in one of ``from_statuses`` (somebody else got there first). Does not commit."""
    cur = await conn.execute(
        "update runs set status = %s, updated_at = %s,"
        " result = coalesce(%s, result), error_code = coalesce(%s, error_code),"
        " session_url = coalesce(%s, session_url),"
        " finished_at = case when %s then %s else finished_at end"
        " where id = %s and status = any(%s) returning id",
        (
            to_status,
            now,
            None if result is None else Jsonb(result),
            error_code,
            session_url,
            finish,
            now,
            run_id,
            list(from_statuses),
        ),
    )
    if await cur.fetchone() is None:
        return None
    return await fetch_run(conn, run_id)
