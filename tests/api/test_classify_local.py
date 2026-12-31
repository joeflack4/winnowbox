"""Classify on a model on the person's own computer: one job a request, and the answer the browser posts is taken as
forged. All mail is made up, and the test plays the browser and the model."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import httpx

from app.core import clock
from tests.api import test_classify_ai, test_gmail_connection
from tests.api.runhelpers import install_recorder
from tests.api.test_ai_accounts import choose, rows, stand_in
from tests.api.test_classify_ai import own, uncategorized
from tests.api.test_gmail_connection import ENV, ROBIN, Google, connect, synced
from tests.api.test_isolation import sign_up
from tests.api.test_local_ai import use_local
from tests.api.test_no_mail_on_server import whole_database
from tests.api.test_skill_model import real_owner
from tests.api.test_together import mail
from tests.conftest import Wb, WbFactory
from tests.pgfixtures import system_connect

google = test_gmail_connection.google

Say = Callable[[list[dict[str, Any]]], str]


async def classify_all(person: Wb, **body: Any) -> httpx.Response:
    return await test_classify_ai.classify_all(person, asks_local=True, **body)


async def classify(person: Wb, thread_ids: list[str]) -> httpx.Response:
    return await test_classify_ai.classify(person, thread_ids, asks_local=True)


def emails(job: dict[str, Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = json.loads(job["request"]["user"])["emails"]
    return found


def first_label(asked: list[dict[str, Any]]) -> str:
    return json.dumps({"answers": [{"email": e["n"], "label": 1, "sure": "high"} for e in asked]})


async def post(person: Wb, job: dict[str, Any], text: str) -> httpx.Response:
    return await person.post(f"/api/local-ai/jobs/{job['id']}/answer", {"text": text})


async def cancel(person: Wb, job: dict[str, Any], reason: str) -> dict[str, Any]:
    r = await person.post(f"/api/local-ai/jobs/{job['id']}/cancel", {"reason": reason})
    assert r.status_code == 200, r.text
    started: dict[str, Any] = r.json()["started"]
    return started


async def click(person: Wb, say: Say = first_label) -> tuple[list[list[dict[str, Any]]], list[str], list[str]]:
    """Classify all as the browser repeats it: what each job held, what was dealt with, what was held back."""
    asked: list[list[dict[str, Any]]] = []
    done: list[str] = []
    held: list[str] = []
    for _ in range(300):
        r = await classify_all(person, skip_thread_ids=done)
        assert r.status_code == 202, r.text
        data = r.json()
        again: set[str] = set()
        if job := data.get("local_job"):
            asked.append(emails(job))
            answered = await post(person, job, say(emails(job)))
            assert answered.status_code == 200, answered.text
            after = answered.json()["started"]
            again = set(after["retry_thread_ids"])
        held += data["held_thread_ids"]
        done += [t for run in data["runs"] for t in run["thread_ids"] if t not in again]
        done += [x["thread_id"] for x in data["archived"]] + data["held_thread_ids"]
        if not data["remaining"] and not again:
            break
    return asked, done, held


async def test_a_forged_answer_can_only_suggest_on_the_jobs_own_emails(make_wb: WbFactory) -> None:
    wb = await make_wb(env={**ENV, "GMAIL_CONNECT": "0"})
    ai = stand_in(wb)
    bea, cal = await sign_up(wb, "bea@example.com", ["inbox"]), await sign_up(wb, "cal@example.com", ["inbox"])
    await use_local(bea)
    await use_local(cal)
    status = (await bea.get("/api/status")).json()["classify"]
    assert (status["by"], status["name"], status["ai"]) == ("ai", "Your computer", "own:Your computer")
    before = await uncategorized(bea)
    r = await classify_all(bea)
    assert r.status_code == 202 and r.headers["cache-control"] == "no-store", r.text
    data = r.json()
    job, [run] = data["local_job"], data["runs"]
    assert (data["ai"], run["status"], len(emails(job))) == ("own:Your computer", "applying", 5)
    assert data["remaining"] == len(before) - 5 and await uncategorized(bea) == before
    stored = await whole_database(wb.dsn)
    assert emails(job)[0]["text"][:60] not in stored
    assert emails(job)[0]["subject"] not in str(await rows(wb, "select data from local_ai_jobs"))
    assert await rows(wb, "select 1 from runs where thread_subjects <> '{}'") == []

    assert (await post(cal, job, first_label(emails(job)))).status_code == 404
    # A label number that isn't, a new name where none are allowed, an email of nobody's, one answered twice.
    forged = [
        {"email": 1, "label": 1, "sure": "high", "thread_id": before[-1]},
        {"email": 2, "label": 999, "sure": "high"},
        {"email": 3, "label": 0, "sure": "high", "new": "IMPORTANT"},
        {"email": 4, "label": 1, "sure": "high"},
        {"email": 4, "label": 2, "sure": "high"},
        {"email": 40, "label": 1, "sure": "high"},
    ]
    after = (await post(bea, job, json.dumps({"answers": forged}))).json()["started"]
    assert after["runs"][0]["outcome"] == {"applied": 1, "failed": 0, "skipped": 4}
    assert len(after["unsorted_thread_ids"]) == 4 and after["ai"] == "own:Your computer"
    [labelled] = set(run["thread_ids"]) - set(after["unsorted_thread_ids"])
    assert set(before) - set(await uncategorized(bea)) == {labelled}
    assert (await post(bea, job, first_label(emails(job)))).status_code == 404  # used once
    assert ai.seen == []  # the server asked nobody
    assert await rows(wb, "select 1 from local_ai_jobs") == []


async def test_what_the_model_cannot_do_is_retried_alone_and_a_changed_email_or_choice_is_left(
    make_wb: WbFactory,
) -> None:
    wb = await make_wb(env={**ENV, "GMAIL_CONNECT": "0"})
    bea = await sign_up(wb, features=["inbox"])
    await use_local(bea)
    first = (await classify_all(bea)).json()
    ids = first["runs"][0]["thread_ids"]
    after = await cancel(bea, first["local_job"], "unusable")  # too long, or nothing readable
    assert after["runs"][0]["error"]["code"] == "result_invalid" and after["retry_thread_ids"] == ids
    # Mail not yet tried goes before them, and then each goes by itself.
    asked, done, _ = await click(bea)
    sizes = [len(call) for call in asked]
    assert sizes[-5:] == [1, 1, 1, 1, 1] and set(done) >= set(ids)

    cal = await sign_up(wb, "cal@example.com", ["inbox"])
    await use_local(cal)
    data = (await classify_all(cal)).json()
    job, ids = data["local_job"], data["runs"][0]["thread_ids"]
    assert (await cal.post("/api/threads/archive", {"thread_ids": ids[:1]})).status_code == 200
    after = (await post(cal, job, first_label(emails(job)))).json()["started"]
    assert after["runs"][0]["outcome"] == {"applied": 4, "failed": 0, "skipped": 1}

    data = (await classify_all(cal)).json()
    job = data["local_job"]
    left = await uncategorized(cal)
    assert (await choose(cal, None)).status_code == 200  # somebody else (or nobody) answers now
    r = await post(cal, job, first_label(emails(job)))
    assert (r.status_code, r.json()["error"]["code"]) == (409, "ai_unavailable")
    assert await uncategorized(cal) == left and await rows(wb, "select 1 from runs where status = 'applying'") == []


async def test_a_job_left_behind_is_replaced_and_an_expired_one_changes_nothing(
    make_wb: WbFactory, monkeypatch: Any
) -> None:
    wb = await make_wb(env={**ENV, "GMAIL_CONNECT": "0"})
    bea = await sign_up(wb, features=["inbox"])
    await use_local(bea)
    ids = await uncategorized(bea)
    old = (await classify(bea, ids[:2])).json()["local_job"]
    new = (await classify(bea, ids[:2])).json()["local_job"]  # the page was reloaded
    assert new and (await post(bea, old, first_label(emails(old)))).status_code == 404
    real = clock.now
    monkeypatch.setattr(clock, "now", lambda: real() + timedelta(minutes=6))
    assert (await post(bea, new, first_label(emails(new)))).status_code == 404
    assert await uncategorized(bea) == ids


async def test_email_that_gives_orders_goes_apart_by_sender_and_only_so_often(make_wb: WbFactory) -> None:
    wb, deployed = await real_owner(make_wb, WINNOWBOX_GMAIL_CONNECT=ENV["WINNOWBOX_GMAIL_CONNECT"])
    flood = await mail(wb, [f"Spam <spam{n}@b.example>" for n in range(7)], "f")
    claude = install_recorder(wb, name="routine", state="connected")
    await use_local(wb)
    # The owner's Classify stays with Claude until they say otherwise, for this choice only.
    assert (await wb.get("/api/status")).json()["classify"]["by"] == "default"
    assert (await wb.send("PUT", "/api/ai/classify", {"chosen": True})).json()["classify_with_chosen"] is True
    asked, done, held = await click(wb)
    apart = [call for call in asked if any(e["subject"].startswith("S f") for e in call)]
    assert len(apart) == 5 and all(len(call) == 1 for call in apart)  # one sender a job, and five jobs at most
    assert set(held) and set(flood) <= set(done) | set(held) and claude.jobs == [] and deployed.asked == []
    # Those runs take none of the Claude runner's places.
    await own(wb, wb)
    assert (await wb.get("/api/ai")).json()["classify_with_chosen"] is False


async def test_connected_mail_on_a_local_model_keeps_the_owners_gate(make_wb: WbFactory, google: Google) -> None:
    wb = await make_wb(env={**ENV, "CONNECTED_GMAIL_AI": "clicks"})
    ann = await sign_up(wb, "ann@example.com")
    await connect(ann, google, ROBIN)
    await synced(ann)
    assert (await ann.post("/api/labels", {"name": "Work"})).status_code in (200, 201)
    await use_local(ann)
    ids = await uncategorized(ann)
    every = await classify_all(ann)
    assert every.status_code == 422 and "tick the emails" in every.json()["error"]["message"]
    one = (await classify(ann, ids[:1])).json()
    after = (await post(ann, one["local_job"], first_label(emails(one["local_job"])))).json()["started"]
    assert after["runs"][0]["status"] == "completed"
    assert ids[0] not in await uncategorized(ann)
    # The owner of this Winnowbox turns AI off for connected mail while a job is out: its answer is refused.
    job = (await classify(ann, (await uncategorized(ann))[:1] or ids[:1])).json().get("local_job")
    if job:
        object.__setattr__(wb.app.state.config, "connected_gmail_ai", "off")
        r = await post(ann, job, first_label(emails(job)))
        assert r.status_code == 409 and await rows(wb, "select 1 from runs where status = 'applying'") == []


async def test_a_job_nobody_has_lets_its_emails_go_soon_and_an_old_page_starts_none(
    make_wb: WbFactory, monkeypatch: Any
) -> None:
    wb = await make_wb(env={**ENV, "GMAIL_CONNECT": "0"})
    bea = await sign_up(wb, features=["inbox"])
    await use_local(bea)
    old = await test_classify_ai.classify_all(bea)  # a page from before the deploy says nothing about jobs
    assert old.status_code == 422 and "Reload" in old.json()["error"]["message"]
    assert await rows(wb, "select 1 from runs") == []

    lost = (await classify_all(bea)).json()["runs"][0]  # the response never arrives: no beat for its job
    real = clock.now
    monkeypatch.setattr(clock, "now", lambda: real() + timedelta(minutes=3))
    again = (await classify_all(bea)).json()
    assert again["runs"][0]["thread_ids"] == lost["thread_ids"]  # not skipped: asked about again at once
    first, *_ = await rows(wb, "select status from runs order by created_at")
    assert first["status"] == "failed"

    job = again["local_job"]
    assert (await bea.post(f"/api/local-ai/jobs/{job['id']}/alive")).status_code == 204
    monkeypatch.setattr(clock, "now", lambda: real() + timedelta(minutes=7))  # heard from: five minutes, as before
    assert (await post(bea, job, first_label(emails(job)))).status_code == 200


async def test_a_job_past_its_time_lets_go_of_its_emails_with_the_next_request(make_wb: WbFactory) -> None:
    wb = await make_wb(env={**ENV, "GMAIL_CONNECT": "0"})
    bea = await sign_up(wb, features=["inbox"])
    await use_local(bea)
    ids = await uncategorized(bea)
    held = (await classify_all(bea)).json()["runs"][0]
    async with await system_connect(wb.dsn) as conn:  # its run was heard from just now: only the job is past
        await conn.execute("update local_ai_jobs set expires_at = now() - interval '1 second'")
        await conn.commit()
    other = next(t for t in ids if t not in held["thread_ids"])
    assert (await classify(bea, [other])).status_code == 202
    [status] = [r["status"] for r in await rows(wb, "select id, status from runs") if r["id"] == held["id"]]
    assert status == "failed"
