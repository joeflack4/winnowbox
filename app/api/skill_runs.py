"""A library skill run on a model that has no tools (``app.runner.model``), while the person waits.

Nothing the answer says is stored. The run keeps its status, counts and email ids; not even subjects. The answer
goes back in the response to the click that asked for it (``app/api/actions.py`` adds it after the idempotency layer
has stored the rest), so a repeat of the request, or a page that was closed, gets the run without it.
"""

from __future__ import annotations

from typing import Any

from fastapi import Request
from psycopg.errors import UniqueViolation

from app import skill_library
from app.api.common import release
from app.core import alerts, clock
from app.core.config import Config
from app.core.errors import ApiError
from app.domain.models import ActionDef, Run, RunOutcome, address_key
from app.domain.text import message_text
from app.fresh_start.detect import call_groups, gives_instructions
from app.fresh_start.llm import (
    FakeProvider,
    LlmBusy,
    LlmDown,
    LlmError,
    LlmNotConfigured,
    LlmOutOfCredit,
    LlmProvider,
    make_provider,
)
from app.gmail.base import GmailThread
from app.runner.base import JobThread
from app.runner.jobspec import build_job_spec, hash_nonce, library_text, make_nonce, new_run_id
from app.runner.model import ModelRunner, SkillStandIn
from app.runner.store import build_result_json, fetch_run, transition
from app.skill_library.answers import AnswerInvalid

__all__ = ["model_runner", "run_now"]

_FAILURES: tuple[tuple[type[LlmError], str], ...] = (
    (LlmNotConfigured, "ai_not_configured"),
    (LlmOutOfCredit, "ai_out_of_credit"),
    (LlmBusy, "ai_busy"),
    (LlmDown, "ai_down"),
)


def model_runner(request: Request, config: Config) -> ModelRunner | None:
    """The tool-less model, when ``SKILLS_AI`` is on and this is the owner (``config_for`` turns it off for
    everyone else) and there is a model to ask. ``None``: library skills go as they did before."""
    if not config.skills_ai or getattr(request.state, "mailbox", None) is not None:
        return None
    state = request.app.state
    provider: LlmProvider | None = getattr(state, "llm", None)
    if provider is None:  # the same one Fresh Start uses
        provider = state.llm = make_provider(state.config)
    if isinstance(provider, FakeProvider):  # the keyword sorter only sorts
        provider = SkillStandIn()
    return ModelRunner(provider) if provider.available else None


