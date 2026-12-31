"""Taking the answer of a model on the person's own computer for Classify (``app/api/classify_ai.py`` made the job).

The browser posts it, so it is as good as forged. It is read and applied by the same code as a chosen AI's
(``classify_items``, ``apply_answer``): it can only become "?label" suggestions on the job's own emails, and only on
those still as they were when the job was made. Who classifies, and the gate for connected mail, are asked again.
"""

from __future__ import annotations

import asyncio
import logging

from fastapi import Request

from app.ai.local import LOCAL_LABEL
from app.api import local_jobs
from app.api import schemas as s
from app.api.classify_ai import apply_answer, classify_by, classify_items
from app.api.common import gmail_guard, gmail_of, own_connection, require_loaded
from app.api.gmailops import Changes, Outcome
from app.api.inboxdata import load_view
from app.api.local_skill import end_run
from app.api.runflow import _answer
from app.core import clock
from app.core.config import Config
from app.core.errors import ApiError
from app.core.stores import get_classification_rules
from app.domain.models import RunOutcome, RunStatus
from app.gmail.base import GmailThread
from app.gmail.headerstore import store_for
from app.runner.store import build_result_json, fetch_run, transition

__all__ = ["answer_job"]

logger = logging.getLogger("winnowbox.classify")


def _gone() -> ApiError:
    return ApiError(404, "not_found", "That request to your computer has ended. Run it again.")


async def _finish(
    request: Request, run_id: str, status: RunStatus, outcome: RunOutcome | None, code: str | None, message: str | None
) -> None:
    async with own_connection(request) as conn:
        await transition(
            conn,
            run_id,
            from_statuses=("applying",),
            to_status=status,
            now=clock.now(),
            result=build_result_json(outcome=outcome, error_message=message),
            error_code=code,
            finish=True,
        )


async def answer_job(request: Request, config: Config, job: local_jobs.Job, text: str) -> s.RunsStarted:
    """Apply what the model said about the job's emails and end the run. The job is used up either way: an answer
    that can't be read ends like a chosen AI's (the emails are asked about again one at a time)."""
    data = job.data
    ids: list[str] = data["sent"]
    gmail = gmail_of(request)
    async with own_connection(request) as conn:
        by = await classify_by(request, conn, every=data["every"])
    if by.runner is None or by.label != LOCAL_LABEL:
        async with own_connection(request) as conn:
            if await local_jobs.take(conn, job.id) is not None:
                await end_run(conn, job.run_id, error="local_ai_cancelled")
        raise ApiError(409, "ai_unavailable", by.problem or "Your computer is no longer the AI that answers for you.")
    async with own_connection(request) as conn:
        if gmail is None:
            raise ApiError(502, "gmail_unavailable", "Gmail is not connected")
        await require_loaded(conn, config, gmail)
        view = await load_view(request, conn, config)
        if view is None:
            raise ApiError(502, "gmail_unavailable", "Gmail is not connected")
        rules = await get_classification_rules(conn)
        if await local_jobs.take(conn, job.id) is None:
            raise _gone()
        run = await fetch_run(conn, job.run_id)
        if run is None or run.status != "applying":  # given up on: a late answer changes nothing
            raise _gone()

    new_labels = bool(data["new_labels"]) and rules.allow_new_labels
    applied: list[GmailThread] = []
    unsorted: list[str] = []
    retry: list[str] = []
    new_labels_in_gmail = None
    try:
        with gmail_guard(request):
            by_id = {x.id: x.name for x in await gmail.list_labels() if x.type == "user"}
        names = [by_id.get(label_id, "") for label_id in data["label_ids"]]  # a label deleted since names nothing
        items = classify_items(names, text, ids, new_labels=new_labels)
        status, outcome, code, message, handled = await apply_answer(
            run, items, gmail, view.settings, new_labels=new_labels, applied=applied,
            before={t: frozenset(x) for t, x in data["before"].items()},
        )  # fmt: skip
        await _finish(request, job.run_id, status, outcome, code, message)
        unsorted = [t for t in ids if t not in handled]
    except ValueError:
        logger.warning("an answer from a local model was not taken")
        await _finish(request, job.run_id, "failed", None, "result_invalid", None)
        retry = ids if len(ids) > 1 else []
    except ApiError:
        await _finish(request, job.run_id, "failed", None, "unexpected", None)
        raise
    except Exception as exc:
        logger.error("classify failed: %s", type(exc).__name__)  # never its words: they could quote mail
        await _finish(request, job.run_id, "failed", None, "unexpected", None)
    except BaseException:  # the request is being cancelled: still don't leave the run in progress
        await asyncio.shield(_finish(request, job.run_id, "failed", None, "unexpected", None))
        raise

    if applied and config.gmail_mode != "demo":
        try:  # asked with no connection held: a "?label" may be new
            new_labels_in_gmail = await gmail.list_labels()
        except Exception as exc:
            logger.warning("labels not refreshed after classify: %s", type(exc).__name__)
    async with own_connection(request) as conn:
        changes = Changes(request, conn, config, gmail, view.labels, view.settings)
        for thread in applied:
            await changes.settle(Outcome(thread.id, thread=thread))
        if new_labels_in_gmail is not None:
            await (await store_for(conn)).replace_labels(new_labels_in_gmail)
            await conn.commit()
        finished = await fetch_run(conn, job.run_id)
        assert finished is not None
        stored = await _answer(
            request, conn, config, [finished], list(changes.results), changes, (), 0, (), unsorted, retry
        )
    return s.RunsStarted.model_validate(dict(stored.body or {}) | {"ai": LOCAL_LABEL})
