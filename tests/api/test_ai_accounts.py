"""People's own AI accounts through the routes, on a stand-in for every provider. All keys and mail are made up."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
from collections.abc import AsyncIterator
from functools import partial
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import pytest

from app.ai.keys import KeyBox, KeyBoxError
from app.ai.places import ATTEMPTS_PER_PERSON
from app.api import ai as ai_routes
from app.api import runflow
from app.core.db import MAX_CONNECTIONS
from app.fresh_start import engine
from app.fresh_start.llm import HuggingFaceProvider
from tests.api import test_gmail_connection
from tests.api.test_gmail_connection import ENV, ROBIN, TOKEN_KEY, Google, connect, synced
from tests.api.test_isolation import sign_up
from tests.api.test_no_mail_on_server import whole_database
from tests.api.test_skill_library import add, start
from tests.api.test_skill_model import real_owner
from tests.conftest import ORIGIN, Wb, WbFactory
from tests.pgfixtures import system_connect

KEY = "sk-made-up-0123456789-WXYZ"
RUN = {"limit": 5, "scope": "inbox", "depth": "headers", "presets": ["work", "bills"]}
google = test_gmail_connection.google  # the fixture: a stand-in for Google


class Providers:
    """Every provider at once. ``asked``: the requests that carried text."""

    def __init__(self) -> None:
        self.seen: list[httpx.Request] = []
        self.status = 200
        self.hold: asyncio.Event | None = None
        self.arrived = asyncio.Event()
        self.challenges: dict[str, str] = {}

    @property
    def asked(self) -> list[httpx.Request]:
        return [r for r in self.seen if r.url.path.endswith("/chat/completions")]

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        if request.url.path.endswith("/auth/keys"):
            body = json.loads(request.content)
            digest = hashlib.sha256(body["code_verifier"].encode()).digest()
            good = base64.urlsafe_b64encode(digest).decode().rstrip("=") == self.challenges.get(body["code"])
            return httpx.Response(200, json={"key": "sk-or-from-sign-in-9999"}) if good else httpx.Response(403)
        if self.status != 200:
            return httpx.Response(self.status, json={"error": {"message": f"no: {KEY}"}})
        if request.method == "GET":
            return httpx.Response(200, json={"data": []})
        if self.hold is not None:
            self.arrived.set()
            async with asyncio.timeout(30):
                await self.hold.wait()
        body = json.loads(request.content)
        schema = body["response_format"]["json_schema"]["schema"]["properties"]
        if "ok" in schema:
            text = json.dumps({"ok": True})
        elif "answers" in schema:
            emails = json.loads(body["messages"][1]["content"])["emails"]
            text = json.dumps({"answers": [{"email": e["n"], "label": 1, "sure": "high"} for e in emails]})
        else:
            text = json.dumps({"body": "Hello from your own AI"})
        return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})


def stand_in(wb: Wb) -> Providers:
    fake = Providers()
    wb.app.state.ai.transport = httpx.MockTransport(fake.handle)
    return fake


async def rows(wb: Wb, sql: str) -> list[dict[str, Any]]:
    async with await system_connect(wb.dsn) as conn:
        return list(await (await conn.execute(sql)).fetchall())


async def add_key(person: Wb, provider: str = "openai", key: str = KEY, **body: Any) -> httpx.Response:
    return await person.send("PUT", f"/api/ai/connections/{provider}", {"key": key, **body})


async def choose(person: Wb, provider: str | None) -> httpx.Response:
    mode = "none" if provider is None else "own"
    return await person.send("PUT", "/api/ai/choice", {"mode": mode, "provider": provider})


async def run_on_first(person: Wb, action: dict[str, Any], nth: int = 0) -> httpx.Response:
    """The skill on one email of the person's own inbox."""
    section = (await person.inbox())["sections"][0]
    body = {"thread_ids": [section["thread_ids"][nth]], "section_key": section["key"]}
    return await person.post(f"/api/actions/{action['id']}/run", body)


async def fresh_start(person: Wb) -> dict[str, Any]:
    r = await person.post("/api/fresh-start/runs", RUN)
    assert r.status_code == 201, r.text
    run: dict[str, Any] = r.json()
    for _ in range(8):
        run = (await person.post(f"/api/fresh-start/runs/{run['id']}/step")).json()
        if run["status"] not in ("collecting", "pass1", "pass2"):
            break
    return run


