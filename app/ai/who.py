"""Who answers for this person: the one place that decides (docs/plans/ai-accounts.md).

Rules it keeps: it never falls back from one to another; the deployment's token is never used for a person who did
not choose Winnowbox's hosted AI (the owner's own deployment is the owner's); and a mailbox somebody connected gets
no AI unless ``CONNECTED_GMAIL_AI`` allows it.

"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from fastapi import Request
from psycopg import AsyncConnection

from app.ai import hosted as hosting
from app.ai.accounts import AiAccounts, AiMode
from app.ai.base import LlmProvider, OffProvider
from app.ai.local import LocalProvider
from app.ai.providers import PROVIDERS
from app.api.common import mailbox_of, own_connection
from app.core.config import Config
from app.fresh_start.llm import FakeProvider, make_provider

__all__ = ["Answerer", "Use", "gate_allows", "hosted_model", "who_answers"]

#: ``skill``: a library skill on emails the person ticked and clicked. ``fresh_start``: suggesting labels for mail
#: nobody picked one by one.
Use = Literal["skill", "fresh_start"]


@dataclass(frozen=True)
class Answerer:
    mode: AiMode
    provider: LlmProvider
    """Ask this one. Not ``available``: nobody answers (and nobody else may be asked instead)."""
    own: bool = False
    """The person's own account: none of Winnowbox's daily limits."""
    passes_on: bool = False
    """The company hands the text on to the one that runs the model."""
    blocked: bool = False
    """A connected mailbox that ``CONNECTED_GMAIL_AI`` keeps AI away from."""
    hosted: bool = False
    """Winnowbox's hosted AI, chosen and agreed to: its money limits apply instead of the others."""

    @property
    def label(self) -> str:
        """Whose account and which company, as kept on a run and said to the browser."""
        if self.hosted:  # the text agreed to names the model too
            return f"hosted:{getattr(self.provider, 'version', '')}" if self.provider.available else "none"
        if self.own:
            return f"own:{self.provider.name}"
        return f"winnowbox:{self.provider.name}" if self.provider.available else "none"


def gate_allows(config: Config, use: Use) -> bool:
    """May an AI read a mailbox that somebody connected themselves?"""
    return config.connected_gmail_ai == "all" or (config.connected_gmail_ai == "clicks" and use == "skill")


def _deployment(request: Request) -> LlmProvider:
    state = request.app.state
    provider: LlmProvider | None = getattr(state, "llm", None)
    if provider is None:
        provider = state.llm = make_provider(state.config)
    return provider


def _built_in(request: Request) -> LlmProvider:
    """The keyword sorter, for made-up mail only."""
    state = request.app.state
    provider: LlmProvider | None = getattr(state, "sample_llm", None)
    if provider is None:
        provider = state.sample_llm = FakeProvider()
    return provider


def hosted_model(request: Request) -> tuple[LlmProvider, hosting.Price] | None:
    """The deployment's model as it may be offered to this person, or ``None``: ``HOSTED_AI`` is off, no key, a model
    with no price, or a daily limit of nothing (which the owner doesn't have)."""
    config = request.app.state.config
    stand_in: LlmProvider | None = getattr(request.app.state, "hosted_llm", None)  # test hooks only
    if stand_in is None and not config.hosted_ai:
        return None
    nothing = not (config.hosted_ai_daily_usd and config.hosted_ai_daily_usd_all)
    if nothing and not request.state.user.is_owner:
        return None
    provider = stand_in or _deployment(request)
    price = hosting.PRICES.get(provider.model)
    return (provider, price) if provider.available and price is not None else None


def _counted(request: Request, inner: LlmProvider, price: hosting.Price, version: str | None) -> LlmProvider:
    state = request.app.state
    return hosting.HostedProvider(
        inner, price=price, db=state.pool, user_id=request.state.user.id, config=state.config, version=version
    )


async def who_answers(request: Request, use: Use, conn: AsyncConnection[Any] | None = None) -> Answerer:
    """``conn``: the person's connection, when the caller holds one already (never take a second one)."""
    if conn is None:
        async with own_connection(request) as own:
            return await who_answers(request, use, own)
    state = request.app.state
    user = request.state.user
    connected = not user.is_owner and mailbox_of(request) is not None
    accounts: AiAccounts = state.ai
    mode, chosen = await accounts.choice(conn)
    if connected and not gate_allows(state.config, use):
        return Answerer(mode, OffProvider(), blocked=True)

    if mode == "own" and chosen in PROVIDERS:
        spec = PROVIDERS[chosen]
        provider: LlmProvider | None = await accounts.open(conn, user.id, chosen)
        if provider is None:
            provider = OffProvider()
        return Answerer(mode, provider, own=True, passes_on=spec.passes_on)
    if mode == "local":  # their own computer: their browser asks it, and nothing of ours is used up
        return Answerer(mode, LocalProvider(), own=True)
    if mode == "hosted":
        model = hosted_model(request)
        agreed = await hosting.agreement(conn)
        if model is None or agreed is None or agreed[0] != hosting.terms_version(model[0].model, connected=connected):
            return Answerer(mode, OffProvider())
        return Answerer(mode, _counted(request, *model, agreed[0]), passes_on=True, hosted=True)
    if mode != "none":  # a choice this version doesn't know: nobody stands in
        return Answerer(mode, OffProvider())

    if user.is_owner:  # the owner's own deployment, as before
        if use == "skill" and not state.config.skills_ai:
            return Answerer(mode, OffProvider())
        provider = _deployment(request)
        passes_on = provider.name == "Hugging Face"
        price = hosting.PRICES.get(provider.model)
        if provider.available and price is not None:  # no limit for the owner, but counted
            provider = _counted(request, provider, price, None)
        return Answerer(mode, provider, passes_on=passes_on)
    elif connected or use == "skill":  # sample skills have their written examples (the sample runner)
        return Answerer(mode, OffProvider())
    else:
        provider = _built_in(request)
    return Answerer(mode, provider, passes_on=provider.name == "Hugging Face")
