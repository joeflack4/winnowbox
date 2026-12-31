"""Moving a run forward: collect, pass 1, pass 2. Plain Python on rows in Postgres.

``step`` does a bounded part of the work, because Cloud Run gives no CPU between requests: the browser calls it
until the run is done. One ``step`` at a time holds the run (a lease). Inside it, up to three batches are read side
by side, and each is saved as it ends. No database connection is open while Gmail or the model is asked.

1. **Collect** lists the IDs of emails without a label. Their senders and subjects are read a hundred at a time, just
   before they are needed: Gmail allows about 100 a minute, so reading 3,000 first would take half an hour.
2. **Pass 1** judges 25 emails at a time by sender and subject, emails of one sender together.
3. **Pass 2**, when the person chose it, judges the ones still unclear by the text of the newest message, 5 at a time.

An email that seems to give the model orders (``detect.py``) is marked, and is never in the same request as another
sender's email.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from uuid import UUID

from app.domain.models import address_key
from app.domain.text import message_text
from app.fresh_start import store
from app.fresh_start.detect import MAX_CHECKED, call_groups, gives_instructions
from app.fresh_start.labels import RunLabel
from app.fresh_start.learn import Lesson
from app.fresh_start.llm import (
    LlmBusy,
    LlmDailyLimit,
    LlmDown,
    LlmError,
    LlmNotConfigured,
    LlmOutOfCredit,
    LlmProvider,
)
from app.fresh_start.prompt import (
    MAX_SENDER,
    MAX_SUBJECT,
    EmailInput,
    answer_schema,
    build_prompt,
    clean_line,
    clean_text,
    read_answers,
)
from app.fresh_start.store import Batch, Db, Header, Limits
from app.gmail.base import GmailClient, GmailMessage, GmailNotFound, GmailUnavailable

__all__ = ["Worker", "read_excerpt", "step"]

logger = logging.getLogger("winnowbox.fresh_start")

MAX_PER_RUN = 3000
SIDE_BY_SIDE = 3
BATCH_SIZE: dict[store.Pass, int] = {1: 25, 2: 5}
HEADERS_AT_ONCE = 100
GMAIL_SIDE_BY_SIDE = 5
#: No new work starts after ``START_WITHIN`` seconds, and requests to the model end at about ``STEP_SECONDS``.
START_WITHIN = 8.0
STEP_SECONDS = 20.0
LEAST_MODEL_SECONDS = 6.0
GMAIL_SECONDS = 12.0
TEXTS_SECONDS = 6.0
#: Characters of a message that are parsed at all. Only the first 2,000 of the result are used.
MAX_PLAIN = 20_000
MAX_HTML = 100_000
monotonic = time.monotonic  # a module attribute so tests can move time

_REASONS: tuple[tuple[type[LlmError], str], ...] = (
    (LlmNotConfigured, "not_configured"),
    (LlmDailyLimit, "daily_limit"),
    (LlmOutOfCredit, "out_of_credit"),
    (LlmBusy, "busy"),
    (LlmDown, "provider_down"),
)


@dataclass(frozen=True, slots=True)
class Worker:
    """What a step needs. ``now`` is the request's time; the daily limit goes by its UTC date."""

    db: Db
    gmail: GmailClient
    provider: LlmProvider
    limits: Limits
    now: datetime
    check: Callable[[], Awaitable[str | None]] | None = None
    """Asked before anything is sent: why nothing may be (the choice changed, or the key is gone), or ``None``."""


async def step(w: Worker, run_id: UUID) -> None:
    """Do the next part of a run. Does nothing when it is finished or another step is working on it.

    A limit or a failing model pauses the run with the reason. A Gmail error is raised, after what was done is saved.
    """
    run = await store.take_lease(w.db, run_id)
    if run is None:
        return
    token: UUID = run["lease_token"]
    reason: str | None = None
    try:
        reason = await _work(w, run, token)
    finally:
        await store.release_lease(w.db, run_id, token, reason)


