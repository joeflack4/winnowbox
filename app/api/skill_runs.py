"""A library skill run on a model that has no tools (``app.runner.model``), while the person waits.

Nothing the answer says is stored. The run keeps its status, counts and email ids; not even subjects. The answer
goes back in the response to the click that asked for it (``app/api/actions.py`` adds it after the idempotency layer
has stored the rest), so a repeat of the request, or a page that was closed, gets the run without it.

No database connection is held while Gmail or the model is waited for: each step opens a short one of the person's
own. The request has one deadline, and only ``MAX_AT_ONCE`` of them are answered at a time.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, replace
from functools import partial
from typing import Any

from fastapi import Request
from psycopg import AsyncConnection
from psycopg.errors import UniqueViolation

from app import skill_library
from app.ai.base import LlmRefused
from app.ai.hosted import HostedProvider
from app.ai.local import LocalProvider
from app.ai.places import Places
from app.ai.who import who_answers
from app.api import local_jobs
from app.api.common import own_connection
from app.api.images import off_loop
from app.api.local_skill import drop_earlier, make_job
from app.core import clock
from app.core.config import Config
from app.core.errors import ApiError
from app.domain.models import ActionDef, Run, RunOutcome
from app.domain.text import message_text
from app.fresh_start.detect import gives_instructions
from app.fresh_start.llm import (
    FakeProvider,
    LlmBusy,
    LlmDailyLimit,
    LlmDown,
    LlmError,
    LlmNotConfigured,
    LlmOutOfCredit,
    LlmProvider,
)
from app.gmail.base import GmailMessage, GmailThread
from app.runner.base import JobSpec, JobThread
from app.runner.jobspec import build_job_spec, hash_nonce, library_text, make_nonce, new_run_id
from app.runner.model import MAX_ANSWER_TOKENS, MODEL_MIN_SECONDS, ModelRunner, SkillStandIn, model_request
from app.runner.store import build_result_json, fetch_run, transition
from app.skill_library.answers import AnswerInvalid

__all__ = ["MAX_AT_ONCE", "ai_changed", "model_runner", "one_of_few", "place_for", "run_now", "too_slow", "who_label"]

logger = logging.getLogger("winnowbox.skills")

#: Skills being answered at once in the whole app.
MAX_AT_ONCE = 2
#: Of a subject, as much as is sent (a stranger writes it).
MAX_SUBJECT_CHARS = 500
#: How much of one message's source (plain or HTML) is read, and of all the messages of one run together.
MAX_SOURCE_CHARS = 200_000
MAX_RUN_SOURCE_CHARS = 2_000_000

_FAILURES: tuple[tuple[type[LlmError], str], ...] = (
    (LlmNotConfigured, "ai_not_configured"),
    (LlmOutOfCredit, "ai_out_of_credit"),
    (LlmBusy, "ai_busy"),
    (LlmDailyLimit, "ai_busy"),  # reserved before the run is recorded, so this is not expected
    (LlmDown, "ai_down"),
)


async def model_runner(request: Request, conn: AsyncConnection[Any] | None = None) -> ModelRunner | None:
    """The tool-less model that answers this person's library skills (``app.ai.who``). ``None``: nobody is chosen
    and there is none to use, so library skills go as they did before (the sample's written answers, or nothing).

    Somebody who did choose gets that one and no other, also when it can't answer: then the run says so."""
    who = await who_answers(request, "skill", conn)
    if who.blocked:
        return None
    provider: LlmProvider = who.provider
    if who.mode == "none":
        if not provider.available:
            return None
        if isinstance(provider, FakeProvider):  # the keyword sorter only sorts
            provider = SkillStandIn()
    return ModelRunner(provider, own=who.own, passes_on=who.passes_on)


def ai_changed() -> ApiError:
    """Said before anything is sent to a model."""
    message = "Who answers has changed since this was started, so nothing more was sent. Run it again."
    return ApiError(422, "action_not_allowed_here", message)


def who_label(model: ModelRunner | None) -> str:
    """Who answers, as said to the browser: whose account and which company. A repeat that sends back another one
    is refused, so a changed choice or a withdrawn agreement stops the rest of a click."""
    if model is None:
        return "none"
    if isinstance(model.provider, HostedProvider) and model.provider.version is not None:
        return f"hosted:{model.provider.version}"  # the text agreed to names the model too
    return f"{'own' if model.own else 'winnowbox'}:{model.provider.name}"


def place_for(request: Request, model: ModelRunner) -> AbstractContextManager[None]:
    """One of the places for a skill being answered (``app/ai/places.py``). Own accounts and the hosted AI give each
    person one place at a time, out of a few for all of them; the owner's places on the deployment's model are apart,
    so nobody can fill them."""
    accounts = request.app.state.ai
    user = request.state.user
    if not model.own and user.is_owner:
        return one_of_few(request)
    places: Places = accounts.places if model.own else accounts.hosted_places
    return places.one(user.id)


@contextmanager
def one_of_few(request: Request) -> Iterator[None]:
    """Holds one of the ``MAX_AT_ONCE`` places for as long as a skill is being answered, or refuses."""
    state = request.app.state
    busy = getattr(state, "skills_being_answered", 0)
    if busy >= MAX_AT_ONCE:
        message = f"{MAX_AT_ONCE} skills are already running. Try again when one has finished."
        raise ApiError(429, "rate_limited", message)
    state.skills_being_answered = busy + 1
    try:
        yield
    finally:
        state.skills_being_answered -= 1


def too_slow() -> ApiError:
    """Said before the model is asked, so nothing was sent and nothing was taken."""
    message = "Reading the emails took too long to still ask the AI. Try again, with fewer emails."
    return ApiError(502, "gmail_unavailable", message)


def _capped(message: GmailMessage, limit: int) -> tuple[GmailMessage, bool]:
    """``message`` with no more than ``limit`` characters of source, and whether that left any out."""
    plain, html = message.plain, message.html
    read = plain if plain is not None and plain.strip() else html
    if read is None or len(read) <= limit:
        return message, False
    return replace(message, plain=None if plain is None else plain[:limit], html=html and html[:limit]), True


@dataclass(frozen=True)
class _Prepared:
    inputs: list[JobThread]
    flagged: list[str]
    cut: list[str]
    later: list[str]
    """Emails that didn't fit this call's text: for the next one."""


def _prepare(skill: skill_library.Skill, threads: list[tuple[JobThread, GmailThread]]) -> _Prepared:
    """Everything that reads the mail, each message once. Slow on big emails: for the parsing threads."""
    count = sum(len(thread.messages) for _, thread in threads)
    limit = min(MAX_SOURCE_CHARS, MAX_RUN_SOURCE_CHARS // max(count, 1))
    read = []
    flagged, shortened = [], []
    for job, thread in threads:
        capped = [_capped(m, limit) for m in thread.messages]
        messages = tuple(m for m, _ in capped)
        parsed = [message_text(m) for m in messages]
        sent = capped if skill.whole_conversation else capped[-1:]
        if any(was_cut for _, was_cut in sent):
            shortened.append(job.id)
        if gives_instructions(
            *(x for m, p in zip(messages, parsed, strict=True) for x in (m.from_, m.subject, p.text))
        ):
            flagged.append(job.id)
        read.append((job, replace(thread, messages=messages), parsed))
    # One request. A thread that gives orders is never in it with any other: the unflagged ones go, or else the first
    # flagged one by itself. (Who wrote its newest message says nothing about who gave the orders.) The rest are named
    # to the person, to run on their own.
    group = [r for r in read if r[0].id not in flagged] or read[:1]
    inputs: list[JobThread] = []
    cut: list[str] = []
    later: list[str] = []
    size = 0
    for job, thread, parsed in group:
        # Whole, or for the next call: only an email too big for a call of its own is cut.
        text, too_long = library_text(skill, thread, 1, parsed)
        subject = job.subject[:MAX_SUBJECT_CHARS]
        if inputs and size + len(text) + len(subject) > skill_library.MAX_TEXT_CHARS:
            later.append(job.id)
            continue
        size += len(text) + len(subject)
        inputs.append(
            JobThread(id=job.id, subject=subject, last_message_from_owner=job.last_message_from_owner, text=text)
        )
        if too_long or job.id in shortened:
            cut.append(job.id)
    return _Prepared(inputs, flagged, cut, later)


#: What a person is told when the hosted AI won't take a request (``app/ai/hosted.py``). Nothing was sent.
_HOSTED_REFUSALS = {
    "person": "Today's limit for Winnowbox's hosted AI is used up. Use your own AI (Settings), or try again tomorrow.",
    "everyone": "Winnowbox's hosted AI has reached today's limit for everyone. Use your own AI (Settings), "
    "or try again tomorrow.",
    "busy": "Too many of your requests are running. Try again when one has finished.",
    "off": "Winnowbox's hosted AI is switched off for your account.",
}


async def _start(
    request: Request, action: ActionDef, ids: list[str], run_id: str, runner: ModelRunner, job: JobSpec, *, ai: str
) -> Run | None:
    """Record the run. On the hosted AI its cost is reserved in the same transaction: a refused or repeated run
    takes nothing. ``None``: go on and ask. A run: this is already being answered."""
    now = clock.now()
    refused: str | None = None
    hosted = runner.provider if isinstance(runner.provider, HostedProvider) else None
    async with own_connection(request) as conn:
        try:
            # "applying": held by this request. No queue fires it and no callback can report on it, and if this
            # instance dies it becomes "unknown". No subjects are stored.
            await conn.execute(
                "insert into runs (id, action_id, kind, status, thread_ids, thread_subjects, args, nonce_hash,"
                " created_at, started_at, updated_at, ai)"
                " values (%s, %s, 'skill', 'applying', %s, '{}', '{}', %s, %s, %s, %s, %s)",
                (run_id, action.id, ids, hash_nonce(make_nonce()), now, now, now, ai),
            )
            for thread_id in sorted(ids):
                await conn.execute(
                    "insert into run_threads (run_id, thread_id, action_id) values (%s, %s, %s)",
                    (run_id, thread_id, action.id),
                )
            if hosted is not None:
                system, user, schema = model_request(job)
                try:
                    refused = await hosted.reserve(
                        conn, system=system, user=user, schema=schema, max_tokens=MAX_ANSWER_TOKENS
                    )
                except LlmRefused:
                    refused = "too_big"
            if refused:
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
    if refused and hosted is not None:
        if refused == "too_big":
            message = "These emails are too long to send to the AI in one go. Run it on fewer of them."
            raise ApiError(422, "validation_error", message)
        await hosted.refused(refused)  # tells the owner when it is everyone's limit
        raise ApiError(429, "rate_limited", _HOSTED_REFUSALS[refused])
    return None


async def _finish(request: Request, run_id: str, *, outcome: RunOutcome | None, error: str | None) -> Run:
    """End the run."""
    async with own_connection(request) as conn:
        stored = await transition(
            conn,
            run_id,
            from_statuses=("applying",),
            to_status="completed" if outcome is not None else "failed",
            now=clock.now(),
            result=build_result_json(outcome=outcome, not_kept=outcome is not None),
            error_code=error,
            finish=True,
        )
        run = stored or await fetch_run(conn, run_id)
    assert run is not None
    return run


async def run_now(
    request: Request,
    config: Config,
    runner: ModelRunner,
    skill: skill_library.Skill,
    action: ActionDef,
    threads: list[tuple[JobThread, GmailThread]],
    deadline: float,
) -> tuple[Run, list[str]]:
    """Ask the model about ``threads`` in one call and finish the run, by ``deadline`` (``time.monotonic``). The
    answer is left in ``request.state.skill_answers``. Also returns the emails that didn't fit and are not in the
    run."""
    try:
        async with asyncio.timeout(deadline - time.monotonic() - MODEL_MIN_SECONDS):
            prepared = await off_loop(partial(_prepare, skill, threads))
    except TimeoutError:
        raise too_slow() from None
    if deadline - time.monotonic() < MODEL_MIN_SECONDS:
        raise too_slow()
    inputs = prepared.inputs
    sent = [t.id for t in inputs]
    ids = [job.id for job, _ in threads if job.id not in prepared.later]
    left_out = [t for t in ids if t not in sent]

    # Reading the emails took a while: ask again who answers, and whether the key is still there, before sending.
    current = await model_runner(request)
    if current is None or who_label(current) != who_label(runner):
        raise ai_changed()
    runner = current
    local = isinstance(runner.provider, LocalProvider)
    if local:  # a job still waiting for these emails is dropped: the person asked again
        await drop_earlier(request, action.id, ids)
        async with own_connection(request) as conn:
            if await local_jobs.full(conn, now=clock.now()):
                raise ApiError(429, "rate_limited", local_jobs.FULL)
    run_id = new_run_id()
    job: JobSpec = build_job_spec(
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
    found = await _start(request, action, ids, run_id, runner, job, ai=who_label(runner))
    if found is not None:
        return found, prepared.later

    answer: dict[str, Any] | None = None
    error: str | None = None
    try:
        if local:  # the person's browser asks the model: the run waits for what it brings back
            run = await make_job(request, skill, job, prepared.flagged, prepared.cut, left_out, threads)
            return run, prepared.later
        answer = await runner.answer(job, seconds=deadline - time.monotonic())
    except LlmError as exc:
        error = next(code for kind, code in _FAILURES if isinstance(exc, kind))
    except AnswerInvalid:
        error = "result_invalid"
    except Exception as exc:
        logger.error("skill run failed: %s", type(exc).__name__)  # never its words: they could quote mail
        error = "unexpected"
    except BaseException:  # the request is being cancelled: still don't leave the run in progress
        await asyncio.shield(_finish(request, run_id, outcome=None, error="unexpected"))
        raise
    finally:
        if isinstance(runner.provider, HostedProvider):
            await asyncio.shield(runner.provider.release())  # nothing is left to give back once it was asked

    outcome = RunOutcome(applied=len(sent), skipped=len(left_out), failed=0) if answer is not None else None
    run = await _finish(request, run_id, outcome=outcome, error=error)
    if answer is not None:
        answer |= {
            "type": skill.answer,
            "read": len(sent),
            "example": runner.stand_in,
            "flagged_thread_ids": prepared.flagged,
            "cut_thread_ids": prepared.cut,
            "left_out_thread_ids": left_out,
        }
        subjects = {job.id: job.subject for job, _ in threads}
        request.state.skill_answers = {run.id: (answer, [subjects[t] for t in run.thread_ids])}
    return run, prepared.later
