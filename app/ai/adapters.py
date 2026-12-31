"""The three wire formats, and the check of a key. One request in, one answer out.

Errors are told apart by codes in the body first, then by the status. Only codes on a fixed list are ever looked
for: nothing else of a provider's words is read, logged, raised or stored. The key is only ever in a header.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable, Iterator
from typing import Any

import httpx

from app.ai.base import (
    LlmBusy,
    LlmDown,
    LlmError,
    LlmNotConfigured,
    LlmOutOfCredit,
    LlmRefused,
    LlmReply,
)
from app.ai.providers import PROVIDERS, ProviderSpec

__all__ = ["MAX_REPLY_BYTES", "HttpProvider", "adapter", "client_for", "read_capped"]

MAX_REPLY_BYTES = 200_000
MAX_ERROR_BYTES = 20_000
MAX_TRIES = 2
MAX_RETRY_WAIT = 3.0
ANTHROPIC_VERSION = "2026-10-21"

_NO_CREDIT = frozenset(
    {
        "credit_balance_exhausted",
        "insufficient_quota",
        "organization_usage_limit_exceeded",
        "billing_error",
        "enforced_spend_limit_reached",
        "openrouter_credits",
        "openrouter_key_limit",
    }
)
_SPEND_LIMIT = re.compile(r"[a-z_]{0,40}_spend_limit_exceeded")
#: OpenRouter: too much under way at once for the credit left. It passes.
_BUSY = frozenset({"openrouter_in_flight_budget"})
_BAD_KEY = frozenset({"api_key_invalid", "authentication_error", "invalid_api_key"})


def _codes(value: Any, depth: int = 0) -> Iterator[str | int]:
    """The short values under the keys that name a kind of error. Never a message."""
    if depth > 4:
        return
    if isinstance(value, list):
        for item in value[:10]:
            yield from _codes(item, depth + 1)
    if not isinstance(value, dict):
        return
    for key, item in list(value.items())[:30]:
        if key in ("code", "type", "reason", "status", "error_code", "limit_type"):
            if isinstance(item, str) and len(item) <= 80:
                yield item.lower()
            elif type(item) is int:
                yield item
        if key in ("error", "details", "metadata"):
            yield from _codes(item, depth + 1)


def _flagged(body: Any) -> bool:
    """Does the error say which input a filter objected to? Only the key's presence is looked at."""
    error = body.get("error") if isinstance(body, dict) else None
    metadata = error.get("metadata") if isinstance(error, dict) else None
    return isinstance(metadata, dict) and "flagged_input" in metadata


def _error_of(status: int, body: Any) -> LlmError:
    """``status`` 200: an error that came inside a successful answer."""
    codes = set(_codes(body))
    if codes & _BUSY:
        return LlmBusy()
    words = {c for c in codes if isinstance(c, str)}
    if words & _NO_CREDIT or any(_SPEND_LIMIT.fullmatch(c) for c in words):
        return LlmOutOfCredit()
    if words & _BAD_KEY:
        return LlmNotConfigured()
    if status == 200:
        status = next((c for c in codes if type(c) is int and 400 <= c < 600), 200)
        if status in (402, 429):
            return LlmOutOfCredit() if status == 402 else LlmBusy()
        return LlmDown(maybe_spent=True)
    if status == 402:
        return LlmOutOfCredit()
    if status == 403 and _flagged(body):  # OpenRouter's content filter: it is the text, not the key
        return LlmRefused()
    if status in (401, 403):
        return LlmNotConfigured()
    if status == 429:
        return LlmBusy()
    if status in (400, 404, 422):
        return LlmRefused()
    # Only these say for certain that no work was done. After a 408, or anything unlisted, it may have been.
    return LlmDown(maybe_spent=status not in (405, 413, 415))


def _count(value: Any) -> int:
    return value if type(value) is int and 0 <= value < 10_000_000 else 0


def _json(data: bytes) -> Any:
    try:
        return json.loads(data)
    except (ValueError, RecursionError):
        return None


def client_for(seconds: float, transport: httpx.AsyncBaseTransport | None) -> httpx.AsyncClient:
    """Every outgoing AI request: no redirects, no proxy or certificate settings from the environment, and no
    compression asked for."""
    return httpx.AsyncClient(
        timeout=httpx.Timeout(seconds, connect=5.0),
        follow_redirects=False,
        trust_env=False,
        headers={"Accept-Encoding": "identity"},
        transport=transport,
    )


