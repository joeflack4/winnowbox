"""Header and message parsing shared by ``FakeGmail`` and ``RealGmail``. Pure; no I/O."""

from __future__ import annotations

from datetime import UTC, datetime
from email import message_from_bytes, policy
from email.header import decode_header, make_header
from email.utils import formataddr, getaddresses, parsedate_to_datetime

from app.gmail.base import SENT, GmailMessage


def decode_value(value: str) -> str:
    """Decode RFC 2047 encoded words ("=?UTF-8?B?...?=") in a header value; leave bad input as is."""
    try:
        return str(make_header(decode_header(value))).strip()
    except (ValueError, UnicodeError, LookupError):
        return value.strip()


def split_addresses(value: str | None) -> tuple[str, ...]:
    """Split an address-list header into single ``Name <addr>`` strings (commas inside quotes are safe)."""
    if not value:
        return ()
    decoded = decode_value(value)
    return tuple(formataddr((name, addr)) if addr else name for name, addr in getaddresses([decoded]) if addr or name)


def parse_date(value: str | None) -> datetime | None:
    """Parse a ``Date`` header to timezone-aware UTC, or ``None`` when absent or unreadable."""
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError):
        return None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def message_from_raw(
    raw: bytes,
    *,
    message_id: str,
    thread_id: str,
    label_ids: tuple[str, ...],
    fallback_date: datetime,
    fallback_from: str,
    with_body: bool = False,
) -> GmailMessage:
    """Build a ``GmailMessage`` from an RFC 5322 message the app sent (headers only unless ``with_body``)."""
    msg = message_from_bytes(raw, policy=policy.default)

    def header(name: str) -> str | None:
        value = msg[name]
        return None if value is None else str(value)

    plain = html = None
    if with_body:
        part = msg.get_body(("plain",))
        plain = part.get_content() if part is not None else None
        part = msg.get_body(("html",))
        html = part.get_content() if part is not None else None
    rfc_id = header("Message-ID") or f"<{message_id}@mail.invalid>"
    return GmailMessage(
        id=message_id,
        thread_id=thread_id,
        label_ids=label_ids,
        from_=decode_value(header("From") or fallback_from),
        to=split_addresses(header("To")),
        cc=split_addresses(header("Cc")),
        reply_to=decode_value(header("Reply-To") or "") or None,
        subject=decode_value(header("Subject") or ""),
        date=parse_date(header("Date")) or fallback_date,
        rfc_message_id=rfc_id.strip(),
        references=" ".join((header("References") or "").split()),
        plain=plain,
        html=html,
    )


def sent_labels(*extra: str) -> tuple[str, ...]:
    """Labels of a message the owner sent: ``SENT`` plus ``extra`` (no duplicates)."""
    return tuple(dict.fromkeys((SENT, *extra)))
