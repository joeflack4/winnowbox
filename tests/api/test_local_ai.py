"""A model on the person's own computer: the server writes a job, takes its answer once, and asks nobody itself."""

from __future__ import annotations

import asyncio
import json
from datetime import timedelta
from typing import Any

import httpx

from app.core import clock, lifecycle
from tests.api import test_gmail_connection
from tests.api.runhelpers import install_recorder
from tests.api.test_ai_accounts import RUN, rows, stand_in
from tests.api.test_gmail_connection import ENV, ROBIN, Google, connect, synced
from tests.api.test_hosted_ai import setup as hosted_setup
from tests.api.test_hosted_ai import switch as hosted_switch
from tests.api.test_isolation import sign_up
from tests.api.test_no_mail_on_server import whole_database
from tests.api.test_skill_library import add
from tests.conftest import Wb, WbFactory
from tests.pgfixtures import system_connect

google = test_gmail_connection.google


async def use_local(person: Wb) -> None:
    r = await person.send("PUT", "/api/ai/choice", {"mode": "local"})
    assert r.status_code == 200 and r.json()["mode"] == "local", r.text


def answer_for(job: dict[str, Any]) -> str:
    numbers = [e["email"] for e in json.loads(job["request"]["user"])["emails"]]
    items = [{"email": n, "text": "Reply", "due": None, "unsure": False} for n in numbers]
    return json.dumps({"items": items} | ({"checked": numbers} if len(numbers) > 1 else {}))


async def post(person: Wb, job: dict[str, Any], text: str) -> httpx.Response:
    return await person.post(f"/api/local-ai/jobs/{job['id']}/answer", {"text": text})


async def ask(person: Wb, n: int = 7) -> tuple[dict[str, Any], dict[str, Any]]:
    """The skill over ``n`` emails: the response of the click, and its action."""
    action = await add(person, "what-needs-me")
    ids = [t for s in (await person.inbox())["sections"] for t in s["thread_ids"]][:n]
    section = (await person.inbox())["sections"][0]
    body = {"thread_ids": ids, "section_key": section["key"]}
    r = await person.post(f"/api/actions/{action['id']}/run", body)
    assert r.status_code == 202, r.text
    return r.json(), action


async def test_a_job_is_one_persons_used_once_and_stores_no_email(make_wb: WbFactory) -> None:
    wb = await make_wb(env=ENV)
    ai = stand_in(wb)
    bea, cal = await sign_up(wb, "bea@example.com"), await sign_up(wb, "cal@example.com")
    await use_local(bea)
    await use_local(cal)
    assert (await bea.get("/api/skill-library")).json()["ai_service"] is None  # no company is sent anything
    started, action = await ask(bea)
    job, [run] = started["local_job"], started["runs"]
    assert run["status"] == "applying" and started.get("answers") is None
    sent = json.loads(job["request"]["user"])["emails"]
    assert len(sent) == 5 and started["remaining"] == 2 and started["ai"] == "own:Your computer"  # a few at a time
    stored = await whole_database(wb.dsn)
    assert sent[0]["text"][:60] not in stored
    assert sent[0]["subject"] not in str(await rows(wb, "select * from local_ai_jobs"))
    good = answer_for(job)

    assert (await post(cal, job, good)).status_code == 404  # another person's job doesn't exist
    broken = await post(bea, job, "Sure! Here you go")
    assert broken.status_code == 409 and broken.json()["error"]["code"] == "result_invalid"
    done = (await post(bea, job, good)).json()["started"]
    assert done["runs"][0]["status"] == "completed" and len(done["answers"][run["id"]]["items"]) == 5
    assert (await post(bea, job, good)).status_code == 404  # a repeat
    assert ai.seen == []  # the server asked nobody
    assert "Reply" not in str(await rows(wb, "select result from runs"))
    # A choice that changed stops the rest of the click.
    assert (await bea.send("PUT", "/api/ai/choice", {"mode": "none"})).status_code == 200
    section = (await bea.inbox())["sections"][0]
    body = {"thread_ids": section["thread_ids"][:1], "section_key": section["key"], "ai": "own:Your computer"}
    changed = await bea.post(f"/api/actions/{action['id']}/run", body)
    assert changed.status_code == 422 and "changed" in changed.json()["error"]["message"]


async def test_cancelled_expired_and_twice_broken_jobs_take_nothing(make_wb: WbFactory, monkeypatch: Any) -> None:
    wb = await make_wb(env=ENV)
    bea = await sign_up(wb)
    await use_local(bea)
    started, _ = await ask(bea, 2)
    job = started["local_job"]
    r = await bea.post(f"/api/local-ai/jobs/{job['id']}/cancel", {"reason": "cancelled"})
    assert r.json()["started"]["runs"][0]["status"] == "failed"
    assert (await post(bea, job, answer_for(job))).status_code == 404

    job = (await ask(bea, 2))[0]["local_job"]
    # An answer that names an email of nobody's: refused, and after the second the run is over.
    made_up = json.dumps({"items": [{"email": 9, "text": "x", "due": None, "unsure": False}], "checked": [1, 2]})
    assert (await post(bea, job, made_up)).status_code == 409
    over = (await post(bea, job, made_up)).json()["started"]["runs"][0]
    assert over["status"] == "failed" and over["error"]["code"] == "result_invalid"

    job = (await ask(bea, 2))[0]["local_job"]
    real = clock.now
    monkeypatch.setattr(clock, "now", lambda: real() + timedelta(minutes=6))
    assert (await post(bea, job, answer_for(job))).status_code == 404  # too late


