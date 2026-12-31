"""Build, size-limit and encode job specs (guide section 4.4).

A job spec holds email text. It exists in memory and in the fire request only; it is never
stored or logged. The nonce is random; only its hash is stored (``runs.nonce_hash``).
"""

from __future__ import annotations

import hashlib
import json
import secrets
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from ulid import ULID

from app import skill_library
from app.core.config import Config
from app.domain.models import ActionDef, JobArgs, MessageText
from app.domain.text import message_text, remove_signature
from app.gmail.base import GmailThread
from app.runner.base import (
    MAX_JOB_SPEC_CHARS,
    Delivery,
    JobLimits,
    JobRules,
    JobSpec,
    JobThread,
    RunKind,
    RunnerUnavailable,
)


class JobSpecTooLarge(RunnerUnavailable):
    """The spec is over ``MAX_JOB_SPEC_CHARS`` even with every thread text dropped. Nothing was sent."""

    code = "job_too_large"

    def __init__(self, message: str = "The job is too large to send") -> None:
        super().__init__(message)


def new_run_id() -> str:
    """``run_`` plus a 26-character ULID."""
    return f"run_{ULID()}"


def make_nonce() -> str:
    """A one-time random string (256 bits)."""
    return secrets.token_urlsafe(32)


def hash_nonce(nonce: str) -> str:
    """SHA-256 hex of the nonce. Only this is stored."""
    return hashlib.sha256(nonce.encode("utf-8")).hexdigest()


def args_to_dict(args: JobArgs | None, on_multiple: str | None = None) -> dict[str, Any]:
    """``JobArgs`` as the JSON dict of the job spec. ``{}`` when there are none."""
    if args is None:
        return {}
    data: dict[str, Any] = {"mode": args.mode}
    if args.step is not None:
        data["step"] = args.step
    if args.jobs is not None:
        data["jobs"] = list(args.jobs)
    if args.threshold is not None:
        data["threshold"] = args.threshold
    if on_multiple is not None:
        data["on_multiple"] = on_multiple
    return data


def skill_text(skill: str | None) -> str | None:
    """The instructions of a library skill, ``None`` for any other."""
    found = skill_library.find(skill)
    return None if found is None else found.instructions


CUT_NOTE = "\n\n[The rest of this text was cut off here.]"


def may_run_library(runner: object, config: Config, skill: str | None, emails: int) -> bool:
    """Checked when a library run is started, again before it is sent anywhere, and when its answer comes back:
    the skill exists, the listing allows that many emails, and the runner hands the model the job and nothing else."""
    found = skill_library.find(skill)
    return (
        found is not None
        and 0 < emails <= found.max_emails
        and getattr(runner, "runs_library_skills", False)
        and config.runner_delivery == "callback"
    )


def library_text(
    skill: skill_library.Skill, thread: GmailThread, emails: int, parsed: Sequence[MessageText] | None = None
) -> tuple[str, bool]:
    """What of one email a library run is handed, and whether anything was cut. The start of each message is
    kept, and every message of a conversation gets a share, so the newest is never dropped. Who sent a message and
    when go with its text only where the skill's listing says ``with`` them.

    ``parsed``: ``message_text`` of each of the thread's messages, when the caller has it, so none is read twice."""
    messages = thread.messages if skill.whole_conversation else thread.messages[-1:]
    texts = [message_text(m) for m in messages] if parsed is None else list(parsed[len(parsed) - len(messages) :])
    parts = []
    for message, found in zip(messages, texts, strict=True):
        body = found.text if skill.whole_conversation else remove_signature(found.text)
        head = []
        if "sender" in skill.details:
            head.append(f"From: {'me' if message.sent_by_owner else message.from_}")
        if "date" in skill.details:
            head.append(f"Date: {message.date.isoformat()}")
        parts.append("\n".join(head) + ("\n\n" if head else "") + body.strip())
    share = skill_library.MAX_TEXT_CHARS // emails
    whole = "\n\n---\n\n".join(parts)
    if len(whole) <= share:
        return whole, False
    each = max(share // len(parts) - len(CUT_NOTE) - 8, 0)
    short = [p if len(p) <= each else p[:each] + CUT_NOTE for p in parts]
    return "\n\n---\n\n".join(short)[:share], True


def library_texts(skill: skill_library.Skill, threads: Sequence[GmailThread]) -> list[tuple[str, bool]]:
    """``library_text`` of the emails of one call: whole while together they fit, an equal share each if not."""
    whole = [library_text(skill, thread, 1) for thread in threads]
    if sum(len(text) for text, _ in whole) <= skill_library.MAX_TEXT_CHARS:
        return whole
    return [library_text(skill, thread, len(threads)) for thread in threads]


def callback_url(public_base_url: str, run_id: str) -> str:
    """Where the session posts its result."""
    return f"{public_base_url.rstrip('/')}/api/agent/runs/{run_id}/result"


def build_job_spec(
    *,
    run_id: str,
    nonce: str,
    kind: RunKind,
    action: ActionDef | None,
    args: JobArgs | None,
    threads: Sequence[JobThread],
    rules: JobRules | None,
    delivery: Delivery,
    public_base_url: str,
    max_jobs: int = 10,
    on_multiple: str | None = None,
) -> JobSpec:
    """Assemble the spec. ``skill`` and ``extra_prompt`` come from the action (none for list_skills
    and propose_skill_update). Thread text is whatever the caller chose for the action's input mode."""
    skill = action.skill if (action is not None and kind == "skill") else None
    extra = action.extra_prompt if (action is not None and kind == "skill") else ""
    return JobSpec(
        run_id=run_id,
        nonce=nonce,
        kind=kind,
        skill=skill,
        extra_prompt=extra,
        args=args_to_dict(args, on_multiple),
        threads=tuple(threads),
        rules=rules,
        delivery=delivery,
        callback_url=callback_url(public_base_url, run_id),
        limits=JobLimits(max_jobs=max_jobs),
        skill_text=skill_text(skill),
    )


def _size(spec: JobSpec) -> tuple[str, int]:
    text = json.dumps(spec.to_dict(), ensure_ascii=False, separators=(",", ":"))
    return text, len(text)


def encode_job_spec(spec: JobSpec) -> str:
    """JSON text of the spec, at most ``MAX_JOB_SPEC_CHARS``.

    Thread text is dropped, largest first, until it fits; the session then reads that thread
    through the Gmail connector. Raises ``JobSpecTooLarge`` when it still does not fit.
    """
    text, size = _size(spec)
    if size <= MAX_JOB_SPEC_CHARS:
        return text
    threads = list(spec.threads)
    order = sorted(
        (i for i, t in enumerate(threads) if t.text is not None),
        key=lambda i: len(threads[i].text or ""),
        reverse=True,
    )
    for i in order:
        threads[i] = replace(threads[i], text=None)
        text, size = _size(replace(spec, threads=tuple(threads)))
        if size <= MAX_JOB_SPEC_CHARS:
            return text
    raise JobSpecTooLarge
