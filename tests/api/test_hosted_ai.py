"""Winnowbox's hosted AI: nobody's mail reaches it without the switch, its two limits hold, and the money adds up."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest

from app import skill_library
from app.ai import hosted as hosting
from app.ai import who
from app.ai.base import LlmBusy, LlmDailyLimit, LlmDown, LlmError, LlmNotConfigured, LlmReply
from app.api import ai as ai_routes
from app.api import hosted as hosted_routes
from app.api import runflow, skill_runs
from app.api.classify_ai import classify_request
from app.api.testhooks import _HostedStandIn
from app.core import alerts, clock
from app.core.config import DEFAULT_LLM_MODEL
from app.core.db import OWNER_ID
from app.core.lifecycle import purge_expired
from app.domain.models import ActionDef, Category, ClassificationRules, Visibility
from app.fresh_start.labels import RunLabel
from app.fresh_start.prompt import EmailInput, build_prompt
from app.gmail.base import GmailMessage, GmailThread
from app.runner.base import JobThread
from app.runner.jobspec import build_job_spec, library_text
from app.runner.model import model_request
from tests.api.test_isolation import sign_up
from tests.api.test_skill_library import add, start
from tests.conftest import ORIGIN, Wb, WbFactory, patch
from tests.pgfixtures import system_connect

PRICE = hosting.PRICES[DEFAULT_LLM_MODEL]
ASK: dict[str, Any] = {"system": "s", "user": "u" * 1000, "schema": {}, "max_tokens": 4000}
MOST = hosting.cost(PRICE, hosting.most_tokens_in("s", "u" * 1000, {}), 4000)
NOON = datetime(2026, 12, 31, 12, tzinfo=UTC)
FRESH = {"limit": 30, "scope": "inbox", "depth": "headers", "presets": ["work"]}
LUNCH = "t08"


class Spy(_HostedStandIn):
    """The deployment's model, keeping what it was sent."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.fail: BaseException | None = None
        self.wait: asyncio.Event | None = None

    async def complete(self, *, system: str, user: str, schema: dict[str, Any], **kw: Any) -> LlmReply:
        self.asked.append(user)
        if self.wait is not None:
            await self.wait.wait()
        if self.fail is not None:
            raise self.fail
        if not schema:
            return LlmReply("{}", 100, 10)
        return await super().complete(system=system, user=user, schema=schema, **kw)


async def setup(make_wb: WbFactory, **env: str) -> tuple[Wb, Spy]:
    """The owner and people who can sign up, with a deployment model that could be offered."""
    wb = await make_wb(env={"SIGNUPS_OPEN": "1", "SKILLS_AI": "1", **env})
    spy = wb.app.state.hosted_llm = Spy()
    return wb, spy


async def person(wb: Wb, email: str = "bea@example.com") -> Wb:
    return await sign_up(wb, email, ["inbox", "fresh_start"])


async def switch(wb: Wb, on: bool = True) -> dict[str, Any]:
    version = (await wb.get("/api/ai/hosted")).json()["version"]
    r = await wb.send("PUT", "/api/ai/hosted", {"on": on, "version": version})
    assert r.status_code == 200, r.text
    view: dict[str, Any] = r.json()
    return view


async def sql(wb: Wb, statement: str, *args: Any) -> list[Any]:
    async with await system_connect(wb.dsn) as conn:
        cur = await conn.execute(statement, args or None)
        rows = await cur.fetchall() if cur.description else []
        return [next(iter(r.values())) if isinstance(r, dict) else r[0] for r in rows]


async def user_id(wb: Wb, email: str = "bea@example.com") -> UUID:
    found: UUID = (await sql(wb, "select id from users where email = %s", email))[0]
    return found


async def spent(wb: Wb, who_id: UUID) -> int:
    return int(sum(await sql(wb, "select micro_usd from ai_spend where user_id = %s", who_id)))


async def everyone(wb: Wb) -> int:
    return int(sum(await sql(wb, "select micro_usd from ai_spend_everyone")))


async def holds(wb: Wb) -> int:
    return int((await sql(wb, "select count(*) from ai_spend_holds"))[0])


