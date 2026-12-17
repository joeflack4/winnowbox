"""Reply and forward messages (guide section 5.4). Pure: no clock, no randomness.

Gmail adds ``Date`` and ``Message-ID`` when they are missing, so they are left out. Every header
value is checked for line breaks, including encoded and Unicode ones, before it is written.
"""

from __future__ import annotations

import hashlib
import json
import re
import urllib.parse
from email import policy
from email.header import decode_header
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import format_datetime, getaddresses
from typing import TYPE_CHECKING

from app.domain.models import GmailMessage, GmailThread
from app.domain.text import message_text

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = [
    "MAX_RECIPIENTS",
    "build_forward",
    "build_reply",
    "default_reply_recipients",
    "forward_subject",
    "reply_subject",
    "send_fingerprint",
    "validate_recipients",
]

MAX_RECIPIENTS = 20
_MAX_REFERENCES = 25
_MAX_ENTRY_CHARS = 500
_FORWARD_RULE = "---------- Forwarded message ----------"

# ---------------------------------------------------------------- line breaks and addresses

_BREAKS = re.compile(r"[\x00-\x08\x0a-\x1f\x7f\x85\u2028\u2029]")
_ENCODED_BREAKS = re.compile(
    r"%0[ad]|%1[0-9a-f]|&#(?:0*(?:10|13|11|12|133|8232|8233)|x0*(?:a|d|b|c|85|2028|2029));", re.I
)
_LOCAL = re.compile(r"^[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*$")
_LABEL = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
_NAMED = re.compile(r'^(?P<name>"(?:[^"\\]|\\.)*"|[^<>"]*?)\s*<(?P<addr>[^<>\s]+)>$')
_TAG = re.compile(r"<[^<>\s]+>")
_SUBJECT_BREAKS = re.compile(r"[\x00-\x1f\x7f\x85\u2028\u2029]+")


def has_line_break(value: str) -> bool:
    """True when ``value`` holds a line break or control character in any form: raw, Unicode,
    percent- or entity-encoded, or inside an RFC 2047 encoded word."""
    if _BREAKS.search(value) or _ENCODED_BREAKS.search(value):
        return True
    if "=?" in value:
        try:
            parts = decode_header(value)
        except Exception:
            return False
        for chunk, charset in parts:
            if isinstance(chunk, bytes):
                try:
                    chunk = chunk.decode(charset or "ascii", "replace")
                except LookupError:
                    continue
            if _BREAKS.search(chunk):
                return True
    return bool(_BREAKS.search(urllib.parse.unquote(value)))


def _ascii_domain(domain: str) -> str | None:
    """The domain as ASCII (IDN encoded) when it is a valid host name with at least one dot."""
    try:
        ascii_domain = domain.encode("idna").decode("ascii") if not domain.isascii() else domain
    except UnicodeError:
        return None
    labels = ascii_domain.rstrip(".").split(".")
    if len(ascii_domain) > 253 or len(labels) < 2 or not all(_LABEL.match(part) for part in labels):
        return None
    if labels[-1].isdigit():
        return None
    return ascii_domain


def _split_address(addr: str) -> tuple[str, str] | None:
    """``(local, ascii domain)`` of a bare address, or ``None`` when it is not acceptable."""
    local, at, domain = addr.rpartition("@")
    if not at or not local or len(local) > 64 or len(addr) > 254 or not _LOCAL.match(local):
        return None
    ascii_domain = _ascii_domain(domain)
    return None if ascii_domain is None else (local, ascii_domain)


def _parse_recipient(entry: str) -> tuple[str, str, str] | None:
    """``(display name, local, ascii domain)`` of one recipient, or ``None`` when invalid."""
    if not isinstance(entry, str) or not entry.strip() or len(entry) > _MAX_ENTRY_CHARS or has_line_break(entry):
        return None
    text = entry.strip()
    named = _NAMED.match(text)
    if named is None:
        parts = _split_address(text)
        return None if parts is None else ("", *parts)
    name = named.group("name").strip()
    if name.startswith('"'):
        name = re.sub(r"\\(.)", r"\1", name[1:-1])
    parts = _split_address(named.group("addr"))
    return None if parts is None else (name, *parts)


