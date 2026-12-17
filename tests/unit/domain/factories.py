"""Builders for domain tests. All data uses example.com."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid5

from app.domain.models import (
    ActionDef,
    ActionHandler,
    GmailLabel,
    GmailMessage,
    GmailThread,
    GroupingSettings,
    Section,
    ThreadHeader,
    Visibility,
)

OWNER = "owner@example.com"
BASE_TIME = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)
_NS = UUID("00000000-0000-0000-0000-000000000001")


def label(name: str, *, id: str | None = None, type: str = "user") -> GmailLabel:
    return GmailLabel(id=id or f"L_{name}", name=name, type=type)  # type: ignore[arg-type]


def header(
    thread_id: str, label_ids: set[str] | frozenset[str], *, minutes: int = 0, subject: str = "s"
) -> ThreadHeader:
    return ThreadHeader(
        id=thread_id,
        subject=subject,
        sender="a@example.com",
        last_date=BASE_TIME + timedelta(minutes=minutes),
        label_ids=frozenset(label_ids),
        last_message_id=f"m_{thread_id}",
        last_from_owner=False,
        history_id="1",
    )


def message(
    *,
    id: str = "m1",
    from_: str = "Ada Example <ada@example.com>",
    to: tuple[str, ...] = (OWNER,),
    cc: tuple[str, ...] = (),
    reply_to: str | None = None,
    subject: str = "Hello",
    plain: str | None = "body",
    html: str | None = None,
    owner: bool = False,
    rfc_id: str | None = None,
    references: str = "",
    minutes: int = 0,
    thread_id: str = "t1",
) -> GmailMessage:
    return GmailMessage(
        id=id,
        thread_id=thread_id,
        label_ids=("SENT",) if owner else ("INBOX",),
        from_=OWNER if owner and from_ == "Ada Example <ada@example.com>" else from_,
        to=to,
        cc=cc,
        reply_to=reply_to,
        subject=subject,
        date=BASE_TIME + timedelta(minutes=minutes),
        rfc_message_id=rfc_id if rfc_id is not None else f"<{id}@mail.example.com>",
        references=references,
        plain=plain,
        html=html,
    )


def thread(*messages: GmailMessage, thread_id: str = "t1") -> GmailThread:
    return GmailThread(id=thread_id, history_id="1", messages=tuple(messages))


def action(
    key: str,
    *,
    handler: ActionHandler | None = None,
    visibility: Visibility | None = None,
    position: int = 0,
    forced: bool = False,
    draft: bool = False,
    deleted: bool = False,
    locked: bool = False,
    skill: str | None = None,
) -> ActionDef:
    return ActionDef(
        id=uuid5(_NS, key),
        key=key,
        label=key,
        icon="star",
        kind="builtin" if handler and not skill else "skill",
        handler=handler,
        skill=skill,
        extra_prompt="",
        input_mode="ref",
        visibility=visibility or Visibility(type="all"),
        locked=locked,
        draft=draft,
        forced=forced,
        position=position,
        deleted=deleted,
    )


def seeded_actions() -> list[ActionDef]:
    """The seeded actions of guide section 10.2."""
    return [
        action("confirm", handler="confirm_classification", visibility=Visibility(type="ai"), forced=True, locked=True),
        action(
            "classify",
            handler="classify",
            visibility=Visibility(type="uncategorized"),
            forced=True,
            locked=True,
            skill="classify-emails",
        ),
        action(
            "apply",
            handler="apply_to_jobs",
            visibility=Visibility(type="label_prefix", prefix="job"),
            forced=True,
            locked=True,
            skill="apply-to-jobs-in-email",
        ),
        action(
            "classify-all",
            handler="classify_all",
            visibility=Visibility(type="top_bar"),
            forced=True,
            locked=True,
            skill="classify-all-emails",
        ),
        action("archive", handler="archive", position=1, locked=True),
        action("trash", handler="trash", position=2, locked=True),
        action(
            "list-job-postings",
            visibility=Visibility(type="label_prefix", prefix="job"),
            position=3,
            skill="list-job-postings-from-email",
        ),
        action(
            "organize",
            handler="organize_hierarchy",
            position=4,
            locked=True,
            skill="personal-skills:organize-hierarchy",
        ),
        action("reply", handler="reply", position=5, locked=True),
        action("forward", handler="forward", position=6, locked=True),
        action("update-workflowy", position=7, draft=True, skill="update-workflowy"),
        action("propose", position=8, draft=True),
    ]


def section(
    kind: Literal["uncategorized", "base", "ai"], base: str | None = None, *, key: str | None = None
) -> Section:
    if kind == "uncategorized":
        return Section(key="uncategorized", kind="uncategorized", label_id=None, title="Uncategorized", thread_ids=())
    name = base if kind == "base" else f"?{base}"
    return Section(
        key=key or f"L_{name}", kind=kind, label_id=f"L_{name}", title=name or "", thread_ids=(), base_name=base
    )


SETTINGS = GroupingSettings()