def provider(wb: Wb, who_id: UUID, spy: Spy) -> hosting.HostedProvider:
    config = wb.app.state.config
    version = None if who_id == OWNER_ID else hosting.terms_version(spy.model)
    return hosting.HostedProvider(
        spy, price=PRICE, db=wb.app.state.pool, user_id=who_id, config=config, version=version
    )


async def inbox_ids(wb: Wb) -> list[str]:
    """Some emails of this person's inbox that give no orders to a model."""
    found = [t for x in (await wb.inbox())["sections"] for t in x["thread_ids"]]
    return [LUNCH, "t09"] if LUNCH in found else found[:2]


async def every_path(wb: Wb, action: dict[str, Any]) -> None:
    """Everything a person can do that could reach a model."""
    assert (await wb.get("/api/fresh-start")).status_code == 200
    run = await wb.post("/api/fresh-start/runs", FRESH)
    assert run.status_code == 201, run.text
    for _ in range(3):
        assert (await wb.post(f"/api/fresh-start/runs/{run.json()['id']}/step")).status_code == 200
    await wb.post(f"/api/fresh-start/runs/{run.json()['id']}/cancel")
    assert (await start(wb, action, (await inbox_ids(wb))[:1])).status_code == 202
    assert (await wb.get("/api/skill-library")).status_code == 200


async def test_mail_reaches_the_hosted_model_only_with_the_switch_and_the_current_agreement(
    make_wb: WbFactory,
) -> None:
    wb, spy = await setup(make_wb)
    bea = await person(wb)
    action = await add(bea, "what-needs-me")
    await every_path(bea, action)  # never switched on
    await every_path(wb, await add(wb, "what-needs-me"))  # nor is the owner moved to it
    assert spy.asked == [] and await everyone(wb) == 0

    bea_id = await user_id(wb)
    await sql(wb, "insert into ai_choice (user_id, mode, updated_at) values (%s, 'hosted', now())", bea_id)
    view = (await bea.get("/api/ai/hosted")).json()
    assert view["on"] and view["needs_agreement"] and view["reader"] == "nobody"
    await every_path(bea, action)  # chosen, never agreed
    await sql(wb, "insert into ai_agreements (user_id, version, agreed_at) values (%s, 'old', now())", bea_id)
    await every_path(bea, action)  # agreed to an earlier text
    r = await bea.send("PUT", "/api/ai/hosted", {"on": True, "version": "old"})
    assert r.status_code == 409 and spy.asked == []

    view = await switch(bea)
    assert view["reader"] == "hosted" and view["recipients"] == ["Hugging Face", "DeepInfra"]
    assert view["agreed_at"] and not view["needs_agreement"]
    await every_path(bea, action)
    assert len(spy.asked) >= 2 and await spent(wb, bea_id) > 0 == await holds(wb)
    used = (await bea.get("/api/ai/hosted")).json()["used_micro_usd"]
    assert used == await spent(wb, bea_id) == await everyone(wb)

    run = (await bea.post("/api/fresh-start/runs", FRESH)).json()
    held = provider(wb, bea_id, spy)  # made while it was still on, as for a step under way
    asked = len(spy.asked)
    assert (await switch(bea, on=False))["reader"] == "built_in"
    stepped = (await bea.post(f"/api/fresh-start/runs/{run['id']}/step")).json()
    assert stepped["pause_reason"] == "ai_changed"  # it doesn't go on with whoever answers now
    await bea.post(f"/api/fresh-start/runs/{run['id']}/cancel")
    with pytest.raises(LlmNotConfigured):
        await held.complete(**ASK, seconds=5)
    await every_path(bea, action)
    assert len(spy.asked) == asked


