"""The language model behind Fresh Start: one small interface, three implementations.

- ``off``: nothing is configured; every call says so.
- ``fake``: sensible answers from words in the email, no network. Demo mode, tests and e2e.
- ``huggingface``: Hugging Face Inference Providers, whose router speaks OpenAI's chat completions.

A provider only turns text into text. It gets no tools, and callers check every answer
(``app.fresh_start.prompt``). Errors say what kind of failure it was and nothing else: a provider's own
message can repeat the email, so it is neither logged, raised nor stored.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from app.core.config import Config
from app.fresh_start.labels import PRESETS

__all__ = [
    "FakeProvider",
    "HuggingFaceProvider",
    "LlmBusy",
    "LlmDown",
    "LlmError",
    "LlmNotConfigured",
    "LlmOutOfCredit",
    "LlmProvider",
    "LlmReply",
    "OffProvider",
    "make_provider",
]

HF_URL = "https://router.huggingface.co/v1/chat/completions"
"""The only address a request may go to. Not a setting on purpose."""
MAX_REPLY_BYTES = 200_000
MAX_TRIES = 2
MAX_RETRY_WAIT = 3.0


class LlmError(Exception):
    """A request that gave no answer. ``maybe_spent``: the provider may have done (and charged) the work."""

    maybe_spent = False

    def __init__(self, *, maybe_spent: bool = False) -> None:
        super().__init__(type(self).__name__)
        self.maybe_spent = maybe_spent


class LlmNotConfigured(LlmError):
    """No token, or the provider refused it."""


class LlmOutOfCredit(LlmError):
    """The account has no credit left (402)."""


class LlmBusy(LlmError):
    """Too many requests (429), also after a retry."""


class LlmDown(LlmError):
    """No connection, a timeout, or an answer that is not one."""


@dataclass(frozen=True, slots=True)
class LlmReply:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0


class LlmProvider(Protocol):
    name: str
    model: str

    @property
    def available(self) -> bool:
        """True when a request has a chance of working. Makes no request."""
        ...

    async def complete(
        self, *, system: str, user: str, schema: dict[str, Any], max_tokens: int, seconds: float
    ) -> LlmReply:
        """One answer in the form of ``schema`` within ``seconds`` seconds, or an ``LlmError``."""
        ...


class OffProvider:
    name = "Off"
    model = ""
    available = False

    async def complete(
        self, *, system: str, user: str, schema: dict[str, Any], max_tokens: int, seconds: float
    ) -> LlmReply:
        raise LlmNotConfigured


class HuggingFaceProvider:
    """Chat completions through Hugging Face's router, on the token's account."""

    name = "Hugging Face"

    def __init__(
        self,
        token: str | None,
        model: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._token = token
        self.model = model
        self._transport = transport
        self._sleep = sleep

    def __repr__(self) -> str:
        return "HuggingFaceProvider(<token hidden>)"

    @property
    def available(self) -> bool:
        return bool(self._token)

    async def complete(
        self, *, system: str, user: str, schema: dict[str, Any], max_tokens: int, seconds: float
    ) -> LlmReply:
        if not self._token:
            raise LlmNotConfigured
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "max_tokens": max_tokens,
            "temperature": 0,
            "stream": False,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "answers", "strict": True, "schema": schema},
            },
        }
        if "gpt-oss" in self.model:
            body["reasoning_effort"] = "low"  # thinking is billed as output; sorting needs little
        started = time.monotonic()
        try:
            async with (
                asyncio.timeout(seconds),
                httpx.AsyncClient(
                    timeout=httpx.Timeout(seconds, connect=5.0), follow_redirects=False, transport=self._transport
                ) as client,
            ):
                for attempt in range(1, MAX_TRIES + 1):
                    status, retry_after, data = await self._post(client, body)
                    if status != 429:
                        break
                    left = seconds - (time.monotonic() - started)
                    if attempt == MAX_TRIES or retry_after > min(MAX_RETRY_WAIT, left / 2):
                        raise LlmBusy
                    await self._sleep(retry_after)
        except (httpx.ConnectError, httpx.ConnectTimeout):
            raise LlmDown from None  # never sent
        except (httpx.HTTPError, TimeoutError):
            raise LlmDown(maybe_spent=True) from None
        return self._reply(status, data)

    async def _post(self, client: httpx.AsyncClient, body: dict[str, Any]) -> tuple[int, float, bytes]:
        headers = {"Authorization": f"Bearer {self._token}", "Accept": "application/json"}
        async with client.stream("POST", HF_URL, json=body, headers=headers) as response:
            raw = response.headers.get("retry-after", "")
            retry_after = float(raw) if raw.isdigit() and len(raw) < 7 else 1.0
            data = b""
            if response.status_code == 200:
                async for chunk in response.aiter_bytes():
                    data += chunk
                    if len(data) > MAX_REPLY_BYTES:
                        raise LlmDown(maybe_spent=True)
            return response.status_code, retry_after, data

    @staticmethod
    def _reply(status: int, data: bytes) -> LlmReply:
        if status == 402:
            raise LlmOutOfCredit
        if status in (401, 403):
            raise LlmNotConfigured
        if status != 200:
            raise LlmDown(maybe_spent=status >= 500)
        try:
            answer = json.loads(data)
            if "error" in answer:  # the router may put an error in a 200 answer
                code = answer["error"].get("code")
                raise LlmOutOfCredit if code == 402 else LlmBusy if code == 429 else LlmDown(maybe_spent=True)
            text = answer["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError):
            raise LlmDown(maybe_spent=True) from None
        usage = answer.get("usage")
        usage = usage if isinstance(usage, dict) else {}
        return LlmReply(
            text if isinstance(text, str) else "",
            _count(usage.get("prompt_tokens")),
            _count(usage.get("completion_tokens")),
        )


def _count(value: Any) -> int:
    return value if type(value) is int and 0 <= value < 10_000_000 else 0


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