async def test_connected_mail_and_the_gate_apply_to_a_local_model_too(make_wb: WbFactory, google: Google) -> None:
    wb = await make_wb(env={**ENV, "CONNECTED_GMAIL_AI": "off"})
    ann = await sign_up(wb, "ann@example.com")
    await connect(ann, google, ROBIN)
    await synced(ann)
    await use_local(ann)
    assert (await ann.get("/api/skill-library")).json()["can_run"] is False
    assert (await ann.get("/api/fresh-start")).json()["ai_available"] is False
    run = (await ann.post("/api/fresh-start/runs", RUN)).json()
    r = await ann.post(f"/api/local-ai/fresh-start/runs/{run['id']}/next")
    assert r.status_code == 409 and r.json()["error"]["code"] == "ai_unavailable"


async def test_fresh_start_is_read_by_the_persons_computer(make_wb: WbFactory) -> None:
    wb = await make_wb(env=ENV)
    ai = stand_in(wb)
    bea = await sign_up(wb, features=["inbox", "fresh_start"])
    await use_local(bea)
    assert (await bea.get("/api/fresh-start")).json()["local_ai"] is True
    run = (await bea.post("/api/fresh-start/runs", {**RUN, "limit": 12})).json()
    refused = await bea.post(f"/api/fresh-start/runs/{run['id']}/step")
    assert refused.status_code == 409  # the server's own step doesn't read for them
    sizes = []
    for _ in range(12):
        step = (await bea.post(f"/api/local-ai/fresh-start/runs/{run['id']}/next")).json()
        run, job = step["run"], step["job"]
        if job is None:
            break
        emails = json.loads(job["request"]["user"])["emails"]
        sizes.append(len(emails))
        # Nothing else reads the run while its job is out.
        assert (await bea.post(f"/api/local-ai/fresh-start/runs/{run['id']}/next")).json()["job"] is None
        text = json.dumps({"answers": [{"email": e["n"], "label": 1, "sure": "high"} for e in emails]})
        assert (await post(bea, job, "not JSON")).status_code == 409
        run = (await post(bea, job, text)).json()["fresh_start"]
    assert run["status"] == "ready" and sum(sizes) == run["total"] and max(sizes) <= 10
    assert run["proposed"] == run["total"] and ai.seen == []
    assert (await bea.get("/api/fresh-start")).json()["demo"]["used"] == 0  # costs nothing, so nothing is counted
    # A run that was started with nobody's computer is not read on it without the person saying so.
    assert (await bea.send("PUT", "/api/ai/choice", {"mode": "none"})).status_code == 200
    other = (await bea.post("/api/fresh-start/runs", {**RUN, "limit": 5})).json()
    await use_local(bea)
    held = (await bea.post(f"/api/local-ai/fresh-start/runs/{other['id']}/next")).json()
    assert held["job"] is None and held["run"]["pause_reason"] == "ai_changed"


async def test_a_job_row_goes_with_the_mailbox_or_soon_after_it_expired(
    make_wb: WbFactory, google: Google, monkeypatch: Any
) -> None:
    monkeypatch.setattr(lifecycle, "PURGE_EVERY", 0.05)
    wb = await make_wb(env={**ENV, "CONNECTED_GMAIL_AI": "all"})
    ann = await sign_up(wb, "ann@example.com", ["inbox", "fresh_start"])
    await connect(ann, google, ROBIN)
    await synced(ann)
    await use_local(ann)
    job = (await ask(ann, 1))[0]["local_job"]
    assert (await ann.send("DELETE", "/api/gmail/connection")).status_code == 200
    assert await rows(wb, "select 1 from local_ai_jobs") == []
    assert (await post(ann, job, answer_for(job))).status_code == 404

    bea = await sign_up(wb, "bea@example.com")
    await use_local(bea)
    await ask(bea, 1)
    async with await system_connect(wb.dsn) as conn:  # the database's clock: with split logins it decides
        await conn.execute("update local_ai_jobs set expires_at = now() - interval '1 minute'")
        await conn.commit()
    for _ in range(100):  # nobody asks for anything: the server's own round clears it
        if not await rows(wb, "select 1 from local_ai_jobs"):
            break
        await asyncio.sleep(0.05)
    assert await rows(wb, "select 1 from local_ai_jobs") == []


