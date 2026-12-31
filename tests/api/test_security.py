"""Every route is protected, whatever is added later: the tests walk ``app.routes``."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute

from app.api.help import help_session
from app.api.owner import require_owner
from app.core.auth import require_agent, require_session, signed_message
from app.core.config import get_config
from app.core.csrf import require_csrf, require_origin
from app.core.db import get_conn
from tests.conftest import AGENT_TOKEN, ORIGIN, OWNER_EMAIL, PASSWORD, Wb, WbFactory

DUMMY = "00000000-0000-0000-0000-000000000000"
SAMPLE_ACTION = {
    "label": "Mine",
    "icon": "star",
    "skill": "my-skill",
    "extra_prompt": "",
    "input_mode": "ref",
    "visibility": {"type": "all"},
    "draft": False,
}
#: A valid body for every state-changing session route (by operationId). A new route must be added here.
BODIES: dict[str, Any] = {
    "logout": None,
    "addLibrarySkill": None,
    "setImageSender": {"sender": "a@example.com", "allowed": True},
    "deleteAccount": {"password": "not this one"},
    "changePassword": {"current_password": "not this one", "new_password": "something new"},
    "startCheckout": {"plan": "plus"},
    "startGmailConnection": None,
    "finishGmailConnection": {"state": "not-a-state", "error": "access_denied"},
    "deleteGmailConnection": None,
    "answerDifferentGmailMailbox": {"delete_saved": False},
    "openPortal": None,
    "addAiKey": {"key": "not-a-real-key"},
    "changeAiModel": {"model": "gpt-6-luna"},
    "testAiKey": None,
    "removeAiKey": None,
    "chooseAi": {"mode": "none"},
    "chooseAiForClassify": {"chosen": True},
    "switchHostedAi": {"on": False},
    "startOpenRouter": None,
    "finishOpenRouter": {"state": "not-a-state", "code": "c"},
    "answerLocalJob": {"text": "{}"},
    "keepLocalJob": None,
    "cancelLocalJob": {"reason": "cancelled"},
    "nextLocalFreshStart": None,
    "updateAccount": {"features": ["inbox"]},
    "syncInbox": {},
    "changeThreadLabels": {"thread_ids": ["t01"], "add": [], "remove": []},
    "moveThreads": {"thread_ids": ["t01"], "label_id": "Label_1"},
    "confirmClassification": {"items": [{"thread_id": "t02", "ai_label_id": "Label_2"}]},
    "archiveThreads": {"thread_ids": ["t01"]},
    "trashThreads": {"thread_ids": ["t01"]},
    "replyToThread": {"to": ["a@example.com"], "cc": [], "text": "x", "in_reply_to_message_id": "m"},
    "forwardThread": {"to": ["a@example.com"], "cc": [], "text": "", "message_id": "m"},
    "createLabel": {"name": "walker"},
    "renameLabel": {"name": "walker"},
    "deleteLabel": None,
    "createAction": SAMPLE_ACTION,
    "reorderActions": {"ids": []},
    "updateAction": {},
    "deleteAction": None,
    "runAction": {"thread_ids": ["t01"], "section_key": "uncategorized"},
    "classifyAll": None,
    "cancelRun": None,
    "refreshSkills": None,
    "updateSettings": {},
    "updateClassification": {"general": "", "categories": [], "archive_done": True, "allow_new_labels": False},
    "sendClassificationToClaude": None,
    "markClassificationSynced": None,
    "startFreshStart": {"limit": 5, "scope": "inbox", "depth": "headers", "presets": ["work"]},
    "stepFreshStart": None,
    "confirmFreshStartAi": {"ai": "none"},
    "cancelFreshStart": None,
    "decideFreshStart": {"decision": "reject", "items": [{"proposal_id": "00000000-0000-4000-8000-000000000009"}]},
    "decideFreshStartSender": {"proposal_id": "00000000-0000-4000-8000-000000000009", "label": "Work"},
    "undoFreshStartApproval": None,
}
NO_KEY = {
    "logout",
    "changePassword",
    "deleteAccount",
    "startGmailConnection",
    "finishGmailConnection",
    "deleteGmailConnection",
    "answerDifferentGmailMailbox",
    "addAiKey",
    "changeAiModel",
    "testAiKey",
    "removeAiKey",
    "chooseAi",
    "chooseAiForClassify",
    "switchHostedAi",
    "startOpenRouter",
    "finishOpenRouter",
    "answerLocalJob",
    "keepLocalJob",
    "cancelLocalJob",
    "nextLocalFreshStart",
}
SAFE = {"GET", "HEAD", "OPTIONS"}


@dataclass(frozen=True)
class Found:
    """One served route, however this FastAPI version includes routers (lazily, so ``app.routes`` nests)."""

    path: str
    methods: frozenset[str]
    dependant: Dependant
    operation_id: str | None


def served_routes(app: FastAPI) -> Iterator[Found]:
    for route in app.routes:
        if hasattr(route, "effective_route_contexts"):
            for ctx in route.effective_route_contexts():
                original = ctx.original_route
                if isinstance(original, APIRoute):
                    yield Found(ctx.path, frozenset(original.methods or ()), ctx.dependant, original.operation_id)
        elif isinstance(route, APIRoute):
            yield Found(route.path, frozenset(route.methods or ()), route.dependant, route.operation_id)


def api_routes(wb: Wb) -> Iterator[tuple[Found, str, str]]:
    for route in served_routes(wb.app):
        if route.path.startswith("/api/"):
            for method in sorted((route.methods or frozenset()) - {"HEAD", "OPTIONS"}):
                yield route, method, route.path.replace("{id}", DUMMY).replace("{approval_id}", DUMMY)


def calls(dependant: Dependant) -> set[Any]:
    found = {d.call for d in dependant.dependencies}
    for d in dependant.dependencies:
        found |= calls(d)
    return found


def kind(route: Found) -> str:
    if route.path in ("/api/health",):
        return "health"
    if route.path in (
        "/api/login",
        "/api/signup",
        "/api/public-config",
        "/api/auth/google/start",
        "/api/auth/google/callback",
    ):
        return "login"
    if route.path == "/api/billing/webhook":
        return "signed"
    if route.path.startswith("/api/help/"):
        return "help"  # a session and, for a change, the Origin, but no CSRF token: tests/api/test_help.py
    if route.path.startswith("/api/owner/"):
        return "owner"  # its own check, which answers 404 and not 401: tests/api/test_owner.py
    if route.path.startswith("/api/agent/"):
        return "agent"
    if route.path.startswith("/api/test/"):
        return "hook"
    return "session"


@pytest.fixture
async def hooked(make_wb: WbFactory) -> Wb:
    return await make_wb(test_hooks=True)


def test_every_route_declares_its_protection(hooked: Wb) -> None:
    """By introspection: session first, CSRF on every state-changing route, agent token on agent routes."""
    seen = 0
    for route, method, _ in api_routes(hooked):
        if kind(route) == "help":
            assert require_session not in calls(route.dependant) and help_session in calls(route.dependant)
            continue
        seen += 1
        used = calls(route.dependant)
        k = kind(route)
        if k == "session":
            assert require_session in used, f"{method} {route.path} has no session check"
            if method not in SAFE:
                assert require_csrf in used, f"{method} {route.path} has no CSRF check"
        elif k == "owner":
            assert require_owner in used, f"{method} {route.path} has no owner check"
        elif k == "agent":
            assert require_agent in used and require_session not in used, route.path
        elif k == "login":
            assert require_origin in used and require_session not in used
        elif k == "signed":
            assert signed_message in used and not used & {require_session, get_conn, get_config}
        elif k == "hook":
            assert require_session not in used  # mounted only with TEST_HOOKS=1 (tested below)
    assert seen == 98


async def test_session_routes_refuse_a_visitor_with_no_session(make_wb: WbFactory) -> None:
    wb = await make_wb(test_hooks=True, login=False)
    checked = 0
    for route, method, path in api_routes(wb):
        if kind(route) != "session":
            continue
        checked += 1
        r = await wb.client.request(method, path, headers={"Origin": ORIGIN}, json={} if method != "GET" else None)
        assert r.status_code == 401, f"{method} {route.path}"
        assert r.json()["error"]["code"] == "unauthorized"
    assert checked == 81


async def test_state_changing_routes_refuse_missing_csrf_wrong_origin_and_missing_key(hooked: Wb) -> None:
    checked = 0
    for route, method, path in api_routes(hooked):
        if kind(route) != "session" or method in SAFE:
            continue
        op = route.operation_id or ""
        assert op in BODIES, f"add a sample body for {op} to BODIES"
        body = BODIES[op]
        checked += 1

        async def call(headers: dict[str, str], method: str = method, path: str = path, body: Any = body) -> Any:
            return await hooked.client.request(
                method, path, headers=headers, **({} if body is None else {"json": body})
            )

        good = hooked.write_headers()
        no_token = {k: v for k, v in good.items() if k != "X-CSRF-Token"}
        r = await call(no_token)
        assert (r.status_code, r.json()["error"]["code"]) == (403, "csrf_failed"), op
        r = await call({**good, "X-CSRF-Token": "wrong"})
        assert (r.status_code, r.json()["error"]["code"]) == (403, "csrf_failed"), op
        r = await call({**good, "Origin": "https://evil.example.com"})
        assert (r.status_code, r.json()["error"]["code"]) == (403, "origin_not_allowed"), op
        r = await call({k: v for k, v in good.items() if k != "Origin"})
        assert (r.status_code, r.json()["error"]["code"]) == (403, "origin_not_allowed"), op
        if op not in NO_KEY:
            r = await call({k: v for k, v in good.items() if k != "Idempotency-Key"})
            assert (r.status_code, r.json()["error"]["code"]) == (422, "idempotency_key_missing"), op
    assert checked == 55


async def test_agent_routes_need_the_token_and_session_routes_refuse_it(hooked: Wb) -> None:
    for route, method, path in api_routes(hooked):
        if kind(route) == "agent":
            for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": f"Basic {AGENT_TOKEN}"}):
                r = await hooked.client.request(method, path, headers=headers, json={"nonce": "n", "status": "failed"})
                assert r.status_code == 401, (path, headers)
    # the agent token opens nothing else, and a session opens nothing on the agent API
    fresh = hooked.client.__class__(transport=hooked.client._transport, base_url=ORIGIN)
    r = await fresh.get("/api/inbox", headers={"Authorization": f"Bearer {AGENT_TOKEN}"})
    assert r.status_code == 401
    r = await hooked.client.get("/api/agent/jobs/next")
    assert r.status_code == 401
    await fresh.aclose()


async def test_test_hooks_exist_only_when_enabled(wb: Wb) -> None:
    r = await wb.client.post("/api/test/reset")
    assert r.status_code in (404, 405)
    assert not [r for r in served_routes(wb.app) if r.path.startswith("/api/test/")]


async def test_login_success_failure_and_lockout(make_wb: WbFactory) -> None:
    wb = await make_wb(login=False)
    h = {"Origin": ORIGIN}
    r = await wb.client.post("/api/login", json={"email": OWNER_EMAIL, "password": "nope"}, headers=h)
    assert (r.status_code, r.json()["error"]["code"]) == (401, "invalid_credentials")
    r = await wb.client.post(
        "/api/login", json={"email": OWNER_EMAIL, "password": PASSWORD}, headers={"Origin": "https://evil.example.com"}
    )
    assert (r.status_code, r.json()["error"]["code"]) == (403, "origin_not_allowed")
    r = await wb.client.post("/api/login", json={"email": OWNER_EMAIL, "password": PASSWORD}, headers=h)
    assert r.status_code == 204
    assert "httponly" in r.headers["set-cookie"].lower() and "samesite=strict" in r.headers["set-cookie"].lower()
    assert (await wb.get("/api/session")).status_code == 200
    # logout clears the session
    await wb.login()
    assert (await wb.post("/api/logout", key="")).status_code == 204
    assert (await wb.get("/api/session")).status_code == 401


async def test_login_locks_out_after_five_failures(make_wb: WbFactory) -> None:
    wb = await make_wb(login=False)
    h = {"Origin": ORIGIN, "X-Forwarded-For": "203.0.113.9"}
    for _ in range(5):
        r = await wb.client.post("/api/login", json={"email": OWNER_EMAIL, "password": "bad"}, headers=h)
        assert r.status_code == 401
    r = await wb.client.post("/api/login", json={"email": OWNER_EMAIL, "password": PASSWORD}, headers=h)
    assert (r.status_code, r.json()["error"]["code"]) == (429, "rate_limited")
    assert int(r.headers["retry-after"]) > 0


async def test_health_needs_nothing_and_session_reports_modes(wb: Wb) -> None:
    assert (await wb.client.get("/api/health")).json() == {"ok": True}
    info = (await wb.get("/api/session")).json()
    assert info["mode"] == {"gmail": "demo", "runner": "demo"} and info["csrf_token"]
