"""A library skill answered by a model on the person's own computer: making its job, and ending it.

The prompt is built by the same code as for every other model (``app.runner.model.model_request``), from the same
emails prepared the same way (``app/api/skill_runs.py``), so nothing the listing doesn't allow is in it. One job is
one call, with a few emails at most; the browser asks again for the rest, as it does for any AI. What comes back is
checked against the job's emails like any model's answer (``app.runner.model.read_reply``).
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import Request
from psycopg import AsyncConnection

from app import skill_library
from app.api import local_jobs
from app.api import schemas as s
from app.api.common import own_connection
from app.core import clock
from app.domain.models import Run, RunOutcome
from app.gmail.base import GmailThread
from app.runner.base import JobSpec, JobThread
from app.runner.model import MAX_ANSWER_TOKENS, model_request
from app.runner.store import build_result_json, fetch_run, transition

__all__ = ["EMAILS_PER_JOB", "drop_earlier", "end_run", "make_job"]

#: A small model on a laptop: fewer emails at once are faster to show and get fewer mistakes.
EMAILS_PER_JOB = 5


async def end_run(
    conn: AsyncConnection[Any], run_id: str, *, error: str | None, applied: int = 0, skipped: int = 0
) -> Run | None:
    """End a run that waited for the person's computer. ``error`` ``None``: it was answered. Does not commit.
    Returns the run; one that had ended already stays as it was."""
    outcome = RunOutcome(applied=applied, skipped=skipped, failed=0) if error is None else None
    stored = await transition(
        conn,
        run_id,
        from_statuses=("applying",),
        to_status="completed" if error is None else "failed",
        now=clock.now(),
        result=build_result_json(outcome=outcome, not_kept=error is None),
        error_code=error,
        finish=True,
    )
    return stored or await fetch_run(conn, run_id)


async def drop_earlier(request: Request, action_id: UUID, ids: list[str]) -> list[str]:
    """Also Classify's jobs. Returns the runs that were ended."""
    async with own_connection(request) as conn:
        dropped = await local_jobs.drop_skill_jobs(conn, action_id, ids)
        for run_id in dropped:
            await end_run(conn, run_id, error="local_ai_cancelled")
    return dropped


async def make_job(
    request: Request,
    skill: skill_library.Skill,
    job: JobSpec,
    flagged: list[str],
    cut: list[str],
    left_out: list[str],
    threads: list[tuple[JobThread, GmailThread]],
) -> Run:
    """Store the job (ids only), leave the prompt for this response (``request.state.local_job``) and give back the
    run, still waiting."""
    system, user, schema = model_request(job)
    data = {
        "skill": skill.action_skill,
        "sent": [t.id for t in job.threads],
        "flagged": flagged,
        "cut": cut,
        "left_out": left_out,
    }
    async with own_connection(request) as conn:
        job_id = await local_jobs.add(conn, "skill", job.run_id, data, now=clock.now())
        if job_id is None:  # another request took the last place since the run was started
            run = await end_run(conn, job.run_id, error="local_ai_failed")
        else:
            run = await fetch_run(conn, job.run_id)
    assert run is not None
    if job_id is None:
        return run
    subjects = {thread.id: thread.subject for thread, _ in threads}
    request.state.local_job = s.LocalJob(
        id=job_id,
        request=s.LocalRequest(system=system, user=user, answer_schema=schema, max_tokens=MAX_ANSWER_TOKENS),
        emails=[s.LocalEmail(thread_id=t, subject=subjects[t]) for t in run.thread_ids],
    )
    return run