@pytest.fixture
async def live(make_wb: WbFactory) -> Wb:
    """A deployment with its own Hugging Face token, which nobody but the owner may use."""
    hf = json.dumps({"token": "hf-the-deployments-own-token"})
    return await make_wb(env={**ENV, "GMAIL_CONNECT": "0", "LLM_MODE": "huggingface", "WINNOWBOX_HF": hf})


async def test_a_key_is_checked_sealed_used_for_both_and_never_given_back(
    live: Wb, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    ai = stand_in(live)
    bea = await sign_up(live, features=["inbox", "fresh_start"])
    r = await add_key(bea)
    assert r.status_code == 200 and r.json()["connections"][0]["last4"] == "WXYZ" and r.json()["mode"] == "none"
    assert [(x.method, x.url.path, x.content) for x in ai.seen] == [("GET", "/v1/models", b"")]  # no email with it
    [row] = await rows(live, "select user_id, sealed from ai_connections")
    assert KEY.encode() not in bytes(row["sealed"])
    box = KeyBox(TOKEN_KEY)
    assert box.open(row["user_id"], "openai", bytes(row["sealed"])) == KEY
    for who, provider in ((row["user_id"], "groq"), (uuid4(), "openai")):
        with pytest.raises(KeyBoxError):
            box.open(who, provider, bytes(row["sealed"]))

    assert (await bea.post("/api/ai/connections/openai/test")).json() == {"ok": True, "problem": None}
    assert (await choose(bea, "openai")).json()["mode"] == "own"
    ai.seen.clear()
    action = await add(bea, "draft-reply")
    done = (await run_on_first(bea, action)).json()
    assert done["answers"][done["runs"][0]["id"]]["body"] == "Hello from your own AI"
    library = (await bea.get("/api/skill-library")).json()
    assert (library["ai_service"], library["ai_passes_on"]) == ("OpenAI", False)
    overview = (await bea.get("/api/fresh-start")).json()
    assert overview["own_ai"] and overview["provider"]["name"] == "OpenAI"
    assert (await fresh_start(bea))["status"] == "ready"
    assert len(ai.asked) >= 2 and all(x.url.host == "api.openai.com" for x in ai.seen)
    assert all(x.headers["authorization"] == f"Bearer {KEY}" for x in ai.seen)
    for table in ("skill_daily", "fresh_start_daily", "fresh_start_usage"):  # none of Winnowbox's limits
        assert not [r for r in await rows(live, f"select * from {table}") if any(v not in (0,) for v in _counts(r))]

    said = [(await bea.get(p)).text for p in ("/api/ai", "/api/account/export", "/api/runs", "/api/skill-library")]
    assert KEY not in "".join(said) + await whole_database(live.dsn) + caplog.text
    assert "sealed" not in said[1]


def _counts(row: dict[str, Any]) -> list[int]:
    return [v for k, v in row.items() if k in ("runs", "units", "emails")]


async def test_bad_keys_and_names_are_refused_without_repeating_them(
    live: Wb, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    ai = stand_in(live)
    bea = await sign_up(live)
    for response in (
        await add_key(bea, key=KEY + " with a space"),
        await add_key(bea, key=KEY * 40),
        await bea.send("PUT", "/api/ai/connections/openai", {"key": KEY, "base_url": "https://evil.example.com"}),
        await add_key(bea, model="https://evil.example.com/v1"),
        await add_key(bea, "gemini"),  # not confirmed as a paid project
        await add_key(bea, "nobody"),
    ):
        assert response.status_code in (404, 422) and KEY not in response.text, response.text
    assert ai.seen == []
    ai.status = 401
    r = await add_key(bea)
    assert (r.status_code, r.json()["error"]["code"]) == (400, "ai_key_refused") and KEY not in r.text
    assert await rows(live, "select 1 from ai_connections") == []
    ai.status = 200
    for _ in range(ATTEMPTS_PER_PERSON):
        r = await add_key(bea)
    assert (r.status_code, r.json()["error"]["code"]) == (429, "rate_limited")
    assert KEY not in caplog.text


async def test_nobody_reaches_anothers_connection_and_nothing_stands_in(live: Wb) -> None:
    ai = stand_in(live)
    bea, cal = await sign_up(live, "bea@example.com"), await sign_up(live, "cal@example.com", ["fresh_start"])
    await add_key(bea)
    await choose(bea, "openai")
    assert (await cal.get("/api/ai")).json()["connections"] == []
    assert (await choose(cal, "openai")).status_code == 404
    assert (await cal.post("/api/ai/connections/openai/test")).status_code == 404
    assert (await cal.send("DELETE", "/api/ai/connections/openai")).status_code == 200
    assert (await cal.send("PATCH", "/api/ai/connections/openai", {"model": "gpt-6-luna"})).status_code == 404
    assert len(await rows(live, "select 1 from ai_connections")) == 1

    # A sealed key copied to another person's row doesn't open, and nobody else is asked instead.
    await add_key(cal)
    await choose(cal, "openai")
    async with await system_connect(live.dsn) as conn:
        await conn.execute(
            "update ai_connections set sealed = (select c.sealed from ai_connections c join users u on u.id = "
            "c.user_id where u.email = 'bea@example.com') where user_id = (select id from users where email = "
            "'cal@example.com')"
        )
        await conn.commit()
    ai.seen.clear()
    assert (await cal.get("/api/fresh-start")).json()["ai_available"] is False
    assert (await fresh_start(cal))["pause_reason"] == "not_configured"
    assert ai.seen == []

    # Removing the chosen one goes back to nobody. A person who chose nobody never uses the deployment's token.
    assert (await bea.send("DELETE", "/api/ai/connections/openai")).json()["mode"] == "none"
    assert (await cal.send("DELETE", "/api/ai/connections/openai")).json()["mode"] == "none"
    overview = (await cal.get("/api/fresh-start")).json()
    assert overview["provider"]["name"] == "Built-in demo" and overview["own_ai"] is False
    assert (await bea.send("PUT", "/api/ai/choice", {"mode": "hosted"})).status_code == 422
    assert (await live.get("/api/fresh-start")).json()["provider"]["name"] == "Hugging Face"  # the owner's own


async def test_openrouter_sign_in_belongs_to_the_session_that_started_it(live: Wb) -> None:
    ai = stand_in(live)
    bea, cal = await sign_up(live, "bea@example.com"), await sign_up(live, "cal@example.com")

    async def trip(person: Wb, code: str) -> dict[str, str]:
        url = (await person.post("/api/ai/openrouter/start")).json()["url"]
        assert url.startswith("https://openrouter.ai/auth?")
        asked = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        assert asked["callback_url"] == f"{ORIGIN}/ai/openrouter/callback" and asked["limit"] == "5"
        assert asked["code_challenge_method"] == "S256" and asked["expiration"] == "90-days"
        ai.challenges[code] = asked["code_challenge"]
        return {"state": asked["state"], "code": code}

    back = await trip(bea, "code-1")
    r = await cal.post("/api/ai/openrouter/finish", back)  # somebody else can't use it
    assert (r.status_code, r.json()["error"]["code"]) == (400, "ai_sign_in_expired")
    r = await bea.post("/api/ai/openrouter/finish", back)
    assert r.status_code == 200 and r.json()["connections"][0]["last4"] == "9999" and r.json()["mode"] == "none"
    assert "sk-or-from" not in r.text
    assert (await bea.post("/api/ai/openrouter/finish", back)).status_code == 400  # once
    other = await trip(bea, "code-2")
    assert (await bea.post("/api/ai/openrouter/finish", {**other, "code": "code-1"})).status_code == 400


async def test_one_person_has_one_request_under_way_and_holds_no_connection(live: Wb) -> None:
    ai = stand_in(live)
    bea = await sign_up(live)
    await add_key(bea)
    await choose(bea, "openai")
    action = await add(bea, "draft-reply")
    ai.hold = asyncio.Event()
    first = asyncio.create_task(run_on_first(bea, action))
    async with asyncio.timeout(20):
        await ai.arrived.wait()
    assert live.app.state.pool._slots._value == MAX_CONNECTIONS
    second = await run_on_first(bea, action, 1)
    assert (second.status_code, second.json()["error"]["code"]) == (429, "rate_limited")
    ai.hold.set()
    assert (await first).json()["answers"]


async def test_the_owner_may_put_library_skills_on_their_own_account(make_wb: WbFactory) -> None:
    wb, deployed = await real_owner(make_wb, SKILLS_AI="0", WINNOWBOX_GMAIL_CONNECT=ENV["WINNOWBOX_GMAIL_CONNECT"])
    ai = stand_in(wb)
    await add_key(wb)
    await choose(wb, "openai")
    action = await add(wb, "draft-reply")
    assert (await start(wb, action, ["t08"])).json()["answers"]
    assert deployed.asked == [] and len(ai.asked) == 1


@pytest.mark.parametrize(("gate", "skills", "sorting"), [("off", False, False), ("clicks", True, False),
                                                         ("all", True, True)])  # fmt: skip
async def test_connected_mail_gets_an_ai_only_as_far_as_the_deployment_allows(
    make_wb: WbFactory,
    google: Google,
    gate: str,
    skills: bool,
    sorting: bool,
) -> None:
    wb = await make_wb(env={**ENV, "CONNECTED_GMAIL_AI": gate})
    ai = stand_in(wb)
    ann = await sign_up(wb, "ann@example.com")
    await connect(ann, google, ROBIN)
    await synced(ann)
    await add_key(ann)
    assert (await choose(ann, "openai")).json()["mail"] == f"connected_{gate}"
    ai.seen.clear()
    assert (await ann.get("/api/fresh-start")).json()["ai_available"] is sorting
    assert (await ann.get("/api/skill-library")).json()["can_run"] is skills
    added = await ann.post("/api/skill-library/draft-reply/add")
    assert (added.status_code == 200) is skills, added.text
    if skills:
        section = (await ann.get("/api/inbox")).json()["sections"][0]
        body = {"thread_ids": section["thread_ids"][:1], "section_key": section["key"]}
        ran = await ann.post(f"/api/actions/{added.json()['id']}/run", body)
        assert ran.status_code == 202 and ran.json()["answers"], ran.text
    run = await ann.post("/api/fresh-start/runs", RUN)
    for _ in range(3):
        await ann.post(f"/api/fresh-start/runs/{run.json()['id']}/step")
    assert len(ai.asked) == int(skills) + int(sorting)


async def test_the_requests_of_one_click_stay_with_one_ai_and_stop_when_it_fails(live: Wb) -> None:
    ai = stand_in(live)
    bea = await sign_up(live)
    await add_key(bea)
    await add_key(bea, "groq")
    await choose(bea, "openai")
    action = await add(bea, "draft-reply")  # one email a call
    section = (await bea.inbox())["sections"][0]
    body = {"thread_ids": section["thread_ids"][:3], "section_key": section["key"]}
    first = (await bea.post(f"/api/actions/{action['id']}/run", body)).json()
    assert (first["ai"], first["remaining"], len(ai.asked)) == ("own:OpenAI", 2, 1)

    rest = {**body, "thread_ids": section["thread_ids"][1:3], "ai": first["ai"]}
    await choose(bea, "groq")
    r = await bea.post(f"/api/actions/{action['id']}/run", rest)
    assert (r.status_code, r.json()["error"]["code"]) == (422, "action_not_allowed_here") and len(ai.asked) == 1

    # Out of credit: the run says failed, which stops the browser's repeats, and one request was made.
    await choose(bea, "openai")
    ai.status = 402
    ai.seen.clear()
    failed = (await bea.post(f"/api/actions/{action['id']}/run", rest)).json()
    assert failed["runs"][0]["status"] == "failed" and failed["remaining"] == 1 and len(ai.seen) == 1


def deployment(wb: Wb) -> Providers:
    """A stand-in behind the deployment's own Hugging Face token."""
    fake = Providers()
    wb.app.state.llm = HuggingFaceProvider(
        "hf-the-deployments-own-token", "m", transport=httpx.MockTransport(fake.handle)
    )
    return fake


async def step(person: Wb, run_id: str) -> dict[str, Any]:
    r = await person.post(f"/api/fresh-start/runs/{run_id}/step")
    assert r.status_code == 200, r.text
    run: dict[str, Any] = r.json()
    return run


async def test_a_fresh_start_run_waits_when_someone_else_would_read_the_rest(live: Wb) -> None:
    ai, hf = stand_in(live), deployment(live)
    assert (await add_key(live)).status_code == 200  # the owner: without a key, the deployment's token answers
    await choose(live, "openai")
    stale = await live.post("/api/fresh-start/runs", {**RUN, "ai": "winnowbox:Hugging Face"})
    assert stale.status_code == 422 and not ai.asked and not hf.asked
    ai.status = 429
    run = (await live.post("/api/fresh-start/runs", {**RUN, "ai": "own:OpenAI"})).json()
    assert run["ai"] == "own:OpenAI" and (await step(live, run["id"]))["pause_reason"] == "busy"
    ai.status = 200
    ai.seen.clear()

    assert (await live.send("DELETE", "/api/ai/connections/openai")).status_code == 200
    for _ in range(2):
        held = await step(live, run["id"])
        assert (held["status"], held["pause_reason"]) == ("paused", "ai_changed")
    assert not ai.asked and not hf.asked

    now = (await live.get("/api/fresh-start")).json()["provider"]["id"]
    assert now == "winnowbox:Hugging Face"
    path = f"/api/fresh-start/runs/{run['id']}/confirm-ai"
    assert (await live.post(path, {"ai": "own:OpenAI"})).status_code == 422
    assert (await step(live, run["id"]))["pause_reason"] == "ai_changed" and not hf.asked
    assert (await live.post(path, {"ai": now})).json()["ai"] == now
    assert (await step(live, run["id"]))["pause_reason"] != "ai_changed" and hf.asked


async def test_the_key_is_looked_for_again_just_before_anything_is_sent(
    live: Wb, monkeypatch: pytest.MonkeyPatch
) -> None:
    ai = stand_in(live)
    bea = await sign_up(live, features=["inbox", "fresh_start"])
    await add_key(bea)
    await choose(bea, "openai")
    action = await add(bea, "draft-reply")

    async def removing(read: Any, *args: Any, **kwargs: Any) -> Any:
        found = await read(*args, **kwargs)
        assert (await bea.send("DELETE", "/api/ai/connections/openai")).status_code == 200
        return found

    with monkeypatch.context() as patch:
        patch.setattr(runflow, "read_inbox_threads", partial(removing, runflow.read_inbox_threads))
        ai.seen.clear()
        r = await run_on_first(bea, action)
        assert r.status_code == 422 and not ai.asked, r.text

    await add_key(bea)
    await choose(bea, "openai")
    run = (await bea.post("/api/fresh-start/runs", RUN)).json()
    with monkeypatch.context() as patch:
        patch.setattr(engine, "_inputs", partial(removing, engine._inputs))
        ai.seen.clear()
        held = await step(bea, run["id"])
        assert held["pause_reason"] == "ai_changed" and not ai.asked and held["pass1_done"] == 0


async def test_a_skill_goes_to_who_the_person_was_told_and_a_repeat_names_who_answered(live: Wb) -> None:
    ai = stand_in(live)
    bea = await sign_up(live)
    await add_key(bea)
    await add_key(bea, "groq")
    await choose(bea, "openai")
    action = await add(bea, "draft-reply")
    section = (await bea.inbox())["sections"][0]
    path = f"/api/actions/{action['id']}/run"
    body = {"thread_ids": section["thread_ids"][:1], "section_key": section["key"]}
    ai.seen.clear()
    assert (await bea.post(path, {**body, "ai": "own:Groq"})).status_code == 422 and not ai.asked
    key = str(uuid4())
    first = await bea.post(path, {**body, "ai": "own:OpenAI"}, key=key)
    assert first.status_code == 202 and first.json()["ai"] == "own:OpenAI"
    assert [r["ai"] for r in await rows(live, "select ai from runs")] == ["own:OpenAI"]
    await choose(bea, "groq")
    again = await bea.post(path, {**body, "ai": "own:OpenAI"}, key=key)
    assert (again.status_code, again.json()["ai"]) == (202, "own:OpenAI") and len(ai.asked) == 1


async def test_a_key_sent_as_a_field_name_is_not_repeated_or_logged(live: Wb, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    bea = await sign_up(live)
    r = await bea.send("PUT", "/api/ai/connections/openai", {"key": KEY, KEY: "x"})
    assert r.status_code == 422 and "extra_forbidden" in r.text
    assert KEY not in r.text + caplog.text


class Endless(httpx.AsyncByteStream):
    """``pause``: seconds before each piece. ``sent``: how many were taken."""

    def __init__(self, piece: bytes, pause: float = 0) -> None:
        self.piece, self.pause, self.sent = piece, pause, 0

    async def __aiter__(self) -> AsyncIterator[bytes]:
        while True:
            await asyncio.sleep(self.pause)
            self.sent += 1
            yield self.piece


@pytest.mark.parametrize(("piece", "pause"), [(b" ", 0.05), (b" " * 4096, 0)], ids=["trickles", "huge"])
async def test_the_openrouter_exchange_ends_in_time_and_size(
    live: Wb, monkeypatch: pytest.MonkeyPatch, piece: bytes, pause: float
) -> None:
    monkeypatch.setattr(ai_routes, "CHECK_SECONDS", 0.5)
    bea = await sign_up(live)
    url = (await bea.post("/api/ai/openrouter/start")).json()["url"]
    stream = Endless(piece, pause)
    live.app.state.ai.transport = httpx.MockTransport(lambda request: httpx.Response(200, stream=stream))
    async with asyncio.timeout(10):
        r = await bea.post(
            "/api/ai/openrouter/finish", {"state": parse_qs(urlsplit(url).query)["state"][0], "code": "c"}
        )
    assert r.status_code == 409 and stream.sent < 100, r.text
