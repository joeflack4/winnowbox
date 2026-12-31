"""Routes: the agent API used by the Claude session or the local runner. Owner: WP5.

No cookie: ``Authorization: Bearer`` is checked against a stored hash, and the run's one-time nonce is in
the body. The agent can only report on an active run. It cannot reach any session route.
"""

from __future__ import annotations

from fastapi import Depends, Request, Response
from fastapi.responses import JSONResponse

from app.api import schemas as s
from app.api.common import Cfg, Conn, gmail_of, runner_of, session_router
from app.api.runafter import refresh_after_run, to_payload
from app.core import clock
from app.core.auth import require_agent
from app.core.errors import ApiError
from app.runner.results import apply_run_result, claim_run_for_result
from app.runner.service import advance_queue, next_queued_job

router = session_router()


@router.post(
    "/agent/runs/{id}/result",
    operation_id="postRunResult",
    tags=["agent"],
    status_code=204,
    response_class=Response,
    dependencies=[Depends(require_agent)],
)
async def post_run_result(id: str, body: s.AgentResultRequest, request: Request, conn: Conn, config: Cfg) -> Response:
    """Report a run's result. The app checks it, makes the Gmail change itself, and only then completes the run."""
    now = clock.now()
    run = await claim_run_for_result(conn, id, body.nonce, now=now)
    payload = to_payload(body.status, body.result, body.question, body.postings, body.message)
    gmail = gmail_of(request)
    try:
        applied = await apply_run_result(
            conn, run, payload, gmail=gmail, config=config, now=now, runner=runner_of(request)
        )
        await refresh_after_run(conn, gmail, config, applied)
    except ApiError:  # a result that did not fit failed the run, so its slot is free all the same
        await conn.commit()
        await advance_queue(conn, runner_of(request), config=config, now=clock.now(), gmail=gmail)
        raise
    await conn.commit()
    # This is what keeps the queue moving while nobody has the app open.
    await advance_queue(conn, runner_of(request), config=config, now=clock.now(), gmail=gmail)
    return Response(status_code=204)


@router.get(
    "/agent/jobs/next",
    operation_id="getNextJob",
    tags=["agent"],
    response_model=s.JobSpec,
    responses={204: {"description": "No queued job."}},
    dependencies=[Depends(require_agent)],
)
async def get_next_job(request: Request, conn: Conn, config: Cfg) -> Response:
    """The next queued job for the local runner, or 204."""
    job = await next_queued_job(conn, config=config, now=clock.now(), gmail=gmail_of(request))
    if job is None:
        return Response(status_code=204)
    return JSONResponse(job.to_dict())