async def _work(w: Worker, run: store.Row, token: UUID) -> str | None:
    """Returns why the run must pause, or ``None``."""
    started = monotonic()
    deadline = started + START_WITHIN
    run_id: UUID = run["id"]
    labels = [RunLabel(x["name"], x["about"]) for x in run["labels"]]
    phase = run["phase"]
    if phase == "collecting":
        await _collect(w, run, token)
        phase = "pass1"
    if not w.provider.available:
        return "not_configured"
    if w.check is not None and (reason := await w.check()):
        return reason
    while monotonic() < deadline:
        c = await store.counts(w.db, run_id, w.limits)
        if c.listed and c.read < BATCH_SIZE[1] and c.demo_left > c.read:
            await _read_headers(w, run, min(HEADERS_AT_ONCE, c.demo_left - c.read), deadline)
            continue
        if c.read and c.demo_left:
            pass_no: store.Pass = 1
        elif c.unsure:  # also at the demo limit: these emails were counted already
            pass_no = 2
        elif c.read or c.listed:
            return "demo_limit"
        else:
            await store.set_phase(w.db, run_id, token, "ready", finished_at=w.now)
            return None
        if phase != f"pass{pass_no}":
            phase = f"pass{pass_no}"
            await store.set_phase(w.db, run_id, token, phase)
        done = await asyncio.gather(
            *(_batch(w, run, token, pass_no, labels, started + STEP_SECONDS) for _ in range(SIDE_BY_SIDE)),
            return_exceptions=True,
        )
        for result in done:
            if isinstance(result, BaseException):
                raise result
        reasons = [r for r in done if isinstance(r, str)]
        if "demo_limit" in reasons and len(set(reasons)) == 1:
            continue  # pass 2 may still have work; the counts decide
        if reasons:
            return next(r for r in reasons if r != "demo_limit")
        if all(r is None for r in done):
            return None  # cancelled or taken over
    return None


# ---------------------------------------------------------------- collect


async def _collect(w: Worker, run: store.Row, token: UUID) -> None:
    try:
        async with asyncio.timeout(GMAIL_SECONDS):
            ids = await w.gmail.list_unlabelled_thread_ids(run["scope"], min(run["requested"], MAX_PER_RUN))
    except TimeoutError:
        raise GmailUnavailable("listing took too long") from None
    await store.save_listed(w.db, run["id"], token, list(dict.fromkeys(ids)))


async def _read_headers(w: Worker, run: store.Row, limit: int, deadline: float) -> None:
    """Read senders and subjects until ``deadline``. What was read is saved, also when Gmail then fails. Before
    pass 1, an email with an unsubscribe header gets the run's newsletter label: no model is asked about it."""
    run_id: UUID = run["id"]
    todo = await store.next_listed(w.db, run_id, limit)
    found: list[Header] = []
    queue = iter(todo)

    async def reader(user_labels: set[str]) -> None:
        for email_id, thread_id in queue:
            found.append(await _header(w.gmail, email_id, thread_id, user_labels))

    try:
        async with asyncio.timeout(max(1.0, deadline - monotonic())):
            users = {x.id for x in await w.gmail.list_labels() if x.type == "user"}
            results = await asyncio.gather(*(reader(users) for _ in range(GMAIL_SIDE_BY_SIDE)), return_exceptions=True)
        failure = next((r for r in results if isinstance(r, BaseException)), None)
    except TimeoutError:
        failure = None if found else GmailUnavailable("reading took too long")
    await store.save_headers(w.db, found, run_id=run_id, header_label=run["header_label"])
    if failure is not None:
        raise failure


async def _header(gmail: GmailClient, email_id: UUID, thread_id: str, user_labels: set[str]) -> Header:
    try:
        thread = await gmail.get_thread(thread_id, full=False)
    except GmailNotFound:
        return Header(email_id, skip=True)
    if user_labels & thread.label_ids:
        return Header(email_id, skip=True)
    message = next((m for m in reversed(thread.messages) if not m.sent_by_owner), thread.last_message)
    return Header(
        email_id,
        message_id=message.id,
        sender=clean_line(message.from_, MAX_SENDER),
        sender_key=_sender_key(message.from_),
        subject=clean_line(message.subject, MAX_SUBJECT),
        sent_at=thread.last_message.date,
        unsubscribe=message.unsubscribe,
        # Both as written (cleaning blurs what hidden characters spell) and as sent (cleaning can join up words
        # that other characters kept apart).
        suspicious=gives_instructions(
            message.from_[:MAX_CHECKED],
            message.subject[:MAX_CHECKED],
            clean_line(message.from_, MAX_SENDER),
            clean_line(message.subject, MAX_SUBJECT),
        ),
    )


def _sender_key(sender: str) -> str:
    """The bare address. Strangers write this header, and Python's parser gives up on deeply nested ones."""
    line = clean_line(sender, 2 * MAX_SENDER)
    try:
        return clean_line(address_key(line), MAX_SENDER)
    except (RecursionError, ValueError):
        return line[:MAX_SENDER]


# ---------------------------------------------------------------- one batch


