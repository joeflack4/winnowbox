"""Starting runs, the done rule, classify-all, organize, jobs and the agent API."""

from __future__ import annotations

from typing import Any

from app.gmail.base import INBOX
from app.gmail.fixtures import OWNER_ADDRESS, THREAD_IDS
from app.runner.fake import FakeRunner
from tests.api.runhelpers import advance, freeze, install_recorder, names_of, run_action
from tests.conftest import Wb, WbFactory

T = THREAD_IDS


def error_code(r: Any) -> tuple[int, str]:
    return r.status_code, r.json()["error"]["code"]


# ---------------------------------------------------------------- classify


async def test_classify_one_thread_completes_and_adds_only_the_ai_label(wb: Wb) -> None:
    freeze()
    r = await run_action(wb, "classify-emails", [T["priority_only"]], "uncategorized")
    assert r.status_code == 202, r.text
    body = r.json()
    assert len(body["runs"]) == 1 and body["archived"] == []
    run = body["runs"][0]
    assert run["status"] == "running" and run["skill"] == "classify-emails"
    advance(5)
    done = (await wb.get(f"/api/runs/{run['id']}")).json()
    assert done["status"] == "completed" and done["outcome"]["applied"] == 1
    assert "?finance" in names_of(wb, T["priority_only"]) and "finance" not in names_of(wb, T["priority_only"])


async def test_classify_sends_the_last_message_the_rules_and_the_run_args(wb: Wb) -> None:
    rec = install_recorder(wb)
    r = await run_action(wb, "classify-emails", [T["quoted_history"], T["uncategorized_plain"]], "uncategorized")
    assert r.status_code == 202
    (job,) = rec.jobs
    assert job.kind == "skill" and job.skill == "classify-emails" and job.rules and "Categories" in job.rules.text
    texts = {t.id: t.text for t in job.threads}
    assert texts[T["uncategorized_plain"]] == "Are you free for lunch on Thursday?"
    assert "Can we move the review" not in (texts[T["quoted_history"]] or "")  # only the last message
    assert job.callback_url.endswith(f"/api/agent/runs/{job.run_id}/result")


async def test_done_rule_archives_an_exact_newest_done_from_anyone(wb: Wb) -> None:
    assert wb.gmail is not None
    wb.gmail.add_message("stranger_done", from_owner=False, text="Done", subject="From someone else")
    wb.gmail.add_message("stranger_near", from_owner=False, text="done.", subject="Not exact")
    rec = install_recorder(wb)
    ids = [
        T["done"],
        T["done_uppercase_quoted"],
        T["done_with_period"],
        T["all_done"],
        T["empty_owner_reply"],
        "stranger_done",
        "stranger_near",
    ]
    r = await run_action(wb, "classify-emails", ids, "uncategorized")
    assert r.status_code == 202, r.text
    body = r.json()
    archived = {a["thread_id"] for a in body["archived"] if a["status"] == "ok"}
    assert archived == {T["done"], T["done_uppercase_quoted"], "stranger_done"}
    assert INBOX not in {x for m in wb.gmail._threads[T["done"]] for x in m.label_ids}
    assert {T["done"], T["done_uppercase_quoted"], "stranger_done"} <= set(body["inbox_patch"]["removed_thread_ids"])
    assert {t.id for t in rec.jobs[0].threads} == {
        T["done_with_period"],
        T["all_done"],
        T["empty_owner_reply"],
        "stranger_near",
    }
    for kept in (T["done_with_period"], T["all_done"], T["empty_owner_reply"], "stranger_near"):
        assert INBOX in {x for m in wb.gmail._threads[kept] for x in m.label_ids}


async def test_done_rule_can_be_switched_off(wb: Wb) -> None:
    rules = (await wb.get("/api/classification")).json()
    body = {k: rules[k] for k in ("general", "categories", "archive_done", "allow_new_labels")}
    assert (await wb.send("PUT", "/api/classification", {**body, "archive_done": False})).status_code == 200
    rec = install_recorder(wb)
    r = await run_action(wb, "classify-emails", [T["done"]], "uncategorized")
    assert r.json()["archived"] == [] and [t.id for t in rec.jobs[0].threads] == [T["done"]]


