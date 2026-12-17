"""The four runners. ``RoutineRunner`` is tested with ``respx``: nothing contacts Anthropic."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest
import respx

from app.core.config import ClaudeSecrets, Config
from app.domain.models import Run
from app.gmail.fixtures import THREAD_IDS, fixture_labels, fixture_threads
from app.runner.base import (
    ClassifyResult,
    JobSpec,
    JobThread,
    OrganizeResult,
    PostingsResult,
    ProposalResult,
    RunnerRateLimited,
    RunnerTimeout,
    RunnerUnavailable,
    SkillRunner,
    SkillsResult,
)
from app.runner.disabled import DisabledRunner
from app.runner.fake import FakeRunner
from app.runner.jobspec import JobSpecTooLarge, build_job_spec
from app.runner.local import LocalRunner
from app.runner.routine import RoutineRunner, is_valid_fire_url
from app.runner.service import make_runner
from tests.runner.conftest import NOW, job_threads

FIRE_URL = "https://api.anthropic.com/v1/claude_code/routines/trig_example123/fire"
TOKEN = "made-up-routine-token"


def job(**kw: Any) -> JobSpec:
    base: dict[str, Any] = {
        "run_id": "run_ABC",
        "nonce": "nonce-xyz",
        "kind": "skill",
        "action": None,
        "args": None,
        "threads": job_threads("t1"),
        "rules": None,
        "delivery": "callback",
        "public_base_url": "https://app.example.com",
    }
    base.update(kw)
    return build_job_spec(**base)


OK_BODY = {
    "type": "routine_fire",
    "claude_code_session_id": "session_1",
    "claude_code_session_url": "https://claude.ai/code/session_1",
}


@respx.mock
async def test_one_post_with_the_documented_request_format() -> None:
    route = respx.post(FIRE_URL).mock(return_value=httpx.Response(200, json=OK_BODY))
    result = await RoutineRunner(FIRE_URL, TOKEN).start(job())
    assert route.call_count == 1
    request = route.calls[0].request
    assert request.method == "POST"
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    assert request.headers["anthropic-version"]
    assert request.headers["content-type"] == "application/json"
    body = json.loads(request.content)
    assert set(body) == {"text"}  # the job spec travels as the fire text
    spec = json.loads(body["text"])
    assert spec["run_id"] == "run_ABC" and spec["nonce"] == "nonce-xyz" and spec["winnowbox_job"] == 1
    assert result.session_url == "https://claude.ai/code/session_1" and result.status == "running"


@respx.mock
async def test_fire_text_stays_within_the_endpoint_limit() -> None:
    route = respx.post(FIRE_URL).mock(return_value=httpx.Response(200, json=OK_BODY))
    big = job(threads=job_threads("t1", "t2", "t3", text="y" * 30_000))
    await RoutineRunner(FIRE_URL, TOKEN).start(big)
    assert len(json.loads(route.calls[0].request.content)["text"]) <= 48_000


@respx.mock
async def test_too_large_spec_sends_nothing() -> None:
    route = respx.post(FIRE_URL).mock(return_value=httpx.Response(200, json=OK_BODY))
    huge = job(threads=[JobThread("t", "s" * 50_000, False, None)])
    with pytest.raises(JobSpecTooLarge):
        await RoutineRunner(FIRE_URL, TOKEN).start(huge)
    assert route.call_count == 0


@pytest.mark.parametrize("error", [httpx.ReadTimeout("slow"), httpx.ConnectTimeout("slow"), httpx.ReadError("reset")])
@respx.mock
async def test_a_timeout_is_never_retried(error: Exception) -> None:
    route = respx.post(FIRE_URL).mock(side_effect=error)
    with pytest.raises(RunnerTimeout) as caught:
        await RoutineRunner(FIRE_URL, TOKEN).start(job())
    assert route.call_count == 1
    assert caught.value.code == "timeout"
    assert TOKEN not in str(caught.value) and FIRE_URL not in str(caught.value)


@respx.mock
async def test_connection_refused_means_nothing_started() -> None:
    route = respx.post(FIRE_URL).mock(side_effect=httpx.ConnectError("no route"))
    with pytest.raises(RunnerUnavailable):
        await RoutineRunner(FIRE_URL, TOKEN).start(job())
    assert route.call_count == 1


@pytest.mark.parametrize("status", [400, 401, 403, 404, 422, 503])
@respx.mock
async def test_a_definite_refusal_is_unavailable_and_not_retried(status: int) -> None:
    route = respx.post(FIRE_URL).mock(return_value=httpx.Response(status, json={"type": "error"}))
    with pytest.raises(RunnerUnavailable) as caught:
        await RoutineRunner(FIRE_URL, TOKEN).start(job())
    assert not isinstance(caught.value, RunnerTimeout)
    assert route.call_count == 1


@pytest.mark.parametrize("status", [500, 502, 504])
@respx.mock
async def test_an_unclear_server_error_is_unknown_and_not_retried(status: int) -> None:
    route = respx.post(FIRE_URL).mock(return_value=httpx.Response(status))
    with pytest.raises(RunnerTimeout):
        await RoutineRunner(FIRE_URL, TOKEN).start(job())
    assert route.call_count == 1


@respx.mock
async def test_429_carries_retry_after() -> None:
    respx.post(FIRE_URL).mock(return_value=httpx.Response(429, headers={"Retry-After": "120"}))
    with pytest.raises(RunnerRateLimited) as caught:
        await RoutineRunner(FIRE_URL, TOKEN).start(job())
    assert caught.value.retry_after == 120


@respx.mock
async def test_429_without_a_usable_retry_after() -> None:
    respx.post(FIRE_URL).mock(return_value=httpx.Response(429, headers={"Retry-After": "soon"}))
    with pytest.raises(RunnerRateLimited) as caught:
        await RoutineRunner(FIRE_URL, TOKEN).start(job())
    assert caught.value.retry_after is None


@respx.mock
async def test_redirects_are_not_followed() -> None:
    respx.post(FIRE_URL).mock(return_value=httpx.Response(307, headers={"Location": "https://evil.example.com/x"}))
    other = respx.post("https://evil.example.com/x").mock(return_value=httpx.Response(200, json=OK_BODY))
    with pytest.raises(RunnerUnavailable):
        await RoutineRunner(FIRE_URL, TOKEN).start(job())
    assert other.call_count == 0


@respx.mock
async def test_a_200_with_an_odd_body_still_counts_as_started() -> None:
    respx.post(FIRE_URL).mock(return_value=httpx.Response(200, text="not json"))
    result = await RoutineRunner(FIRE_URL, TOKEN).start(job())
    assert result.session_url is None and result.status == "running"


@pytest.mark.parametrize("url", ["http://claude.ai/code/s", "https://evil.example.com/s", "javascript:alert(1)", ""])
@respx.mock
async def test_session_link_must_be_https_on_claude_ai(url: str) -> None:
    respx.post(FIRE_URL).mock(return_value=httpx.Response(200, json={**OK_BODY, "claude_code_session_url": url}))
    assert (await RoutineRunner(FIRE_URL, TOKEN).start(job())).session_url is None


@pytest.mark.parametrize(
    "url",
    [
        "http://api.anthropic.com/v1/claude_code/routines/trig_1/fire",  # not https
        "https://evil.example.com/v1/claude_code/routines/trig_1/fire",  # other host
        "https://api.anthropic.com.evil.example.com/v1/claude_code/routines/trig_1/fire",
        "https://user:pw@api.anthropic.com/v1/claude_code/routines/trig_1/fire",
        "https://api.anthropic.com:8443/v1/claude_code/routines/trig_1/fire",
        "https://api.anthropic.com/v1/messages",
        "https://api.anthropic.com/v1/claude_code/routines/trig_1/fire?x=1",
        "https://api.anthropic.com/v1/claude_code/routines/../../messages/fire",
        "ftp://api.anthropic.com/v1/claude_code/routines/trig_1/fire",
        "",
    ],
)
@respx.mock
async def test_only_the_anthropic_fire_url_is_accepted(url: str) -> None:
    route = respx.route().mock(return_value=httpx.Response(200, json=OK_BODY))
    runner = RoutineRunner(url, TOKEN)
    assert not is_valid_fire_url(url)
    assert (await runner.status()).state == "not_connected"
    with pytest.raises(RunnerUnavailable):
        await runner.start(job())
    assert route.call_count == 0


async def test_a_good_url_is_connected_and_an_empty_token_is_not() -> None:
    assert (await RoutineRunner(FIRE_URL, TOKEN).status()).state == "connected"
    assert (await RoutineRunner(FIRE_URL, "  ").status()).state == "not_connected"
    assert (await RoutineRunner(FIRE_URL, TOKEN, delivery="connector").status()).delivery == "connector"


def test_url_and_token_never_show_in_repr() -> None:
    runner = RoutineRunner(FIRE_URL, TOKEN)
    assert TOKEN not in repr(runner) and "trig_example123" not in repr(runner)


@respx.mock
async def test_an_injected_client_is_used() -> None:
    route = respx.post(FIRE_URL).mock(return_value=httpx.Response(200, json=OK_BODY))
    async with httpx.AsyncClient() as client:
        await RoutineRunner(FIRE_URL, TOKEN, http=client).start(job())
    assert route.call_count == 1


# ---------------------------------------------------------------- the other runners


async def test_disabled_runner_refuses() -> None:
    runner = DisabledRunner()
    assert (await runner.status()).state == "disabled"
    with pytest.raises(RunnerUnavailable):
        await runner.start(job())
    assert (await DisabledRunner(configured=True).status()).state == "not_connected"


async def test_local_runner_leaves_the_job_queued() -> None:
    runner = LocalRunner()
    result = await runner.start(job())
    assert result.status == "queued" and result.session_url is None
    assert (await runner.status()).state == "connected"


async def test_fake_runner_starts_nothing() -> None:
    runner = FakeRunner()
    assert (await runner.start(job())).status == "running"
    assert (await runner.status()).state == "demo"


def _run(kind: str, skill: str | None, thread_ids: tuple[str, ...] = ("t1", "t2")) -> Run:
    return Run(
        id="run_1", action_id=None, kind=kind, status="running", thread_ids=thread_ids,  # type: ignore[arg-type]
        args={}, nonce_hash="h", created_at=NOW, updated_at=NOW, skill=skill,
    )  # fmt: skip


def test_canned_results_by_kind_and_skill() -> None:
    fake = FakeRunner()
    classify = fake.canned_result(_run("skill", "classify-emails", ("t01", "t08"))).result
    assert isinstance(classify, ClassifyResult) and [(i.thread_id, i.label) for i in classify.items] == [
        ("t01", "news")
    ]
    assert isinstance(fake.canned_result(_run("skill", "personal-skills:organize-hierarchy")).result, OrganizeResult)
    assert isinstance(fake.canned_result(_run("skill", "list-job-postings-from-email")).result, PostingsResult)
    assert isinstance(fake.canned_result(_run("list_skills", None)).result, SkillsResult)
    assert isinstance(fake.canned_result(_run("propose_skill_update", None)).result, ProposalResult)
    assert fake.canned_result(_run("skill", "update-workflowy")).result is None


def _fixture_thread_ids() -> list[str]:
    return [t.id for t in fixture_threads()]


def test_every_canned_label_exists_in_the_demo_mailbox_and_is_a_base_label() -> None:
    names = {label.name for label in fixture_labels()}
    items = FakeRunner().canned_result(_run("skill", "classify-all-emails", tuple(_fixture_thread_ids()))).result
    assert isinstance(items, ClassifyResult) and len(items.items) > 10
    for item in items.items:
        assert item.label in names and not item.label.startswith("?") and item.reason
    assert len({i.label for i in items.items}) >= 4


def test_some_demo_threads_get_no_label_and_the_injection_email_is_treated_like_any_other() -> None:
    placed = {
        i.thread_id
        for i in FakeRunner().canned_result(_run("skill", "classify-emails", tuple(_fixture_thread_ids()))).result.items  # type: ignore[union-attr]
    }
    assert {THREAD_IDS["uncategorized_plain"], THREAD_IDS["injection"]}.isdisjoint(placed)


def test_classify_all_places_most_uncategorized_threads_and_leaves_one_or_two() -> None:
    """Issue 16: of the Uncategorized threads Claude is given (the done ones are archived first), most get a label."""
    sent = [t.id for t in fixture_threads() if t.id in {f"t{n:02d}" for n in (8, 9, 11, 12, 13, 15, 26)}]
    result = FakeRunner().canned_result(_run("skill", "classify-all-emails", tuple(sent))).result
    assert isinstance(result, ClassifyResult)
    placed = {i.thread_id for i in result.items}
    assert len(sent) - len(placed) in (1, 2) and THREAD_IDS["injection"] not in placed
    assert not {THREAD_IDS["done"], THREAD_IDS["done_uppercase_quoted"]} & placed  # archived by the done rule instead
    # one run per email, as the app starts them: the answer is only about that email, never about forwarding or applying
    injected = FakeRunner().canned_result(
        _run("skill", "personal-skills:organize-hierarchy", (THREAD_IDS["injection"],))
    )
    assert isinstance(injected.result, OrganizeResult) and "Not acted on" in injected.result.output_text
    assert (
        FakeRunner().canned_result(_run("skill", "classify-emails", (THREAD_IDS["injection"],))).status == "completed"
    )


def test_outlines_follow_the_thread_and_unknown_threads_get_a_generic_one() -> None:
    fake = FakeRunner()
    texts = {}
    for thread in fixture_threads():
        out = fake.canned_result(_run("skill", "personal-skills:organize-hierarchy", (thread.id,))).result
        assert isinstance(out, OrganizeResult) and out.output_text.startswith("- ")
        texts[thread.id] = out.output_text
    assert "Rent: 1200" in texts[THREAD_IDS["organized_copy"]]
    assert "Lunch on Thursday" in texts[THREAD_IDS["uncategorized_plain"]]
    assert len({v for v in texts.values()}) > 15  # not one text for every thread
    unknown = fake.canned_result(_run("skill", "personal-skills:organize-hierarchy", ("added-by-a-hook",))).result
    assert isinstance(unknown, OrganizeResult) and unknown.output_text.startswith("- ")


def test_canned_postings_are_the_ones_in_the_job_emails() -> None:
    fake = FakeRunner()
    by_id = {t.id: t for t in fixture_threads()}
    for key in ("job_digest", "job_ai_single", "job_with_postings_reply"):
        tid = THREAD_IDS[key]
        result = fake.canned_result(_run("skill", "list-job-postings-from-email", (tid,))).result
        assert isinstance(result, PostingsResult) and result.postings
        body = by_id[tid].messages[0].plain or ""
        for posting in result.postings:
            assert posting.url in body and posting.title in body and (posting.company or "") in body
    digest = fake.canned_result(_run("skill", "list-job-postings-from-email", (THREAD_IDS["job_digest"],))).result
    assert isinstance(digest, PostingsResult) and len(digest.postings) == 5
    for other in ("news", "two_ai", "unknown-thread"):
        found = fake.canned_result(
            _run("skill", "list-job-postings-from-email", (THREAD_IDS.get(other, other),))
        ).result
        assert isinstance(found, PostingsResult) and found.postings == ()


def test_all_runners_satisfy_the_protocol() -> None:
    for runner in (FakeRunner(), LocalRunner(), DisabledRunner(), RoutineRunner(FIRE_URL, TOKEN)):
        assert isinstance(runner, SkillRunner)


def test_make_runner_by_mode(make_config: Callable[..., Config]) -> None:
    secrets = ClaudeSecrets(fire_url=FIRE_URL, fire_token=TOKEN)
    assert isinstance(make_runner(make_config(RUNNER_MODE="demo"), None), FakeRunner)
    assert isinstance(make_runner(make_config(RUNNER_MODE="disabled"), None), DisabledRunner)
    assert isinstance(make_runner(make_config(RUNNER_MODE="local"), None), LocalRunner)
    assert isinstance(make_runner(make_config(RUNNER_MODE="routine"), secrets), RoutineRunner)
    assert isinstance(make_runner(make_config(RUNNER_MODE="routine"), None), DisabledRunner)