async def test_a_connected_mailbox_stays_behind_the_owners_gate_and_no_key_means_not_available(
    make_wb: WbFactory,
) -> None:
    wb, spy = await setup(make_wb)
    bea = await person(wb)
    await switch(bea)
    patch(who, "mailbox_of", lambda request: None if request.state.user.is_owner else object())
    run = (await bea.post("/api/fresh-start/runs", FRESH)).json()
    for _ in range(3):
        await bea.post(f"/api/fresh-start/runs/{run['id']}/step")
    assert spy.asked == []

    wb.app.state.hosted_llm = None  # this deployment: no token, and the built-in sorter has no price
    view = (await bea.get("/api/ai/hosted")).json()
    assert not view["available"] and view["unavailable_reason"]
    r = await bea.send("PUT", "/api/ai/hosted", {"on": True, "version": view["version"]})
    assert r.status_code == 409


async def test_requests_at_the_same_moment_cannot_pass_either_limit(make_wb: WbFactory) -> None:
    room = f"{2 * MOST / 1_000_000:.6f}"  # each person: two requests at the most; everyone: three
    wb, spy = await setup(make_wb, HOSTED_AI_DAILY_USD=room, HOSTED_AI_DAILY_USD_ALL=f"{3 * MOST / 1e6:.6f}")
    bea, cal = await person(wb), await person(wb, "cal@example.com")
    ids = []
    for p, email in ((bea, "bea@example.com"), (cal, "cal@example.com")):
        await switch(p)
        ids.append(await user_id(wb, email))
    spy.wait = asyncio.Event()
    asks = [asyncio.create_task(provider(wb, i, spy).complete(**ASK, seconds=30)) for i in ids for _ in range(6)]
    async with asyncio.timeout(20):
        while sum(t.done() for t in asks) < 9:  # noqa: ASYNC110
            await asyncio.sleep(0.05)
    assert len(spy.asked) == 3 and await everyone(wb) == 3 * MOST
    assert all([await spent(wb, i) <= 2 * MOST for i in ids])
    spy.wait.set()
    results = await asyncio.gather(*asks, return_exceptions=True)
    assert sum(isinstance(r, LlmDailyLimit) for r in results) == 9
    # Settled to what was reported: 100 tokens in and 10 out.
    assert await everyone(wb) == 3 * hosting.cost(PRICE, 100, 10) and await holds(wb) == 0


async def test_two_clicks_past_the_limit_record_one_run_and_say_why(make_wb: WbFactory) -> None:
    wb, spy = await setup(make_wb, HOSTED_AI_DAILY_USD_ALL="0.001")  # one action's reservation, not two
    bea, cal = await person(wb), await person(wb, "cal@example.com")
    clicks = []
    spy.wait = asyncio.Event()
    for p in (bea, cal):
        await switch(p)
        action = await add(p, "draft-reply")
        clicks.append(asyncio.create_task(start(p, action, (await inbox_ids(p))[:1])))
    async with asyncio.timeout(20):
        while not any(c.done() for c in clicks):  # noqa: ASYNC110
            await asyncio.sleep(0.05)
    spy.wait.set()
    answers = await asyncio.gather(*clicks)
    assert sorted(r.status_code for r in answers) == [202, 429] and len(spy.asked) == 1
    refused = next(r for r in answers if r.status_code == 429).json()["error"]["message"]
    assert "Use your own AI" in refused and "tomorrow" in refused
    assert len((await bea.get("/api/runs")).json()) + len((await cal.get("/api/runs")).json()) == 1
    # Fresh Start pauses with the same limit, and asks nothing.
    await sql(wb, "update ai_spend_everyone set micro_usd = 1000")  # the rest of the day, used
    run = (await bea.post("/api/fresh-start/runs", FRESH)).json()
    stepped = (await bea.post(f"/api/fresh-start/runs/{run['id']}/step")).json()
    assert (stepped["status"], stepped["pause_reason"]) == ("paused", "daily_limit")
    assert stepped["processed"] == 0 and len(spy.asked) == 1