async def test_classify_all_covers_every_uncategorized_thread_in_chunks_of_fifty(wb: Wb) -> None:
    assert wb.gmail is not None
    for n in range(120):
        wb.gmail.add_message(f"bulk{n}", from_owner=False, text=f"message {n}", subject=f"Bulk {n}")
    uncategorized = next(s for s in (await wb.inbox())["sections"] if s["key"] == "uncategorized")["thread_ids"]
    rec = install_recorder(wb)
    r = await wb.post("/api/classify-all")
    assert r.status_code == 202, r.text
    body = r.json()
    archived = {a["thread_id"] for a in body["archived"] if a["status"] == "ok"}
    assert archived == {T["done"], T["done_uppercase_quoted"]}
    sent = [t.id for job in rec.jobs for t in job.threads]
    assert set(sent) == set(uncategorized) - archived and len(sent) == len(set(sent))
    # The one that gives orders to an AI shares no run.
    assert [len(job.threads) for job in rec.jobs] == [50, 50, len(sent) - 101, 1] and len(body["runs"]) == 4
    assert [t.id for t in rec.jobs[-1].threads] == [T["injection"]]
    assert all(job.skill == "classify-all-emails" for job in rec.jobs)


async def test_classify_all_with_nothing_to_classify_starts_no_run(wb: Wb) -> None:
    ids = next(s for s in (await wb.inbox())["sections"] if s["key"] == "uncategorized")["thread_ids"]
    assert (await wb.post("/api/threads/archive", {"thread_ids": ids})).status_code == 200
    r = await wb.post("/api/classify-all")
    assert r.status_code == 202 and r.json()["runs"] == []


async def test_classify_all_refuses_a_partial_sync_and_disabled_runner_archives_nothing(make_wb: WbFactory) -> None:
    wb = await make_wb(runner_mode="disabled")
    r = await wb.post("/api/classify-all")
    assert error_code(r) == (502, "runner_unavailable")
    assert INBOX in {x for m in wb.gmail._threads[T["done"]] for x in m.label_ids}  # type: ignore[union-attr]
    real = await make_wb(gmail_mode="real", real_fake_gmail=True)
    assert error_code(await real.post("/api/classify-all"))[1] == "mail_not_loaded"  # never synced


# ---------------------------------------------------------------- the server re-checks the request


async def test_classify_is_refused_outside_uncategorized_and_for_foreign_threads(wb: Wb) -> None:
    r = await run_action(wb, "classify-emails", [T["news"]], wb.lid("news"))
    assert error_code(r) == (422, "action_not_allowed_here")
    r = await run_action(wb, "classify-emails", [T["news"]], "uncategorized")  # t01 is not in Uncategorized
    assert error_code(r) == (422, "action_not_allowed_here")
    r = await run_action(wb, "classify-emails", [T["archived"]], "uncategorized")
    assert error_code(r) == (422, "action_not_allowed_here")
    r = await run_action(wb, "classify-emails", [T["uncategorized_plain"]], "no-such-section")
    assert error_code(r) == (422, "action_not_allowed_here")
    r = await run_action(wb, "classify-emails", [T["uncategorized_plain"], T["news"]], "uncategorized")  # a mix
    assert error_code(r) == (422, "action_not_allowed_here")
    r = await run_action(wb, "classify-emails", [T["uncategorized_plain"], T["archived"]], "uncategorized")
    assert error_code(r) == (422, "action_not_allowed_here")


async def test_builtin_draft_deleted_and_top_bar_actions_are_refused(wb: Wb) -> None:
    for key in ("reply", "forward", "confirm-classification", "classify-all"):
        r = await run_action(wb, key, [T["uncategorized_plain"]], "uncategorized")
        assert error_code(r) == (422, "action_not_allowed_here"), key
    r = await run_action(wb, "update-workflowy", [T["uncategorized_plain"]], "uncategorized")  # a draft
    assert error_code(r) == (422, "action_not_allowed_here")
    r = await run_action(
        wb, "list-job-postings", [T["uncategorized_plain"]], "uncategorized"
    )  # labels starting with job
    assert error_code(r) == (422, "action_not_allowed_here")
    gone = await wb.post(
        "/api/actions",
        {
            "label": "Gone",
            "icon": "star",
            "skill": "gone",
            "extra_prompt": "",
            "input_mode": "ref",
            "visibility": {"type": "all"},
            "draft": False,
        },
    )
    action_id = gone.json()["id"]
    assert (await wb.send("DELETE", f"/api/actions/{action_id}")).status_code == 204
    r = await wb.post(
        f"/api/actions/{action_id}/run", {"thread_ids": [T["uncategorized_plain"]], "section_key": "uncategorized"}
    )
    assert r.status_code == 404
    r = await wb.post(
        "/api/actions/00000000-0000-4000-8000-000000000000/run", {"thread_ids": ["t01"], "section_key": "uncategorized"}
    )
    assert r.status_code == 404


