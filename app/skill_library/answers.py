"""The model's answer, checked against the skill's answer type before anybody sees it. Pure.

The answer is untrusted: it may have been steered by an email. So it must have exactly the fields of its type (an
extra one, such as a label to add or an address to send to, refuses the whole answer), may only name emails of its
own run, and keeps no links and no invisible characters. Email addresses, file names and ordinary text stay as
they were written.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from datetime import date
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

__all__ = ["AnswerInvalid", "check_answer"]

_DOT = r"(?:\.|\u3002(?=[a-z]))"
_LABELS = rf"(?:[\w-]+{_DOT})+"
#: A bare domain is only looked for from the start of its run of name characters, so that one long run is read once.
#: (Starting again after every ``_`` or ideographic stop took seconds on a hostile answer.)
_HOST = rf"(?<![\w@.\u3002-])[.-]*+(?=\w){_LABELS}"
#: Endings that make a bare ``name.ending`` a link. File endings (``.md``, ``.pdf``) are left out, and two-letter
#: ones count only all lower or all upper case, so that "Paid.It" is two words.
_ENDINGS = (
    "com|org|net|edu|gov|mil|int|info|biz|app|dev|xyz|top|site|online|shop|store|club|link|click|live|example|test"
    "|invalid|localhost|page|cloud|tech|space|website|fun|icu|buzz|work|support|email|life|world|today|news|blog|pro"
    "|name|mobi|asia"
)
_SHORT = "io|co|ai|me|tv|cc|ly|to|gg|so|us|uk|de|fr|es|it|nl|be|ch|at|se|no|dk|fi|pl|pt|ie|cz|ru|ua|cn|jp|kr|in|au"
_SHORT += "|nz|ca|br|mx|ar|za|ng|ke|il|tr|gr|hu|ro|bg"
#: Anything a person or a calendar app could open: a scheme with or without ``//``, ``//host``, ``www.``, a domain
#: with a path or a common ending, or an address by number. An email address is matched first and kept.
_LINK = re.compile(
    r"(?i)(?P<mail>(?<![\w.+%'-])[\w.+%'-]+@(?:[\w-]+\.)+[\w-]+(?![\w@-])(?!/|:\S))"
    r"|(?<![a-z0-9])(?:(?:https?|ftps?|wss?|file|mailto|tel|sms|data|javascript|vbscript|intent):(?=\S)"
    r"|www\.)\S*"
    r"|(?<![a-z0-9+.-])[a-z0-9+.-]++://\S*"
    r"|(?<![:\w])//(?=\w|\[)\S+"
    rf"|{_HOST}(?:xn--[a-z0-9-]+|[^\W\d_]{{2,24}})(?=[/\\?#]|:[0-9])\S*"
    rf"|{_HOST}(?:(?:{_ENDINGS})|xn--[a-z0-9-]+|(?-i:{_SHORT}|{_SHORT.upper()}))(?![\w@-])"
    r"|(?<![\w.])(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?:[:/]\S*)?"
)
LINK_REMOVED = "[link removed]"
#: Each field's own longest length, applied again after cleaning.
_MAX: dict[str, dict[str, int]] = {
    "text": {"text": 8000},
    "list": {"text": 300, "due": 200},
    "calendar": {"title": 200, "date": 10, "time": 5, "location": 200, "quote": 300},
    "table": {"columns": 200, "cells": 300},
    "reply_draft": {"body": 5000},
}


class AnswerInvalid(ValueError):
    """The answer doesn't fit the type. Nothing of it is kept."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


Short = Annotated[str, StringConstraints(min_length=1, max_length=200)]
Line = Annotated[str, StringConstraints(min_length=1, max_length=300)]
Id = Annotated[str, StringConstraints(min_length=1, max_length=128)]


class _Text(_Strict):
    text: Annotated[str, StringConstraints(min_length=1, max_length=8000)]


class _Item(_Strict):
    thread_id: Id
    text: Line
    due: Short | None = None
    unsure: bool = False


class _List(_Strict):
    items: Annotated[list[_Item], Field(max_length=20)]


