"""The single entry for every runner's result: ``apply_run_result`` (guide sections 4.4, 10.3, 10.4, 11.5).

This is the security boundary against a prompt-injected agent. Whatever a session reports is a
*proposal*. The app checks it against the run and then makes the Gmail change itself:

- only threads listed in the run are touched;
- the only labels ever added are ``?labels`` (the AI prefix plus a base name); never a real label,
  and never a removal;
- a label must exist already unless the owner allowed new ones;
- the only mail ever sent is a reply, in the run's own thread, addressed to the mailbox's own
  address (the organize output and the "Job postings:" list). Nothing goes to a third party;
- nothing is deleted, trashed, archived or applied for. The ``done`` archive is decided by the app
  before the run (``app.domain.classify``), never from a result;
- caps: 100 classify items, 20,000 characters of text, 200 postings, bounded questions and names.

The claim is atomic: the first call moves the run from ``firing``/``running`` to ``applying`` in one
``UPDATE ... WHERE status IN (...)`` and commits before any Gmail call, so two posts of the same
result change Gmail once. A crash after the claim leaves ``applying``, which becomes ``unknown`` when
read later (``service.get_run``); a send is never repeated automatically.

Stored results hold counts and codes only, never message text. The one exception is a library skill's answer
from the stand-in about made-up mail; anything else is refused here, and a model's answer never comes this way
(``app/api/skill_runs.py``).
"""

from __future__ import annotations

import hmac
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from psycopg import AsyncConnection

from app import skill_library
from app.core.config import Config
from app.core.errors import ApiError
from app.core.stores import get_classification_rules, get_grouping_settings, upsert_skills
from app.domain.classify import validate_classify_result
from app.domain.mime import build_reply
from app.domain.models import GroupingSettings, Run, RunOutcome, RunStatus
from app.domain.organize import build_organize_body, self_reply_recipients
from app.domain.text import message_text
from app.fresh_start.detect import gives_instructions
from app.gmail.base import (
    GmailAuthError,
    GmailClient,
    GmailError,
    GmailLabel,
    GmailNotFound,
    GmailRateLimited,
    GmailThread,
    GmailUnavailable,
    LabelExists,
)
from app.runner.base import (
    MAX_POSTINGS,
    MAX_RESULT_ITEMS,
    MAX_RESULT_TEXT_CHARS,
    ClassifyItem,
    ClassifyResult,
    OrganizeResult,
    Posting,
    PostingsResult,
    ProposalResult,
    RunResultPayload,
    SkillAnswerResult,
    SkillsResult,
)
from app.runner.jobspec import hash_nonce, library_texts, may_run_library
from app.runner.store import action_handler, build_result_json, fetch_run, transition
from app.skill_library.answers import AnswerInvalid, check_answer
from app.skill_library.demo import has_example

#: Statuses a result may arrive in. ``queued`` is not one: the local runner marks a job ``running`` when it hands it out.
CLAIMABLE: tuple[str, ...] = ("firing", "running")

MAX_QUESTION_CHARS = 2000
MAX_MESSAGE_CHARS = 200
MAX_LABEL_CHARS = 200
MAX_TITLE_CHARS = 300
MAX_URL_CHARS = 2048
MAX_SKILL_DESCRIPTION_CHARS = 500
POSTINGS_HEADER = "Job postings:"
NO_LINK = "link in email"  # the skill writes this for a posting with no clean link; kept with an empty url

_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
_SKILL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9:_./\-]{0,99}$")

ResultKind = str  # "classify" | "organize" | "postings" | "skills" | "proposal" | "library" | "none"


# ---------------------------------------------------------------- small pure helpers


def clean_line(text: str, limit: int) -> str:
    """One line: control characters and line breaks become spaces, runs of spaces collapse, cut at ``limit``."""
    return " ".join(_CONTROL.sub(" ", text).split())[:limit]


def clean_posting_field(text: str, limit: int) -> str:
    """Like ``clean_line``, and a ``|`` can no longer break the ``N. Title | Company | URL`` format."""
    return clean_line(text.replace("|", "/"), limit)


def clean_url(url: str) -> str | None:
    """The URL if it is plain ``http``/``https`` with a host and no spaces or controls, else ``None``.

    A ``|`` is percent-encoded so it cannot break the posting line format."""
    candidate = url.strip()
    if not candidate or len(candidate) > MAX_URL_CHARS or _CONTROL.search(candidate) or " " in candidate:
        return None
    try:
        parts = urlsplit(candidate)
        _ = parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        return None
    return candidate.replace("|", "%7C")