async def read_capped(response: httpx.Response, most: int) -> bytes | None:
    """The body as it came, or ``None``: it is longer than ``most`` or it is compressed. A compressed answer is never
    unpacked (a small one can become hundreds of megabytes), and no more than ``most`` is ever held."""
    if response.headers.get("content-encoding", "identity").strip().lower() != "identity":
        return None
    data = bytearray()
    async for chunk in response.aiter_bytes():  # with no encoding these are the bytes as sent
        if len(data) + len(chunk) > most:
            return None
        data += chunk
    return bytes(data)


class HttpProvider:
    """The loop every format shares. A subclass says what to send and how to read the answer."""

    def __init__(
        self,
        spec: ProviderSpec,
        key: str | None,
        model: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        base: str | None = None,
    ) -> None:
        """``base``: the local stand-in of demo mode and tests, instead of the provider's address."""
        self.spec = spec
        self.name = spec.name
        self.model = model
        self._key = key
        self._transport = transport
        self._sleep = sleep
        self._base = base or spec.base
        self._check_url = spec.check_url if base is None else f"{base}/{spec.check_url.rsplit('/', 1)[-1]}"

    def __repr__(self) -> str:
        return f"{type(self).__name__}(<key hidden>)"

    @property
    def available(self) -> bool:
        return bool(self._key)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._key}"}

    def _request(self, system: str, user: str, schema: dict[str, Any], max_tokens: int) -> tuple[str, dict[str, Any]]:
        raise NotImplementedError

    def _answer(self, answer: dict[str, Any]) -> LlmReply:
        raise NotImplementedError

    async def check(self, *, seconds: float) -> None:
        """Does the key work? Sends the key and nothing else."""
        await self._run("GET", self._check_url, None, seconds)

    async def complete(
        self, *, system: str, user: str, schema: dict[str, Any], max_tokens: int, seconds: float
    ) -> LlmReply:
        url, body = self._request(system, user, schema, max_tokens)
        data = await self._run("POST", url, body, seconds)
        answer = _json(data)
        if isinstance(answer, dict) and answer.get("error"):  # a router may put an error in a 200 answer
            raise _error_of(200, answer)
        try:
            return self._answer(answer)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise LlmDown(maybe_spent=True) from None

    async def _run(self, method: str, url: str, body: dict[str, Any] | None, seconds: float) -> bytes:
        """The body of a 200 answer, or an ``LlmError``."""
        if not self._key:
            raise LlmNotConfigured
        started = time.monotonic()
        try:
            async with asyncio.timeout(seconds), client_for(seconds, self._transport) as client:
                for attempt in range(1, MAX_TRIES + 1):
                    status, retry_after, data = await self._send(client, method, url, body)
                    if status == 200:
                        return data
                    error = _error_of(status, _json(data))
                    if not isinstance(error, LlmBusy):
                        raise error
                    left = seconds - (time.monotonic() - started)
                    if attempt == MAX_TRIES or retry_after > min(MAX_RETRY_WAIT, left / 2):
                        raise error
                    await self._sleep(retry_after)
        except (httpx.ConnectError, httpx.ConnectTimeout):
            raise LlmDown from None  # never sent
        except (httpx.HTTPError, TimeoutError):
            raise LlmDown(maybe_spent=method == "POST") from None
        raise LlmBusy  # not reached

    async def _send(
        self, client: httpx.AsyncClient, method: str, url: str, body: dict[str, Any] | None
    ) -> tuple[int, float, bytes]:
        headers = {**self._headers(), "Accept": "application/json"}
        async with client.stream(method, url, json=body, headers=headers) as response:
            raw = response.headers.get("retry-after", "")
            retry_after = float(raw) if raw.isascii() and raw.isdigit() and len(raw) < 7 else 1.0
            status = response.status_code
            if status == 200 and method == "GET":
                return status, retry_after, b""  # the status is all a key check needs
            data = await read_capped(response, MAX_REPLY_BYTES if status == 200 else MAX_ERROR_BYTES)
            if data is None and status == 200:
                raise LlmDown(maybe_spent=True)
            return status, retry_after, data or b""  # an error that can't be read is told by its status


#: Hosts where the gpt-oss models take ``reasoning_effort``: thinking is billed as output, and sorting needs little.
_TAKES_EFFORT = ("huggingface", "groq", "together", "deepinfra", "fireworks")
_OPENAI_THINKS = re.compile(r"(?:gpt-[5-9]|o[0-9])")