async def test_run_refuses_a_thread_that_left_the_inbox(wb: Wb) -> None:
    assert wb.gmail is not None
    assert (await wb.post("/api/threads/archive", {"thread_ids": [T["uncategorized_plain"]]})).status_code == 200
    r = await run_action(wb, "classify-emails", [T["uncategorized_plain"]], "uncategorized")
    assert error_code(r) == (422, "action_not_allowed_here")


# ---------------------------------------------------------------- custom skill actions


async def make_action(wb: Wb, **over: Any) -> str:
    body = {
        "label": "Custom",
        "icon": "star",
        "skill": "my-custom-skill",
        "extra_prompt": "Be brief.",
        "input_mode": "full_thread",
        "visibility": {"type": "all"},
        "draft": False,
        **over,
    }
    r = await wb.post("/api/actions", body)
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def test_custom_action_passes_mode_prompt_and_thread_text(wb: Wb) -> None:
    rec = install_recorder(wb)
    section = "uncategorized"
    for mode in ("full_thread", "last_message", "ref"):
        action_id = await make_action(wb, input_mode=mode, label=f"Custom {mode}")
        r = await wb.post(
            f"/api/actions/{action_id}/run", {"thread_ids": [T["quoted_history"]], "section_key": section}
        )
        assert r.status_code == 202, r.text
        job = rec.jobs[-1]
        assert job.skill == "my-custom-skill" and job.extra_prompt == "Be brief." and job.kind == "skill"
        (thread,) = job.threads
        if mode == "ref":
            assert thread.text is None
        elif mode == "last_message":
            assert thread.text and "Can we move the review" not in thread.text
        else:
            assert thread.text and "Can we move the review to Friday?" in thread.text and "From:" in thread.text
        assert thread.subject == "Schedule change"


async def test_custom_action_visibility_is_rechecked(wb: Wb) -> None:
    action_id = await make_action(wb, visibility={"type": "label_prefix", "prefix": "job"})
    r = await wb.post(
        f"/api/actions/{action_id}/run", {"thread_ids": [T["uncategorized_plain"]], "section_key": "uncategorized"}
    )
    assert error_code(r) == (422, "action_not_allowed_here")
    r = await wb.post(
        f"/api/actions/{action_id}/run", {"thread_ids": [T["job_digest"]], "section_key": wb.lid("job-hunt")}
    )
    assert r.status_code == 202
    arguments = await wb.post(
        f"/api/actions/{action_id}/run",
        {"thread_ids": [T["job_digest"]], "section_key": wb.lid("job-hunt"), "args": {"mode": "full"}},
    )
    assert error_code(arguments) == (422, "validation_error")


async def test_one_active_run_per_thread_and_action(wb: Wb) -> None:
    install_recorder(wb)
    first = await run_action(wb, "classify-emails", [T["uncategorized_plain"]], "uncategorized")
    second = await run_action(wb, "classify-emails", [T["uncategorized_plain"]], "uncategorized")
    assert first.json()["runs"][0]["id"] == second.json()["runs"][0]["id"]


# ---------------------------------------------------------------- organize


async def test_organize_run_sends_a_self_reply_and_the_stage_becomes_copy(wb: Wb) -> None:
    freeze()
    rec = install_recorder(wb)
    r = await run_action(wb, "organize-hierarchy", [T["uncategorized_plain"]], "uncategorized")
    assert r.status_code == 202, r.text
    assert "Are you free for lunch" in (rec.jobs[0].threads[0].text or "")
    assert rec.jobs[0].skill == "personal-skills:organize-hierarchy"
    wb.app.state.runner = type(rec).__mro__[1]("callback")  # back to the plain fake: it completes by itself
    advance(5)
    run = (await wb.get(f"/api/runs/{r.json()['runs'][0]['id']}")).json()
    assert run["status"] == "completed"
    assert wb.gmail is not None
    last = wb.gmail._threads[T["uncategorized_plain"]][-1]
    assert (last.sent_by_owner and last.to == (OWNER_ADDRESS,)) or OWNER_ADDRESS in last.to[0]
    assert (last.plain or "").startswith("Organized hierarchy:")
    thread = (await wb.inbox())["threads"][T["uncategorized_plain"]]
    assert thread["organize_stage"] == "copy" and "Lunch on Thursday" in thread["organize_text"]


