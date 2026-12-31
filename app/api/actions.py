"""Routes: actions (list, create, edit, delete, reorder) and starting runs. Owner: WP5."""

from __future__ import annotations

import json
import time
from functools import partial
from typing import Any, cast
from uuid import UUID

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from psycopg import AsyncConnection

from app import skill_library
from app.api import schemas as s
from app.api.classify_ai import DEFAULT_AI, classify_by, classify_on_model
from app.api.common import (
    Cfg,
    Conn,
    Gm,
    IdemKey,
    ShortConnection,
    answer,
    dump,
    idempotent,
    own_connection,
    release,
    require_loaded,
    session_router,
    stored,
)
from app.api.runflow import classify_all as _classify_all
from app.api.runflow import run_action, run_on_model
from app.api.skill_runs import ai_changed, model_runner, who_label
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
from app.runner.model import DEADLINE_SECONDS, ModelRunner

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
    config: Cfg,
    gmail: Gm,
    key: IdemKey = None,
) -> Response:
    """Start a skill action on threads, after the server re-checks section, action and inbox.

    The route opens its own connections: a skill answered by a model must hold none while it waits."""
    deadline = time.monotonic() + DEADLINE_SECONDS
    model, ai, classify = None, None, None
    async with own_connection(request) as conn:
        found = await get_action(conn, id)
        if found is not None and skill_library.is_library(found.skill):
            model = await model_runner(request, conn)
            ai = who_label(model)
        elif found is not None and found.handler == "classify":
            classify = await classify_by(request, conn, every=False)
            ai = classify.label

    def expected() -> None:
        """The browser says who it told the person would read (``ai``). Checked inside the handler, so that a
        replayed click still gets its first answer."""
        if ai is not None and body.ai is not None and body.ai != ai:
            raise ai_changed()

    def said(result: StoredResponse) -> StoredResponse:
        """With who answers, stored with the reply to this click, so that a replay says the same."""
        if ai is None or result.body is None:
            return result
        return StoredResponse(result.status_code, result.body | {"ai": ai})

    async def answered_now(model: ModelRunner | None) -> Response:
        async def handler() -> StoredResponse:
            async with own_connection(request) as conn:
                action = await get_action(conn, id)
            if action is None or action.deleted:
                raise ApiError(404, "not_found", "No such action")
            expected()
            if classify is not None:
                return said(
                    await classify_on_model(
                        request, config, gmail, classify, action, body.thread_ids, body, deadline=deadline
                    )
                )
            assert model is not None
            return said(await run_on_model(request, config, gmail, model, action, body, deadline=deadline))

        short = ShortConnection(partial(own_connection, request), request.state.user.id)
        try:
            return await idempotent(request, cast(AsyncConnection[Any], short), key, handler)
        finally:
            await short.rollback()

    if model is not None:
        return _with_answers(request, await answered_now(model))
    if classify is not None and classify.label != DEFAULT_AI:
        return _with_answers(request, await answered_now(None))

    async with own_connection(request) as conn:
        await require_loaded(conn, config, gmail)

        async def handler() -> StoredResponse:
            action = await get_action(conn, id)
            if action is None or action.deleted:
                raise ApiError(404, "not_found", "No such action")
            expected()
            await release(conn)
            return said(await run_action(request, conn, config, gmail, action, body))

        return await idempotent(request, conn, key, handler)


def _with_answers(request: Request, response: Response) -> Response:
    """Add what a tool-less model just answered (``app/api/skill_runs.py``). It goes to this response only: the
    stored answer to this Idempotency-Key never had it."""
    answers = getattr(request.state, "skill_answers", None)
    job = getattr(request.state, "local_job", None)  # a model on the person's own computer: the prompt, this once
    if not answers and not job:
        return response
    body = json.loads(bytes(response.body))
    if job:
        body["local_job"] = dump(job)
        return JSONResponse(body, status_code=response.status_code, headers={"Cache-Control": "no-store"})
    assert answers
    for run in body["runs"]:
        if run["id"] in answers:
            run["thread_subjects"] = answers[run["id"]][1]
    body["answers"] = {run_id: dump(s.SkillAnswer.model_validate(a)) for run_id, (a, _) in answers.items()}
    return JSONResponse(body, status_code=response.status_code, headers={"Cache-Control": "no-store"})


@router.post(
    "/classify-all", operation_id="classifyAll", tags=["actions"], status_code=202, response_model=s.RunsStarted
)
async def classify_all(
    request: Request,
    config: Cfg,
    gmail: Gm,
    body: s.ClassifyAllRequest | None = None,
    key: IdemKey = None,
) -> Response:
    """Classify every Uncategorized inbox thread (the app archives ``done`` threads itself first). On a chosen AI,
    one small group per request: the browser repeats until nothing remains.

    The route opens its own connections: a model that is asked must find none held."""
    deadline = time.monotonic() + DEADLINE_SECONDS
    skip = () if body is None else body.skip_thread_ids
    async with own_connection(request) as conn:
        classify = await classify_by(request, conn, every=True)

    def said(result: StoredResponse) -> StoredResponse:
        if result.body is None:
            return result
        return StoredResponse(result.status_code, result.body | {"ai": classify.label})

    def expected() -> None:
        if body is not None and body.ai is not None and body.ai != classify.label:
            raise ai_changed()

    if classify.label != DEFAULT_AI:

        async def on_model() -> StoredResponse:
            expected()
            return said(
                await classify_on_model(
                    request,
                    config,
                    gmail,
                    classify,
                    None,
                    None,
                    None,
                    deadline=deadline,
                    skip=skip,
                    asks_local=body is not None and body.asks_local,
                )
            )

        short = ShortConnection(partial(own_connection, request), request.state.user.id)
        try:
            return _with_answers(request, await idempotent(request, cast(AsyncConnection[Any], short), key, on_model))
        finally:
            await short.rollback()

    async with own_connection(request) as conn:
        await require_loaded(conn, config, gmail)

        async def handler() -> StoredResponse:
            expected()
            return said(await _classify_all(request, conn, config, gmail, skip))

        return await idempotent(request, conn, key, handler)
