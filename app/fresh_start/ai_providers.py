"""AI accounts a person might connect one day. Information only: nothing here can be switched on, and no route
accepts a key or token. How each would connect comes from ``docs/research/providers.md``."""

from __future__ import annotations

from app.api.schemas import AiProvider

__all__ = ["AI_PROVIDERS"]


def _p(key: str, name: str, how: str, note: str) -> AiProvider:
    return AiProvider(key=key, name=name, how=how, enabled=False, note=note)


AI_PROVIDERS: tuple[AiProvider, ...] = (
    _p(
        "huggingface",
        "Hugging Face",
        "Sign in with Hugging Face and allow it to make AI requests on your account.",
        "Fresh Start runs on Hugging Face today, on Winnowbox's own account.",
    ),
    _p(
        "openrouter",
        "OpenRouter",
        "Sign in with OpenRouter, with a spending limit you choose.",
        "One account for many models.",
    ),
    _p(
        "openai",
        "ChatGPT (OpenAI)",
        "An OpenAI API key with a spending limit.",
        "Using a ChatGPT plan here needs OpenAI's approval first.",
    ),
    _p(
        "anthropic",
        "Claude (Anthropic)",
        "An Anthropic API key from a workspace with a spending limit.",
        "A Claude subscription can't be used by other companies' apps.",
    ),
    _p(
        "gemini",
        "Gemini (Google)",
        "A Gemini API key from a paid project.",
        "Only the paid tier: Google may learn from what is sent on the free one.",
    ),
    _p("mistral", "Mistral", "A Mistral API key from a paid plan.", "With training on your data switched off."),
    _p("groq", "Groq", "A Groq API key.", "Runs open models very fast."),
)