def validate_recipients(to: Sequence[str], cc: Sequence[str]) -> list[str]:
    """Error messages for the recipient lists; ``[]`` means fine. Messages never repeat an address."""
    errors: list[str] = []
    if not to:
        errors.append("Add at least one recipient")
    if len(to) + len(cc) > MAX_RECIPIENTS:
        errors.append(f"At most {MAX_RECIPIENTS} recipients in total")
    for field, entries in (("To", to), ("Cc", cc)):
        for number, entry in enumerate(entries, start=1):
            if isinstance(entry, str) and has_line_break(entry):
                errors.append(f"{field} recipient {number} contains a line break")
            elif _parse_recipient(entry) is None:
                errors.append(f"{field} recipient {number} is not a valid address")
    return errors


def _bare(entry: str) -> str | None:
    parsed = _parse_recipient(entry)
    return None if parsed is None else f"{parsed[1]}@{parsed[2]}"


def _addresses(values: Sequence[str]) -> list[str]:
    """Bare addresses found in raw header values (each value may hold several), valid ones only."""
    found: list[str] = []
    for _name, addr in getaddresses(list(values)):
        bare = _bare(addr)
        if bare is not None:
            found.append(bare)
    return found


def _dedupe(addresses: Sequence[str], exclude: Sequence[str] = ()) -> list[str]:
    seen = {a.casefold() for a in exclude}
    result: list[str] = []
    for address in addresses:
        if address.casefold() not in seen:
            seen.add(address.casefold())
            result.append(address)
    return result


# ---------------------------------------------------------------- recipients and subjects


def default_reply_recipients(thread: GmailThread, owner_address: str) -> tuple[list[str], list[str]]:
    """``(to, cc)`` for a reply. Bare addresses.

    Last message from the owner: its own To and Cc (the owner follows up). Otherwise the
    last message's ``Reply-To``, else its ``From``; Cc is empty. If the owner's message has no
    recipients, the newest earlier message from someone else is answered instead.
    """
    if not thread.messages:
        return [], []
    last = thread.last_message
    if last.sent_by_owner:
        to = _dedupe(_addresses(last.to))
        cc = _dedupe(_addresses(last.cc), exclude=to)
        if to:
            return to, cc
        for message in reversed(thread.messages[:-1]):
            if not message.sent_by_owner:
                return _reply_target(message), []
        return [], cc
    return _reply_target(last), []


def _reply_target(message: GmailMessage) -> list[str]:
    reply_to = _dedupe(_addresses([message.reply_to])) if message.reply_to else []
    return reply_to or _dedupe(_addresses([message.from_]))


def _clean_subject(subject: str) -> str:
    return " ".join(_SUBJECT_BREAKS.sub(" ", subject).split())


_RE_PREFIX = re.compile(r"^\s*(?:re|aw|sv)(?:\[\d+\])?\s*:\s*", re.IGNORECASE)
_FWD_PREFIX = re.compile(r"^\s*(?:fwd?|wg|tr)\s*:\s*", re.IGNORECASE)


def _strip_prefixes(subject: str, pattern: re.Pattern[str]) -> str:
    previous = None
    while previous != subject:
        previous = subject
        subject = pattern.sub("", subject, count=1)
    return subject.strip()


def reply_subject(subject: str) -> str:
    """``Re: `` plus the subject, with repeated ``Re:`` prefixes collapsed to one."""
    rest = _strip_prefixes(_clean_subject(subject), _RE_PREFIX)
    return f"Re: {rest}" if rest else "Re:"


def forward_subject(subject: str) -> str:
    """``Fwd: `` plus the subject, with repeated ``Fwd:`` and ``Fw:`` prefixes collapsed to one."""
    rest = _strip_prefixes(_clean_subject(subject), _FWD_PREFIX)
    return f"Fwd: {rest}" if rest else "Fwd:"


# ---------------------------------------------------------------- building messages


def _address_objects(entries: Sequence[str], *, exclude: Sequence[str] = (), what: str = "recipient") -> list[Address]:
    seen = {a.casefold() for a in exclude}
    result: list[Address] = []
    for entry in entries:
        parsed = _parse_recipient(entry)
        if parsed is None:
            raise ValueError(f"invalid {what}")
        name, local, domain = parsed
        bare = f"{local}@{domain}".casefold()
        if bare not in seen:
            seen.add(bare)
            result.append(Address(display_name=name, username=local, domain=domain))
    return result


