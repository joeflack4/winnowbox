"""What the person turned down or picked in a run, by sender. Pure.

Only label names from the person's own decisions come out of here, keyed by the sender's address. Nothing an email
says is ever part of a lesson, and the model is told lessons as label numbers only (``prompt.py``).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

__all__ = ["Decided", "Lesson", "lessons"]


@dataclass(frozen=True, slots=True)
class Decided:
    """One email the person decided on."""

    sender: str
    """The sender's bare address."""
    rejected: bool
    label: str | None
    picked: bool = False
    turned_down: str | None = None


@dataclass(frozen=True, slots=True)
class Lesson:
    turned_down: frozenset[str]
    picked: str | None


def lessons(decided: Iterable[Decided]) -> dict[str, Lesson]:
    """``{sender: lesson}`` from decisions in the order they were made: a later one wins."""
    turned: dict[str, set[str]] = {}
    picked: dict[str, str | None] = {}
    for d in decided:
        if not d.sender:
            continue
        no = turned.setdefault(d.sender, set())
        picked.setdefault(d.sender, None)
        down = d.label if d.rejected else d.turned_down
        if down:
            no.add(down)
            if picked[d.sender] == down:
                picked[d.sender] = None
        if not d.rejected and d.label:
            no.discard(d.label)  # approved after all
            if d.picked:
                picked[d.sender] = d.label
    return {s: Lesson(frozenset(no), picked[s]) for s, no in turned.items() if no or picked[s]}