def _units(inputs: list[JobThread]) -> int:
    """What the run takes of everyone's daily AI limit, shared with Fresh Start: its pass 2 reads about 2,000
    characters of an email and counts it as 4."""
    return max(4, sum(len(t.text or "") for t in inputs) // 500)


async def run_now(
    request: Request,
    conn: Any,
    config: Config,
    runner: ModelRunner,
    skill: skill_library.Skill,
    action: ActionDef,
    threads: list[tuple[JobThread, GmailThread]],
) -> Run:
    """Ask the model about ``threads`` and finish the run. The answer is left in ``request.state.skill_answers``."""
    mail = {job.id: thread for job, thread in threads}
    flagged = [
        t
        for t, thread in mail.items()
        if gives_instructions(*(x for m in thread.messages for x in (m.from_, m.subject, message_text(m).text)))
    ]
    # One request. An email that gives orders is never in it with another sender's email: the unflagged ones go,
    # or else one sender's flagged ones. The rest are named to the person, to run on their own.
    emails = [(address_key(mail[job.id].last_message.from_), job.id in flagged) for job, _ in threads]
    groups = call_groups(emails)
    group = next((g for g in groups if not emails[g[0]][1]), groups[0])
    inputs = [
        JobThread(
            id=threads[i][0].id,
            subject=threads[i][0].subject,
            last_message_from_owner=threads[i][0].last_message_from_owner,
            text=library_text(skill, threads[i][1], len(group))[0],
        )
        for i in group
    ]
    sent = [t.id for t in inputs]
    ids = list(mail)
    left_out = [t for t in ids if t not in sent]
    run_id, now = new_run_id(), clock.now()

    # The run and what it takes of the day's limits, together: a refused or repeated run takes nothing.
    await release(conn)
    refused = False
    try:
        # "applying": held by this request. No queue fires it and no callback can report on it, and if this
        # instance dies it becomes "unknown". No subjects are stored.
        await conn.execute(
            "insert into runs (id, action_id, kind, status, thread_ids, thread_subjects, args, nonce_hash,"
            " created_at, started_at, updated_at) values (%s, %s, 'skill', 'applying', %s, '{}', '{}', %s, %s, %s, %s)",
            (run_id, action.id, ids, hash_nonce(make_nonce()), now, now, now),
        )
        for thread_id in sorted(ids):
            await conn.execute(
                "insert into run_threads (run_id, thread_id, action_id) values (%s, %s, %s)",
                (run_id, thread_id, action.id),
            )
        day, units = now.date(), _units(inputs)
        cur = await conn.execute("select skill_take_run(%s, %s) as ok", (day, config.skills_daily_limit))
        ok = (await cur.fetchone())["ok"]
        if ok:
            cur = await conn.execute(
                "select fresh_start_take_units(%s, %s, %s) as taken", (day, units, config.fresh_start_daily_limit)
            )
            ok = (await cur.fetchone())["taken"] == units
        if not ok:
            refused = True
            await conn.rollback()
        else:
            await conn.commit()
    except UniqueViolation:  # already being answered: that run, without a second request to the model
        await conn.rollback()
        cur = await conn.execute(
            "select run_id from run_threads where active and action_id = %s and thread_id = any(%s) limit 1",
            (action.id, ids),
        )
        row = await cur.fetchone()
        found = None if row is None else await fetch_run(conn, row["run_id"])
        if found is None:
            raise ApiError(409, "run_active", "That skill is already running on this email") from None
        return found
    if refused:
        await alerts.daily_limit(request.app.state.pool, cap=config.fresh_start_daily_limit, now=now, refused=True)
        raise ApiError(429, "rate_limited", "Today's AI limit is used up. Try again tomorrow.")

    job = build_job_spec(
        run_id=run_id,
        nonce="",
        kind="skill",
        action=action,
        args=None,
        threads=inputs,
        rules=None,
        delivery="callback",
        public_base_url=config.public_base_url,
    )
    answer: dict[str, Any] | None = None
    error: str | None = None
    try:
        answer = await runner.answer(job)
    except LlmError as exc:
        error = next(code for kind, code in _FAILURES if isinstance(exc, kind))
        if not exc.maybe_spent:  # nothing was charged: the day gets its units back
            await conn.execute("select fresh_start_return_units(%s, %s)", (now.date(), units))
    except AnswerInvalid:
        error = "result_invalid"

    done = clock.now()
    outcome = RunOutcome(applied=len(sent), skipped=len(left_out), failed=0) if answer is not None else None
    stored = await transition(
        conn,
        run_id,
        from_statuses=("applying",),
        to_status="completed" if answer is not None else "failed",
        now=done,
        result=build_result_json(outcome=outcome, not_kept=answer is not None),
        error_code=error,
        finish=True,
    )
    await conn.commit()
    run = stored or await fetch_run(conn, run_id)
    assert run is not None
    if answer is not None:
        answer |= {
            "type": skill.answer,
            "read": len(sent),
            "example": runner.stand_in,
            "flagged_thread_ids": flagged,
            "cut_thread_ids": [t for t in sent if library_text(skill, mail[t], len(sent))[1]],
            "left_out_thread_ids": left_out,
        }
        subjects = {job.id: job.subject for job, _ in threads}
        request.state.skill_answers = {run.id: (answer, [subjects[t] for t in run.thread_ids])}
    return run
