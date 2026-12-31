"""A model on the person's own computer (Ollama, LM Studio). This server never contacts it.

The person's browser asks it: the server writes a job (``app/api/local_jobs.py``), the browser asks the model at
``127.0.0.1`` and posts back what it said, and the server checks that like any model's answer. So there is nothing
here to send a request with: this provider only says who answers.
"""

from __future__ import annotations

from typing import Any

from app.ai.base import LlmNotConfigured, LlmReply

__all__ = ["LOCAL_LABEL", "LocalProvider"]


class LocalProvider:
    name = "Your computer"
    model = ""
    """Which model is a choice kept in the person's browser: the server doesn't know it."""
    available = True

    async def complete(
        self, *, system: str, user: str, schema: dict[str, Any], max_tokens: int, seconds: float
    ) -> LlmReply:
        raise LlmNotConfigured  # nothing of ours may stand in for it


#: What a run answered this way has in ``runs.ai`` (``who_label``: a person's own AI).
LOCAL_LABEL = f"own:{LocalProvider.name}"
