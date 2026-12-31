"""``RoutineRunner``: one POST to a Claude Code routine's fire URL (guide sections 4.3 to 4.5).

Request format (Anthropic's "Trigger a routine through the API" page, read when this was written):
``POST https://api.anthropic.com/v1/claude_code/routines/{id}/fire`` with headers ``Authorization:
Bearer <routine token>``, ``anthropic-version`` and ``Content-Type: application/json``, and a body
``{"text": "<up to 65,536 characters>"}``. A 200 answers ``claude_code_session_id`` and
``claude_code_session_url``. The endpoint is experimental, has no idempotency key, and answers 429
with ``Retry-After`` at the hourly limit. The ``anthropic-beta`` header is accepted but optional.

Rules kept here:

- The request is sent once. A timeout or any ambiguous failure raises ``RunnerTimeout``; the run
  then becomes ``unknown`` and is never retried, because a retry could start a second session.
- A definite refusal (4xx, 503, connection refused) raises ``RunnerUnavailable``; nothing started.
- Only an ``https`` URL on ``api.anthropic.com`` from the secret is accepted.
- The URL and the token are never logged and never appear in an error message.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.runner.base import (
    Delivery,
    JobSpec,
    RunnerRateLimited,
    RunnerStatus,
    RunnerTimeout,
    RunnerUnavailable,
    StartResult,
)
from app.runner.jobspec import encode_job_spec

ANTHROPIC_API_HOST = "api.anthropic.com"
ANTHROPIC_VERSION = "2026-10-21"
ANTHROPIC_BETA = "experimental-cc-routine-2026-04-01"
FIRE_TIMEOUT_SECONDS = 20.0
_PATH_RE = re.compile(r"^/v1/claude_code/routines/[A-Za-z0-9_\-]{1,100}/fire$")
_SESSION_HOSTS = frozenset({"claude.ai", "www.claude.ai"})


def is_valid_fire_url(url: str) -> bool:
    """True only for ``https://api.anthropic.com/v1/claude_code/routines/<id>/fire``, no credentials or query."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    return (
        parts.scheme == "https"
        and parts.hostname == ANTHROPIC_API_HOST
        and port in (None, 443)
        and parts.username is None
        and parts.password is None
        and not parts.query
        and not parts.fragment
        and bool(_PATH_RE.match(parts.path))
    )


def _session_url(body: Any) -> str | None:
    """The session link from a 200 answer, if it is a plain https claude.ai address."""
    if not isinstance(body, dict):
        return None
    url = body.get("claude_code_session_url")
    if not isinstance(url, str) or len(url) > 2048:
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    return url if parts.scheme == "https" and parts.hostname in _SESSION_HOSTS else None


def _retry_after(response: httpx.Response) -> int | None:
    raw = response.headers.get("retry-after", "")
    return int(raw) if raw.isdigit() and int(raw) < 86_400 * 2 else None


class RoutineRunner:
    """Starts one routine session per ``start`` call."""

    name = "routine"

    def __init__(
        self,
        fire_url: str,
        token: str,
        *,
        delivery: Delivery = "callback",
        http: httpx.AsyncClient | None = None,
        timeout: float = FIRE_TIMEOUT_SECONDS,
    ) -> None:
        self._url = fire_url if is_valid_fire_url(fire_url) else None
        self._token = token if token.strip() else None
        self._delivery = delivery
        self._http = http
        self._timeout = timeout

    def __repr__(self) -> str:  # never show the URL or token
        return "RoutineRunner()"

    @property
    def configured(self) -> bool:
        return self._url is not None and self._token is not None

    async def status(self) -> RunnerStatus:
        return RunnerStatus("connected" if self.configured else "not_connected", self._delivery)

    async def start(self, job: JobSpec) -> StartResult:
        """Fire once. Raises ``RunnerUnavailable`` (nothing started), ``RunnerRateLimited`` (429) or
        ``RunnerTimeout`` (outcome unknown)."""
        if self._url is None or self._token is None:
            raise RunnerUnavailable("Claude is not connected")
        text = encode_job_spec(job)  # may raise JobSpecTooLarge, before anything is sent
        headers = {
            "Authorization": f"Bearer {self._token}",
            "anthropic-version": ANTHROPIC_VERSION,
            "anthropic-beta": ANTHROPIC_BETA,
            "Content-Type": "application/json",
        }
        try:
            if self._http is not None:
                response = await self._http.post(
                    self._url, headers=headers, json={"text": text}, timeout=self._timeout, follow_redirects=False
                )
            else:
                async with httpx.AsyncClient(timeout=self._timeout, follow_redirects=False, trust_env=False) as client:
                    response = await client.post(self._url, headers=headers, json={"text": text})
        except httpx.ConnectError:
            raise RunnerUnavailable("Could not reach Claude", code="runner_unavailable") from None
        except httpx.TransportError:
            # Timeouts and mid-request failures: a session may have started. Never retried.
            raise RunnerTimeout("Claude did not answer") from None
        return self._interpret(response)

    @staticmethod
    def _interpret(response: httpx.Response) -> StartResult:
        status = response.status_code
        if status == 200:
            try:
                body = response.json()
            except ValueError:
                body = None
            return StartResult(session_url=_session_url(body), status="running")
        if status == 429:
            raise RunnerRateLimited(retry_after=_retry_after(response))
        if status == 503 or 300 <= status < 500:
            # A definite refusal (a redirect is not followed): nothing was started.
            raise RunnerUnavailable("Claude refused the request", code="runner_unavailable")
        # Other 5xx and any odd status: unknown whether a session started.
        raise RunnerTimeout("Claude gave an unclear answer", code="unclear_answer")
