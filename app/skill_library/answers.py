"""The model's answer, checked against the skill's answer type before anybody sees it. Pure.

The answer is untrusted: it may have been steered by an email. So it must have exactly the fields of its type (an
extra one, such as a label to add or an address to send to, refuses the whole answer), may only name emails of its
own run, and keeps no links and no invisible characters.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from datetime import date
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

__all__ = ["AnswerInvalid", "check_answer"]

_LINK = re.compile(r"(?i)(?:\b[a-z][a-z0-9+.-]*://|\bwww\.|\b(?:mailto|tel|data|javascript):(?=\S))\S*")
LINK_REMOVED = "[link removed]"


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
    date: Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$")]
    time: Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")] | None = None
    location: Short | None = None
    quote: Line


class _Calendar(_Strict):
    entries: Annotated[list[_Entry], Field(max_length=20)]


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


def _clean(value: Any, key: str = "") -> Any:
    if isinstance(value, dict):
        return {k: _clean(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean(v, key) for v in value]
    if not isinstance(value, str) or key == "thread_id":
        return value
    keep = "\n\t" if key in ("text", "body") else ""
    plain = "".join(
        c if c in keep or unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Zl", "Zp") else " " for c in value
    )
    return _LINK.sub(LINK_REMOVED, plain).strip()


def check_answer(kind: str, raw: Any, thread_ids: Sequence[str]) -> dict[str, Any]:
    """``raw`` as a clean answer of type ``kind`` about ``thread_ids``, or ``AnswerInvalid``."""
    model = _TYPES[kind]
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
    cleaned: dict[str, Any] = _clean(data)
    return cleaned
