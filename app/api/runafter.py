"""After a run's result was applied: refresh what Gmail changed so the next inbox read shows it."""

from __future__ import annotations

import logging
from typing import Any

from psycopg import AsyncConnection

from app.api import schemas as s
from app.api.labelcache import refresh_label_cache
from app.core import clock
from app.core.config import Config
from app.domain.models import Run
from app.gmail.base import GmailClient, GmailError
from app.gmail.sync import refresh_threads
from app.runner import base as rb

logger = logging.getLogger("winnowbox.runafter")


async def refresh_after_run(conn: AsyncConnection[Any], gmail: GmailClient | None, config: Config, run: Run) -> None:
    """Re-read the run's threads (labels added, a reply sent) and the label list. Failures are only logged:
    the change already happened and the next sync repairs the cache."""
    if gmail is None or config.gmail_mode == "demo" or not run.thread_ids:
        return
    try:
        await refresh_label_cache(conn, gmail, config)
        await refresh_threads(conn, gmail, list(run.thread_ids), mode=config.gmail_mode, now=clock.now())
    except GmailError as exc:
        logger.warning("refresh after run failed: %s", type(exc).__name__)
        await conn.rollback()


def to_payload(
    status: s.AgentStatus,
    result: s.AgentResult | None,
    question: str | None,
    postings: list[s.AgentPosting] | None,
    message: str | None = None,
) -> rb.RunResultPayload:
    """The wire body as the runner package's payload."""
    body: rb.ResultBody | None = None
    if isinstance(result, s.ClassifyResult):
        body = rb.ClassifyResult(tuple(rb.ClassifyItem(i.thread_id, i.label, i.reason) for i in result.items))
    elif isinstance(result, s.OrganizeResult):
        body = rb.OrganizeResult(result.output_text)
    elif isinstance(result, s.PostingsResult):
        body = rb.PostingsResult(tuple(_posting(p) for p in result.postings))
    elif isinstance(result, s.SkillsResult):
        body = rb.SkillsResult(tuple(rb.SkillsResultItem(i.name, i.description) for i in result.skills))
    elif isinstance(result, s.SkillAnswerResult):
        body = rb.SkillAnswerResult(result.answer)
    elif isinstance(result, s.ProposalResult):
        body = rb.ProposalResult(result.emailed)
    return rb.RunResultPayload(
        status=status,
        result=body,
        question=question,
        postings=None if postings is None else tuple(_posting(p) for p in postings),
        message=message,
    )


def _posting(p: s.AgentPosting) -> rb.Posting:
    return rb.Posting(number=p.number or 0, title=p.title, url=p.url or "", company=p.company)