async def test_an_answer_nested_too_deeply_is_unusable_not_a_crash(make_wb: WbFactory) -> None:
    wb = await make_wb(env=ENV)
    bea = await sign_up(wb, features=["inbox", "fresh_start"])
    await use_local(bea)
    run = (await bea.post("/api/fresh-start/runs", {**RUN, "limit": 3})).json()
    job = (await bea.post(f"/api/local-ai/fresh-start/runs/{run['id']}/next")).json()["job"]
    deep = '{"x":' + "[" * 100_000 + "}"
    r = await post(bea, job, deep)
    assert r.status_code == 409 and r.json()["error"]["code"] == "result_invalid"
    assert (await post(bea, job, deep)).json()["fresh_start"]["pause_reason"] == "provider_down"


async def test_a_person_has_at_most_twenty_jobs_waiting(make_wb: WbFactory) -> None:
    wb = await make_wb(env=ENV)
    bea = await sign_up(wb, features=["inbox", "fresh_start"])
    await use_local(bea)
    _, action = await ask(bea, 1)
    async with await system_connect(wb.dsn) as conn:
        await conn.execute(
            "insert into local_ai_jobs (user_id, kind, run_id, data, created_at, expires_at) "
            "select user_id, kind, run_id, data, created_at, expires_at from local_ai_jobs, generate_series(1, 19)"
        )
        await conn.commit()
    inbox = await bea.inbox()
    section = inbox["sections"][0]
    other = [t for s in inbox["sections"] for t in s["thread_ids"]][1]
    key = next(s["key"] for s in inbox["sections"] if other in s["thread_ids"])
    r = await bea.post(f"/api/actions/{action['id']}/run", {"thread_ids": [other], "section_key": key})
    assert r.status_code == 429 and "20 requests" in r.json()["error"]["message"]
    assert len(await rows(wb, "select 1 from runs")) == 1  # nothing was started
    run = (await bea.post("/api/fresh-start/runs", {**RUN, "limit": 3})).json()
    assert (await bea.post(f"/api/local-ai/fresh-start/runs/{run['id']}/next")).status_code == 429
    # Asking again about the email whose job is out takes its place, not a new one.
    again = {"thread_ids": section["thread_ids"][:1], "section_key": section["key"]}
    assert (await bea.post(f"/api/actions/{action['id']}/run", again)).status_code == 202


async def test_a_job_on_the_owners_computer_takes_none_of_the_runners_places(make_wb: WbFactory) -> None:
    wb = await make_wb(env={"RUNNER_MAX_CONCURRENT_RUNS": "1"})
    runner = install_recorder(wb)
    await use_local(wb)
    assert (await ask(wb, 1))[0]["local_job"]
    r = await wb.post("/api/classify-all")
    assert r.status_code in (200, 202), r.text
    assert len(runner.jobs) == 1  # started at once, not left queued behind the job


async def test_a_local_model_uses_none_of_the_hosted_ais_money_or_places(make_wb: WbFactory) -> None:
    wb, spy = await hosted_setup(make_wb)
    bea = await sign_up(wb, features=["inbox", "fresh_start"])
    hosted = (await hosted_switch(bea))["version"]
    await use_local(bea)
    view = (await bea.get("/api/ai/hosted")).json()
    assert view["reader"] == "local" and view["on"] is False and view["recipients"] == []
    started, action = await ask(bea, 2)
    assert (await post(bea, started["local_job"], answer_for(started["local_job"]))).status_code == 200
    run = (await bea.post("/api/fresh-start/runs", {**RUN, "limit": 3})).json()
    assert (await bea.post(f"/api/local-ai/fresh-start/runs/{run['id']}/next")).json()["job"]
    for table in ("ai_spend", "ai_spend_holds", "ai_spend_everyone"):
        assert await rows(wb, f"select 1 from {table}") == [], table
    assert spy.asked == [] and not wb.app.state.ai.hosted_places.busy
    # A click that began on the hosted AI doesn't go on to this computer, nor the other way round.
    section = (await bea.inbox())["sections"][0]
    body = {"thread_ids": section["thread_ids"][-1:], "section_key": section["key"], "ai": f"hosted:{hosted}"}
    changed = await bea.post(f"/api/actions/{action['id']}/run", body)
    assert changed.status_code == 422 and "changed" in changed.json()["error"]["message"]
    await hosted_switch(bea)
    changed = await bea.post(f"/api/actions/{action['id']}/run", body | {"ai": "own:Your computer"})
    assert changed.status_code == 422 and spy.asked == []


async def test_classify_is_refused_for_a_local_model_and_stays_on_claude_for_the_owner(make_wb: WbFactory) -> None:
    wb = await make_wb(env=ENV)
    bea = await sign_up(wb)
    await use_local(bea)
    status = (await bea.get("/api/status")).json()["classify"]
    assert status["by"] == "blocked" and "your own computer" in status["reason"]
    await use_local(wb)
    # Even with the switch set for it, which the page doesn't offer: the owner's Classify doesn't change.
    assert (await wb.send("PUT", "/api/ai/classify", {"chosen": True})).status_code == 200
    assert (await wb.get("/api/status")).json()["classify"]["by"] == "default"