async def test_organize_in_copy_stage_is_refused_and_a_newer_reply_resets_it(wb: Wb) -> None:
    r = await run_action(wb, "organize-hierarchy", [T["organized_copy"]], wb.lid("finance"))
    assert error_code(r) == (422, "action_not_allowed_here")
    r = await run_action(wb, "organize-hierarchy", [T["organized_then_newer"]], wb.lid("finance"))
    assert r.status_code == 202


async def test_organize_bulk_makes_one_run_per_thread(wb: Wb) -> None:
    rec = install_recorder(wb)
    r = await run_action(
        wb,
        "organize-hierarchy",
        [T["uncategorized_plain"], T["no_subject"] if False else T["quoted_history"]],
        "uncategorized",
    )
    assert r.status_code == 202 and len(r.json()["runs"]) == 2 and [len(j.threads) for j in rec.jobs] == [1, 1]


# ---------------------------------------------------------------- apply to jobs


async def apply(wb: Wb, thread_id: str, section: str, args: Any = None) -> Any:
    for active in (await wb.get("/api/runs?active=true")).json():  # one active run per thread and action
        await wb.post(f"/api/runs/{active['id']}/cancel")
    extra = {} if args is None else {"args": args}
    return await run_action(wb, "apply-to-jobs", [thread_id], section, **extra)


async def test_apply_is_forced_only_in_confirmed_job_sections(wb: Wb) -> None:
    job = wb.lid("job-hunt")
    assert (await apply(wb, T["job_ai_single"], wb.lid("?job-hunt"), {"mode": "full"})).status_code == 422
    r = await apply(wb, T["job_digest"], wb.lid("news"), {"mode": "full", "threshold": 7})
    assert error_code(r) == (422, "action_not_allowed_here")
    assert (await apply(wb, T["job_digest"], job, {"mode": "full", "threshold": 7})).status_code == 202
    # after Confirm, the thread is in job-hunt and apply works
    await wb.post(
        "/api/threads/confirm", {"items": [{"thread_id": T["job_ai_single"], "ai_label_id": wb.lid("?job-hunt")}]}
    )
    r = await apply(wb, T["job_ai_single"], job, {"mode": "full"})
    assert r.status_code == 202, r.text


async def test_apply_rules_follow_the_table(wb: Wb) -> None:
    job = wb.lid("job-hunt")
    rec = install_recorder(wb)
    assert error_code(await apply(wb, T["job_digest"], job)) == (422, "job_request_invalid")  # no args
    two = await run_action(
        wb, "apply-to-jobs", [T["job_digest"], T["job_with_postings_reply"]], job, args={"mode": "full"}
    )
    assert error_code(two) == (422, "job_request_invalid")
    # several known postings, nothing chosen: refused
    r = await apply(wb, T["job_with_postings_reply"], job, {"mode": "full"})
    assert error_code(r) == (422, "job_request_invalid") and "Choose jobs" in r.json()["error"]["message"]
    # a threshold allows a bulk apply; chosen jobs are fine; more than 10 is refused
    assert (await apply(wb, T["job_with_postings_reply"], job, {"mode": "full", "threshold": 8})).status_code == 202
    assert rec.jobs[-1].args == {"mode": "full", "threshold": 8} and rec.jobs[-1].limits.max_jobs == 10
    assert (
        await apply(wb, T["job_with_postings_reply"], job, {"mode": "full", "jobs": ["1", " Demo Engineer "]})
    ).status_code == 202
    assert rec.jobs[-1].args["jobs"] == ["1", "Demo Engineer"]
    eleven = [str(n) for n in range(1, 12)]
    assert (
        error_code(await apply(wb, T["job_digest"], job, {"mode": "full", "jobs": eleven}))[1] == "job_request_invalid"
    )
    # unknown number of postings: allowed, but the agent must stop and ask
    assert (await apply(wb, T["job_digest"], job, {"mode": "full"})).status_code == 202
    assert rec.jobs[-1].args["on_multiple"] == "stop_and_ask"
    # threshold bounds are the schema's
    assert error_code(await apply(wb, T["job_digest"], job, {"mode": "full", "threshold": 11}))[1] == "validation_error"


