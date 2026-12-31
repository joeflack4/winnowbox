"""Routes: what the page does with a job for a model on the person's own computer (``app/api/local_jobs.py``).

All need a session, the CSRF token and Origin. None takes an Idempotency-Key: a job is its own, used once, and
storing a response here would store a prompt (email text) or an answer (which can quote it). What is posted back
was written by a program on the person's computer and is as untrusted as any model's answer. No database connection
is held while Gmail is read.
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from fastapi import Request, Response
from psycopg import AsyncConnection

from app import skill_library
from app.ai.local import LocalProvider
from app.ai.who import Use, who_answers
from app.api import local_classify, local_jobs
from app.api import schemas as s
from app.api.common import Cfg, Gm, answer, gmail_guard, own_connection, session_router
from app.api.freshstart import _db, _limits, _run_or_404, _run_view
from app.api.local_skill import end_run
from app.api.runflow import _answer
from app.core import clock
from app.core.config import Config
from app.core.errors import ApiError
from app.domain.models import Run
from app.fresh_start import local as fresh_local
from app.fresh_start.engine import Worker
from app.runner.model import read_reply
from app.runner.store import fetch_run
from app.skill_library.answers import AnswerInvalid

logger = logging.getLogger("winnowbox.local_ai")
router = session_router()

_NO_STORE = {"Cache-Control": "no-store"}


def _gone() -> ApiError:
    return ApiError(404, "not_found", "That request to your computer has ended. Run it again.")


def _unusable() -> ApiError:
    return ApiError(409, "result_invalid", "The model's answer couldn't be used. Ask it once more.")


async def _still_local(request: Request, use: Use) -> str:
    """The person may have changed who answers, or the deployment what an AI may read, since the job was made."""
    who = await who_answers(request, use)
    if who.blocked or not isinstance(who.provider, LocalProvider):
        raise ApiError(409, "ai_unavailable", "Your computer is no longer the AI that answers for you.")
    return who.label


async def _fetch(conn: AsyncConnection[Any], run_id: str) -> Run:
    run = await fetch_run(conn, run_id)
    if run is None:
        raise _gone()
    return run


async def _started(request: Request, config: Config, run_id: str) -> s.RunsStarted:
    """The run and the inbox as the page knows them, as after any click that ran a skill."""
    async with own_connection(request) as conn:
        stored = await _answer(request, conn, config, [await _fetch(conn, run_id)])
    return s.RunsStarted.model_validate(stored.body)


async def _answer_skill(request: Request, config: Config, job: local_jobs.Job, text: str) -> s.LocalResult:
    skill = skill_library.find(job.data["skill"])
    assert skill is not None
    await _still_local(request, "skill")
    try:
        result = read_reply(skill, text, job.data["sent"])
    except AnswerInvalid:
        logger.warning("an answer from a local model was not taken")
        if job.attempts < local_jobs.MAX_ANSWERS:
            raise _unusable() from None
        async with own_connection(request) as conn:
            if await local_jobs.take(conn, job.id) is None:
                raise _gone() from None
            await end_run(conn, job.run_id, error="result_invalid")
        return s.LocalResult(started=await _started(request, config, job.run_id))
    sent = job.data["sent"]
    async with own_connection(request) as conn:
        if await local_jobs.take(conn, job.id) is None:
            raise _gone()
        run = await _fetch(conn, job.run_id)
        if run.status != "applying":  # it was given up on: a late answer is not shown
            raise _gone()
        await end_run(conn, job.run_id, error=None, applied=len(sent), skipped=len(job.data["left_out"]))
    result |= {
        "type": skill.answer,
        "read": len(sent),
        "example": False,
        "flagged_thread_ids": job.data["flagged"],
        "cut_thread_ids": job.data["cut"],
        "left_out_thread_ids": job.data["left_out"],
    }
    started = await _started(request, config, job.run_id)
    started.answers = {job.run_id: s.SkillAnswer.model_validate(result)}
    return s.LocalResult(started=started)


async def _answer_fresh(request: Request, job: local_jobs.Job, text: str) -> s.LocalResult:
    db, run_id = _db(request), UUID(job.run_id)
    label = await _still_local(request, "fresh_start")
    row = await _run_or_404(db, run_id)
    if row["phase"] == "cancelled" or row["ai"] != label:  # stopped, or meant for somebody else by now
        async with own_connection(request) as conn:
            await local_jobs.take(conn, job.id)
        await fresh_local.give_back(db, run_id, job.data)
        raise _gone()
    good = fresh_local.usable(text)
    if not good and job.attempts < local_jobs.MAX_ANSWERS:
        raise _unusable()
    async with own_connection(request) as conn:
        if await local_jobs.take(conn, job.id) is None:
            raise _gone()
    if good:
        await fresh_local.save_answer(db, row, job.data, text)
    else:  # twice: stop, rather than call every email unclear
        await fresh_local.give_back(db, run_id, job.data, pause="provider_down")
    return s.LocalResult(fresh_start=_run_view(await _run_or_404(db, run_id)))


@router.post("/local-ai/jobs/{id}/answer", operation_id="answerLocalJob", tags=["ai"], response_model=s.LocalResult)
async def answer_job(id: UUID, request: Request, body: s.LocalAnswerRequest, config: Cfg) -> Response:
    """What the model on the person's computer said."""
    async with own_connection(request) as conn:
        job = await local_jobs.attempt(conn, id, now=clock.now())
    if job is None:
        raise _gone()
    if job.data.get("classify"):
        result = s.LocalResult(started=await local_classify.answer_job(request, config, job, body.text))
    elif job.kind == "skill":
        result = await _answer_skill(request, config, job, body.text)
    else:
        result = await _answer_fresh(request, job, body.text)
    return answer(result, headers=_NO_STORE)