async def test_one_click_of_several_calls_pays_for_each_and_stops_at_the_first_refusal(make_wb: WbFactory) -> None:
    wb, spy = await setup(make_wb)
    bea = await person(wb)
    await switch(bea)
    bea_id = await user_id(wb)
    action = await add(bea, "draft-reply")  # one call for each email
    ids = await inbox_ids(bea)
    section = (await bea.inbox())["sections"]
    key = next(x["key"] for x in section if ids[0] in x["thread_ids"])
    body = {"thread_ids": ids, "section_key": key}

    async def click(**extra: str) -> Any:
        return await bea.post(f"/api/actions/{action['id']}/run", body | extra)

    first = (await click()).json()
    assert first["remaining"] == 1 and first["ai"].startswith("hosted:") and len(spy.asked) == 1
    used = await spent(wb, bea_id)
    assert used == await everyone(wb) > 0 and await holds(wb) == 0
    await switch(bea, on=False)  # the agreement is withdrawn before the repeat
    r = await click(ai=first["ai"])
    assert r.status_code == 422 and "Who answers has changed" in r.json()["error"]["message"]
    await switch(bea)
    await sql(wb, "update ai_spend set micro_usd = 10000000")  # the day is used up before the repeat
    r = await click(ai=first["ai"])
    assert r.status_code == 429 and len(spy.asked) == 1 and len((await bea.get("/api/runs")).json()) == 1


async def test_refunds_lost_answers_crashes_and_midnight(make_wb: WbFactory) -> None:
    wb, spy = await setup(make_wb)
    bea = await person(wb)
    await switch(bea)
    bea_id = await user_id(wb)
    clock.set_now(NOON)

    async def ask(fail: BaseException | None) -> int:
        before = await spent(wb, bea_id)
        spy.fail = fail
        if fail is None:
            await provider(wb, bea_id, spy).complete(**ASK, seconds=5)
        else:
            with pytest.raises(type(fail)):
                await provider(wb, bea_id, spy).complete(**ASK, seconds=5)
        assert await holds(wb) == 0 and await everyone(wb) == await spent(wb, bea_id)
        return await spent(wb, bea_id) - before

    assert await ask(None) == hosting.cost(PRICE, 100, 10)
    assert await ask(LlmBusy()) == await ask(LlmDown()) == 0  # nothing was sent or charged
    assert await ask(LlmDown(maybe_spent=True)) == MOST  # a timeout: nobody knows
    assert await ask(asyncio.CancelledError()) == MOST

    # The instance dies: the reservation is never settled. It stays counted, and stops taking a place.
    before = await spent(wb, bea_id)
    async with wb.app.state.pool.connection(bea_id) as conn:
        dead = provider(wb, bea_id, spy)
        for _ in range(hosting.AT_ONCE):
            assert await dead.reserve(conn, **ASK) is None
        assert await dead.reserve(conn, **ASK) == "busy"
    clock.set_now(NOON + timedelta(minutes=6))
    assert await ask(LlmBusy()) == 0 and await spent(wb, bea_id) == before + hosting.AT_ONCE * MOST

    # Reserved before midnight, settled after: the day it was reserved on is corrected.
    clock.set_now(datetime(2026, 12, 31, 23, 59, 59, tzinfo=UTC))
    today = await spent(wb, bea_id)
    spy.fail, spy.wait = None, asyncio.Event()
    late = asyncio.create_task(provider(wb, bea_id, spy).complete(**ASK, seconds=30))
    async with asyncio.timeout(10):
        while await holds(wb) == 0:  # noqa: ASYNC110
            await asyncio.sleep(0.05)
    clock.set_now(datetime(2027, 1, 1, 0, 0, 1, tzinfo=UTC))
    view = (await bea.get("/api/ai/hosted")).json()
    assert view["used_micro_usd"] == 0 and view["resets_at"].startswith("2027-01-02T00:00:00")
    spy.wait.set()
    await late
    by_day = await sql(wb, "select micro_usd from ai_spend where user_id = %s order by day", bea_id)
    assert by_day == [today + hosting.cost(PRICE, 100, 10)]