def clean_postings(postings: tuple[Posting, ...]) -> tuple[tuple[Posting, ...], int]:
    """Valid postings renumbered from 1, and how many were dropped (bad URL or empty title)."""
    kept: list[Posting] = []
    dropped = 0
    for p in postings[:MAX_POSTINGS]:
        url = clean_url(p.url) if isinstance(p.url, str) and p.url.strip() else ""
        if p.url and p.url.strip().strip("()<>").lower() == NO_LINK:
            url = ""
        title = clean_posting_field(p.title, MAX_TITLE_CHARS) if isinstance(p.title, str) else ""
        if url is None or not title:
            dropped += 1
            continue
        company = clean_posting_field(p.company, MAX_TITLE_CHARS) if isinstance(p.company, str) else ""
        kept.append(Posting(number=len(kept) + 1, title=title, url=url, company=company or None))
    return tuple(kept), dropped


def format_postings_reply(postings: tuple[Posting, ...]) -> str:
    """The body of the reply: ``Job postings:`` then ``N. Title | Company | URL`` lines (guide 13.9 item 15)."""
    lines = [POSTINGS_HEADER]
    lines += [f"{p.number}. {p.title} | {p.company or '-'} | {p.url or NO_LINK}" for p in postings]
    return "\n".join(lines)


def expected_result_kind(kind: str, handler: str | None, skill: str | None) -> ResultKind:
    """Which result body a completed run of this kind and action may carry."""
    if kind == "list_skills":
        return "skills"
    if kind == "propose_skill_update":
        return "proposal"
    if skill_library.is_library(skill):  # before the handler: a listing never widens what comes back
        return "library"
    if handler in ("classify", "classify_all") or skill in ("classify-emails", "classify-all-emails"):
        return "classify"
    if handler == "organize_hierarchy" or (skill or "").endswith("organize-hierarchy"):
        return "organize"
    if skill == "list-job-postings-from-email":
        return "postings"
    return "none"


# ---------------------------------------------------------------- claim


async def claim_run_for_result(conn: AsyncConnection[Any], run_id: str, nonce: str, *, now: datetime) -> Run:
    """Check an agent post: the run exists, the nonce matches (constant time) and the run can take a result.

    Raises ``ApiError`` 404 ``not_found``, 401 ``unauthorized`` (bad nonce) or 409 ``run_not_active``.
    The nonce works once because the atomic claim in ``apply_run_result`` moves the run out of the
    states checked here; a second post finds it ``applying`` or finished and gets 409. Only the nonce's
    hash is stored. ``now`` is unused here and kept for the frozen signature."""
    run = await fetch_run(conn, run_id)
    if run is None:
        raise ApiError(404, "not_found", "No such run")
    if not hmac.compare_digest(hash_nonce(nonce).encode(), run.nonce_hash.encode()):
        raise ApiError(401, "unauthorized", "Bad token or nonce")
    if run.status not in CLAIMABLE:
        raise ApiError(409, "run_not_active", "The run is not waiting for a result")
    return run


# ---------------------------------------------------------------- apply


@dataclass
class _Done:
    """What a finished application hands back to be stored."""

    status: RunStatus
    outcome: RunOutcome | None = None
    error_code: str | None = None
    error_message: str | None = None
    question: str | None = None
    postings: tuple[Posting, ...] | None = None
    answer: dict[str, Any] | None = None


class _Invalid(Exception):
    """The payload does not fit the run. The run is failed with ``result_invalid`` and the post gets 422."""


class _Unknown(Exception):
    """A send whose outcome is not known. The run becomes ``unknown`` and nothing is resent."""