@router.post("/local-ai/jobs/{id}/alive", operation_id="keepLocalJob", tags=["ai"], status_code=204)
async def keep_job(id: UUID, request: Request) -> Response:
    """The model is still at work: the job waits a little longer (``LONGEST`` at most)."""
    async with own_connection(request) as conn:
        job = await local_jobs.extend(conn, id, now=clock.now())
        if job is None:
            raise _gone()
        if job.kind == "skill":  # a run left "applying" too long is given up on (app/runner/dispatch.py)
            await conn.execute(
                "update runs set updated_at = %s where id = %s and status = 'applying'", (clock.now(), job.run_id)
            )
    if job.kind == "fresh_start":
        await fresh_local.hold(_db(request), UUID(job.run_id), job.data, local_jobs.JOB_FOR.total_seconds())
    return Response(status_code=204)


@router.post("/local-ai/jobs/{id}/cancel", operation_id="cancelLocalJob", tags=["ai"], response_model=s.LocalResult)
async def cancel_job(id: UUID, request: Request, body: s.LocalCancelRequest, config: Cfg) -> Response:
    """Drop a job: the person stopped it, or their computer gave no answer. A later answer is refused."""
    async with own_connection(request) as conn:
        job = await local_jobs.take(conn, id)
        if job is None:
            raise _gone()
        # "unusable": the model couldn't do these emails (too long, too slow, nothing readable). For Classify that
        # counts like a chosen AI's refusal: asked about one at a time, then last.
        classify = bool(job.data.get("classify"))
        error = f"local_ai_{'failed' if body.reason == 'unusable' else body.reason}"
        if classify and body.reason == "unusable":
            error = "result_invalid"
        if job.kind == "skill":
            await end_run(conn, job.run_id, error=error)
    if job.kind == "skill":
        started = await _started(request, config, job.run_id)
        if classify and error == "result_invalid" and len(job.data["sent"]) > 1:
            started.retry_thread_ids = job.data["sent"]
        return answer(s.LocalResult(started=started), headers=_NO_STORE)
    db, run_id = _db(request), UUID(job.run_id)
    await fresh_local.give_back(db, run_id, job.data)
    return answer(s.LocalResult(fresh_start=_run_view(await _run_or_404(db, run_id))), headers=_NO_STORE)


@router.post(
    "/local-ai/fresh-start/runs/{id}/next",
    operation_id="nextLocalFreshStart",
    tags=["ai"],
    response_model=s.LocalStep,
)
async def next_step(id: UUID, request: Request, gmail: Gm, config: Cfg) -> Response:
    """Do the server's part of the next step, and give the page what to ask its model."""
    db = _db(request)
    run = await _run_or_404(db, id)
    who = await who_answers(request, "fresh_start")
    if who.blocked or not isinstance(who.provider, LocalProvider):
        raise ApiError(409, "ai_unavailable", "Your computer is not the AI that answers for you.")

    async def check() -> str | None:
        return None if run["ai"] == who.label else "ai_changed"

    worker = Worker(db, gmail, who.provider, _limits(request, who), clock.now(), check)
    async with own_connection(request) as conn:
        if await local_jobs.full(conn, now=clock.now()):
            raise ApiError(429, "rate_limited", local_jobs.FULL)
    with gmail_guard(request):
        found = await fresh_local.next_request(worker, id)
    job = None
    if found is not None:
        async with own_connection(request) as conn:
            job_id = await local_jobs.add(conn, "fresh_start", str(id), found.data, now=clock.now())
        if job_id is None:
            await fresh_local.give_back(db, id, found.data)
            raise ApiError(429, "rate_limited", local_jobs.FULL)
        await fresh_local.hold(db, id, found.data, local_jobs.JOB_FOR.total_seconds())
        job = s.LocalJob(
            id=job_id,
            request=s.LocalRequest(
                system=found.system, user=found.user, answer_schema=found.schema, max_tokens=found.max_tokens
            ),
            emails=[],
        )
    view = _run_view(await _run_or_404(db, id))
    return answer(s.LocalStep(run=view, job=job), headers=_NO_STORE)
