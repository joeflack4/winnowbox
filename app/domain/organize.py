"""Organize hierarchy: two stages (guide section 10.4). Pure."""

from __future__ import annotations

from app.domain.models import GmailThread, OrganizeInfo
from app.domain.text import message_text

__all__ = ["ORGANIZE_MARKER", "build_organize_body", "organize_info", "self_reply_recipients"]

ORGANIZE_MARKER = "Organized hierarchy:"


def _after_marker(text: str) -> str | None:
    """The text after the marker line when the first non-blank line is exactly the marker, else ``None``."""
    lines = text.split("\n")
    first = next((i for i, line in enumerate(lines) if line.strip()), None)
    if first is None or lines[first].strip().casefold() != ORGANIZE_MARKER.casefold():
        return None
    rest = lines[first + 1 :]
    while rest and not rest[0].strip():
        rest.pop(0)
    return "\n".join(rest).rstrip()


def organize_info(thread: GmailThread) -> OrganizeInfo:
    """Stage ``copy`` iff the last message has ``SENT`` and starts with the marker line, else ``run``.

    A newer reply always makes the stage ``run`` again, since only the last message counts.
    """
    if not thread.messages or not thread.last_message.sent_by_owner:
        return OrganizeInfo(stage="run")
    text = _after_marker(message_text(thread.last_message).text)
    return OrganizeInfo(stage="run") if text is None else OrganizeInfo(stage="copy", text=text)


def build_organize_body(output_text: str) -> str:
    """The reply body: the marker line, a blank line, then the text (indentation kept)."""
    lines = output_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    body = "\n".join(lines)
    again = _after_marker(body)  # the session repeated the marker: do not double it
    if again is not None:
        body = again
    body = body.strip("\n").rstrip()
    return f"{ORGANIZE_MARKER}\n\n{body}\n"


def self_reply_recipients(owner_address: str) -> tuple[list[str], list[str]]:
    """The organize reply goes to the mailbox's own address only."""
    return [owner_address], []
