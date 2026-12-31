"""Fresh Start read by a model on the person's own computer: the same steps as ``engine.step``, except that the
server stops at each request to the model and hands it to the person's browser.

``next_request`` collects and reads headers like a step, reserves a small batch and returns its prompt. The run
stays held (its lease) until the answer is in or the job ends; a job that is dropped or left gives the emails back.
Nothing is counted: it costs Winnowbox nothing.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from app.fresh_start import engine, store
from app.fresh_start.detect import call_groups
from app.fresh_start.labels import RunLabel
from app.fresh_start.prompt import _find_json, answer_schema, build_prompt, read_answers

__all__ = ["BATCH_SIZE", "Request", "give_back", "hold", "next_request", "save_answer", "usable"]

#: Sender and subject only, then with text.
BATCH_SIZE: dict[store.Pass, int] = {1: 10, 2: 5}


@dataclass(frozen=True, slots=True)
class Request:
    system: str
    user: str
    schema: dict[str, Any]
    max_tokens: int
    #: What the job keeps to take the answer: ids and numbers only.
    data: dict[str, Any]


async def next_request(w: engine.Worker, run_id: UUID) -> Request | None:
    """The next request for the person's model, or ``None``: nothing to ask right now (the run says why)."""
    run = await store.take_lease(w.db, run_id)
    if run is None:
        return None
    token: UUID = run["lease_token"]
    request, pause = None, None
    try:
        pause = None if w.check is None else await w.check()  # someone else than the run started with: not asked
        if pause is None:
            request = await _prepare(w, run, token)
    finally:
        if request is None:
            await store.release_lease(w.db, run_id, token, pause)
    return request


async def _prepare(w: engine.Worker, run: store.Row, token: UUID) -> Request | None:
    deadline = engine.monotonic() + engine.START_WITHIN
    run_id: UUID = run["id"]
    labels = [RunLabel(x["name"], x["about"]) for x in run["labels"]]
    phase = run["phase"]
    if phase == "collecting":
        await engine._collect(w, run, token)
        phase = "pass1"
    while engine.monotonic() < deadline:
        c = await store.counts(w.db, run_id, w.limits)
        if c.listed and c.read < BATCH_SIZE[1]:
            await engine._read_headers(w, run, engine.HEADERS_AT_ONCE, deadline)
            continue
        if c.read:
            pass_no: store.Pass = 1
        elif c.unsure:
            pass_no = 2
        elif c.listed:
            return None
        else:
            await store.set_phase(w.db, run_id, token, "ready", finished_at=w.now)
            return None
        if phase != f"pass{pass_no}":
            phase = f"pass{pass_no}"
            await store.set_phase(w.db, run_id, token, phase)
        batch = await store.reserve(
            w.db, run_id, token, pass_no, size=BATCH_SIZE[pass_no], limits=w.limits, day=w.now.date()
        )
        if batch is None or isinstance(batch, str):
            return None
        try:
            emails, found = await engine._inputs(w.gmail, batch)
            flagged = [e.suspicious or f for e, f in zip(batch.emails, found, strict=True)]
            # One request only. An email found to give orders waits for one of its own.
            group = call_groups([(e.sender_key, f) for e, f in zip(batch.emails, flagged, strict=True)])[0]
            later = [e.id for i, e in enumerate(batch.emails) if i not in group]
            if later:
                async with w.db() as conn:
                    await conn.execute("update fresh_start_emails set batch_id = null where id = any(%s)", (later,))
            learned = await store.run_lessons(w.db, run_id)
            system, user = build_prompt(
                labels, [engine._taught(emails[i], learned.get(batch.emails[i].sender_key), labels) for i in group]
            )
        except BaseException:
            await store.return_batch(w.db, batch, keep_units=False)
            raise
        return Request(
            system,
            user,
            answer_schema(len(labels), len(group)),
            1000 + 60 * len(group),
            {
                "lease": str(token),
                "batch": str(batch.id),
                "pass": pass_no,
                "emails": [str(batch.emails[i].id) for i in group],
                "flagged": [flagged[i] for i in group],
            },
        )
    return None


async def hold(db: store.Db, run_id: UUID, data: dict[str, Any], seconds: float) -> None:
    """Keep the run for its job: no other step reads it, and the batch isn't taken for a dead worker's."""
    async with db() as conn:
        await conn.execute(
            "update fresh_start_runs set lease_until = now() + make_interval(secs => %s) "
            "where id = %s and lease_token = %s",
            (seconds, run_id, UUID(data["lease"])),
        )


def _batch(run_id: UUID, data: dict[str, Any]) -> store.Batch:
    emails = tuple(store.BatchEmail(UUID(i), "", "", "", "", False) for i in data["emails"])
    return store.Batch(UUID(data["batch"]), run_id, data["pass"], emails)


async def give_back(db: store.Db, run_id: UUID, data: dict[str, Any], *, pause: str | None = None) -> None:
    """The job was dropped: its emails wait again."""
    await store.return_batch(db, _batch(run_id, data), keep_units=False)
    await store.release_lease(db, run_id, UUID(data["lease"]), pause)


def usable(text: str) -> bool:
    """Is there anything to read at all? (What doesn't fit of it is dropped by ``read_answers``, as always.)"""
    answers = _find_json(text)["answers"]
    return isinstance(answers, list) and any(isinstance(a, dict) and "email" in a for a in answers)


async def save_answer(db: store.Db, run: store.Row, data: dict[str, Any], text: str) -> None:
    labels = [RunLabel(x["name"], x["about"]) for x in run["labels"]]
    await store.finish_batch(
        db,
        _batch(run["id"], data),
        read_answers(text, labels=len(labels), emails=len(data["emails"])),
        labels,
        flagged=data["flagged"],
        read_bodies=run["depth"] == "bodies",
        input_tokens=0,
        output_tokens=0,
    )
    await store.release_lease(db, run["id"], UUID(data["lease"]), None)