async def test_apply_steps(wb: Wb) -> None:
    job = wb.lid("job-hunt")
    rec = install_recorder(wb)
    assert (await apply(wb, T["job_digest"], job, {"mode": "step", "step": "demo_plans"})).status_code == 202
    assert (await apply(wb, T["job_digest"], job, {"mode": "step", "step": "fit_analysis"})).status_code == 202
    assert rec.jobs[0].args["step"] == "demo_plans"
    for bad in ({"mode": "step"}, {"mode": "step", "step": "no_such_step"}):
        assert error_code(await apply(wb, T["job_digest"], job, bad)) == (422, "job_request_invalid")


async def test_needs_input_shows_the_question_and_a_new_choice_starts_a_new_run(make_wb: WbFactory) -> None:
    wb = await make_wb(test_hooks=True)
    job = wb.lid("job-hunt")
    install_recorder(wb)
    first = (await apply(wb, T["job_digest"], job, {"mode": "full"})).json()["runs"][0]
    postings = [
        {"number": 1, "title": "A", "url": "https://jobs.example.com/a"},
        {"number": 2, "title": "B", "url": "https://jobs.example.com/b"},
    ]
    done = await wb.client.post(
        "/api/test/runner/complete",
        json={"run_id": first["id"], "status": "needs_input", "question": "Which job?", "postings": postings},
    )
    assert done.status_code == 200 and done.json()["status"] == "needs_input"
    shown = (await wb.get(f"/api/runs/{first['id']}")).json()
    assert shown["question"] == "Which job?" and [p["number"] for p in shown["postings"]] == [1, 2]
    second = (await apply(wb, T["job_digest"], job, {"mode": "full", "jobs": ["2"]})).json()["runs"][0]
    assert second["id"] != first["id"]
    assert (await wb.get(f"/api/runs/{first['id']}")).json()["status"] == "cancelled"


# ---------------------------------------------------------------- runs, cancel, timeouts, limits


async def test_run_queries_cancel_and_unknown(wb: Wb) -> None:
    install_recorder(wb)
    run = (await run_action(wb, "classify-emails", [T["uncategorized_plain"]], "uncategorized")).json()["runs"][0]
    assert [r["id"] for r in (await wb.get("/api/runs?active=true")).json()] == [run["id"]]
    assert (await wb.get("/api/runs/run_missing")).status_code == 404
    cancelled = await wb.post(f"/api/runs/{run['id']}/cancel")
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    assert (await wb.get("/api/runs?active=true")).json() == []
    assert (await wb.post(f"/api/runs/{run['id']}/cancel")).json()["status"] == "cancelled"  # repeating is harmless
    freeze()
    other = (await run_action(wb, "classify-emails", [T["quoted_history"]], "uncategorized")).json()["runs"][0]
    wb.app.state.runner = FakeRunner("callback")
    advance(5)
    assert (await wb.get(f"/api/runs/{other['id']}")).json()["status"] == "completed"
    assert error_code(await wb.post(f"/api/runs/{other['id']}/cancel")) == (409, "run_not_active")
    assert (await wb.post("/api/runs/run_missing/cancel")).status_code == 404
    assert len((await wb.get("/api/runs")).json()) == 2


async def test_runner_disabled_and_unavailable(make_wb: WbFactory) -> None:
    wb = await make_wb(runner_mode="disabled")
    r = await run_action(wb, "classify-emails", [T["uncategorized_plain"]], "uncategorized")
    assert error_code(r) == (502, "runner_unavailable")
    assert (await wb.get("/api/status")).json()["runner"]["state"] == "disabled"


async def test_timeout_becomes_unknown_and_never_completed(make_wb: WbFactory) -> None:
    wb = await make_wb(
        runner_mode="routine",
        env={"WINNOWBOX_CLAUDE": '{"fire_url": "https://routine.example.com/fire", "fire_token": "t"}'},
    )
    install_recorder(wb, name="routine", state="connected")
    freeze()
    run = (await run_action(wb, "classify-emails", [T["uncategorized_plain"]], "uncategorized")).json()["runs"][0]
    advance(21 * 60)
    got = (await wb.get(f"/api/runs/{run['id']}")).json()
    assert got["status"] == "unknown" and got["session_url"]


