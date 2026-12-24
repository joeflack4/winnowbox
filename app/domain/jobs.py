"""Apply to jobs: request rules and the postings list (guide sections 10.7, 13.9 item 15). Pure."""

from __future__ import annotations

import math
import re
from typing import TYPE_CHECKING, Any

from app.domain.models import GmailThread, JobArgs, JobDecision, Posting
from app.domain.text import message_text
from app.runner.base import MAX_POSTINGS

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = [
    "MAX_JOBS",
    "POSTINGS_HEADER",
    "clean_job_names",
    "newest_known_postings",
    "parse_job_postings_reply",
    "validate_job_request",
]

MAX_JOBS = 10
POSTINGS_HEADER = "Job postings:"
_TOO_MANY = "At most 10 jobs"
_CHOOSE = "Choose jobs or set a minimum fit"
_BAD_THRESHOLD = "Minimum fit must be a whole number from 1 to 10"


class _Invalid(ValueError):
    """Raised inside this module for a value that makes the whole request invalid."""


def _job_name(value: Any) -> str:
    """One job entry as trimmed text with inner whitespace collapsed. Booleans and odd types are invalid."""
    if isinstance(value, bool) or value is None:
        raise _Invalid("Jobs must be names or numbers")
    if isinstance(value, float):
        if not math.isfinite(value) or value != int(value):
            raise _Invalid("Jobs must be names or numbers")
        value = int(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return " ".join(value.split())
    raise _Invalid("Jobs must be names or numbers")


def clean_job_names(jobs: Any) -> tuple[str, ...]:
    """Trim, drop blanks and repeats (ignoring case), keep order. A bare string is split on commas.

    Raises ``ValueError`` for booleans, non-integral floats and other types.
    """
    if jobs is None:
        return ()
    entries = jobs.split(",") if isinstance(jobs, str) else list(jobs)
    seen: set[str] = set()
    cleaned: list[str] = []
    for entry in entries:
        name = _job_name(entry)
        if name and name.casefold() not in seen:
            seen.add(name.casefold())
            cleaned.append(name)
    return tuple(cleaned)


def _threshold(value: Any) -> int | None:
    """The threshold as an int from 1 to 10, ``None`` when absent. Raises ``_Invalid`` otherwise."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise _Invalid(_BAD_THRESHOLD)
    if isinstance(value, float):
        if not math.isfinite(value) or value != int(value):
            raise _Invalid(_BAD_THRESHOLD)
        value = int(value)
    if not 1 <= value <= MAX_JOBS:
        raise _Invalid(_BAD_THRESHOLD)
    return int(value)


def validate_job_request(args: JobArgs, known_postings: Sequence[Posting] | None) -> JobDecision:
    """The table of guide section 10.7. ``known_postings`` is ``None`` when the thread has no postings list."""
    try:
        if args.mode not in {"full", "step"}:
            raise _Invalid("Choose full pipeline or one step")
        if args.mode == "step" and not (args.step or "").strip():
            raise _Invalid("Choose a step")
        jobs = clean_job_names(args.jobs)
        threshold = _threshold(args.threshold)
    except (_Invalid, TypeError, ValueError) as error:
        return JobDecision(allowed=False, message=str(error) if isinstance(error, _Invalid) else "Invalid jobs")
    if jobs:
        if len(jobs) > MAX_JOBS:
            return JobDecision(allowed=False, message=_TOO_MANY)
        return JobDecision(allowed=True, max_jobs=MAX_JOBS)
    if threshold is not None:
        return JobDecision(allowed=True, max_jobs=MAX_JOBS)
    if known_postings is None or len(known_postings) == 0:
        return JobDecision(allowed=True, max_jobs=MAX_JOBS, on_multiple="stop_and_ask")
    if len(known_postings) == 1:
        return JobDecision(allowed=True, max_jobs=MAX_JOBS)
    return JobDecision(allowed=False, message=_CHOOSE)


# ---------------------------------------------------------------- the postings reply

_HEADER = re.compile(r"^\s*Job postings(?:\s+in\s+this\s+email)?\s*:\s*$", re.IGNORECASE)
_ROW = re.compile(r"^\s*(\d{1,4})\s*[.)]\s+(.+?)\s*$")
_URL = re.compile(r"^https?://[^\s<>\"']{1,2000}$", re.IGNORECASE)
# The list-job-postings-from-email skill's own rows: ``N. Company: Title - <link>``. The company ends at the first
# ``: `` and the link starts after the last `` - ``, so a title may hold both. The link is in angle brackets, bare,
# or the words "link in email".
_SKILL_ROW = re.compile(
    r"^\s*(\d{1,4})\s*[.)]\s+(?P<company>[^:]+?)\s*:\s+(?P<title>.+)\s+[-\u2013\u2014]\s+"
    r"(?:<(?P<angle>[^<>\s]+)>|(?P<link>\S+)|(?P<none>\(?link in email\)?))\s*$",
    re.IGNORECASE,
)
_NO_COMPANY = {"", "-", "n/a", "unknown", "none"}


def parse_job_postings_reply(text: str) -> list[Posting] | None:
    """Parse a postings reply. ``None`` when absent or empty.

    The first line is ``Job postings:`` (the app's own format, rows ``N. Title | Company | URL``) or
    ``Job postings in this email:`` (the skill's format, rows ``N. Company: Title - <link>``). In the app's
    format the title may contain ``|``: the last part is the URL and the one before it the company. In the
    skill's format the link may be ``link in email``: the posting is kept with an empty ``url``.
    Lines that are not rows are skipped; the first non-row line after the rows ends the list.
    """
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    start = next((i for i, line in enumerate(lines) if line.strip()), None)
    if start is None or not _HEADER.match(lines[start]):
        return None
    postings: list[Posting] = []
    numbers: set[int] = set()
    for line in lines[start + 1 :]:
        if not line.strip():
            continue
        posting = _parse_row(line)
        if posting is None:
            if postings:
                break
            continue
        if posting.number not in numbers and len(postings) < MAX_POSTINGS:
            numbers.add(posting.number)
            postings.append(posting)
    return postings or None


#: Longer lines aren't postings. With the spaces made single, it also bounds the work of the patterns above, which
#: grows much faster than the line (a line of spaces once took minutes).
MAX_ROW_CHARS = 3000


def _parse_row(line: str) -> Posting | None:
    line = " ".join(line[: MAX_ROW_CHARS * 4].split())
    if len(line) > MAX_ROW_CHARS:
        return None
    return _parse_app_row(line) or _parse_skill_row(line)


def _parse_skill_row(line: str) -> Posting | None:
    """``N. Company: Title - <link>``; ``None`` when the line has another shape or an unusable link."""
    row = _SKILL_ROW.match(line)
    if row is None:
        return None
    link = row.group("angle") or row.group("link")
    if link is not None and not _URL.match(link):
        return None
    title = row.group("title").strip()
    company = row.group("company").strip()
    if not title:
        return None
    return Posting(
        number=int(row.group(1)),
        title=title,
        url=link or "",
        company=None if company.lower() in _NO_COMPANY else company,
    )


def _parse_app_row(line: str) -> Posting | None:
    row = _ROW.match(line)
    if row is None:
        return None
    parts = [p.strip() for p in row.group(2).split("|")]
    if len(parts) < 2:
        return None
    url = parts[-1]
    if url.lower() == "link in email":
        url = ""
    elif not _URL.match(url):
        return None
    company: str | None = None
    title_parts = parts[:-1]
    if len(parts) >= 3:
        company = parts[-2]
        title_parts = parts[:-2]
    title = " | ".join(title_parts).strip()
    if not title:
        return None
    return Posting(
        number=int(row.group(1)),
        title=title,
        url=url,
        company=None if (company or "").lower() in _NO_COMPANY else company,
    )


def newest_known_postings(thread: GmailThread) -> list[Posting] | None:
    """Postings from the newest owner message that starts with ``Job postings:``. Needs bodies read."""
    for message in reversed(thread.messages):
        if not message.sent_by_owner:
            continue
        postings = parse_job_postings_reply(message_text(message, strip_signature=True).text)
        if postings is not None:
            return postings
    return None
