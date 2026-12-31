"""Fresh Start through its routes: a signed-up person with the sample mailbox, the built-in model, a real database."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import date
from typing import Any
from uuid import UUID

import httpx
import psycopg
import pytest

from app.core import clock
from app.fresh_start import store
from app.fresh_start.llm import FakeProvider, LlmDown, LlmOutOfCredit, LlmReply
from app.fresh_start.prompt import Answer
from app.fresh_start.store import Limits
from app.gmail.sample import SampleGmail
from tests.conftest import ORIGIN, PASSWORD, Wb, WbFactory

BODY = {
    "limit": 3000,
    "scope": "inbox",
    "depth": "headers",
    "presets": ["receipts", "newsletters", "promotions", "bills"],
}
Join = Callable[[str], Awaitable[Wb]]


@pytest.fixture
async def join(make_wb: WbFactory) -> Join:
    """``await join("a@example.com")``: a new person on one running app, signed in, with a sample mailbox."""
    first = await make_wb(login=False, env={"SIGNUPS_OPEN": "1"})

    async def sign_up(email: str) -> Wb:
        client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=first.app, raise_app_exceptions=False), base_url=ORIGIN
        )
        body = {"email": email, "password": PASSWORD, "features": ["fresh_start"]}
        r = await client.post("/api/signup", json=body, headers={"Origin": ORIGIN})
        assert r.status_code == 204, r.text
        wb = Wb(app=first.app, client=client, gmail=None, dsn=first.dsn)
        wb.csrf = (await client.get("/api/session")).json()["csrf_token"]
        return wb

    return sign_up


def user_id(wb: Wb, email: str) -> UUID:
    with psycopg.connect(wb.dsn) as conn:
        row = conn.execute("select id from users where email = %s", (email,)).fetchone()
    assert row is not None
    found: UUID = row[0]
    return found


def value(wb: Wb, sql: str) -> Any:
    with psycopg.connect(wb.dsn) as conn:
        row = conn.execute(sql).fetchone()
    return row[0] if row else None


def use_model(wb: Wb, provider: FakeProvider) -> FakeProvider:
    wb.app.state.llm = wb.app.state.sample_llm = provider  # the sample mailbox gets the built-in one
    return provider


async def start(wb: Wb, **changes: Any) -> dict[str, Any]:
    r = await wb.post("/api/fresh-start/runs", BODY | changes)
    assert r.status_code == 201, r.text
    run: dict[str, Any] = r.json()
    return run


async def finish(wb: Wb, run_id: str) -> dict[str, Any]:
    for _ in range(20):
        r = await wb.post(f"/api/fresh-start/runs/{run_id}/step")
        assert r.status_code == 200, r.text
        run: dict[str, Any] = r.json()
        if run["status"] not in ("collecting", "pass1", "pass2"):
            return run
    raise AssertionError("the run never ended")


async def page(wb: Wb, run_id: str, query: str = "") -> dict[str, Any]:
    r = await wb.get(f"/api/fresh-start/runs/{run_id}/proposals{query}")
    assert r.status_code == 200, r.text
    data: dict[str, Any] = r.json()
    return data


def mailbox(wb: Wb, email: str) -> SampleGmail:
    client = wb.app.state.samples.get(user_id(wb, email))
    assert isinstance(client, SampleGmail)
    return client


async def test_suggest_then_approve_adds_labels_only_then(join: Join) -> None:
    wb = await join("a@example.com")
    before = (await wb.get("/api/fresh-start")).json()
    assert before["mailbox"] == "sample" and before["ai_available"] and before["latest_run"] is None
    assert before["unlabelled_count"] > 200
    assert next(p for p in before["presets"] if p["key"] == "bills")["existing_label"] == "Bills"

    run = await finish(wb, (await start(wb, limit=60))["id"])
    assert run["status"] == "ready" and run["total"] == run["processed"] == 60
    first = await page(wb, run["id"])
    assert len(first["items"]) == 60 and run["proposed"] + run["unclear"] == 60
    gmail = mailbox(wb, "a@example.com")
    assert "modify_thread" not in gmail.calls() and "create_label" not in gmail.calls()

    plain = [p for p in first["items"] if not p["suspicious"]]  # flagged ones are approved one at a time
    new = [p for p in plain if p["is_new_label"]][:5]
    own = [p for p in plain if p["label"] == "Bills"][:1]
    assert new and own and not own[0]["is_new_label"]
    items = [{"proposal_id": p["id"]} for p in new + own]
    done = (await wb.post(f"/api/fresh-start/runs/{run['id']}/decide", {"decision": "approve", "items": items})).json()
    assert [r["status"] for r in done["results"]] == ["applied"] * len(items)
    assert sorted(done["created_labels"]) == sorted({p["label"] for p in new})
    names = {x.id: x.name for x in await gmail.list_labels()}
    for p in new + own:
        thread = await gmail.get_thread(p["thread_id"], full=False)
        assert p["label"] in {names[i] for i in thread.label_ids} and "INBOX" in thread.label_ids

    writes = gmail.calls().count("modify_thread")
    again = (await wb.post(f"/api/fresh-start/runs/{run['id']}/decide", {"decision": "approve", "items": items})).json()
    assert {r["status"] for r in again["results"]} == {"applied"} and again["created_labels"] == []
    assert gmail.calls().count("modify_thread") == writes


async def test_demo_limit_stops_at_100_keeps_everything_and_still_reads_bodies(join: Join) -> None:
    wb = await join("a@example.com")
    run = await finish(wb, (await start(wb, depth="bodies"))["id"])
    assert (run["status"], run["pause_reason"]) == ("paused", "demo_limit")
    assert run["pass1_done"] == run["processed"] == 100 and run["total"] > 200
    assert run["pass2_total"] == run["pass2_done"] > 0
    assert (await wb.get("/api/fresh-start")).json()["demo"] == {"limit": 100, "used": 100, "remaining": 0}
    assert value(wb, "select units from fresh_start_daily") == 100 + 4 * run["pass2_done"]
    # Another run doesn't start the count again, and there can be only one unfinished run.
    assert (await wb.post("/api/fresh-start/runs", BODY)).json()["error"]["code"] == "run_active"
    await wb.post(f"/api/fresh-start/runs/{run['id']}/cancel")
    second = await finish(wb, (await start(wb))["id"])
    assert second["pause_reason"] == "demo_limit" and second["processed"] == 0
    assert len((await page(wb, run["id"]))["items"]) == 100


@pytest.mark.parametrize(
    ("error", "reason", "units_kept"),
    [(LlmOutOfCredit(), "out_of_credit", False), (LlmDown(maybe_spent=True), "provider_down", True)],
)
async def test_a_failing_provider_pauses_and_the_run_can_go_on(
    join: Join, error: Any, reason: str, units_kept: bool
) -> None:
    wb = await join("a@example.com")
    model = use_model(wb, FakeProvider())
    model.fail_with = error
    run = await finish(wb, (await start(wb, limit=50))["id"])
    assert (run["status"], run["pause_reason"], run["processed"]) == ("paused", reason, 0)
    assert value(wb, "select emails from fresh_start_usage") == 0
    assert (value(wb, "select units from fresh_start_daily") > 0) is units_kept
    model.fail_with = None
    run = await finish(wb, run["id"])
    assert (run["status"], run["pause_reason"], run["processed"]) == ("ready", None, 50)
    assert value(wb, "select emails from fresh_start_usage") == 50


async def test_cancelling_keeps_the_suggestions_of_pass_1(join: Join) -> None:
    wb = await join("a@example.com")

    class NoBodies(FakeProvider):
        async def complete(self, *, system: str, user: str, **kw: Any) -> LlmReply:
            if '"text"' in user:
                raise LlmDown
            return await super().complete(system=system, user=user, **kw)

    use_model(wb, NoBodies())
    run = await finish(wb, (await start(wb, limit=50, depth="bodies"))["id"])
    assert run["pause_reason"] == "provider_down" and 0 < run["processed"] < 50
    run = (await wb.post(f"/api/fresh-start/runs/{run['id']}/cancel")).json()
    assert run["status"] == "cancelled" and run["processed"] == 50 == len((await page(wb, run["id"]))["items"])
    assert (await wb.post(f"/api/fresh-start/runs/{run['id']}/step")).json() == run


async def test_steps_at_the_same_time_read_each_email_once(join: Join) -> None:
    wb = await join("a@example.com")

    class Slow(FakeProvider):
        seen: list[str] = []

        async def complete(self, *, system: str, user: str, **kw: Any) -> LlmReply:
            await asyncio.sleep(0.05)
            self.seen.append(user)
            return await super().complete(system=system, user=user, **kw)

    model = use_model(wb, Slow())
    run = await start(wb, limit=75)
    await asyncio.gather(*(wb.post(f"/api/fresh-start/runs/{run['id']}/step") for _ in range(5)))
    run = await finish(wb, run["id"])
    assert run["processed"] == run["total"] == 75
    # One request for each batch, so no email was asked about twice (flagged ones get a batch of their own).
    assert model.calls == value(wb, "select count(*) from fresh_start_batches where state = 'done'")
    assert value(wb, "select emails from fresh_start_usage") == 75
    assert value(wb, "select units from fresh_start_daily") == 75


async def test_the_daily_limit_holds_for_everyone_together_at_once(join: Join) -> None:
    people = []
    for name in ("a", "b", "c"):
        wb = await join(f"{name}@example.com")
        run = await start(wb)
        uid = user_id(wb, f"{name}@example.com")
        db = lambda uid=uid, wb=wb: wb.app.state.pool.connection(uid)  # noqa: E731
        lease = await store.take_lease(db, UUID(run["id"]))
        assert lease is not None
        await store.save_listed(db, UUID(run["id"]), lease["lease_token"], [f"t{i}" for i in range(60)])
        listed = await store.next_listed(db, UUID(run["id"]), 60)
        await store.save_headers(db, [store.Header(i, sender=t) for i, t in listed])
        people.append((db, UUID(run["id"]), lease["lease_token"]))
    day = date(2026, 12, 24)
    limits = Limits(demo=30, daily=70)
    got = await asyncio.gather(
        *(store.reserve(db, r, t, 1, size=25, limits=limits, day=day) for db, r, t in people for _ in range(3))
    )
    batches = [b for b in got if isinstance(b, store.Batch)]
    assert sum(len(b.emails) for b in batches) == 70 == value(wb, "select units from fresh_start_daily")
    assert value(wb, "select max(emails) from fresh_start_usage") <= 30
    ids = [e.id for b in batches for e in b.emails]
    assert len(ids) == len(set(ids))


async def test_a_dead_worker_is_counted_once_and_its_late_answer_is_dropped(join: Join) -> None:
    wb = await join("a@example.com")
    run_id = UUID((await start(wb, limit=25))["id"])
    db = lambda: wb.app.state.pool.connection(user_id(wb, "a@example.com"))  # noqa: E731
    model = use_model(wb, FakeProvider())
    model.fail_with = LlmOutOfCredit()
    await finish(wb, str(run_id))  # collected and headers read, nothing judged
    lease = await store.take_lease(db, run_id)
    assert lease is not None
    batch = await store.reserve(
        db, run_id, lease["lease_token"], 1, size=25, limits=Limits(100, 1000), day=clock.now().date()
    )
    assert isinstance(batch, store.Batch) and value(wb, "select emails from fresh_start_usage") == len(batch.emails)
    with psycopg.connect(wb.dsn) as conn:
        conn.execute("update fresh_start_runs set lease_until = now() - interval '1 second'")
    model.fail_with = None
    run = await finish(wb, str(run_id))
    assert run["status"] == "ready" and value(wb, "select emails from fresh_start_usage") == 25
    late = [Answer(None, None)] * len(batch.emails)
    assert not await store.finish_batch(
        db, batch, late, [], flagged=[], read_bodies=False, input_tokens=0, output_tokens=0
    )
    assert (await page(wb, str(run_id)))["groups"]


async def test_nobody_reaches_another_persons_run(join: Join) -> None:
    a, b = await join("a@example.com"), await join("b@example.com")
    run = await finish(a, (await start(a, limit=10))["id"])
    item = (await page(a, run["id"]))["items"][0]
    path = f"/api/fresh-start/runs/{run['id']}"
    decide = {"decision": "approve", "items": [{"proposal_id": item["id"], "label": "Mine"}]}
    answers = [
        await b.get(path),
        await b.get(f"{path}/proposals"),
        await b.post(f"{path}/step"),
        await b.post(f"{path}/cancel"),
        await b.post(f"{path}/decide", decide),
    ]
    assert [r.status_code for r in answers] == [404] * 5
    assert (await b.get("/api/fresh-start")).json()["latest_run"] is None
    # Not through a run of their own either.
    own = await finish(b, (await start(b, limit=5))["id"])
    assert (await b.post(f"/api/fresh-start/runs/{own['id']}/decide", decide)).status_code == 404
    assert (await page(a, run["id"]))["items"][0]["status"] == item["status"]
    async with a.app.state.pool.connection(user_id(a, "b@example.com")) as conn:
        cur = await conn.execute("select count(*) as n from fresh_start_emails where run_id = %s", (run["id"],))
        assert (await cur.fetchone())["n"] == 0
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            await conn.execute("update fresh_start_daily set units = 0")
        await conn.rollback()


async def test_approval_is_truthful_leaves_labelled_mail_alone_and_makes_a_label_once(join: Join) -> None:
    wb = await join("a@example.com")
    run = await finish(wb, (await start(wb, limit=40))["id"])
    path = f"/api/fresh-start/runs/{run['id']}/decide"
    items = (await page(wb, run["id"]))["items"]
    gmail = mailbox(wb, "a@example.com")
    await gmail.modify_thread(items[0]["thread_id"], ["Label_2"], [])
    gmail.fail_next("modify_thread", "unavailable")
    body = {"decision": "approve", "items": [{"proposal_id": p["id"], "label": "Garden"} for p in items[:4]]}
    r1, r2 = await asyncio.gather(wb.post(path, body), wb.post(path, body))
    created = r1.json()["created_labels"] + r2.json()["created_labels"]
    assert created == ["Garden"] and [x.name for x in await gmail.list_labels()].count("Garden") == 1
    garden = next(x.id for x in await gmail.list_labels() if x.name == "Garden")
    now = {p["id"]: p["status"] for p in (await page(wb, run["id"]))["items"]}
    has = [garden in (await gmail.get_thread(p["thread_id"], full=False)).label_ids for p in items[:4]]
    assert [now[p["id"]] == "applied" for p in items[:4]] == has
    assert now[items[0]["id"]] == "failed" and has.count(True) == 2
    # Names the inbox keeps for itself are refused, and rejecting never touches the mailbox.
    bad = [{"proposal_id": items[5]["id"], "label": "?news"}, {"proposal_id": items[6]["id"], "label": "INBOX"}]
    results = (await wb.post(path, {"decision": "approve", "items": bad})).json()["results"]
    assert all(r["error"] and r["status"] in ("proposed", "unclear") for r in results)
    writes = gmail.calls().count("modify_thread")
    reject = {"decision": "reject", "items": [{"proposal_id": items[7]["id"]}]}
    assert (await wb.post(path, reject)).json()["results"][0]["status"] == "rejected"
    assert gmail.calls().count("modify_thread") == writes


async def test_the_sample_mailbox_survives_a_restart_and_is_each_persons_own(join: Join) -> None:
    a, b = await join("a@example.com"), await join("b@example.com")
    gmail = mailbox(a, "a@example.com")
    label = await gmail.create_label("Garden")
    tid = (await gmail.list_unlabelled_thread_ids("inbox", 1))[0]
    await gmail.modify_thread(tid, [label.id], ["INBOX"])
    sent = await gmail.send(b"To: someone@example.com\r\nSubject: Hi\r\n\r\nprivate words", None)
    a.app.state.samples.clear()  # as after a restart
    again = mailbox(a, "a@example.com")
    assert again is not gmail and (await again.get_thread(tid, full=False)).label_ids == {label.id}
    assert (await again.get_message(sent.id)).subject == "Hi"
    other = mailbox(b, "b@example.com")
    assert "Garden" not in {x.name for x in await other.list_labels()} and tid in await other.list_inbox_thread_ids(300)
    assert "private words" not in str(value(a, "select string_agg(state::text, '') from sample_mailboxes"))
    assert "private words" not in str(value(a, "select string_agg(t::text, '') from fresh_start_emails t"))


async def test_the_limit_on_changes_counts_these_routes_too(join: Join, monkeypatch: pytest.MonkeyPatch) -> None:
    wb = await join("a@example.com")
    run = await start(wb, limit=5)
    monkeypatch.setattr("app.core.idempotency.CHANGES_PER_HOUR", 1)
    r = await wb.post(f"/api/fresh-start/runs/{run['id']}/step")
    assert (r.status_code, r.json()["error"]["code"]) == (429, "rate_limited")


async def test_without_an_ai_account_only_sample_mailboxes_get_the_built_in_sorter(make_wb: WbFactory) -> None:
    from tests.api.test_isolation import sign_up

    wb = await make_wb(gmail_mode="real", real_fake_gmail=True, env={"SIGNUPS_OPEN": "1"})
    mine = (await wb.get("/api/fresh-start")).json()
    assert mine["ai_available"] is False and mine["provider"]["name"] == "Off"  # real mail waits for a real model
    bea = await sign_up(wb, features=["fresh_start"])
    hers = (await bea.get("/api/fresh-start")).json()
    assert hers["mailbox"] == "sample" and hers["ai_available"] is True
    assert hers["provider"]["name"] == "Built-in demo"