class OpenAiStyle(HttpProvider):
    """Chat completions, as OpenAI and most hosts speak it."""

    def _request(self, system: str, user: str, schema: dict[str, Any], max_tokens: int) -> tuple[str, dict[str, Any]]:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "stream": False,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "answers", "strict": True, "schema": schema},
            },
        }
        if self.spec.key == "openai":  # its newer models take neither max_tokens nor a temperature
            body |= {"max_completion_tokens": max_tokens, "store": False}
            if _OPENAI_THINKS.match(self.model):
                body["reasoning_effort"] = "low"
        else:
            body |= {"max_tokens": max_tokens, "temperature": 0}
        if "gpt-oss" in self.model and self.spec.key in _TAKES_EFFORT:
            body["reasoning_effort"] = "low"
        if self.spec.key == "openrouter":  # always: only hosts that keep nothing and support the answer format
            body["provider"] = {"zdr": True, "data_collection": "deny", "require_parameters": True}
            # A provider gets no tools: an account's own default must not add web search.
            body["plugins"] = [{"id": "web", "enabled": False}]
        return f"{self._base}/chat/completions", body

    def _answer(self, answer: dict[str, Any]) -> LlmReply:
        text = answer["choices"][0]["message"]["content"]
        usage = answer.get("usage")
        usage = usage if isinstance(usage, dict) else {}
        return LlmReply(
            text if isinstance(text, str) else "",
            _count(usage.get("prompt_tokens")),
            _count(usage.get("completion_tokens")),
        )


class Anthropic(HttpProvider):
    """The Messages API. No temperature: this API version has none."""

    def _headers(self) -> dict[str, str]:
        return {"x-api-key": str(self._key), "anthropic-version": ANTHROPIC_VERSION}

    def _request(self, system: str, user: str, schema: dict[str, Any], max_tokens: int) -> tuple[str, dict[str, Any]]:
        output: dict[str, Any] = {"format": {"type": "json_schema", "schema": schema}}
        if re.match(r"claude-[a-z]+-[5-9]", self.model):  # they think before answering: as little as they can
            output["effort"] = "low"
        body = {
            "model": self.model,
            "max_tokens": max_tokens + 1000,  # thinking counts against it
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "output_config": output,
        }
        return f"{self._base}/messages", body

    def _answer(self, answer: dict[str, Any]) -> LlmReply:
        texts = [b["text"] for b in answer["content"] if b.get("type") == "text" and isinstance(b.get("text"), str)]
        usage = answer.get("usage")
        usage = usage if isinstance(usage, dict) else {}
        read = sum(
            _count(usage.get(k)) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
        )
        return LlmReply(texts[-1] if texts else "", read, _count(usage.get("output_tokens")))


class Gemini(HttpProvider):
    def _headers(self) -> dict[str, str]:
        return {"x-goog-api-key": str(self._key)}  # never in the address, which gets logged

    def _request(self, system: str, user: str, schema: dict[str, Any], max_tokens: int) -> tuple[str, dict[str, Any]]:
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {
                "maxOutputTokens": max_tokens,
                "temperature": 0,
                "responseMimeType": "application/json",
                "responseJsonSchema": schema,
            },
        }
        return f"{self._base}/models/{self.model}:generateContent", body

    def _answer(self, answer: dict[str, Any]) -> LlmReply:
        candidates = answer.get("candidates") or []  # none: it would not answer
        parts = candidates[0].get("content", {}).get("parts", []) if candidates else []
        text = "".join(p["text"] for p in parts if isinstance(p.get("text"), str) and not p.get("thought"))
        usage = answer["usageMetadata"] if not candidates else answer.get("usageMetadata", {})
        return LlmReply(
            text,
            _count(usage.get("promptTokenCount")),
            _count(usage.get("candidatesTokenCount")) + _count(usage.get("thoughtsTokenCount")),
        )


_WIRES: dict[str, type[HttpProvider]] = {"openai": OpenAiStyle, "anthropic": Anthropic, "gemini": Gemini}


def adapter(
    provider: str,
    key: str | None,
    model: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    standin: str | None = None,
) -> HttpProvider:
    """The adapter for one provider of the table. ``standin``: the local stand-in's address (never on Cloud Run)."""
    spec = PROVIDERS[provider]
    base = None if standin is None else f"{standin}/{spec.key}"
    return _WIRES[spec.wire](spec, key, model, transport=transport, base=base)
