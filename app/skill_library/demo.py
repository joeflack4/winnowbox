"""Stand-in answers for the demo: no model is called. Keyed to the made-up mail in ``app/gmail/fixtures.py``."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

__all__ = ["SAMPLES", "has_example", "stand_in"]

#: The made-up emails each skill is tried on in the gallery.
SAMPLES: dict[str, tuple[str, ...]] = {
    "what-needs-me": ("t08", "t09", "t23"),
    "find-dates": ("t07",),
    "job-tracker": ("t05", "t07", "t04"),
    "draft-reply": ("t08",),
}

_NEEDS: dict[str, dict[str, Any]] = {
    "t08": {"text": "Reply to Ben about lunch.", "due": "Thursday"},
    "t09": {"text": "Sign the contract so work can start.", "due": "Today"},
    "t11": {"text": "Return the permit form with 60 USD.", "due": "End of the month"},
    "t23": {"text": "Pay the card balance of 312.40 USD.", "due": "December 28"},
    "t13": {"text": "Confirm the dinner venue.", "due": "Friday"},
    "t27": {"text": "Tell Pat who the invoice goes to."},
    "t05": {"text": "Decide whether to apply for the opening.", "unsure": True},
}
_DATES: dict[str, list[dict[str, Any]]] = {
    "t07": [
        {
            "title": "Hiring meetup",
            "date": "2027-01-14",
            "location": "Example Hall",
            "quote": "Join our hiring meetup on January 14 at Example Hall.",
        }
    ],
    "t23": [
        {
            "title": "Card payment due",
            "date": "2026-12-28",
            "quote": "The balance is 312.40 USD, due on December 28.",
        }
    ],
}
_JOBS: dict[str, list[str]] = {
    "t04": ["Job Alerts", "5 openings", "lead", "Your daily job matches"],
    "t05": ["Wingtip Studio", "Senior Engineer", "lead", "We have one opening at Wingtip Studio"],
    "t07": ["Meetup Events", "-", "not clear", "Join our hiring meetup on January 14"],
}
_REPLIES: dict[str, str] = {
    "t08": "Hi Ben,\n\nThanks for asking. Thursday [works / does not work] for me. "
    "Shall we say [time] at [place]?\n\nBest",
}


NO_REPLY = "There is no example reply for this email."
_EXAMPLES: dict[str, dict[str, Any]] = {
    "what-needs-me": _NEEDS,
    "find-dates": _DATES,
    "job-tracker": _JOBS,
    "draft-reply": _REPLIES,
}


def has_example(slug: str, thread_id: str) -> bool:
    return thread_id in _EXAMPLES.get(slug, {})


def stand_in(slug: str, thread_ids: Sequence[str]) -> dict[str, Any]:
    """A written-in-advance answer about the made-up mail it knows. Nothing is made up for any other email."""
    known = [t for t in thread_ids if has_example(slug, t)]
    if slug == "what-needs-me":
        return {"items": [{"thread_id": t, **_NEEDS[t]} for t in known]}
    if slug == "find-dates":
        return {"entries": [{"thread_id": t, **e} for t in known for e in _DATES[t]]}
    if slug == "job-tracker":
        return {
            "columns": ["From", "Role", "Status", "Why"],
            "rows": [{"thread_id": t, "cells": _JOBS[t]} for t in known],
        }
    first = thread_ids[0] if thread_ids else ""
    return {"thread_id": first, "body": _REPLIES.get(first, NO_REPLY)}