def _bare_of(addresses: Sequence[Address]) -> list[str]:
    return [a.addr_spec for a in addresses]


def _new_message(*, from_address: str, to: Sequence[str], cc: Sequence[str], subject: str, text: str) -> EmailMessage:
    errors = validate_recipients(to, cc)
    if errors:
        raise ValueError(errors[0])
    sender = _address_objects([from_address], what="sender")
    to_addresses = _address_objects(to)
    cc_addresses = _address_objects(cc, exclude=_bare_of(to_addresses))
    msg = EmailMessage(policy=policy.SMTP)
    msg["From"] = sender[0]
    msg["To"] = to_addresses
    if cc_addresses:
        msg["Cc"] = cc_addresses
    msg["Subject"] = subject
    body = _clean_body(text)
    msg.set_content(body, subtype="plain", charset="utf-8", cte="8bit" if body.isascii() else "base64")
    return msg


def _clean_body(text: str) -> str:
    body = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    return body if body.endswith("\n") else body + "\n"


def _threading(message: GmailMessage) -> tuple[str, str] | None:
    """``(In-Reply-To, References)`` header values for replying to ``message``, or ``None``."""
    ids = _TAG.findall(message.rfc_message_id)
    if len(ids) != 1 or message.rfc_message_id.strip() != ids[0] or has_line_break(ids[0]):
        return None
    refs = [r for r in _TAG.findall(message.references) if not has_line_break(r)]
    if not refs or refs[-1] != ids[0]:
        refs.append(ids[0])
    if len(refs) > _MAX_REFERENCES:
        refs = [refs[0], *refs[-(_MAX_REFERENCES - 1) :]]
    return ids[0], " ".join(refs)


def build_reply(
    thread: GmailThread,
    in_reply_to: GmailMessage,
    *,
    from_address: str,
    to: Sequence[str],
    cc: Sequence[str],
    text: str,
) -> bytes:
    """An RFC 5322 reply: ``Re:`` subject, ``In-Reply-To`` the message, ``References`` its references plus its ID.

    Raises ``ValueError`` for an invalid sender or recipient; call ``validate_recipients`` first for messages.
    """
    msg = _new_message(
        from_address=from_address,
        to=to,
        cc=cc,
        subject=reply_subject(thread.subject or in_reply_to.subject),
        text=text,
    )
    threading = _threading(in_reply_to)
    if threading is not None:
        msg["In-Reply-To"], msg["References"] = threading
    return msg.as_bytes()


def _header_value(value: str) -> str:
    return _clean_subject(value)


def build_forward(
    thread: GmailThread,
    message: GmailMessage,
    *,
    from_address: str,
    to: Sequence[str],
    cc: Sequence[str],
    text: str,
) -> bytes:
    """A new message ``Fwd: `` plus the subject: the owner's text, then a plain-text copy of ``message``.

    No threading headers are set (the app passes ``thread_id`` to Gmail). Attachments are not carried over.
    """
    body = message_text(message)
    original = (body.text + ("\n\n" + body.quoted_text if body.quoted_text else "")).strip("\n")
    header_lines = [
        _FORWARD_RULE,
        f"From: {_header_value(message.from_)}",
        f"Date: {format_datetime(message.date)}",
        f"Subject: {_header_value(message.subject)}",
        f"To: {_header_value(', '.join(message.to))}",
    ]
    if message.cc:
        header_lines.append(f"Cc: {_header_value(', '.join(message.cc))}")
    parts = [text.rstrip("\n"), "\n".join(header_lines) + "\n\n" + original]
    combined = "\n\n".join(p for p in parts if p.strip())
    msg = _new_message(
        from_address=from_address,
        to=to,
        cc=cc,
        subject=forward_subject(message.subject or thread.subject),
        text=combined,
    )
    return msg.as_bytes()


def send_fingerprint(thread_id: str, to: Sequence[str], cc: Sequence[str], text: str) -> str:
    """SHA-256 of the thread, the recipients (order and case ignored) and the text, for the duplicate guard."""

    def norm(entries: Sequence[str]) -> list[str]:
        return sorted({(_bare(e) or e.strip()).casefold() for e in entries})

    payload = json.dumps([thread_id, norm(to), norm(cc), text.replace("\r\n", "\n").strip()], ensure_ascii=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
