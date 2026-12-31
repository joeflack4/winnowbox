"""The providers a person can connect. A fixed table: every address is written here, so no person can make the
server call anything else. HTTPS only; redirects are never followed (``app/ai/adapters.py``).

Model names are checked (``valid_model``): one of the listed ones, or a name of the provider's own shape.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

__all__ = ["PROVIDERS", "ProviderSpec", "valid_model"]

Wire = Literal["openai", "anthropic", "gemini"]

_NAME = r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}"


@dataclass(frozen=True)
class ProviderSpec:
    key: str
    name: str
    """The company that is sent the emails."""
    wire: Wire
    base: str
    check_url: str
    """A request that shows whether a key works and sends nothing else."""
    models: tuple[str, ...]
    """Suggested names, the default first."""
    pattern: str
    """What another model name must look like, in full."""
    key_url: str
    key_help: str
    data_note: str
    passes_on: bool = False
    """It hands the text to another company, the one that runs the model."""
    confirm: str | None = None
    """What the person must confirm before the key is taken: the provider doesn't tell us."""
    refused_prefixes: tuple[str, ...] = ()
    sign_in: bool = False

    @property
    def default_model(self) -> str:
        return self.models[0]


def _spec(key: str, name: str, base: str, **kw: object) -> ProviderSpec:
    kw.setdefault("wire", "openai")
    kw.setdefault("check_url", f"{base}/models")
    return ProviderSpec(key=key, name=name, base=base, **kw)  # type: ignore[arg-type]


_SPECS = (
    _spec(
        "openai",
        "OpenAI",
        "https://api.openai.com/v1",
        models=("gpt-6-luna",),
        pattern=_NAME,
        key_url="https://platform.openai.com/api-keys",
        key_help="Make a project with a monthly spending limit, then a key that may list models and write "
        "chat completions.",
        data_note="OpenAI says it doesn't train on API data by default. Winnowbox asks it not to store the request.",
    ),
    _spec(
        "anthropic",
        "Anthropic",
        "https://api.anthropic.com/v1",
        wire="anthropic",
        models=("claude-haiku-5-5", "claude-sonnet-5-6"),
        pattern=r"claude-[a-z0-9.-]{1,60}",
        key_url="https://platform.claude.com/settings/keys",
        key_help="Make a workspace with a spending limit, then a key in that workspace.",
        data_note="Anthropic says it doesn't train on API data without your permission.",
    ),
    _spec(
        "gemini",
        "Google (Gemini)",
        "https://generativelanguage.googleapis.com/v1beta",
        wire="gemini",
        models=("gemini-2.5-flash-lite",),
        pattern=r"gemini-[a-z0-9.-]{1,60}",  # goes into the address: no slash, colon or "%"
        key_url="https://aistudio.google.com/apikey",
        key_help="Use a key of a paid project, with a spending cap.",
        data_note="Google may learn from what is sent on the free tier, and people there may read it. "
        "Only use a paid project.",
        confirm="This key belongs to a paid project, so Google doesn't learn from what is sent.",
    ),
    _spec(
        "huggingface",
        "Hugging Face",
        "https://router.huggingface.co/v1",
        check_url="https://huggingface.co/api/whoami-v2",
        models=("openai/gpt-oss-20b:deepinfra", "openai/gpt-oss-20b:groq", "openai/gpt-oss-120b:crusoe"),
        # The ":host" part is required: it pins who runs the model. ":cheapest" and ":fastest" do not.
        pattern=rf"{_NAME}/{_NAME}:(?!(?:cheapest|fastest|preferred|auto)$)[a-z0-9-]{{1,40}}",
        key_url="https://huggingface.co/settings/tokens",
        key_help="Make a fine-grained token with only the permission to make calls to Inference Providers.",
        data_note="Hugging Face says it doesn't keep the content; the company that runs the model has its own rules.",
        passes_on=True,
    ),
    _spec(
        "openrouter",
        "OpenRouter",
        "https://openrouter.ai/api/v1",
        check_url="https://openrouter.ai/api/v1/key",
        models=("openai/gpt-oss-20b", "openai/gpt-oss-120b"),
        pattern=rf"{_NAME}/{_NAME}(?::{_NAME})?",
        key_url="https://openrouter.ai/settings/keys",
        key_help="Or sign in instead. Either way, give the key a credit limit.",
        data_note="Winnowbox asks OpenRouter to use only hosts that keep nothing and don't train on what is sent.",
        passes_on=True,
        sign_in=True,
    ),
    _spec(
        "groq",
        "Groq",
        "https://api.groq.com/openai/v1",
        models=("openai/gpt-oss-20b", "openai/gpt-oss-120b"),
        pattern=rf"(?:{_NAME}/)?{_NAME}",
        key_url="https://console.groq.com/keys",
        key_help="Set a spend limit for your organization first: Groq has none per key.",
        data_note="Groq says it keeps no request content by default, and up to 30 days to stop abuse.",
    ),
    _spec(
        "together",
        "Together AI",
        "https://api.together.ai/v1",
        models=("Qwen/Qwen3.5-9B",),
        pattern=rf"{_NAME}/{_NAME}",
        key_url="https://api.together.ai/settings/api-keys",
        key_help="Keep a low balance or set a spending limit.",
        data_note="Check Together's own settings for storing and training before you connect.",
    ),
    _spec(
        "deepinfra",
        "DeepInfra",
        "https://api.deepinfra.com/v1/openai",
        check_url="https://api.deepinfra.com/v1/me",
        models=("openai/gpt-oss-20b", "openai/gpt-oss-120b"),
        pattern=rf"{_NAME}/{_NAME}",
        refused_prefixes=("google/", "anthropic/"),  # passed on to those companies, under other data rules
        key_url="https://deepinfra.com/dash/api_keys",
        key_help="Set a usage limit in your account.",
        data_note="DeepInfra says it doesn't keep or train on request content for models it runs itself.",
    ),
    _spec(
        "fireworks",
        "Fireworks AI",
        "https://api.fireworks.ai/inference/v1",
        models=("accounts/fireworks/models/gpt-oss-20b",),
        pattern=rf"accounts/{_NAME}/models/{_NAME}",
        key_url="https://app.fireworks.ai/settings/users/api-keys",
        key_help="Set a spending limit in your account.",
        data_note="Fireworks says it doesn't keep request content for open models.",
    ),
    _spec(
        "mistral",
        "Mistral",
        "https://api.mistral.ai/v1",
        models=("mistral-small-latest",),
        pattern=_NAME,
        key_url="https://console.mistral.ai/api-keys",
        key_help="Use a paid plan with a spending limit, and switch training off.",
        data_note="Mistral may train on what is sent unless that is switched off in your account.",
        confirm="Training on my data is switched off in this Mistral account.",
    ),
)

PROVIDERS: dict[str, ProviderSpec] = {p.key: p for p in _SPECS}


#: Models that search the web, browse or run code by themselves, and routers that may pick one. A provider gets no
#: tools: it is given text and gives text back.
_HAS_TOOLS = re.compile(
    r":online|search|perplexity/|sonar|deep-?research|computer-use|compound|browser|code-interpreter|^openrouter/"
)


def valid_model(spec: ProviderSpec, name: str) -> bool:
    if _HAS_TOOLS.search(name.lower()):
        return False
    if len(name) > 120 or ".." in name or name.lower().startswith(spec.refused_prefixes or ("\0",)):
        return False
    return name in spec.models or re.fullmatch(spec.pattern, name) is not None
