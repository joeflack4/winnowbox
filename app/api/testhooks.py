"""Test hooks. Owner: WP5. Mounted by ``app/main.py`` only when ``TEST_HOOKS=1`` (never with real Gmail).

They need no session, CSRF token or idempotency key. They drive the fake mailbox, the fake runner and the
clock for end-to-end tests.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request, Response

from app.ai.base import LlmReply
from app.api import schemas as s
from app.api.common import Cfg, Conn, WbRoute, answer, gmail_of, runner_of
from app.api.runafter import refresh_after_run, to_payload
from app.api.views import run_view
from app.core import clock
from app.core.auth import act_as_owner, session_cache
from app.core.config import DEFAULT_LLM_MODEL
from app.core.errors import ApiError
from app.core.seed import seed
from app.fresh_start.llm import FakeProvider
from app.gmail.base import FakeGmailControls
from app.runner.fake import FakeRunner
from app.runner.model import SkillStandIn
from app.runner.results import apply_run_result
from app.runner.service import get_run

router = APIRouter(route_class=WbRoute, dependencies=[Depends(act_as_owner)])  # they work on the owner's data

_RESET_TABLES = (
    "fresh_start_runs",  # cascades to its emails and batches
    "fresh_start_usage",
    "ai_choice",
    "ai_agreements",
    "sample_mailboxes",
    "runs",  # cascades to run_threads
    "idempotency_keys",
    "threads_cache",
    "labels_cache",
    "skills",
    "actions",
    "settings",
    "classification_rules",
    "ai_choice",  # a test that chose who answers doesn't leave the next one with it
    "local_ai_jobs",
)


class _HostedStandIn:
    """Winnowbox's hosted AI for tests and demos: priced like the real model, no network, no AI."""

    name = "Hugging Face"
    model = DEFAULT_LLM_MODEL
    available = True

    async def complete(
        self, *, system: str, user: str, schema: dict[str, Any], max_tokens: int, seconds: float
    ) -> LlmReply:
        inner = FakeProvider() if "answers" in schema["properties"] else SkillStandIn()
        reply = await inner.complete(system=system, user=user, schema=schema, max_tokens=max_tokens, seconds=seconds)
        return LlmReply(reply.text, len(system + user) // 4, len(reply.text) // 4)


def _fake(request: Request) -> FakeGmailControls:
    gmail = gmail_of(request)
    if not isinstance(gmail, FakeGmailControls):
        raise ApiError(422, "validation_error", "Test hooks need the fake mailbox")
    return gmail


@router.post("/test/reset", operation_id="testReset", tags=["test hooks"], status_code=204, response_class=Response)
async def reset(request: Request, conn: Conn) -> Response:
    """Back to a fresh start: fixture mailbox, reseeded settings and actions, no runs, real clock."""
    gmail = gmail_of(request)
    if isinstance(gmail, FakeGmailControls):
        gmail.reset()
    clock.set_now(None)
    request.app.state.gmail_disconnected = False
    request.app.state.hosted_llm = None
    ai = request.app.state.ai  # tries at a key are counted in memory: a test run again starts with none
    ai.places, ai.hosted_places = type(ai.places)(), type(ai.hosted_places)()
    for table in _RESET_TABLES:
        await conn.execute(f"delete from {table}")  # noqa: S608 (fixed table names)
    await conn.execute(
        "update sync_state set history_id = null, full_synced_at = null, synced_at = null, complete = false, "
        "phase = 'idle', total = 0, done = 0, pending_thread_ids = '{}', target_history_id = null, "
        "started_at = null, lease_until = null, mailbox_hash = null"
    )
    await seed(conn)
    await conn.commit()
    async with request.app.state.pool.system() as system:
        for table in ("login_failures", "signup_attempts", "known_devices", "sessions"):
            await system.execute(f"delete from {table}")  # noqa: S608 (fixed table names)
        await system.execute("delete from fresh_start_daily")
        await system.execute("delete from ai_spend_holds")
        await system.execute("delete from ai_spend")
        await system.execute("delete from ai_spend_everyone")
        await system.execute("delete from owner_alerts")
        await system.execute("delete from account_switches")
        await system.execute("delete from users where not is_owner")
        await system.execute(
            "update users set features = '{inbox,fresh_start}', must_change_password = false, "
            "last_sign_in_at = null where is_owner"
        )
    session_cache(request.app.state.pool).clear()
    request.app.state.samples.clear()
    return Response(status_code=204)


@router.post(
    "/test/gmail/fail-next",
    operation_id="testGmailFailNext",
    tags=["test hooks"],
    status_code=204,
    response_class=Response,
)
async def fail_next(request: Request, body: s.FailNextRequest) -> Response:
    _fake(request).fail_next(body.op, body.error)
    return Response(status_code=204)


@router.post(
    "/test/gmail/add-message",
    operation_id="testGmailAddMessage",
    tags=["test hooks"],
    response_model=s.AddMessageResult,
)
async def add_message(request: Request, body: s.AddMessageRequest) -> Response:
    message = _fake(request).add_message(
        body.thread_id,
        from_owner=body.from_owner,
        text=body.text,
        subject=body.subject,
        label_names=body.label_names,
    )
    return answer(s.AddMessageResult(thread_id=message.thread_id, message_id=message.id))


@router.post("/test/runner/complete", operation_id="testRunnerComplete", tags=["test hooks"], response_model=s.Run)
async def runner_complete(request: Request, body: s.RunnerCompleteRequest, conn: Conn, config: Cfg) -> Response:
    """Report a run's result as the session would. With no result, the fake runner's canned answer is used."""
    now = clock.now()
    gmail = gmail_of(request)
    run = await get_run(conn, body.run_id, config=config, now=now, gmail=gmail)
    if run is None:
        raise ApiError(404, "not_found", "No such run")
    if body.status == "completed" and body.result is None and body.question is None:
        if config.gmail_mode != "demo":
            raise ApiError(409, "validation_error", "Canned answers exist only in demo mode")
        payload = FakeRunner().canned_result(run)
    else:
        payload = to_payload(body.status, body.result, body.question, body.postings)
    applied = await apply_run_result(conn, run, payload, gmail=gmail, config=config, now=now, runner=runner_of(request))
    await refresh_after_run(conn, gmail, config, applied)
    return answer(run_view(applied))


@router.post(
    "/test/hosted-ai",
    operation_id="testHostedAi",
    tags=["test hooks"],
    status_code=204,
    response_class=Response,
)
async def hosted_ai(request: Request) -> Response:
    """Offer the hosted AI, answered by a stand-in, until the next reset."""
    request.app.state.hosted_llm = _HostedStandIn()
    return Response(status_code=204)


@router.post("/test/clock", operation_id="testClock", tags=["test hooks"], status_code=204, response_class=Response)
async def set_clock(body: s.ClockRequest) -> Response:
    clock.set_now(body.now)
    return Response(status_code=204)
