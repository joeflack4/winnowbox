"""Routes: runs, skills and pipeline steps. Owner: WP5.

Run time-outs and demo-runner results are worked out when a run is read (``get_run``, ``list_runs``). These
reads, and cancel, also move the queue on (``advance_queue``): there is no background worker.
"""

from __future__ import annotations

from fastapi import Request, Response

from app.api import schemas as s
from app.api.common import Cfg, Conn, IdemKey, answer, gmail_of, idempotent, release, runner_of, session_router, stored
from app.api.views import run_view
from app.core import clock
from app.core.errors import ApiError
from app.core.idempotency import StoredResponse
from app.core.stores import list_pipeline_steps, list_skills
from app.runner.service import advance_queue, cancel_run, get_run, list_runs, start_runs

router = session_router()


async def _advance(request: Request, conn: Conn, config: Cfg) -> None:
    runner = runner_of(request)
    await advance_queue(conn, runner, config=config, now=clock.now(), gmail=gmail_of(request))


@router.get("/runs", operation_id="listRuns", tags=["runs"], response_model=list[s.Run])
async def runs_list(request: Request, conn: Conn, config: Cfg, active: bool = False) -> Response:
    """The newest 50 runs (and any older one at work), or all the active ones."""
    await _advance(request, conn, config)
    runs = await list_runs(conn, active_only=active, config=config, now=clock.now(), gmail=gmail_of(request))
    return answer([run_view(r) for r in runs])


@router.get("/runs/{id}", operation_id="getRun", tags=["runs"], response_model=s.Run)
async def run_get(id: str, request: Request, conn: Conn, config: Cfg) -> Response:
    await _advance(request, conn, config)
    run = await get_run(conn, id, config=config, now=clock.now(), gmail=gmail_of(request))
    if run is None:
        raise ApiError(404, "not_found", "No such run")
    return answer(run_view(run))


@router.post("/runs/{id}/cancel", operation_id="cancelRun", tags=["runs"], response_model=s.Run)
async def run_cancel(id: str, request: Request, conn: Conn, config: Cfg, key: IdemKey = None) -> Response:
    """Stop waiting for a run. It cannot stop the Claude session."""

    async def handler() -> StoredResponse:
        now = clock.now()
        before = await get_run(conn, id, config=config, now=now, gmail=gmail_of(request))
        if before is None:
            raise ApiError(404, "not_found", "No such run")
        run = await cancel_run(conn, id, now=now)
        if run is None:
            raise ApiError(404, "not_found", "No such run")
        if run.status != "cancelled":
            raise ApiError(409, "run_not_active", "That run can no longer be cancelled")
        return stored(run_view(run))

    response = await idempotent(request, conn, key, handler)
    await conn.commit()
    await _advance(request, conn, config)  # its slot is free
    return response


@router.get("/skills", operation_id="listSkills", tags=["runs"], response_model=s.SkillList)
async def skills(conn: Conn) -> Response:
    """Known skills: seeded, reported by the runner, or typed."""
    items, refreshed_at = await list_skills(conn)
    return answer(s.SkillList(skills=items, refreshed_at=refreshed_at))


@router.post("/skills/refresh", operation_id="refreshSkills", tags=["runs"], status_code=202, response_model=s.Run)
async def refresh_skills(request: Request, conn: Conn, config: Cfg, key: IdemKey = None) -> Response:
    """Ask Claude for the account's skill names (a ``list_skills`` run)."""

    async def handler() -> StoredResponse:
        await release(conn)
        runs = await start_runs(
            conn,
            runner_of(request),
            kind="list_skills",
            action=None,
            thread_ids=[],
            thread_inputs=[],
            args=None,
            rules=None,
            config=config,
            now=clock.now(),
            gmail=gmail_of(request),
        )
        return stored(run_view(runs[0]), 202)

    return await idempotent(request, conn, key, handler)


@router.get("/pipeline-steps", operation_id="listPipelineSteps", tags=["runs"], response_model=list[s.PipelineStep])
async def pipeline_steps(conn: Conn) -> Response:
    return answer(await list_pipeline_steps(conn))