async def test_over_the_hourly_limit_a_run_is_accepted_and_queued(make_wb: WbFactory) -> None:
    wb = await make_wb(
        runner_mode="routine",
        env={
            "WINNOWBOX_CLAUDE": '{"fire_url": "https://routine.example.com/fire", "fire_token": "t"}',
        },
    )
    rec = install_recorder(wb, name="routine", state="connected")
    assert (
        await wb.send("PATCH", "/api/settings", {"runner_max_fires_per_hour": 1})
    ).status_code == 200  # the saved cap, not the env
    assert (await run_action(wb, "classify-emails", [T["uncategorized_plain"]], "uncategorized")).status_code == 202
    r = await run_action(wb, "classify-emails", [T["no_subject"] if False else T["quoted_history"]], "uncategorized")
    assert r.status_code == 202 and r.json()["runs"][0]["status"] == "queued"
    assert len(rec.jobs) == 1


async def test_skills_refresh_pipeline_steps_and_skill_list(wb: Wb) -> None:
    freeze()
    r = await wb.post("/api/skills/refresh")
    assert r.status_code == 202 and r.json()["kind"] == "list_skills"
    advance(5)
    assert (await wb.get(f"/api/runs/{r.json()['id']}")).json()["status"] == "completed"
    skills = (await wb.get("/api/skills")).json()
    assert skills["refreshed_at"] and "classify-emails" in [s["name"] for s in skills["skills"]]
    steps = (await wb.get("/api/pipeline-steps")).json()
    assert [s["position"] for s in steps] == [1, 2, 3, 4, 5, 6]


# ---------------------------------------------------------------- the agent API


async def agent_run(wb: Wb) -> tuple[dict[str, Any], str]:
    rec = install_recorder(wb)
    run = (
        await run_action(wb, "classify-emails", [T["uncategorized_plain"], T["quoted_history"]], "uncategorized")
    ).json()["runs"][0]
    return run, rec.jobs[-1].nonce


def classify_result(nonce: str, *items: tuple[str, str]) -> dict[str, Any]:
    return {
        "nonce": nonce,
        "status": "completed",
        "result": {"items": [{"thread_id": t, "label": lb, "reason": "r"} for t, lb in items]},
    }


async def test_callback_applies_the_ai_label_only_and_the_nonce_works_once(wb: Wb) -> None:
    assert wb.gmail is not None
    run, nonce = await agent_run(wb)
    path = f"/api/agent/runs/{run['id']}/result"
    assert (
        await wb.agent("POST", path, classify_result("wrong", (T["uncategorized_plain"], "news")))
    ).status_code == 401
    r = await wb.agent("POST", path, classify_result(nonce, (T["uncategorized_plain"], "news"), ("not-in-run", "news")))
    assert r.status_code == 204
    done = (await wb.get(f"/api/runs/{run['id']}")).json()
    assert done["status"] == "failed" and done["outcome"] == {
        "applied": 1,
        "failed": 1,
        "skipped": 1,
    }  # a rejected item is not applied
    assert "?news" in names_of(wb, T["uncategorized_plain"]) and "news" not in names_of(wb, T["uncategorized_plain"])
    again = await wb.agent("POST", path, classify_result(nonce, (T["uncategorized_plain"], "news")))
    assert error_code(again) == (409, "run_not_active")
    # the label change shows in the inbox
    assert (
        T["uncategorized_plain"]
        in next(s for s in (await wb.inbox())["sections"] if s["key"] == wb.lid("?news"))["thread_ids"]
    )


async def test_callback_rejects_unknown_labels_wrong_kinds_and_big_results(wb: Wb) -> None:
    run, nonce = await agent_run(wb)
    path = f"/api/agent/runs/{run['id']}/result"
    r = await wb.agent("POST", path, {"nonce": nonce, "status": "completed", "result": {"output_text": "hi"}})
    assert error_code(r) == (422, "result_invalid")
    assert (await wb.get(f"/api/runs/{run['id']}")).json()["status"] == "failed"
    run, nonce = await agent_run(wb)
    path = f"/api/agent/runs/{run['id']}/result"
    r = await wb.agent("POST", path, classify_result(nonce, *[(f"t{n}", "news") for n in range(101)]))
    assert r.status_code == 422  # over the 100-item cap
    r = await wb.agent("POST", "/api/agent/runs/run_missing/result", classify_result("x"))
    assert r.status_code == 404


