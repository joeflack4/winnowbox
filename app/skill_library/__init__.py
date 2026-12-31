"""Winnowbox's own skill library: the format, and the only skills the gallery offers.

A skill is a folder in ``skills/`` holding exactly two files:

- ``SKILL.md``: the open Agent Skills format (https://agentskills.io): ``name`` and ``description``, then plain
  instructions. No scripts, no tool permissions, nothing tied to one AI.
- ``winnowbox.json``: the listing. ``button`` (its name), ``reads``, ``with``, ``changes``, ``answer``.

The listing decides what the server hands to the model (``reads``: which messages' text, always with the subject;
``with``: each message's ``sender`` and ``date``, or neither) and what it takes back (``answer``, checked in
``answers.py``). Anything unknown is refused, never ignored: an unknown field, value or permission fails the load.
``changes`` must be empty: no skill in this version changes anything.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

__all__ = ["LIBRARY", "PREFIX", "Skill", "SkillInvalid", "find", "is_library", "load_skill"]

#: An action with a skill of this form runs a library skill. Every path that starts or finishes a run checks it.
PREFIX = "winnowbox:"
SKILLS_DIR = Path(__file__).resolve().parent / "skills"

#: ``reads`` -> (the most emails in one AI call, whole conversation or newest message only, the words for people).
READS: dict[str, tuple[int, bool, str]] = {
    "email": (1, False, "The newest message of one email. Each one you tick gets its own AI call."),
    "conversation": (1, True, "Every message of one conversation. Each one you tick gets its own AI call."),
    "selected_emails": (20, False, "The newest message of each email you tick, up to 20 in one AI call."),
    "selected_conversations": (10, True, "Every message of each conversation you tick, up to 10 in one AI call."),
}
#: Answers that are one piece of writing, so nothing says which email each part is about.
ONE_EMAIL_ANSWERS = frozenset({"text", "reply_draft"})
#: ``with`` -> the words for people. Nothing else of an email goes with its subject and text.
WITH: dict[str, str] = {
    "sender": "who sent it (name and address)",
    "date": "when it was sent",
}
ANSWERS: dict[str, str] = {
    "text": "Text to read.",
    "list": "A list across the emails.",
    "calendar": "Calendar entries, to check and save as files.",
    "table": "A table.",
    "reply_draft": "A reply for you to check and copy. It is never sent.",
}
CHANGES_NOTHING = "Nothing. It can't send, delete, archive or label."
#: Text of the emails handed over in one run, shared between them.
MAX_TEXT_CHARS = 40_000

_NAME = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_LISTING_KEYS = {"button", "reads", "with", "changes", "answer"}
_FRONT_KEYS = {"name", "description", "license"}
_FILES = {"SKILL.md", "winnowbox.json"}


class SkillInvalid(ValueError):
    """A skill folder that breaks the format or asks for something that doesn't exist."""


@dataclass(frozen=True, slots=True)
class Skill:
    slug: str
    description: str
    instructions: str
    button: str
    reads: str
    answer: str
    details: tuple[str, ...] = ()

    @property
    def reads_words(self) -> str:
        sent = ", ".join(("its subject and text", *(WITH[d] for d in self.details)))
        return f"{READS[self.reads][2]} Sent for each message: {sent}. No attachments."

    @property
    def action_skill(self) -> str:
        return PREFIX + self.slug

    @property
    def max_emails(self) -> int:
        return READS[self.reads][0]

    @property
    def whole_conversation(self) -> bool:
        return READS[self.reads][1]


def _frontmatter(text: str) -> tuple[dict[str, str], str]:
    parts = text.split("---\n", 2)
    if len(parts) != 3 or parts[0]:
        raise SkillInvalid("SKILL.md must start with a frontmatter block")
    fields: dict[str, str] = {}
    for line in parts[1].splitlines():
        key, sep, value = line.partition(": ")
        if not sep or key not in _FRONT_KEYS or key in fields:
            raise SkillInvalid("SKILL.md frontmatter may only hold name, description and license, once each")
        fields[key] = value.strip()
    return fields, parts[2].strip()


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    if len({k for k, _ in pairs}) != len(pairs):
        raise SkillInvalid("winnowbox.json repeats a field")
    return dict(pairs)


def load_skill(folder: Path) -> Skill:
    """Read and strictly check one skill folder."""
    if {p.name for p in folder.iterdir()} != _FILES or any(p.is_symlink() or p.is_dir() for p in folder.iterdir()):
        raise SkillInvalid("a skill folder holds SKILL.md and winnowbox.json, and nothing else")
    front, instructions = _frontmatter((folder / "SKILL.md").read_text(encoding="utf-8"))
    name, description = front.get("name", ""), front.get("description", "")
    if name != folder.name or not _NAME.match(name) or len(name) > 64:
        raise SkillInvalid("name must be the folder's name: lower-case letters, digits and hyphens")
    if not 1 <= len(description) <= 1024 or not instructions:
        raise SkillInvalid("a skill needs a description and instructions")
    try:
        listing = json.loads((folder / "winnowbox.json").read_text(encoding="utf-8"), object_pairs_hook=_no_duplicates)
    except json.JSONDecodeError:
        raise SkillInvalid("winnowbox.json is not valid JSON") from None
    if not isinstance(listing, dict) or set(listing) != _LISTING_KEYS:
        raise SkillInvalid("winnowbox.json holds exactly button, reads, with, changes and answer")
    button, reads, details, changes, answer = (listing[k] for k in ("button", "reads", "with", "changes", "answer"))
    if not isinstance(button, str) or not 1 <= len(button.strip()) <= 60:
        raise SkillInvalid("button must be 1 to 60 characters")
    if not isinstance(reads, str) or reads not in READS:
        raise SkillInvalid("reads asks for something Winnowbox doesn't give")
    if not isinstance(details, list) or any(d not in list(WITH) for d in details) or len(set(details)) != len(details):
        raise SkillInvalid("with asks for something Winnowbox doesn't give")
    if changes != []:
        raise SkillInvalid("changes must be empty: skills can't change anything yet")
    if not isinstance(answer, str) or answer not in ANSWERS:
        raise SkillInvalid("answer is not a kind Winnowbox accepts")
    if answer in ONE_EMAIL_ANSWERS and READS[reads][0] > 1:
        raise SkillInvalid("this answer can't name its emails, so the skill must read one at a time")
    return Skill(name, description, instructions, button.strip(), reads, answer, tuple(d for d in WITH if d in details))


def _load_all() -> Mapping[str, Skill]:
    """Every skill in the library. A broken one stops the app from starting."""
    return {s.slug: s for s in (load_skill(f) for f in sorted(SKILLS_DIR.iterdir()) if f.is_dir())}


LIBRARY: Mapping[str, Skill] = _load_all()


def is_library(skill: str | None) -> bool:
    return (skill or "").strip().startswith(PREFIX)


def find(skill: str | None) -> Skill | None:
    """The library skill an action's ``skill`` names, or ``None``."""
    value = (skill or "").strip()
    return LIBRARY.get(value.removeprefix(PREFIX)) if value.startswith(PREFIX) else None