async def test_the_owner_has_no_limit_and_is_counted_apart(make_wb: WbFactory) -> None:
    wb, spy = await setup(make_wb, HOSTED_AI_DAILY_USD="0", HOSTED_AI_DAILY_USD_ALL="0")
    wb.app.state.llm = spy  # the owner's own deployment, as before (mode none)
    action = await add(wb, "what-needs-me")
    for _ in range(12):  # past the old 10 runs a day
        assert (await start(wb, action, [LUNCH])).json()["answers"]
    assert len(spy.asked) == 12 and await spent(wb, OWNER_ID) > 0 and await everyone(wb) == 0
    view = await switch(wb)  # and when the owner chooses the hosted AI
    assert view["unlimited"] and not view["everyone_used_up"]
    assert (await start(wb, action, [LUNCH])).json()["answers"] and await everyone(wb) == 0
    overview = (await wb.get("/api/fresh-start")).json()
    assert overview["limited"] is False


async def test_nobody_sees_or_changes_anothers_tally_or_agreement(make_wb: WbFactory) -> None:
    wb, spy = await setup(make_wb)
    bea, cal = await person(wb), await person(wb, "cal@example.com")
    await switch(bea)
    bea_id, cal_id = await user_id(wb), await user_id(wb, "cal@example.com")
    async with wb.app.state.pool.connection(bea_id) as conn:
        assert await provider(wb, bea_id, spy).reserve(conn, **ASK) is None
    hold = (await sql(wb, "select id from ai_spend_holds"))[0]
    assert (await cal.get("/api/ai/hosted")).json()["used_micro_usd"] == 0
    assert (await cal.get("/api/ai/hosted")).json()["agreed_at"] is None
    async with wb.app.state.pool.connection(cal_id) as conn:
        for table in ("ai_spend", "ai_spend_holds", "ai_agreements"):
            assert await (await conn.execute(f"select * from {table}")).fetchall() == []
        row = await (await conn.execute("select hosted_settle(%s, 0) as total", (hold,))).fetchone()
        assert row is not None and row["total"] is None
    for statement in (
        "update ai_spend set micro_usd = 0",
        "delete from ai_spend_holds",
        "insert into ai_spend (day) values (current_date)",
        "select * from ai_spend_everyone",
    ):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            async with wb.app.state.pool.connection(bea_id) as conn:
                await conn.execute(statement)
    assert await spent(wb, bea_id) == MOST and await holds(wb) == 1

    exported = (await bea.get("/api/account/export")).json()["tables"]
    assert exported["ai_spend"][0]["micro_usd"] == MOST and exported["ai_agreements"][0]["version"]
    r = await bea.post("/api/account/delete", {"password": "bea's own password"})
    assert r.status_code == 204, r.text
    for table in ("ai_spend", "ai_spend_holds", "ai_agreements"):
        assert await sql(wb, f"select * from {table}") == []
    assert await everyone(wb) == MOST  # it names nobody, so deleting an account doesn't make room


async def test_the_owner_is_told_at_half_and_at_all_of_everyones_limit_once_a_day(
    make_wb: WbFactory, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.ERROR, "winnowbox.errors.report")
    half = hosting.cost(PRICE, 100, 10)
    wb, spy = await setup(make_wb, HOSTED_AI_DAILY_USD_ALL=f"{(MOST + 3 * half) / 1e6:.6f}")
    bea = await person(wb)
    await switch(bea)
    bea_id = await user_id(wb)

    def told() -> list[str]:
        return [json.loads(r.message)["message"] for r in caplog.records if "hosted AI" in r.message]

    async def ask(fail: LlmError | None = None) -> None:
        spy.fail = fail
        await provider(wb, bea_id, spy).complete(**ASK, seconds=5)

    await ask()
    assert told() == []
    with pytest.raises(LlmDown):
        await ask(LlmDown(maybe_spent=True))  # now past half
    assert len(told()) == 1 and "half of" in told()[0]
    for _ in range(2):
        with pytest.raises(LlmDailyLimit):
            await ask()  # no longer fits
    assert len(told()) == 2 and "all of" in told()[1] and "bea" not in "".join(told())
    assert (await bea.get("/api/ai/hosted")).json()["daily_limit_micro_usd"] == 10_000_000


def _mail_from(sender: str, words: str, n: int) -> GmailMessage:
    return GmailMessage(
        id=f"m{n}", thread_id="t", label_ids=(), from_=sender, to=("me@example.com",), cc=(), reply_to=None,
        subject="S", date=NOON, rfc_message_id=f"<{n}@example.com>", references="", plain=words,
    )  # fmt: skip


