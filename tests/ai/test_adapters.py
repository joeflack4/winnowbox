"""The providers' wire formats against a stand-in (``httpx.MockTransport``): no real provider is ever called."""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx
import pytest

from app.ai.adapters import adapter
from app.ai.base import LlmBusy, LlmDown, LlmError, LlmNotConfigured, LlmOutOfCredit, LlmRefused
from app.ai.providers import PROVIDERS, valid_model

KEY = "sk-made-up-0123456789-WXYZ"
SCHEMA = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}
THEIRS = f"Your key {KEY} and the email 'lunch on Thursday?' were refused"


def answer_for(wire: str) -> dict[str, Any]:
    if wire == "anthropic":
        blocks = [{"type": "thinking", "thinking": ""}, {"type": "text", "text": "{}"}]
        return {"content": blocks, "usage": {"input_tokens": 7, "output_tokens": 3}}
    if wire == "gemini":
        usage = {"promptTokenCount": 7, "candidatesTokenCount": 2, "thoughtsTokenCount": 1}
        return {"candidates": [{"content": {"parts": [{"text": "{}"}]}}], "usageMetadata": usage}
    return {"choices": [{"message": {"content": "{}"}}], "usage": {"prompt_tokens": 7, "completion_tokens": 3}}


async def ask(provider: str, handler: Any, model: str | None = None) -> Any:
    spec = PROVIDERS[provider]
    made = adapter(provider, KEY, model or spec.default_model, transport=httpx.MockTransport(handler))
    assert KEY not in repr(made)
    return await made.complete(system="s", user="u", schema=SCHEMA, max_tokens=50, seconds=5)


@pytest.mark.parametrize("provider", sorted(PROVIDERS))
async def test_each_provider_is_asked_at_its_fixed_address_and_reports_tokens(provider: str) -> None:
    spec, seen = PROVIDERS[provider], []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=answer_for(spec.wire))

    reply = await ask(provider, handle)
    assert (reply.text, reply.input_tokens, reply.output_tokens) == ("{}", 7, 3)
    [sent] = seen
    assert str(sent.url).startswith(spec.base + "/") and sent.url.scheme == "https"
    assert KEY not in str(sent.url) and KEY not in sent.content.decode()
    assert KEY in " ".join(sent.headers.values())
    body = json.loads(sent.content)
    if provider == "openrouter":
        assert body["provider"] == {"zdr": True, "data_collection": "deny", "require_parameters": True}
    if provider == "openai":
        assert body["store"] is False and "temperature" not in body
    if provider == "anthropic":
        assert sent.headers["x-api-key"] == KEY and "temperature" not in body


@pytest.mark.parametrize(
    ("status", "error", "kind"),
    [
        (401, {}, LlmNotConfigured),
        (400, {"status": "INVALID_ARGUMENT", "details": [{"reason": "API_KEY_INVALID"}]}, LlmNotConfigured),
        (402, {}, LlmOutOfCredit),
        (429, {"code": "credit_balance_exhausted"}, LlmOutOfCredit),
        (429, {"code": "project_spend_limit_exceeded"}, LlmOutOfCredit),
        (429, {"type": "rate_limit_error", "details": {"error_code": "enforced_spend_limit_reached"}}, LlmOutOfCredit),
        (402, {"code": 402, "metadata": {"limit_type": "openrouter_in_flight_budget"}}, LlmBusy),
        (429, {"code": "rate_limit_exceeded"}, LlmBusy),
        (404, {}, LlmRefused),
        (529, {}, LlmDown),
        (302, {}, LlmDown),  # a redirect is never followed
        (200, {"code": 502}, LlmDown),
        (200, {"code": 402}, LlmOutOfCredit),
    ],
)
async def test_failures_are_one_of_the_kinds_and_carry_none_of_the_providers_words(
    status: int, error: dict[str, Any], kind: type[LlmError], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    seen: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        headers = {"retry-after": "0", "location": "https://elsewhere.example.com/"}
        return httpx.Response(status, json={"error": {**error, "message": THEIRS}}, headers=headers)

    with pytest.raises(kind) as raised:
        await ask("openai", handle)
    assert str(raised.value) == type(raised.value).__name__ and raised.value.__cause__ is None
    assert set(seen) == {f"{PROVIDERS['openai'].base}/chat/completions"}
    assert KEY not in caplog.text and "lunch on Thursday" not in caplog.text


async def test_a_key_check_sends_the_key_and_nothing_else() -> None:
    seen = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, str(request.url), request.content))
        return httpx.Response(200, json={"data": []})

    for name in ("openai", "huggingface", "openrouter"):
        await adapter(name, KEY, "m", transport=httpx.MockTransport(handle)).check(seconds=5)
    assert seen == [
        ("GET", "https://api.openai.com/v1/models", b""),
        ("GET", "https://huggingface.co/api/whoami-v2", b""),
        ("GET", "https://openrouter.ai/api/v1/key", b""),
    ]


def test_model_names_are_checked() -> None:
    bad = [
        ("gemini", "gemini-x/../../files"),
        ("gemini", "gemini-2.5:generateContent?key="),
        ("huggingface", "openai/gpt-oss-20b"),  # no host named: anybody might run it
        ("huggingface", "openai/gpt-oss-20b:cheapest"),
        ("deepinfra", "google/gemma-3"),
        ("deepinfra", "Anthropic/claude"),
        ("openai", "https://evil.example.com"),
        ("openai", "a b"),
        ("fireworks", "gpt-oss-20b"),
    ]
    for provider, name in bad:
        assert not valid_model(PROVIDERS[provider], name), (provider, name)
    for spec in PROVIDERS.values():
        assert all(valid_model(spec, m) for m in spec.models), spec.key
        assert spec.base.startswith("https://") and spec.check_url.startswith("https://")
