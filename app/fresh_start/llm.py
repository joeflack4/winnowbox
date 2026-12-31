"""The language model behind Fresh Start when the deployment pays for it.

- ``off``: nothing is configured; every call says so.
- ``fake``: sensible answers from words in the email, no network. Demo mode, tests and e2e.
- ``huggingface``: Hugging Face Inference Providers, on the deployment's token.

The interface and the adapters for every provider are in ``app/ai``; people's own accounts are chosen there
(``app.ai.who``). A provider only turns text into text. It gets no tools, and callers check every answer
(``app.fresh_start.prompt``).
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from app.ai.adapters import MAX_REPLY_BYTES, OpenAiStyle
from app.ai.base import (
    LlmBusy,
    LlmDailyLimit,
    LlmDown,
    LlmError,
    LlmNotConfigured,
    LlmOutOfCredit,
    LlmProvider,
    LlmReply,
    OffProvider,
)
from app.ai.providers import PROVIDERS
from app.core.config import Config
from app.fresh_start.labels import PRESETS

__all__ = [
    "MAX_REPLY_BYTES",
    "FakeProvider",
    "HuggingFaceProvider",
    "LlmBusy",
    "LlmDailyLimit",
    "LlmDown",
    "LlmError",
    "LlmNotConfigured",
    "LlmOutOfCredit",
    "LlmProvider",
    "LlmReply",
    "OffProvider",
    "make_provider",
]

HF_URL = f"{PROVIDERS['huggingface'].base}/chat/completions"
"""The only address a request may go to. Not a setting on purpose."""


class HuggingFaceProvider(OpenAiStyle):
    """Chat completions through Hugging Face's router, on the deployment's token. Its model is a setting of the
    deployment, so it is not held to the list a person's model is."""

    def __init__(
        self,
        token: str | None,
        model: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        super().__init__(PROVIDERS["huggingface"], token, model, transport=transport, sleep=sleep)


# ---------------------------------------------------------------- the fake

#: Words that point to a preset. Each word found in the email is one vote; the subject and sender count double.
_HINTS: dict[str, tuple[str, ...]] = {
    "bills": ("invoice", "amount due", "payment due", " bill", "overdue", "past due"),
    "receipts": ("receipt", "order confirm", "your order", "thanks for your purchase", "refund", "renewed"),
    "deliveries": ("shipped", "out for delivery", "delivered", "parcel", "tracking", "package"),
    "banking": ("bank", "statement is ready", "transfer", "deposit", "credit card", "savings", "portfolio"),
    "travel": ("flight", "hotel", "boarding", "check-in", "itinerary", "train to", "your trip", "car hire"),
    "health": ("doctor", "dentist", "dental", "clinic", "prescription", "pharmacy", "test results", "physio"),
    "personal": ("love,", "mum", "dad", "grandma", "birthday", "dinner on", "see you soon", "hugs"),
    "work": ("project", "q3", "q4", "draft", "deck", "roadmap", "client", "budget review", "handover"),
    "meetings": ("invitation:", "meeting", "rescheduled", "agenda", "calendar", "video call"),
    "newsletters": ("newsletter", "digest", "brief:", "this week in", "weekly", "issue #", "reading list"),
    "promotions": ("% off", "sale", "coupon", "last chance", "deal", "exclusive offer", "free shipping"),
    "accounts": ("password", "sign-in", "verification code", "verify your", "security alert", "terms of service"),
    "job-search": ("job alert", "recruiter", "interview", "your application", "hiring"),
    "school": ("homework", "teacher", "school", "course", "lecture", "enrol"),
    "home": ("rent", "landlord", "plumber", "building", "tenancy", "boiler"),
    "insurance": ("insurance", "policy", "claim"),
    "government": ("tax", "council", "permit", "ballot", "city hall"),
    "events": ("tickets", "concert", "festival", "doors open", "match day"),
    "social": ("followed you", "liked your", "commented on", "friend request", "mentioned you"),
    "notifications": ("build failed", "deploy", "pull request", "disk usage", "uptime", "error rate"),
    "support": ("your ticket", "case #", "support request", "help request"),
    "pitches": ("we offer", "quick question about your"),
    "community": ("donation", "volunteer", "charity", "fundraiser", "club"),
}


class FakeProvider:
    """Answers like a careful model would, from ``_HINTS`` and the words of the labels it is offered.

    ``fail_with`` makes the next calls raise that error until it is set back to ``None`` (tests).
    """

    name = "Built-in demo"
    model = "keywords"
    available = True

    def __init__(self) -> None:
        self.fail_with: LlmError | None = None
        self.calls = 0

    async def complete(
        self, *, system: str, user: str, schema: dict[str, Any], max_tokens: int, seconds: float
    ) -> LlmReply:
        self.calls += 1
        await asyncio.sleep(0)
        if self.fail_with is not None:
            raise self.fail_with
        data = json.loads(user)
        labels = [(x["n"], _words_for(x["name"], x.get("about", ""))) for x in data["labels"]]
        answers = []
        for email in data["emails"]:
            head = f"{email['from']} {email['subject']}".casefold()
            text = str(email.get("text", "")).casefold()
            no = email.get("no", [])
            scores = [(sum(2 * (w in head) + (w in text) for w in words), -n) for n, words in labels if n not in no]
            best, number = max(scores, default=(0, 0))
            sure = "high" if best >= 4 else "medium" if best >= 2 else "low"
            label = -number if best else 0
            if "picked" in email:
                label, sure = email["picked"], "medium"
            answers.append({"email": email["n"], "label": label, "sure": sure})
        text = json.dumps({"answers": answers})
        return LlmReply(text, len(system + user) // 4, len(text) // 4)


def _words_for(name: str, about: str) -> tuple[str, ...]:
    for preset in PRESETS:
        if about == preset.description or name == preset.name:
            return _HINTS[preset.key]
    return tuple(w for w in re.findall(r"[^\W_]{4,}", name.casefold()))


def make_provider(config: Config) -> LlmProvider:
    """The provider the deployment's settings ask for (``LLM_MODE``)."""
    if config.llm_mode == "huggingface":
        return HuggingFaceProvider(config.hf_token, config.llm_model)
    return FakeProvider() if config.llm_mode == "fake" else OffProvider()