def test_the_text_to_agree_to_names_all_that_is_sent() -> None:
    """Holds ``statement`` to what a skill is really handed, listing by listing, and to Fresh Start's request."""
    text = hosting.statement("DeepInfra")
    older = _mail_from("Old Writer <old@example.com>", "older words", 1)
    newest = _mail_from("New Writer <new@example.com>", "newest words", 2)
    thread = GmailThread(id="t", history_id="1", messages=(older, newest))
    said = {"From: ": "who sent it", "Date: ": "when it was sent"}
    for skill in skill_library.LIBRARY.values():
        sent, _ = library_text(skill, thread, 1)
        name = f'"{skill.button}"'
        heads = {line.split(": ")[0] + ": " for line in sent.splitlines() if re.match(r"[A-Z][a-z]+: ", line)}
        assert heads <= set(said), f"{skill.slug} sends a kind of line the text doesn't name: {heads}"
        sentences = [x for x in text.split(". ") if name in x]
        for head in heads:
            assert any(said[head] in x for x in sentences), (skill.slug, head)
        if "older words" in sent:
            assert any("whole conversation" in x and "other people wrote" in x for x in sentences), skill.slug
        action = ActionDef(
            id=uuid4(), key=None, label="A", icon="star", kind="skill", handler=None, skill=skill.action_skill,
            extra_prompt="be brief", input_mode="full_thread", visibility=Visibility(), locked=False, draft=False,
            forced=False, position=1,
        )  # fmt: skip
        job = build_job_spec(
            run_id="r", nonce="", kind="skill", action=action, args=None,
            threads=[JobThread(id="t", subject="S", last_message_from_owner=False, text=sent)], rules=None,
            delivery="callback", public_base_url=ORIGIN,
        )  # fmt: skip
        system, user, _ = model_request(job)
        assert "be brief" in system and "extra text" in text
        emails = json.loads(user)["emails"]
        assert set(json.loads(user)) == {"emails"} and set(emails[0]) == {"email", "subject", "text"}

    rules = ClassificationRules(
        version=1, skill_synced_version=0, general="be tidy", archive_done=True, allow_new_labels=True,
        categories=(Category("Work", "my job", ("desk",), ("the report",)),),
    )  # fmt: skip
    start = SimpleNamespace(names=["Work"], rules=rules)
    system, user, _ = classify_request(start, [EmailInput("a@b.c", "S", "body")], new_labels=True)  # type: ignore[arg-type]
    sent = system + user
    for part, words in (
        ("be tidy", "general instructions"), ("my job", "description"), ("desk", "keywords"),
        ("the report", "examples"), ("Work", "names of your labels"), ("a@b.c", "sender"), ("body", "newest message"),
    ):  # fmt: skip
        classify = text[text.index("Classify and Classify all") : text.index("Fresh Start sends")]
        assert part in sent and words in classify, part

    _, user = build_prompt([RunLabel("Work", "my job")], [EmailInput("a@b.c", "S", "body", no=(1,), picked=1)])
    data = json.loads(user)
    assert set(data) == {"labels", "emails"}
    named = {
        "name": "names of your labels", "about": "what you wrote about them", "from": "sender", "subject": "subject",
        "text": "start of its text", "no": "turned down", "picked": "picked",
    }  # fmt: skip
    for key in {*data["labels"][0], *data["emails"][0]} - {"n"}:
        assert key in named and named[key] in text, key
    assert hosting.terms_version(DEFAULT_LLM_MODEL) != hosting.terms_version(DEFAULT_LLM_MODEL, connected=True)