async def test_callback_never_creates_a_real_label_or_sends_to_a_third_party(wb: Wb) -> None:
    assert wb.gmail is not None
    run, nonce = await agent_run(wb)
    r = await wb.agent(
        "POST", f"/api/agent/runs/{run['id']}/result", classify_result(nonce, (T["uncategorized_plain"], "invented"))
    )
    assert r.status_code == 204
    assert "invented" not in [lb.name for lb in wb.gmail._labels] and "?invented" not in [
        lb.name for lb in wb.gmail._labels
    ]
    assert (await wb.get(f"/api/runs/{run['id']}")).json()["status"] == "failed"


async def test_local_runner_job_queue(make_wb: WbFactory) -> None:
    wb = await make_wb(runner_mode="local")
    assert (await wb.agent("GET", "/api/agent/jobs/next")).status_code == 204
    run = (await run_action(wb, "classify-emails", [T["uncategorized_plain"]], "uncategorized")).json()["runs"][0]
    assert run["status"] == "queued"
    job = await wb.agent("GET", "/api/agent/jobs/next")
    assert job.status_code == 200 and job.json()["run_id"] == run["id"] and job.json()["skill"] == "classify-emails"
    assert (await wb.agent("GET", "/api/agent/jobs/next")).status_code == 204
    nonce = job.json()["nonce"]
    r = await wb.agent(
        "POST", f"/api/agent/runs/{run['id']}/result", classify_result(nonce, (T["uncategorized_plain"], "news"))
    )
    assert r.status_code == 204


# ---------------------------------------------------------------- what Claude may choose (issue: nothing could ever be picked)


async def test_classification_preview_and_run_rules_list_every_label_with_no_rules_written(wb: Wb) -> None:
    got = (await wb.get("/api/classification")).json()
    assert got["categories"] == []  # the owner has written nothing
    preview = got["preview"]
    assert "(none defined)" not in preview
    for name in ("news", "job-hunt", "finance", "receipts", "travel", "Family", "projects/alpha"):
        assert f"- {name}\n" in preview or f"- {name}:" in preview
    assert "?news" not in preview and "priority:" not in preview  # no AI labels, no excluded ones
    assert "judge it by its name" in preview
    rec = install_recorder(wb)
    r = await run_action(wb, "classify-emails", [T["uncategorized_plain"]], "uncategorized")
    assert r.status_code == 202, r.text
    assert rec.jobs[0].rules is not None and rec.jobs[0].rules.text == preview  # exactly what the page shows


async def test_written_details_appear_next_to_their_label(wb: Wb) -> None:
    cats = [{"label": "news", "description": "Headlines and briefings", "keywords": ["brief"], "examples": []}]
    body = {"general": "", "categories": cats, "archive_done": True, "allow_new_labels": False}
    preview = (await wb.send("PUT", "/api/classification", body)).json()["preview"]
    assert "- news: Headlines and briefings" in preview and "Keywords: brief" in preview and "- finance\n" in preview


async def test_classify_with_no_usable_label_starts_no_run_and_says_what_to_do(wb: Wb) -> None:
    assert wb.gmail is not None
    wb.gmail._labels = [lb for lb in wb.gmail._labels if lb.type == "system"]
    rec = install_recorder(wb)
    r = await run_action(wb, "classify-emails", [T["uncategorized_plain"]], "uncategorized")
    assert error_code(r) == (422, "validation_error")
    assert "Create a label first" in r.json()["error"]["message"]
    assert rec.jobs == []


async def test_list_postings_on_several_emails_starts_one_run_per_email(wb: Wb) -> None:
    recorder = install_recorder(wb)
    ids = [T["job_digest"], T["job_with_postings_reply"]]
    r = await run_action(wb, "list-job-postings", ids, wb.lid("job-hunt"))
    assert r.status_code == 202
    assert sorted(len(j.threads) for j in recorder.jobs) == [1, 1]
