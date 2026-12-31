"""One small interface for every model, and the kinds of failure.

A provider only turns text into text. It gets no tools, and callers check every answer. Errors say what kind of
failure it was and nothing else: a provider's own message can repeat an email or a key, so it is neither logged,
raised, shown nor stored.

"A bad answer" is the fifth kind: the request worked and the text is not what was asked for. Whoever reads the
answer says so (``app.skill_library.answers.AnswerInvalid``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

__all__ = [
    "LlmBusy",
    "LlmDailyLimit",
    "LlmDown",
    "LlmError",
    "LlmNotConfigured",
    "LlmOutOfCredit",
    "LlmProvider",
    "LlmRefused",
    "LlmReply",
    "OffProvider",
]


class LlmError(Exception):
    """A request that gave no answer. ``maybe_spent``: the provider may have done (and charged) the work."""

    maybe_spent = False

    def __init__(self, *, maybe_spent: bool = False) -> None:
        super().__init__(type(self).__name__)
        self.maybe_spent = maybe_spent


class LlmNotConfigured(LlmError):
    """No key, or the provider refused it."""


class LlmOutOfCredit(LlmError):
    """The account has no credit left, or its own spending limit is reached."""


class LlmBusy(LlmError):
    """Too many requests, also after a retry."""


class LlmDailyLimit(LlmError):
    """Winnowbox's own daily limit for the hosted AI (``app/ai/hosted.py``). Nothing was sent."""


class LlmDown(LlmError):
    """No connection, a timeout, or an answer that is not one."""


class LlmRefused(LlmDown):
    """The provider would not take the request (400, 404, 422). Most often the model's name."""


@dataclass(frozen=True, slots=True)
class LlmReply:
    text: str
    #: As the provider reports them. 0 when it reports none.
    input_tokens: int = 0
    output_tokens: int = 0


class LlmProvider(Protocol):
    name: str
    """The company that is sent the text."""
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