async def test_slow_hosted_clicks_take_one_place_each_and_leave_the_owners(make_wb: WbFactory) -> None:
    wb, spy = await setup(make_wb)
    wb.app.state.llm = spy
    bea, cal = await person(wb), await person(wb, "cal@example.com")
    for p in (bea, cal):
        await switch(p)
    actions = [await add(p, "draft-reply") for p in (bea, cal)]
    mine = await add(wb, "what-needs-me")
    ids = await inbox_ids(bea)
    spy.wait = asyncio.Event()
    slow = [asyncio.create_task(start(bea, actions[0], ids[:1]))]
    async with asyncio.timeout(20):
        while len(spy.asked) < 1:  # noqa: ASYNC110
            await asyncio.sleep(0.05)
    again = await start(bea, actions[0], ids[1:2])  # her own second click waits for the first
    assert again.status_code == 429 and "still answering" in again.json()["error"]["message"]
    slow.append(asyncio.create_task(start(cal, actions[1], (await inbox_ids(cal))[:1])))
    slow.append(asyncio.create_task(start(wb, mine, [LUNCH])))  # the owner isn't held up
    async with asyncio.timeout(20):
        while len(spy.asked) < 3:  # noqa: ASYNC110
            await asyncio.sleep(0.05)
    spy.wait.set()
    assert [r.status_code for r in await asyncio.gather(*slow)] == [202, 202, 202]


async def test_the_model_for_the_owner_is_not_offered_to_others_without_the_setting(make_wb: WbFactory) -> None:
    env = {"SIGNUPS_OPEN": "1", "LLM_MODE": "huggingface", "WINNOWBOX_HF": json.dumps({"token": "hf_madeup"})}
    for setting, offered in (({}, False), ({"HOSTED_AI": "1"}, True)):
        wb = await make_wb(env=env | setting)
        bea = await person(wb, f"p{int(offered)}@example.com")
        view = (await bea.get("/api/ai/hosted")).json()
        assert view["available"] is offered
        r = await bea.send("PUT", "/api/ai/hosted", {"on": True, "version": view["version"]})
        assert r.status_code == (200 if offered else 409)


async def test_a_missing_token_count_is_charged_at_the_most_that_part_could_be(make_wb: WbFactory) -> None:
    wb, spy = await setup(make_wb)
    bea = await person(wb)
    await switch(bea)
    bea_id = await user_id(wb)
    tokens_in = hosting.most_tokens_in("s", "u" * 1000, {})
    for reported, charged in (((5000, 0), (5000, 4000)), ((0, 7), (tokens_in, 7)), ((0, 0), (tokens_in, 4000))):

        async def answer(reported: tuple[int, int] = reported, **kw: Any) -> LlmReply:
            return LlmReply("{}", *reported)

        model = provider(wb, bea_id, spy)
        model.inner = type("Partial", (Spy,), {"complete": lambda self, **kw: answer(**kw)})()
        before = await spent(wb, bea_id)
        await model.complete(**ASK, seconds=5)
        assert await spent(wb, bea_id) - before == hosting.cost(PRICE, *charged), reported


async def test_long_subjects_are_cut_and_too_much_text_is_said_plainly(make_wb: WbFactory) -> None:
    wb, spy = await setup(make_wb)
    wb.app.state.llm = spy
    action = await add(wb, "what-needs-me")
    original = runflow._input
    patch(runflow, "_input", lambda v, t, x: replace(original(v, t, x), subject="漢" * 101_000))
    assert (await start(wb, action, [LUNCH])).status_code == 202
    assert len(json.loads(spy.asked[-1])["emails"][0]["subject"]) == skill_runs.MAX_SUBJECT_CHARS
    patch(hosting, "MAX_INPUT_BYTES", 10)
    r = await start(wb, action, ["t09"])
    assert r.status_code == 422 and "too long" in r.json()["error"]["message"]
    assert len(spy.asked) == 1 and len((await wb.get("/api/runs")).json()) == 1 and await holds(wb) == 0


async def test_a_limit_of_nothing_means_not_available_and_no_alert(
    make_wb: WbFactory, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.ERROR, "winnowbox.errors.report")
    wb, spy = await setup(make_wb, HOSTED_AI_DAILY_USD_ALL="0")
    bea = await person(wb)
    view = (await bea.get("/api/ai/hosted")).json()
    assert view["available"] is False and view["unavailable_reason"]
    r = await bea.send("PUT", "/api/ai/hosted", {"on": True, "version": view["version"]})
    assert r.status_code == 409 and spy.asked == []
    await alerts.hosted_limit(wb.app.state.pool, cap=0, total=0, day=NOON.date(), now=NOON, refused=True)
    assert "hosted AI" not in caplog.text
    assert (await wb.get("/api/ai/hosted")).json()["available"] is True  # the owner has no limit


