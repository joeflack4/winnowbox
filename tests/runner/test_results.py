"""``apply_run_result``: the security boundary for everything a session reports (guide 10.3, 10.4, 11.5, 13.7)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from typing import Any

import psycopg
import pytest

from app.core.config import Config
from app.core.errors import ApiError
from app.domain.jobs import parse_job_postings_reply
from app.domain.models import Run
from app.gmail.base import GmailThread
from app.gmail.fake import FakeGmail
from app.gmail.fixtures import OWNER_ADDRESS, THREAD_IDS
from app.runner.base import (
    ClassifyItem,
    ClassifyResult,
    OrganizeResult,
    Posting,
    PostingsResult,
    ProposalResult,
    RunResultPayload,
    SkillsResult,
    SkillsResultItem,
)
from app.runner.results import apply_run_result, claim_run_for_result, clean_url
from app.runner.service import get_run
from app.runner.store import fetch_run
from tests.runner.conftest import NOW, Connect, make_run

T1 = THREAD_IDS["uncategorized_plain"]
T2 = THREAD_IDS["priority_only"]
OTHER = THREAD_IDS["done"]  # a thread that is not part of the runs below
SECRET = "SECRET-EMAIL-TEXT-9d3"

Conn = psycopg.AsyncConnection[Any]


async def apply(conn: Conn, run_id: str, payload: RunResultPayload, gmail: FakeGmail | None, config: Config) -> Run:
    run = await fetch_run(conn, run_id)
    assert run is not None
    return await apply_run_result(conn, run, payload, gmail=gmail, config=config, now=NOW)


def classify(*pairs: tuple[str, str]) -> RunResultPayload:
    return RunResultPayload(
        "completed", result=ClassifyResult(tuple(ClassifyItem(t, label, SECRET) for t, label in pairs))
    )


async def thread(gmail: FakeGmail, thread_id: str) -> GmailThread:
    return await gmail.get_thread(thread_id, full=True)


async def names_on(gmail: FakeGmail, thread_id: str) -> set[str]:
    by_id = {x.id: x.name for x in await gmail.list_labels()}
    return {by_id[i] for i in (await gmail.get_thread(thread_id, full=False)).label_ids}


async def row_text(conn: Conn, run_id: str) -> str:
    cur = await conn.execute("select * from runs where id = %s", (run_id,))
    return json.dumps(await cur.fetchone(), default=str)


# ---------------------------------------------------------------- classify


async def test_classify_adds_only_ai_labels_on_listed_threads(conn: Conn, gmail: FakeGmail, config: Config) -> None:
    run_id = await make_run(conn, "classify-emails", [T1, T2])
    before_other = await names_on(gmail, OTHER)
    run = await apply(conn, run_id, classify((T1, "news"), (T2, "Receipts")), gmail, config)
    assert run.status == "completed" and run.outcome is not None
    assert (run.outcome.applied, run.outcome.failed, run.outcome.skipped) == (2, 0, 0)
    assert run.finished_at is not None
    assert "?news" in await names_on(gmail, T1) and "news" not in await names_on(gmail, T1)  # never the real label
    assert "?receipts" in await names_on(gmail, T2)  # the AI label is created when missing, spelled as the base label
    assert await names_on(gmail, OTHER) == before_other
    # Nothing but labels changed: no trash, no archive, no send.
    assert set(gmail.calls()) <= {"list_labels", "create_label", "modify_thread", "get_thread"}
    assert "INBOX" in (await gmail.get_thread(T1, full=False)).label_ids


async def test_thread_not_in_the_run_is_never_touched(conn: Conn, gmail: FakeGmail, config: Config) -> None:
    run_id = await make_run(conn, "classify-emails", [T1])
    before = await names_on(gmail, OTHER)
    run = await apply(conn, run_id, classify((T1, "news"), (OTHER, "news")), gmail, config)
    assert await names_on(gmail, OTHER) == before
    assert run.status == "failed" and run.error_code == "partial"
    assert run.outcome is not None and (run.outcome.applied, run.outcome.failed) == (1, 1)


@pytest.mark.parametrize("label", ["no-such-label", "?news", "INBOX", "TRASH", "priority:high", "", "x" * 500])
async def test_unusable_labels_are_rejected_and_nothing_changes(
    conn: Conn, gmail: FakeGmail, config: Config, label: str
) -> None:
    run_id = await make_run(conn, "classify-emails", [T1])
    before = await names_on(gmail, T1)
    run = await apply(conn, run_id, classify((T1, label)), gmail, config)
    assert run.status == "failed" and run.outcome is not None and run.outcome.applied == 0 and run.outcome.failed == 1
    assert await names_on(gmail, T1) == before
    assert "modify_thread" not in gmail.calls() and "create_label" not in gmail.calls()


async def test_new_labels_only_when_the_owner_allows(
    conn: Conn, gmail: FakeGmail, make_config: Callable[..., Config]
) -> None:
    config = make_config()
    run_id = await make_run(conn, "classify-emails", [T1])
    assert (await apply(conn, run_id, classify((T1, "brand-new")), gmail, config)).status == "failed"
    await conn.execute("insert into classification_rules (id) values (true) on conflict (user_id) do nothing")
    await conn.execute("update classification_rules set allow_new_labels = true")
    await conn.commit()
    run_id = await make_run(conn, "classify-emails", [T1])
    run = await apply(conn, run_id, classify((T1, "brand-new")), gmail, config)
    assert run.status == "completed"
    names = {x.name for x in await gmail.list_labels()}
    assert "?brand-new" in names and "brand-new" not in names  # only the AI label is created


async def test_label_race_uses_the_label_that_now_exists(conn: Conn, gmail: FakeGmail, config: Config) -> None:
    run_id = await make_run(conn, "classify-emails", [T1])
    await gmail.create_label("?receipts")  # appears between our list and our create
    original = gmail.list_labels
    calls = {"n": 0}

    async def stale_first() -> Any:
        calls["n"] += 1
        labels = await original()
        return [x for x in labels if x.name != "?receipts"] if calls["n"] == 1 else labels

    gmail.list_labels = stale_first  # type: ignore[method-assign]
    run = await apply(conn, run_id, classify((T1, "receipts")), gmail, config)
    assert run.status == "completed" and "?receipts" in await names_on(gmail, T1)


async def test_duplicate_thread_items_apply_once(conn: Conn, gmail: FakeGmail, config: Config) -> None:
    run_id = await make_run(conn, "classify-emails", [T1])
    run = await apply(conn, run_id, classify((T1, "news"), (T1, "finance")), gmail, config)
    assert run.outcome is not None and run.outcome.applied == 1 and run.outcome.failed == 1
    assert gmail.calls().count("modify_thread") == 1


async def test_more_than_100_items_is_invalid_and_changes_nothing(conn: Conn, gmail: FakeGmail, config: Config) -> None:
    run_id = await make_run(conn, "classify-emails", [T1])
    with pytest.raises(ApiError) as caught:
        await apply(conn, run_id, classify(*[(T1, "news")] * 101), gmail, config)
    assert caught.value.status_code == 422 and caught.value.code == "result_invalid"
    assert "modify_thread" not in gmail.calls()
    run = await fetch_run(conn, run_id)
    assert run is not None and run.status == "failed" and run.error_code == "result_invalid"


async def test_exactly_100_items_is_allowed(conn: Conn, gmail: FakeGmail, config: Config) -> None:
    ids = [f"t_{i:03d}" for i in range(100)]
    run_id = await make_run(conn, "classify-emails", ids)
    run = await apply(conn, run_id, classify(*[(t, "news") for t in ids]), gmail, config)
    assert run.outcome is not None and run.outcome.failed == 100  # unknown threads in Gmail: counted, not applied
    assert run.status == "failed"


async def test_partial_gmail_failure_is_counts_not_success(conn: Conn, gmail: FakeGmail, config: Config) -> None:
    run_id = await make_run(conn, "classify-emails", [T1, T2])
    gmail.fail_next("modify_thread", "unavailable")
    run = await apply(conn, run_id, classify((T1, "news"), (T2, "news")), gmail, config)
    assert run.status == "failed" and run.error_code == "partial"
    assert run.outcome is not None and (run.outcome.applied, run.outcome.failed) == (1, 1)
    assert run.finished_at is not None  # the thread is free again for a retry


async def test_every_change_failing_is_apply_failed(conn: Conn, gmail: FakeGmail, config: Config) -> None:
    run_id = await make_run(conn, "classify-emails", [T1])
    gmail.fail_next("modify_thread", "rate_limited")
    run = await apply(conn, run_id, classify((T1, "news")), gmail, config)
    assert run.status == "failed" and run.error_code == "apply_failed"


async def test_auth_failure_stops_further_changes(conn: Conn, gmail: FakeGmail, config: Config) -> None:
    run_id = await make_run(conn, "classify-emails", [T1, T2])
    gmail.fail_next("modify_thread", "auth")
    run = await apply(conn, run_id, classify((T1, "news"), (T2, "news")), gmail, config)
    assert run.outcome is not None and run.outcome.applied == 0 and run.outcome.failed == 2
    assert gmail.calls().count("modify_thread") == 1


async def test_threads_the_agent_skipped_are_counted(conn: Conn, gmail: FakeGmail, config: Config) -> None:
    run_id = await make_run(conn, "classify-emails", [T1, T2])
    run = await apply(conn, run_id, classify((T1, "news")), gmail, config)
    assert run.status == "completed" and run.outcome is not None
    assert (run.outcome.applied, run.outcome.failed, run.outcome.skipped) == (1, 0, 1)


async def test_classify_without_gmail_fails_cleanly(conn: Conn, config: Config) -> None:
    run_id = await make_run(conn, "classify-emails", [T1])
    run = await apply(conn, run_id, classify((T1, "news")), None, config)
    assert run.status == "failed" and run.error_code == "gmail_unavailable"


async def test_label_listing_failure_changes_nothing(conn: Conn, gmail: FakeGmail, config: Config) -> None:
    run_id = await make_run(conn, "classify-emails", [T1])
    gmail.fail_next("list_labels", "unavailable")
    run = await apply(conn, run_id, classify((T1, "news")), gmail, config)
    assert run.status == "failed" and "modify_thread" not in gmail.calls()


async def test_classify_all_uses_the_same_rules(conn: Conn, gmail: FakeGmail, config: Config) -> None:
    run_id = await make_run(conn, "classify-all", [T1])
    assert (await apply(conn, run_id, classify((T1, "news")), gmail, config)).status == "completed"


async def test_connector_delivery_makes_no_gmail_change(
    conn: Conn, gmail: FakeGmail, make_config: Callable[..., Config]
) -> None:
    run_id = await make_run(conn, "classify-emails", [T1])
    run = await apply(conn, run_id, classify((T1, "news")), gmail, make_config(RUNNER_DELIVERY="connector"))
    assert run.status == "completed" and gmail.calls() == []


# ---------------------------------------------------------------- the atomic claim


async def test_two_posts_of_one_result_change_gmail_once(connect: Connect, gmail: FakeGmail, config: Config) -> None:
    first, second = await connect(), await connect()
    run_id = await make_run(first, "classify-emails", [T1])
    run_a, run_b = await fetch_run(first, run_id), await fetch_run(second, run_id)
    assert run_a is not None and run_b is not None
    payload = classify((T1, "news"))

    outcomes = await asyncio.gather(
        apply_run_result(first, run_a, payload, gmail=gmail, config=config, now=NOW),
        apply_run_result(second, run_b, payload, gmail=gmail, config=config, now=NOW),
        return_exceptions=True,
    )
    errors = [o for o in outcomes if isinstance(o, ApiError)]
    done = [o for o in outcomes if isinstance(o, Run)]
    assert len(done) == 1 and len(errors) == 1
    assert errors[0].status_code == 409 and errors[0].code == "run_not_active"
    assert gmail.calls().count("modify_thread") == 1


async def test_a_second_post_after_completion_is_refused(conn: Conn, gmail: FakeGmail, config: Config) -> None:
    run_id = await make_run(conn, "classify-emails", [T1])
    await apply(conn, run_id, classify((T1, "news")), gmail, config)
    with pytest.raises(ApiError) as caught:
        await apply(conn, run_id, classify((T1, "news")), gmail, config)
    assert caught.value.code == "run_not_active"
    assert gmail.calls().count("modify_thread") == 1


@pytest.mark.parametrize("status", ["queued", "needs_input", "applying", "completed", "failed", "unknown", "cancelled"])
async def test_only_a_firing_or_running_run_takes_a_result(
    conn: Conn, gmail: FakeGmail, config: Config, status: str
) -> None:
    run_id = await make_run(conn, "classify-emails", [T1], status=status)
    with pytest.raises(ApiError) as caught:
        await apply(conn, run_id, classify((T1, "news")), gmail, config)
    assert caught.value.status_code == 409
    assert gmail.calls() == []


async def test_a_crash_after_the_claim_becomes_unknown_and_nothing_is_repeated(
    conn: Conn, gmail: FakeGmail, config: Config
) -> None:
    run_id = await make_run(conn, "list-job-postings", [T1])
    sends = 0

    async def broken_send(raw: bytes, thread_id: str | None) -> Any:
        nonlocal sends
        sends += 1
        raise RuntimeError("process died")

    gmail.send = broken_send  # type: ignore[method-assign, assignment]
    payload = RunResultPayload(
        "completed", result=PostingsResult((Posting(1, "Engineer", "https://jobs.example.com/1"),))
    )
    with pytest.raises(RuntimeError):
        await apply(conn, run_id, payload, gmail, config)
    run = await fetch_run(conn, run_id)
    assert run is not None and run.status == "unknown" and run.error_code == "apply_crashed"
    with pytest.raises(ApiError):  # a retry of the same post is refused, so the send is never repeated
        await apply(conn, run_id, payload, gmail, config)
    assert sends == 1


async def test_a_claim_left_behind_is_read_as_unknown(conn: Conn, config: Config) -> None:
    run_id = await make_run(conn, "classify-emails", [T1], status="applying")
    soon = await get_run(conn, run_id, config=config, now=NOW.replace(minute=1))
    assert soon is not None and soon.status == "applying"
    later = await get_run(conn, run_id, config=config, now=NOW.replace(hour=13))
    assert later is not None and later.status == "unknown" and later.error_code == "apply_interrupted"


# ---------------------------------------------------------------- nonce


async def test_claim_checks_the_nonce_in_constant_time_and_by_hash(conn: Conn) -> None:
    run_id = await make_run(conn, "classify-emails", [T1], nonce="the-right-nonce")
    assert "the-right-nonce" not in await row_text(conn, run_id)  # only the hash is stored
    with pytest.raises(ApiError) as caught:
        await claim_run_for_result(conn, run_id, "the-wrong-nonce", now=NOW)
    assert caught.value.status_code == 401
    assert (await claim_run_for_result(conn, run_id, "the-right-nonce", now=NOW)).id == run_id
    with pytest.raises(ApiError) as missing:
        await claim_run_for_result(conn, "run_missing", "x", now=NOW)
    assert missing.value.status_code == 404


async def test_a_nonce_works_once(conn: Conn, gmail: FakeGmail, config: Config) -> None:
    run_id = await make_run(conn, "classify-emails", [T1], nonce="n1")
    run = await claim_run_for_result(conn, run_id, "n1", now=NOW)
    await apply_run_result(conn, run, classify((T1, "news")), gmail=gmail, config=config, now=NOW)
    with pytest.raises(ApiError) as caught:
        await claim_run_for_result(conn, run_id, "n1", now=NOW)
    assert caught.value.status_code == 409


async def test_wrong_nonce_on_a_finished_run_is_still_401(conn: Conn) -> None:
    run_id = await make_run(conn, "classify-emails", [T1], status="completed")
    with pytest.raises(ApiError) as caught:
        await claim_run_for_result(conn, run_id, "guess", now=NOW)
    assert caught.value.status_code == 401


# ---------------------------------------------------------------- what is stored

ALLOWED_RESULT_KEYS = {"question", "postings", "outcome", "error_message"}


async def test_stored_result_has_counts_and_codes_only(conn: Conn, gmail: FakeGmail, config: Config) -> None:
    run_id = await make_run(conn, "classify-emails", [T1])
    await apply(conn, run_id, classify((T1, "news")), gmail, config)
    cur = await conn.execute("select result from runs where id = %s", (run_id,))
    row = await cur.fetchone()
    assert row is not None and set(row["result"]) == ALLOWED_RESULT_KEYS
    assert SECRET not in await row_text(conn, run_id)


async def test_failure_message_is_short_and_one_line(conn: Conn, gmail: FakeGmail, config: Config) -> None:
    run_id = await make_run(conn, "classify-emails", [T1])
    payload = RunResultPayload("failed", message="line one\nline two\x00" + "z" * 600)
    run = await apply(conn, run_id, payload, gmail, config)
    assert run.status == "failed" and run.error_code == "agent_failed"
    assert run.error_message is not None and len(run.error_message) <= 200 and "\n" not in run.error_message
    assert "\x00" not in run.error_message


async def test_skill_not_found(conn: Conn, config: Config) -> None:
    run_id = await make_run(conn, "classify-emails", [T1])
    run = await apply(conn, run_id, RunResultPayload("skill_not_found"), None, config)
    assert run.status == "failed" and run.error_code == "skill_not_found"


# ---------------------------------------------------------------- wrong shapes


@pytest.mark.parametrize(
    ("action", "payload"),
    [
        ("classify-emails", RunResultPayload("completed", result=OrganizeResult("x"))),
        ("classify-emails", RunResultPayload("completed")),
        ("organize-hierarchy", RunResultPayload("completed", result=ClassifyResult(()))),
        ("list-job-postings", RunResultPayload("completed", result=SkillsResult(()))),
        (
            "update-workflowy",
            RunResultPayload("completed", result=OrganizeResult("x")),
        ),  # a plain skill returns no result
        ("apply-to-jobs", RunResultPayload("completed", result=ProposalResult(True))),
        ("classify-emails", RunResultPayload("needs_input")),  # a question is required
        ("classify-emails", RunResultPayload("needs_input", question="q" * 2001)),
    ],
)
async def test_a_result_that_does_not_fit_the_run_is_422_and_fails_the_run(
    conn: Conn, gmail: FakeGmail, config: Config, action: str, payload: RunResultPayload
) -> None:
    run_id = await make_run(conn, action, [T1])
    with pytest.raises(ApiError) as caught:
        await apply(conn, run_id, payload, gmail, config)
    assert caught.value.status_code == 422 and caught.value.code == "result_invalid"
    run = await fetch_run(conn, run_id)
    assert run is not None and run.status == "failed" and run.error_code == "result_invalid"
    assert not {"modify_thread", "send", "create_label", "trash_thread"} & set(gmail.calls())


async def test_a_run_with_no_action_checks_by_kind(conn: Conn, gmail: FakeGmail, config: Config) -> None:
    run_id = await make_run(conn, None, [], kind="list_skills")
    with pytest.raises(ApiError):
        await apply(conn, run_id, RunResultPayload("completed", result=ClassifyResult(())), gmail, config)


# ---------------------------------------------------------------- organize hierarchy


async def test_organize_replies_to_the_mailbox_address_only(conn: Conn, gmail: FakeGmail, config: Config) -> None:
    run_id = await make_run(conn, "organize-hierarchy", [T1])
    payload = RunResultPayload("completed", result=OrganizeResult("- Topic\n  - Point"))
    run = await apply(conn, run_id, payload, gmail, config)
    assert run.status == "completed" and run.outcome is not None and run.outcome.applied == 1
    sent = (await thread(gmail, T1)).last_message
    assert sent.sent_by_owner
    assert [a.split("<")[-1].strip("> ") for a in sent.to] == [OWNER_ADDRESS] and sent.cc == ()
    assert sent.plain is not None and sent.plain.replace("\r\n", "\n").startswith(
        "Organized hierarchy:\n\n- Topic\n  - Point"
    )
    assert gmail.calls().count("send") == 1


async def test_organize_text_cap_and_empty_text(conn: Conn, gmail: FakeGmail, config: Config) -> None:
    for text in ("x" * 20_001, "   \n "):
        run_id = await make_run(conn, "organize-hierarchy", [T1])
        with pytest.raises(ApiError):
            await apply(conn, run_id, RunResultPayload("completed", result=OrganizeResult(text)), gmail, config)
    assert "send" not in gmail.calls()
    run_id = await make_run(conn, "organize-hierarchy", [T1])
    ok = await apply(conn, run_id, RunResultPayload("completed", result=OrganizeResult("y" * 20_000)), gmail, config)
    assert ok.status == "completed"


async def test_organize_needs_exactly_one_thread(conn: Conn, gmail: FakeGmail, config: Config) -> None:
    run_id = await make_run(conn, "organize-hierarchy", [T1, T2])
    with pytest.raises(ApiError):
        await apply(conn, run_id, RunResultPayload("completed", result=OrganizeResult("a")), gmail, config)
    assert "send" not in gmail.calls()


async def test_a_send_with_a_lost_answer_is_unknown_and_never_resent(
    conn: Conn, gmail: FakeGmail, config: Config
) -> None:
    run_id = await make_run(conn, "organize-hierarchy", [T1])
    gmail.fail_next("send", "unavailable")
    run = await apply(conn, run_id, RunResultPayload("completed", result=OrganizeResult("a")), gmail, config)
    assert run.status == "unknown" and run.error_code == "send_unknown"
    assert gmail.calls().count("send") == 1
    with pytest.raises(ApiError):
        await apply(conn, run_id, RunResultPayload("completed", result=OrganizeResult("a")), gmail, config)
    assert gmail.calls().count("send") == 1


@pytest.mark.parametrize("failure", ["auth", "rate_limited", "not_found"])
async def test_a_refused_send_is_a_plain_failure(conn: Conn, gmail: FakeGmail, config: Config, failure: Any) -> None:
    run_id = await make_run(conn, "organize-hierarchy", [T1])
    gmail.fail_next("send", failure)
    run = await apply(conn, run_id, RunResultPayload("completed", result=OrganizeResult("a")), gmail, config)
    assert run.status == "failed" and run.error_code == "gmail_unavailable"


async def test_organize_in_connector_mode_sends_nothing(
    conn: Conn, gmail: FakeGmail, make_config: Callable[..., Config]
) -> None:
    run_id = await make_run(conn, "organize-hierarchy", [T1])
    run = await apply(
        conn,
        run_id,
        RunResultPayload("completed", result=OrganizeResult("a")),
        gmail,
        make_config(RUNNER_DELIVERY="connector"),
    )
    assert run.status == "completed" and gmail.calls() == []


# ---------------------------------------------------------------- job postings


async def test_postings_reply_is_in_the_exact_format_and_parses(conn: Conn, gmail: FakeGmail, config: Config) -> None:
    run_id = await make_run(conn, "list-job-postings", [T1])
    postings = (
        Posting(7, "Senior | Engineer\nWith a break", "https://jobs.example.com/a|b", "Example | Co"),
        Posting(9, "Analyst", "http://jobs.example.com/b", None),
    )
    run = await apply(conn, run_id, RunResultPayload("completed", result=PostingsResult(postings)), gmail, config)
    assert run.status == "completed" and run.outcome is not None and run.outcome.applied == 1
    body = ((await thread(gmail, T1)).last_message.plain or "").replace("\r\n", "\n")
    lines = body.strip().split("\n")
    assert lines[0] == "Job postings:" and len(lines) == 3
    assert lines[1] == "1. Senior / Engineer With a break | Example / Co | https://jobs.example.com/a%7Cb"
    assert lines[2] == "2. Analyst | - | http://jobs.example.com/b"
    parsed = parse_job_postings_reply(body)
    assert parsed is not None and [(p.number, p.company) for p in parsed] == [(1, "Example / Co"), (2, None)]
    assert run.postings is not None and [p.number for p in run.postings] == [1, 2]
    sent = (await thread(gmail, T1)).last_message
    assert [a.split("<")[-1].strip("> ") for a in sent.to] == [OWNER_ADDRESS]


@pytest.mark.parametrize(
    "url",
    ["javascript:alert(1)", "file:///etc/passwd", "ftp://x.example.com/a", "data:text/html,hi", "https://", "//x.example.com",
     "https://a.example.com/with space", "https://u:p@a.example.com/", "https://a.example.com/" + "a" * 2100],
)  # fmt: skip
async def test_only_http_and_https_posting_urls_are_kept(
    conn: Conn, gmail: FakeGmail, config: Config, url: str
) -> None:
    assert clean_url(url) is None
    run_id = await make_run(conn, "list-job-postings", [T1])
    good = Posting(2, "Good", "https://jobs.example.com/ok")
    run = await apply(
        conn,
        run_id,
        RunResultPayload("completed", result=PostingsResult((Posting(1, "Bad", url), good))),
        gmail,
        config,
    )
    assert run.postings is not None and [p.url for p in run.postings] == ["https://jobs.example.com/ok"]
    assert run.postings[0].number == 1  # renumbered
    assert run.outcome is not None and run.outcome.skipped == 1


@pytest.mark.parametrize("url", ["", "link in email", "(Link in email)"])
async def test_posting_without_a_link_is_kept_and_listed_as_link_in_email(
    conn: Conn, gmail: FakeGmail, config: Config, url: str
) -> None:
    run_id = await make_run(conn, "list-job-postings", [T1])
    postings = (Posting(1, "Platform Engineer", url, "Acme"), Posting(2, "Analyst", "https://jobs.example.com/2"))
    run = await apply(conn, run_id, RunResultPayload("completed", result=PostingsResult(postings)), gmail, config)
    assert run.postings is not None and [p.url for p in run.postings] == ["", "https://jobs.example.com/2"]
    body = ((await thread(gmail, T1)).last_message.plain or "").replace("\r\n", "\n")
    assert "1. Platform Engineer | Acme | link in email" in body
    parsed = parse_job_postings_reply(body)
    assert parsed is not None and [p.url for p in parsed] == ["", "https://jobs.example.com/2"]


def test_agent_result_body_accepts_a_missing_or_null_link_and_a_long_list() -> None:
    from app.api.schemas import AgentResultRequest

    items = [
        {"number": i + 1, "title": f"Role {i}", "company": "Acme", "url": f"https://jobs.example.com/{i}"}
        for i in range(120)
    ]
    items[40] = {"number": 41, "title": "No link", "company": None, "url": None}
    items[41] = {"number": 42, "title": "Link in email", "url": "link in email", "location": "Remote"}
    items[42] = {"title": "No number or url"}
    body = AgentResultRequest.model_validate({"nonce": "n", "status": "completed", "result": {"postings": items}})
    assert len(body.result.postings) == 120  # type: ignore[union-attr]


async def test_posting_cap_and_empty_list(conn: Conn, gmail: FakeGmail, config: Config) -> None:
    many = tuple(Posting(i + 1, f"T{i}", f"https://jobs.example.com/{i}") for i in range(201))
    run_id = await make_run(conn, "list-job-postings", [T1])
    with pytest.raises(ApiError):
        await apply(conn, run_id, RunResultPayload("completed", result=PostingsResult(many)), gmail, config)
    run_id = await make_run(conn, "list-job-postings", [T1])
    run = await apply(conn, run_id, RunResultPayload("completed", result=PostingsResult(many[:200])), gmail, config)
    assert run.status == "completed" and run.postings is not None and len(run.postings) == 200
    run_id = await make_run(conn, "list-job-postings", [T2])
    empty = await apply(conn, run_id, RunResultPayload("completed", result=PostingsResult(())), gmail, config)
    assert empty.status == "completed" and gmail.calls().count("send") == 1  # the empty one sends nothing


# ---------------------------------------------------------------- needs input


async def test_needs_input_keeps_the_run_active_with_the_question(conn: Conn, config: Config) -> None:
    run_id = await make_run(conn, "apply-to-jobs", [T1])
    postings = (Posting(1, "Engineer", "https://jobs.example.com/1", "Co"), Posting(2, "Bad", "javascript:x"))
    payload = RunResultPayload("needs_input", question="Which one?\nThere are two.", postings=postings)
    run = await apply(conn, run_id, payload, None, config)
    assert run.status == "needs_input" and run.active and run.finished_at is None
    assert run.question == "Which one? There are two."
    assert run.postings is not None and [p.url for p in run.postings] == ["https://jobs.example.com/1"]


async def test_apply_to_jobs_completes_with_no_gmail_change(conn: Conn, gmail: FakeGmail, config: Config) -> None:
    run_id = await make_run(conn, "apply-to-jobs", [T1])
    run = await apply(conn, run_id, RunResultPayload("completed"), gmail, config)
    assert run.status == "completed" and gmail.calls() == []


# ---------------------------------------------------------------- skills and proposals


async def test_skills_are_saved_and_bad_names_skipped(conn: Conn, config: Config) -> None:
    run_id = await make_run(conn, None, [], kind="list_skills")
    items = (
        SkillsResultItem("classify-emails", "Sorts mail"),
        SkillsResultItem("personal-skills:terse", "Short\nanswers"),
        SkillsResultItem("bad name; drop table", "x"),
        SkillsResultItem("", "x"),
    )
    run = await apply(conn, run_id, RunResultPayload("completed", result=SkillsResult(items)), None, config)
    assert (
        run.status == "completed" and run.outcome is not None and (run.outcome.applied, run.outcome.skipped) == (2, 2)
    )
    cur = await conn.execute(
        "select name, description, source from skills where name = any(%s)",
        (["personal-skills:terse", "bad name; drop table"],),
    )
    rows = await cur.fetchall()
    assert [(r["name"], r["description"], r["source"]) for r in rows] == [
        ("personal-skills:terse", "Short answers", "runner")
    ]


async def test_skills_over_the_cap_are_invalid(conn: Conn, config: Config) -> None:
    run_id = await make_run(conn, None, [], kind="list_skills")
    items = tuple(SkillsResultItem(f"s{i}", "d") for i in range(101))
    with pytest.raises(ApiError):
        await apply(conn, run_id, RunResultPayload("completed", result=SkillsResult(items)), None, config)


async def test_proposal_result(conn: Conn, config: Config) -> None:
    ok = await make_run(conn, None, [], kind="propose_skill_update")
    assert (
        await apply(conn, ok, RunResultPayload("completed", result=ProposalResult(True)), None, config)
    ).status == "completed"
    bad = await make_run(conn, None, [], kind="propose_skill_update")
    run = await apply(conn, bad, RunResultPayload("completed", result=ProposalResult(False)), None, config)
    assert run.status == "failed" and run.error_code == "not_emailed"


def test_classify_outcome_words_are_plain() -> None:
    from app.runner.results import _classify_words

    assert _classify_words(5, 0, 2) == "5 labelled, 2 emails had no fitting label."
    assert _classify_words(0, 0, 1) == "1 email had no fitting label."
    assert _classify_words(3, 1, 0) == "3 labelled, 1 could not be labelled."
    assert _classify_words(0, 0, 0) == "Nothing to label."