class _Entry(_Strict):
    thread_id: Id
    title: Short
    date: Annotated[str, StringConstraints(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")]
    time: Annotated[str, StringConstraints(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")] | None = None
    location: Short | None = None
    quote: Line


#: Calendar entries shown. More than this are cut off, and the answer says how many.
MAX_ENTRIES = 50


class _Calendar(_Strict):
    entries: Annotated[list[_Entry], Field(max_length=MAX_ENTRIES)]


class _Row(_Strict):
    thread_id: Id
    cells: Annotated[list[Annotated[str, StringConstraints(max_length=300)]], Field(min_length=1, max_length=8)]


class _Table(_Strict):
    columns: Annotated[list[Short], Field(min_length=1, max_length=8)]
    rows: Annotated[list[_Row], Field(max_length=50)]


class _ReplyDraft(_Strict):
    thread_id: Id
    body: Annotated[str, StringConstraints(min_length=1, max_length=5000)]


_TYPES: dict[str, type[_Strict]] = {
    "text": _Text,
    "list": _List,
    "calendar": _Calendar,
    "table": _Table,
    "reply_draft": _ReplyDraft,
}


def _remove_links(text: str, limit: int) -> str:
    """Links are looked for in the text as it would be read (full-width letters made plain), and cut out of the
    text as written, so nothing else changes (``10²`` stays)."""
    view = text
    origin: Sequence[int] = range(len(text))
    if not unicodedata.is_normalized("NFKC", text):
        chars: list[str] = []
        at: list[int] = []
        for i, c in enumerate(text):
            if len(chars) > 2 * limit:  # one character can become many: what isn't looked at isn't kept
                text = text[:i]
                break
            plain = unicodedata.normalize("NFKC", c)
            chars.extend(plain)
            at.extend([i] * len(plain))
        view, origin = "".join(chars), at
    out: list[str] = []
    done = 0
    for found in _LINK.finditer(view):
        if found.group("mail") or origin[found.start()] < done:
            continue
        out += [text[done : origin[found.start()]], LINK_REMOVED]
        done = origin[found.end() - 1] + 1
    return "".join([*out, text[done:]])


def _clean(value: Any, limits: dict[str, int], key: str = "") -> Any:
    if isinstance(value, dict):
        return {k: _clean(v, limits, k) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean(v, limits, key) for v in value]
    if not isinstance(value, str) or key == "thread_id":
        return value
    keep = "\n\t" if key in ("text", "body") else ""
    plain = "".join(
        c if c in keep or unicodedata.category(c) not in ("Cc", "Cs", "Zl", "Zp") else " "
        for c in value
        if unicodedata.category(c) != "Cf"  # invisible characters
    )
    return _remove_links(plain, limits[key]).strip()[: limits[key]]


def check_answer(kind: str, raw: Any, thread_ids: Sequence[str]) -> dict[str, Any]:
    """``raw`` as a clean answer of type ``kind`` about ``thread_ids``, or ``AnswerInvalid``."""
    model = _TYPES[kind]
    more = 0
    if kind == "calendar" and isinstance(raw, dict) and isinstance(raw.get("entries"), list):
        more = max(0, len(raw["entries"]) - MAX_ENTRIES)  # a long list is cut, not thrown away
        raw = raw | {"entries": raw["entries"][:MAX_ENTRIES]}
    try:
        data = model.model_validate(raw).model_dump(exclude_none=True)
    except ValidationError:
        raise AnswerInvalid("the answer doesn't fit its type") from None
    parts = data.get("items", []) + data.get("entries", []) + data.get("rows", [])
    named = [p["thread_id"] for p in parts] + ([data["thread_id"]] if "thread_id" in data else [])
    if not set(named) <= set(thread_ids):
        raise AnswerInvalid("the answer names an email that wasn't part of the run")
    if kind == "table" and any(len(r["cells"]) != len(data["columns"]) for r in data["rows"]):
        raise AnswerInvalid("a row doesn't fit the columns")
    if kind == "calendar":
        try:
            for entry in data["entries"]:
                date.fromisoformat(entry["date"])
        except ValueError:
            raise AnswerInvalid("not a date") from None
    cleaned: dict[str, Any] = _clean(data, _MAX[kind])
    return cleaned | {"more_entries": more} if more else cleaned