async def test_the_alert_is_for_the_day_the_money_was_reserved_on(
    make_wb: WbFactory, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.ERROR, "winnowbox.errors.report")
    wb, spy = await setup(make_wb, HOSTED_AI_DAILY_USD_ALL=f"{MOST * 1.5 / 1e6:.6f}")
    bea = await person(wb)
    await switch(bea)
    bea_id = await user_id(wb)
    clock.set_now(datetime(2026, 12, 31, 23, 59, 59, tzinfo=UTC))
    spy.wait, spy.fail = asyncio.Event(), LlmDown(maybe_spent=True)
    late = asyncio.create_task(provider(wb, bea_id, spy).complete(**ASK, seconds=30))
    async with asyncio.timeout(10):
        while not spy.asked:  # noqa: ASYNC110
            await asyncio.sleep(0.05)
    clock.set_now(datetime(2027, 1, 1, 0, 0, 1, tzinfo=UTC))
    spy.wait.set()
    with pytest.raises(LlmDown):
        await late
    assert await sql(wb, "select period from owner_alerts where kind = 'hosted_ai_half'") == ["2026-12-31"]


async def test_connecting_ones_own_gmail_asks_for_the_agreement_again(make_wb: WbFactory) -> None:
    wb, spy = await setup(make_wb, CONNECTED_GMAIL_AI="all")
    bea = await person(wb)
    assert (await switch(bea))["needs_agreement"] is False
    signed_in = lambda request: None if request.state.user.is_owner else object()  # noqa: E731
    for module in (who, hosted_routes, ai_routes):
        patch(module, "mailbox_of", signed_in)
    view = (await bea.get("/api/ai/hosted")).json()
    assert view["needs_agreement"] and view["reader"] == "nobody"
    run = (await bea.post("/api/fresh-start/runs", FRESH)).json()
    await bea.post(f"/api/fresh-start/runs/{run['id']}/step")
    assert spy.asked == []
    assert (await switch(bea))["reader"] == "hosted"


async def test_what_is_left_for_everyone_shows_without_others_figures_and_old_tallies_go(make_wb: WbFactory) -> None:
    wb, spy = await setup(make_wb)
    bea, cal = await person(wb), await person(wb, "cal@example.com")
    for p in (bea, cal):
        await switch(p)
    bea_id = await user_id(wb)
    await provider(wb, bea_id, spy).complete(**ASK, seconds=5)
    seen = (await cal.get("/api/ai/hosted")).json()  # one tiny request of somebody else changes nothing
    assert seen["actions_left"] == seen["actions_per_day"]
    for total, shown in ((9_877_123, 100_000), (9_990_123, 0)):  # what is left, in steps of a two hundredth
        await sql(wb, "update ai_spend_everyone set micro_usd = %s", total)
        seen = (await cal.get("/api/ai/hosted")).json()
        assert seen["actions_left"] == shown // seen["typical_action_micro_usd"] and seen["used_micro_usd"] == 0
        assert seen["everyone_used_up"] is (shown == 0)
    clock.set_now(datetime.now(UTC) + timedelta(days=200))
    await provider(wb, await user_id(wb, "cal@example.com"), spy).complete(**ASK, seconds=5)
    assert await sql(wb, "select count(*) from ai_spend where user_id = %s", bea_id) == [0]
    clock.set_now(datetime.now(UTC) + timedelta(days=400))  # and at start-up, when nobody asks anything
    async with await system_connect(wb.dsn) as conn:
        await purge_expired(conn, now=clock.now())
        await conn.commit()
    assert (
        await sql(wb, "select count(*) from ai_spend") == await sql(wb, "select count(*) from ai_spend_everyone") == [0]
    )