async def _batch(
    w: Worker, run: store.Row, token: UUID, pass_no: store.Pass, labels: Sequence[RunLabel], end: float
) -> str | bool | None:
    """Read one batch. ``True`` when it was saved, a pause reason, or ``None`` when there was nothing to do."""
    batch = await store.reserve(
        w.db, run["id"], token, pass_no, size=BATCH_SIZE[pass_no], limits=w.limits, day=w.now.date()
    )
    if batch is None or isinstance(batch, str):
        return batch
    asking = False  # a request is on its way, or its answer is not saved yet
    try:
        emails, found = await _inputs(w.gmail, batch)
        flagged = [e.suspicious or f for e, f in zip(batch.emails, found, strict=True)]
        # One request, unless the text just read shows that an email gives orders: then it gets one of its own.
        groups = call_groups([(e.sender_key, f) for e, f in zip(batch.emails, flagged, strict=True)])
        for number, group in enumerate(groups, start=1):
            learned = await store.run_lessons(w.db, batch.run_id)
            system, user = build_prompt(
                labels, [_taught(emails[i], learned.get(batch.emails[i].sender_key), labels) for i in group]
            )
            if w.check is not None and (reason := await w.check()):
                await store.return_batch(w.db, batch, keep_units=False)
                return reason
            asking = True
            reply = await w.provider.complete(
                system=system,
                user=user,
                schema=answer_schema(len(labels), len(group)),
                max_tokens=1000 + 60 * len(group),
                seconds=max(LEAST_MODEL_SECONDS, end - monotonic()),
            )
            # Saved at once: if a later request of this batch fails, this one is not paid for and asked again.
            saved = await store.finish_batch(
                w.db,
                replace(batch, emails=tuple(batch.emails[i] for i in group)),
                read_answers(reply.text, labels=len(labels), emails=len(group)),
                labels,
                flagged=[flagged[i] for i in group],
                read_bodies=run["depth"] == "bodies",
                input_tokens=reply.input_tokens,
                output_tokens=reply.output_tokens,
                last=number == len(groups),
            )
            asking = False
            if not saved:  # the batch was taken over
                break
    except LlmError as exc:
        await store.return_batch(w.db, batch, keep_units=exc.maybe_spent)
        reason = next(name for kind, name in _REASONS if isinstance(exc, kind))
        logger.warning("fresh start paused: %s", reason)
        return reason
    except BaseException:
        await store.return_batch(w.db, batch, keep_units=asking)
        raise
    return True


def _taught(email: EmailInput, lesson: Lesson | None, labels: Sequence[RunLabel]) -> EmailInput:
    """The person's earlier decisions about this sender, as label numbers."""
    if lesson is None:
        return email
    numbers = {x.name.casefold(): n for n, x in enumerate(labels, start=1)}
    no = sorted(numbers[x.casefold()] for x in lesson.turned_down if x.casefold() in numbers)
    return replace(email, no=tuple(no), picked=numbers.get((lesson.picked or "").casefold()))


async def _inputs(gmail: GmailClient, batch: Batch) -> tuple[list[EmailInput], list[bool]]:
    """What is sent for each email of the batch, and whether the text read for it seems to give orders."""
    if batch.pass_no == 1:
        return [EmailInput(e.sender, e.subject) for e in batch.emails], [False] * len(batch.emails)
    try:
        async with asyncio.timeout(TEXTS_SECONDS):
            texts = await asyncio.gather(*(_text(gmail, e.message_id) for e in batch.emails))
    except TimeoutError:
        raise GmailUnavailable("reading took too long") from None
    emails = [EmailInput(e.sender, e.subject, text) for e, (text, _) in zip(batch.emails, texts, strict=True)]
    return emails, [flagged for _, flagged in texts]


async def read_excerpt(gmail: GmailClient, message_id: str) -> str:
    """The text pass 2 sends for this message, made the same way, so the person can see it. Nothing is kept."""
    message = await gmail.get_message(message_id)
    return await asyncio.to_thread(_new_text, message)


async def _text(gmail: GmailClient, message_id: str) -> tuple[str, bool]:
    """The start of the newest message, new text only, and whether it gives orders. In memory for one request,
    never stored or logged."""
    try:
        message = await gmail.get_message(message_id)
    except GmailNotFound:
        return "", False
    return await asyncio.to_thread(_text_and_flag, message)  # parsing can take a while: keep it off the event loop


def _text_and_flag(message: GmailMessage) -> tuple[str, bool]:
    body = _body(message)
    sent = clean_text(body)
    return sent, gives_instructions(body[:MAX_CHECKED], sent)


def _new_text(message: GmailMessage) -> str:
    return clean_text(_body(message))


def _body(message: GmailMessage) -> str:
    """The new text of one message. Strangers write it, so it is cut before parsing, and a message that can't be
    parsed is judged by its subject instead of stopping the run."""
    plain, html = message.plain, message.html
    short = replace(message, plain=plain and plain[:MAX_PLAIN], html=html and html[:MAX_HTML])
    try:
        return message_text(short, strip_signature=True).text
    except (RecursionError, ValueError):
        return ""
