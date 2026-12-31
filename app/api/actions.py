"""Routes: actions (list, create, edit, delete, reorder) and starting runs. Owner: WP5."""

from __future__ import annotations

import json
from uuid import UUID

from fastapi import Request, Response
from fastapi.responses import JSONResponse

from app import skill_library
from app.api import schemas as s
from app.api.common import Cfg, Conn, IdemKey, LoadedGm, answer, dump, idempotent, release, session_router, stored
from app.api.runflow import classify_all as _classify_all
from app.api.runflow import run_action
from app.api.views import action_view
from app.core.errors import ApiError
from app.core.idempotency import StoredResponse
from app.core.stores import (
    create_action,
    delete_action,
    get_action,
    list_actions,
    reorder_actions,
    update_action,
)
from app.domain.actions import validate_action_input

router = session_router()


def _invalid(errors: list[str]) -> ApiError:
    return ApiError(422, "validation_error", "; ".join(errors))


@router.get("/actions", operation_id="listActions", tags=["actions"], response_model=list[s.Action])
async def list_all(conn: Conn) -> Response:
    """Every action that is not deleted: drafts and forced ones included."""
    return answer([action_view(a) for a in await list_actions(conn)])


@router.post("/actions", operation_id="createAction", tags=["actions"], status_code=201, response_model=s.Action)
async def create(request: Request, body: s.ActionInput, conn: Conn, key: IdemKey = None) -> Response:
    async def handler() -> StoredResponse:
        if skill_library.is_library(body.skill):
            raise ApiError(422, "validation_error", "Add library skills from the skill gallery")
        errors = validate_action_input(body, None)
        if errors:
            raise _invalid(errors)
        return stored(action_view(await create_action(conn, body)), 201)

    return await idempotent(request, conn, key, handler)


@router.put("/actions/order", operation_id="reorderActions", tags=["actions"], response_model=list[s.Action])
async def reorder(request: Request, body: s.ActionOrderRequest, conn: Conn, key: IdemKey = None) -> Response:
    async def handler() -> StoredResponse:
        return stored([action_view(a) for a in await reorder_actions(conn, body.ids)])

    return await idempotent(request, conn, key, handler)


@router.patch("/actions/{id}", operation_id="updateAction", tags=["actions"], response_model=s.Action)
async def update(id: UUID, request: Request, body: s.ActionPatch, conn: Conn, key: IdemKey = None) -> Response:
    async def handler() -> StoredResponse:
        current = await get_action(conn, id)
        if current is None or current.deleted:
            raise ApiError(404, "not_found", "No such action")
        if current.locked:
            raise ApiError(403, "action_locked", "This action is built in and cannot be edited")
        changed = {
            n for n in ("skill", "input_mode") if n in body.model_fields_set and getattr(body, n) != getattr(current, n)
        }
        mine = skill_library.is_library(current.skill)
        # No action becomes a library skill or stops being one: a run already waiting would change with it.
        if (mine and changed) or ("skill" in changed and skill_library.is_library(body.skill)):
            raise ApiError(403, "action_locked", "What a library skill reads is set by its listing")
        errors = validate_action_input(body, current)
        if errors:
            raise _invalid(errors)
        return stored(action_view(await update_action(conn, id, body)))

    return await idempotent(request, conn, key, handler)


@router.delete("/actions/{id}", operation_id="deleteAction", tags=["actions"], status_code=204, response_class=Response)
async def delete(id: UUID, request: Request, conn: Conn, key: IdemKey = None) -> Response:
    async def handler() -> StoredResponse:
        current = await get_action(conn, id)
        if current is None or current.deleted:
            raise ApiError(404, "not_found", "No such action")
        await delete_action(conn, id)
        return StoredResponse(204, None)

    return await idempotent(request, conn, key, handler)


@router.post(
    "/actions/{id}/run", operation_id="runAction", tags=["actions"], status_code=202, response_model=s.RunsStarted
)
async def run(
    id: UUID,
    request: Request,
    body: s.RunActionRequest,
    conn: Conn,
    config: Cfg,
    gmail: LoadedGm,
    key: IdemKey = None,
) -> Response:
    """Start a skill action on threads, after the server re-checks section, action and inbox."""

    async def handler() -> StoredResponse:
        action = await get_action(conn, id)
        if action is None or action.deleted:
            raise ApiError(404, "not_found", "No such action")
        await release(conn)
        return await run_action(request, conn, config, gmail, action, body)

    return _with_answers(request, await idempotent(request, conn, key, handler))


def _with_answers(request: Request, response: Response) -> Response:
    """Add what a tool-less model just answered (``app/api/skill_runs.py``). It goes to this response only: the
    stored answer to this Idempotency-Key never had it."""
    answers = getattr(request.state, "skill_answers", None)
    if not answers:
        return response
    body = json.loads(bytes(response.body))
    for run in body["runs"]:
        if run["id"] in answers:
            run["thread_subjects"] = answers[run["id"]][1]
    body["answers"] = {run_id: dump(s.SkillAnswer.model_validate(a)) for run_id, (a, _) in answers.items()}
    return JSONResponse(body, status_code=response.status_code, headers={"Cache-Control": "no-store"})


@router.post(
    "/classify-all", operation_id="classifyAll", tags=["actions"], status_code=202, response_model=s.RunsStarted
)
async def classify_all(request: Request, conn: Conn, config: Cfg, gmail: LoadedGm, key: IdemKey = None) -> Response:
    """Classify every Uncategorized inbox thread (the app archives ``done`` threads itself first)."""

    async def handler() -> StoredResponse:
        return await _classify_all(request, conn, config, gmail)

    return await idempotent(request, conn, key, handler)
