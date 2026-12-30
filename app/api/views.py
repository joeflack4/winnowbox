"""Domain objects to wire models (``app.api.schemas``). Pure conversions, no I/O, no logging."""

from __future__ import annotations

from collections.abc import Sequence

from app.api import schemas as s
from app.domain.grouping import chips_for, to_label_view
from app.domain.models import (
    ActionDef,
    GmailLabel,
    GroupingSettings,
    Run,
    Section,
    ThreadHeader,
)
from app.gmail.base import GmailThread
from app.runner.base import Posting

ORGANIZED = "organized"


def label_view(label: GmailLabel, settings: GroupingSettings) -> s.Label:
    is_ai, base, groupable = to_label_view(label, settings)
    return s.Label(id=label.id, name=label.name, is_ai=is_ai, base_name=base, groupable=groupable)


def labels_view(labels: Sequence[GmailLabel], settings: GroupingSettings) -> list[s.Label]:
    """User labels only: system labels (INBOX, SENT, ...) are never shown or chosen."""
    return [label_view(lb, settings) for lb in labels if lb.type == "user"]


def section_view(section: Section) -> s.Section:
    return s.Section(
        key=section.key,
        kind=section.kind,
        label_id=section.label_id,
        title=section.title,
        thread_ids=list(section.thread_ids),
        action_ids=list(section.action_ids),
    )


def summary(
    header: ThreadHeader,
    labels: Sequence[GmailLabel],
    settings: GroupingSettings,
    *,
    stage: s.OrganizeStage | None = None,
    organize_text: str | None = None,
) -> s.ThreadSummary:
    """A thread row. The stage defaults to the cached marker; the text only exists in the copy stage."""
    stage = stage or ("copy" if header.marker == ORGANIZED else "run")
    kind: s.SenderKind = header.sender_kind or ("you" if header.last_from_owner else "other")
    return s.ThreadSummary(
        id=header.id,
        subject=header.subject,
        sender=header.sender,
        last_date=header.last_date,
        label_ids=sorted(header.label_ids),
        chips=chips_for(header, labels, settings),
        organize_stage=stage,
        sender_kind=kind,
        counterpart=header.counterpart if kind in ("you_and", "to") else None,
        organize_text=organize_text if stage == "copy" else None,
    )


def posting_view(p: Posting) -> s.Posting:
    return s.Posting(number=p.number, title=p.title, company=p.company, url=p.url)


def run_summary(run: Run) -> s.RunSummary:
    return s.RunSummary(
        id=run.id,
        action_id=run.action_id,
        kind=run.kind,
        status=run.status,
        thread_ids=list(run.thread_ids),
        session_url=run.session_url,
    )


def run_view(run: Run) -> s.Run:
    error = (
        s.RunError(code=run.error_code, message=run.error_message or run.error_code.replace("_", " "))
        if run.error_code
        else None
    )
    return s.Run(
        id=run.id,
        action_id=run.action_id,
        kind=run.kind,
        status=run.status,
        thread_ids=list(run.thread_ids),
        thread_subjects=[subject or None for subject in run.thread_subjects]
        if run.thread_subjects
        else [None] * len(run.thread_ids),
        session_url=run.session_url,
        skill=run.skill,
        question=run.question,
        postings=None if run.postings is None else [posting_view(p) for p in run.postings],
        answer=None if run.answer is None else s.SkillAnswer.model_validate(run.answer),
        outcome=None
        if run.outcome is None
        else s.RunOutcome(applied=run.outcome.applied, failed=run.outcome.failed, skipped=run.outcome.skipped),
        error=error,
        created_at=run.created_at,
        updated_at=run.updated_at,
        finished_at=run.finished_at,
    )


def action_view(action: ActionDef) -> s.Action:
    return s.Action.model_validate(
        {
            "id": action.id,
            "key": action.key,
            "label": action.label,
            "icon": action.icon,
            "kind": action.kind,
            "handler": action.handler,
            "skill": action.skill,
            "extra_prompt": action.extra_prompt,
            "input_mode": action.input_mode,
            "visibility": action.visibility.to_json(),
            "locked": action.locked,
            "draft": action.draft,
            "forced": action.forced,
            "position": action.position,
        }
    )


def thread_text(thread: GmailThread) -> str:
    """The whole thread as plain text for a run (oldest first). Quoted history is left out; it repeats."""
    from app.domain.text import message_text

    parts: list[str] = []
    for message in thread.messages:
        body = message_text(message).text.strip()
        who = "me" if message.sent_by_owner else message.from_
        parts.append(f"From: {who}\nDate: {message.date.isoformat()}\n\n{body}")
    return "\n\n---\n\n".join(parts)