class _Failed(Exception):
    """A definite failure with nothing (more) changed in Gmail."""

    def __init__(self, code: str, message: str, outcome: RunOutcome | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.outcome = outcome


async def apply_run_result(
    conn: AsyncConnection[Any],
    run: Run,
    payload: RunResultPayload,
    *,
    gmail: GmailClient | None,
    config: Config,
    now: datetime,
    runner: object | None = None,
) -> Run:
    """Validate ``payload`` against ``run``, claim the run atomically, make the Gmail change, store counts.

    Commits the claim before any Gmail call and the final status after it. Raises ``ApiError`` 409
    ``run_not_active`` when another call already claimed the run, and 422 ``result_invalid`` after
    failing a run whose payload did not fit its kind or broke a cap."""
    claimed = await transition(conn, run.id, from_statuses=CLAIMABLE, to_status="applying", now=now)
    if claimed is None:
        await conn.rollback()
        raise ApiError(409, "run_not_active", "The run is not waiting for a result")
    await conn.commit()
    try:
        handler, skill = await action_handler(conn, claimed.action_id)
        expected = expected_result_kind(claimed.kind, handler, skill)
        if expected == "library":
            done = await _finish_library(claimed, payload, skill, gmail, config, runner)
        else:
            done = await _finish(conn, claimed, payload, expected, gmail, config, now)
    except _Invalid:
        await _store(
            conn,
            claimed,
            _Done("failed", error_code="result_invalid", error_message="The result did not fit the run"),
            now,
        )
        raise ApiError(422, "result_invalid", "The result does not fit this run") from None
    except _Unknown:
        done = _Done("unknown", error_code="send_unknown", error_message="Gmail's answer to the send was lost")
    except _Failed as exc:
        done = _Done("failed", outcome=exc.outcome, error_code=exc.code, error_message=exc.message)
    except Exception:
        # Whatever happened, a send may or may not have gone out: never resend, never claim success.
        await conn.rollback()
        await _store(
            conn, claimed, _Done("unknown", error_code="apply_crashed", error_message="Applying the result failed"), now
        )
        raise
    return await _store(conn, claimed, done, now)


async def _store(conn: AsyncConnection[Any], run: Run, done: _Done, now: datetime) -> Run:
    result = build_result_json(
        question=done.question,
        postings=done.postings,
        outcome=done.outcome,
        error_message=done.error_message,
        answer=done.answer,
    )
    stored = await transition(
        conn,
        run.id,
        from_statuses=("applying",),
        to_status=done.status,
        now=now,
        result=result,
        error_code=done.error_code,
        finish=done.status != "needs_input",
    )
    await conn.commit()
    return stored if stored is not None else run


async def _finish_library(
    run: Run, payload: RunResultPayload, name: str | None, gmail: GmailClient | None, config: Config, runner: object
) -> _Done:
    """A library skill changes nothing: the only thing accepted back is an answer of the listing's type, about the
    run's own emails, from a runner that was handed only those. No question, no postings, no Gmail write."""
    skill = skill_library.find(name)
    if skill is None or not may_run_library(runner, config, name, len(run.thread_ids)):
        raise _Invalid
    if payload.postings is not None or payload.question is not None:
        raise _Invalid
    if payload.status == "failed":
        # The session's own words are not kept: they could repeat what an email told it to say.
        return _Done("failed", error_code="agent_failed", error_message="The skill could not finish")
    if payload.status != "completed" or not isinstance(payload.result, SkillAnswerResult):
        raise _Invalid
    try:
        answer = check_answer(skill.answer, payload.result.answer, run.thread_ids)
    except AnswerInvalid:
        raise _Invalid from None
    # An answer is stored from here, and it can quote the email: only the stand-in's, about made-up mail.
    if getattr(runner, "name", None) != "fake" or config.gmail_mode != "demo":
        raise _Invalid
    answer |= {"type": skill.answer, "read": len(run.thread_ids), "example": True}
    answer["no_example_thread_ids"] = [t for t in run.thread_ids if not has_example(skill.slug, t)]
    answer |= await _check_mail(run, skill, gmail)
    return _Done("completed", outcome=RunOutcome(), answer=answer)


async def _check_mail(run: Run, skill: skill_library.Skill, gmail: GmailClient | None) -> dict[str, list[str]]:
    """What to tell the person about the run's emails: which seem to give orders to an AI (sender, subject or
    text), which could not be checked, and which were too long to be handed over whole."""
    flagged: list[str] = []
    unchecked: list[str] = []
    read: dict[str, GmailThread] = {}
    for thread_id in run.thread_ids:
        try:
            if gmail is None:
                raise GmailError("no mailbox")
            thread = await gmail.get_thread(thread_id, full=True)
        except GmailError:
            unchecked.append(thread_id)
            continue
        if gives_instructions(*(x for m in thread.messages for x in (m.from_, m.subject, message_text(m).text))):
            flagged.append(thread_id)
        read[thread_id] = thread
    texts = library_texts(skill, list(read.values()))
    cut = [t for t, (_, was_cut) in zip(read, texts, strict=True) if was_cut]
    return {"flagged_thread_ids": flagged, "unchecked_thread_ids": unchecked, "cut_thread_ids": cut}


async def _finish(
    conn: AsyncConnection[Any],
    run: Run,
    payload: RunResultPayload,
    expected: ResultKind,
    gmail: GmailClient | None,
    config: Config,
    now: datetime,
) -> _Done:
    if payload.status == "failed":
        message = clean_line(payload.message or "", MAX_MESSAGE_CHARS) or "The session reported a failure"
        return _Done("failed", error_code="agent_failed", error_message=message)
    if payload.status == "skill_not_found":
        return _Done("failed", error_code="skill_not_found", error_message="The skill was not found")
    if payload.status == "needs_input":
        question = clean_line(payload.question or "", MAX_QUESTION_CHARS + 1)
        if not question or len(question) > MAX_QUESTION_CHARS:
            raise _Invalid
        postings = None
        if payload.postings is not None:
            if len(payload.postings) > MAX_POSTINGS:
                raise _Invalid
            postings, _ = clean_postings(payload.postings)
        return _Done("needs_input", question=question, postings=postings)
    if payload.status != "completed":
        raise _Invalid

    delivery_connector = config.runner_delivery == "connector"
    result = payload.result
    if expected == "none":
        if result is not None:
            raise _Invalid
        return _Done("completed", outcome=RunOutcome())
    if expected == "classify":
        if not isinstance(result, ClassifyResult) or len(result.items) > MAX_RESULT_ITEMS:
            raise _Invalid
        if delivery_connector:
            return _Done("completed", outcome=RunOutcome())
        return await _apply_classify(conn, run, result.items, gmail)
    if expected == "organize":
        if not isinstance(result, OrganizeResult) or not result.output_text.strip():
            raise _Invalid
        if len(result.output_text) > MAX_RESULT_TEXT_CHARS:
            raise _Invalid
        if delivery_connector:
            return _Done("completed", outcome=RunOutcome())
        return await _send_self_reply(run, gmail, _organize_body(result.output_text), outcome_skipped=0)
    if expected == "postings":
        if not isinstance(result, PostingsResult) or len(result.postings) > MAX_POSTINGS:
            raise _Invalid
        postings, dropped = clean_postings(result.postings)
        if delivery_connector or not postings:
            return _Done("completed", outcome=RunOutcome(skipped=dropped), postings=postings)
        done = await _send_self_reply(run, gmail, format_postings_reply(postings), outcome_skipped=dropped)
        done.postings = postings
        return done
    if expected == "skills":
        if not isinstance(result, SkillsResult) or len(result.skills) > MAX_RESULT_ITEMS:
            raise _Invalid
        good = [
            (s.name, clean_line(s.description, MAX_SKILL_DESCRIPTION_CHARS))
            for s in result.skills
            if isinstance(s.name, str) and _SKILL_NAME.match(s.name)
        ]
        await upsert_skills(conn, good, source="runner", now=now)
        return _Done("completed", outcome=RunOutcome(applied=len(good), skipped=len(result.skills) - len(good)))
    if expected == "proposal":
        if not isinstance(result, ProposalResult):
            raise _Invalid
        if not result.emailed:
            return _Done("failed", error_code="not_emailed", error_message="The proposal was not emailed")
        return _Done("completed", outcome=RunOutcome(applied=1))
    raise _Invalid


# ---------------------------------------------------------------- classify


def _find_label(labels: list[GmailLabel], name: str) -> GmailLabel | None:
    wanted = name.casefold()
    return next((x for x in labels if x.type == "user" and x.name.casefold() == wanted), None)


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _classify_words(applied: int, failed: int, skipped: int) -> str:
    """What a classify run did, in plain words (counts only, never message text)."""
    parts = []
    if applied:
        parts.append(f"{applied} labelled")
    if skipped:
        parts.append(f"{_plural(skipped, 'email', 'emails')} had no fitting label")
    if failed:
        parts.append(f"{failed} could not be labelled")
    return ", ".join(parts).capitalize() + "." if parts else "Nothing to label."


async def _apply_classify(
    conn: AsyncConnection[Any], run: Run, items: tuple[ClassifyItem, ...], gmail: GmailClient | None
) -> _Done:
    """Add ``?label`` to each accepted thread. Only AI labels, only on the run's threads, never a removal."""
    for item in items:
        if not (isinstance(item.thread_id, str) and isinstance(item.label, str) and isinstance(item.reason, str)):
            raise _Invalid
    settings = await get_grouping_settings(conn)
    rules = await get_classification_rules(conn)
    return await _add_labels(run, items, gmail, settings, rules.allow_new_labels)


async def apply_classify_now(
    run: Run,
    items: tuple[ClassifyItem, ...],
    gmail: GmailClient,
    *,
    settings: GroupingSettings,
    allow_new_labels: bool,
    changed: list[GmailThread],
) -> tuple[RunStatus, RunOutcome | None, str | None, str | None]:
    """The same, for an answer got while the person waits (``app.api.classify_ai``), which holds no database
    connection: ``(status, outcome, error code, message)``. Each thread Gmail changed is added to ``changed``."""
    try:
        done = await _add_labels(run, items, gmail, settings, allow_new_labels, changed)
    except _Failed as exc:
        return "failed", exc.outcome, exc.code, exc.message
    return done.status, done.outcome, done.error_code, done.error_message


async def _add_labels(
    run: Run,
    items: tuple[ClassifyItem, ...],
    gmail: GmailClient | None,
    settings: GroupingSettings,
    allow_new_labels: bool,
    changed: list[GmailThread] | None = None,
) -> _Done:
    if gmail is None:
        raise _Failed("gmail_unavailable", "Gmail is not connected")
    try:
        labels = await gmail.list_labels()
    except GmailError:
        raise _Failed("gmail_unavailable", "Gmail could not be reached", RunOutcome(failed=len(items))) from None

    # Cheap shape checks first; the domain validator then does the label and duplicate rules.
    prefix = settings.ai_prefix
    shaped = [ClassifyItem(i.thread_id, clean_line(i.label, MAX_LABEL_CHARS), clean_line(i.reason, 500)) for i in items]
    validation = validate_classify_result(
        shaped,
        thread_ids=set(run.thread_ids),
        labels=labels,
        settings=settings,
        allow_new_labels=allow_new_labels,
    )
    listed = set(run.thread_ids)
    applied = failed = 0
    failed += len(validation.rejected)
    handled = {t for t, _ in validation.accepted} | {t for t, _ in validation.rejected}
    auth_broken = False
    for thread_id, base in validation.accepted:
        base_name = clean_line(base, MAX_LABEL_CHARS)
        # Server-side guards, whatever the validator said.
        if thread_id not in listed or not base_name or base_name.startswith(prefix) or auth_broken:
            failed += 1
            continue
        try:
            label = _find_label(labels, prefix + base_name)
            if label is None:
                try:
                    label = await gmail.create_label(prefix + base_name)
                except LabelExists:
                    labels = await gmail.list_labels()
                    label = _find_label(labels, prefix + base_name)
                    if label is None:
                        raise
                else:
                    labels = [*labels, label]
            if label.type != "user" or not label.name.startswith(prefix):
                failed += 1
                continue
            thread = await gmail.modify_thread(thread_id, [label.id], [])
            if changed is not None:
                changed.append(thread)
            applied += 1
        except GmailAuthError:
            auth_broken = True
            failed += 1
        except (GmailRateLimited, GmailNotFound, GmailUnavailable, GmailError):
            failed += 1
    skipped = len(listed - handled)
    outcome = RunOutcome(applied=applied, failed=failed, skipped=skipped)
    if failed:
        code = "partial" if applied else "apply_failed"
        return _Done(
            "failed",
            outcome=outcome,
            error_code=code,
            error_message=_classify_words(applied, failed, skipped),
        )
    return _Done("completed", outcome=outcome)


# ---------------------------------------------------------------- self reply (organize, postings)


def _organize_body(output_text: str) -> str:
    """Marker, blank line, text. Control characters other than line breaks and tabs are removed."""
    cleaned = "".join(
        ch
        for ch in output_text.replace("\r\n", "\n").replace("\r", "\n")
        if ch in "\n\t" or (ch >= " " and ch != "\x7f")
    )
    return build_organize_body(cleaned.strip())


async def _send_self_reply(run: Run, gmail: GmailClient | None, body: str, *, outcome_skipped: int) -> _Done:
    """Reply in the run's single thread, To the mailbox's own address only. Sent at most once."""
    if len(run.thread_ids) != 1:
        raise _Invalid
    if gmail is None:
        raise _Failed("gmail_unavailable", "Gmail is not connected")
    thread_id = run.thread_ids[0]
    try:
        owner = (await gmail.profile()).address
        thread = await gmail.get_thread(thread_id, full=False)
    except GmailError:
        raise _Failed("gmail_unavailable", "Gmail could not be reached") from None
    to, cc = self_reply_recipients(owner)
    if list(to) != [owner] or list(cc) != []:  # belt and braces: never a third party
        raise _Failed("recipient_refused", "Only the mailbox's own address may be written to")
    raw = build_reply(thread, thread.last_message, from_address=owner, to=to, cc=cc, text=body)
    try:
        await gmail.send(raw, thread_id)
    except (GmailAuthError, GmailRateLimited, GmailNotFound):
        raise _Failed("gmail_unavailable", "Gmail refused the reply") from None
    except GmailUnavailable:
        raise _Unknown from None
    except GmailError:
        raise _Unknown from None
    return _Done("completed", outcome=RunOutcome(applied=1, skipped=outcome_skipped))
