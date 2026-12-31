"""Message text: plain part or stripped HTML, quoted history and signatures (guide sections 9.3, 10.3, 11.4).

Pure. The server picks ``text/plain``; HTML-only mail is reduced to text. Hidden elements
(``display:none``, the ``hidden`` attribute, scripts, styles) are dropped, as is all markup, so invisible
text cannot reach a reader or a classifier.
Splitting never loses text: ``text`` and ``quoted_text`` together hold every line of the body.
"""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser

import nh3

from app.domain.models import GmailMessage, GmailThread, MessageText

__all__ = [
    "html_to_text",
    "last_message_text",
    "message_text",
    "remove_signature",
    "split_quoted",
]

# ---------------------------------------------------------------- cleaning

_LINE_BREAKS = re.compile(r"\r\n|[\r\x0b\x0c\x85\u2028\u2029]")
_INVISIBLE = re.compile("[\u200b\u2060\ufeff\xad\u202a-\u202e]")
_CONTROL = re.compile(r"[\x00-\x08\x0e-\x1f\x7f-\x84\x86-\x9f]")


def _clean(text: str) -> str:
    """Normalise line breaks to ``\\n`` and drop control and invisible characters."""
    text = _LINE_BREAKS.sub("\n", text)
    text = _CONTROL.sub("", text)
    return _INVISIBLE.sub("", text)


# ---------------------------------------------------------------- HTML to text

_VOID = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
)
_ALWAYS_DROPPED = frozenset({"script", "style", "title", "template"})
_BLOCK_1 = frozenset(
    {"div", "tr", "li", "dt", "dd", "section", "article", "header", "footer", "nav", "aside", "form", "address", "pre"}
)
_BLOCK_2 = frozenset({"p", "h1", "h2", "h3", "h4", "h5", "h6", "table", "ul", "ol", "dl", "blockquote", "figure", "hr"})
_IMPLIED_CLOSE = frozenset({"p", "li", "dt", "dd", "tr", "td", "th", "option"})
_HIDDEN_STYLE = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden|mso-hide\s*:\s*all"
    r"|(?:^|;)\s*(?:font-size|max-height|max-width|height|width)\s*:\s*0(?:px|pt|em|rem|%)?\s*(?:;|$)"
    r"|(?:^|;)\s*opacity\s*:\s*0(?:\.0+)?\s*(?:;|$)",
    re.IGNORECASE,
)
_WS = re.compile(r"[ \t\r\n\f]+")
_SPACES = re.compile(r" {2,}")
_BLANK_CHARS = " \u200c\u200d\u2007\u2008\u2009\u200a\u034f"


def _without_comments(style: str) -> str:
    """CSS comments removed, in one pass: a regular expression takes quadratic time on many unclosed ones."""
    kept, at = [], 0
    while (start := style.find("/*", at)) >= 0 and (end := style.find("*/", start + 2)) >= 0:
        kept.append(style[at:start])
        at = end + 2
    kept.append(style[at:])
    return "".join(kept)


def _is_hidden(attrs: list[tuple[str, str | None]]) -> bool:
    for name, value in attrs:
        if name == "hidden":
            return True
        if name == "style" and value:
            style = _without_comments(value).replace("\\", "")
            if _HIDDEN_STYLE.search(style):
                return True
    return False


class _Frame:
    __slots__ = ("hidden", "is_pre", "is_quote", "tag")

    def __init__(self, tag: str, hidden: bool) -> None:
        self.tag = tag
        self.hidden = hidden
        self.is_pre = tag == "pre"
        self.is_quote = tag == "blockquote"


class _TextBuilder(HTMLParser):
    """Rebuilds the visible text: the data and the character references, none of the tags."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.parts: list[str] = []
        self.stack: list[_Frame] = []
        self.open: dict[str, int] = {}  # so an end tag that closes nothing costs nothing
        self.hidden = 0
        self.pre = 0
        self.quote = 0
        self.trail = 2  # newlines at the end of the output; 2 at the start means "at a line start"

    # -- output helpers

    def _break(self, count: int) -> None:
        if self.hidden:
            return
        missing = count - self.trail
        if missing > 0:
            self.parts.append("\n" * missing)
            self.trail += missing

    def _emit(self, text: str) -> None:
        if self.trail and self.quote:
            self.parts.append("> " * self.quote)
        self.parts.append(text)
        self.trail = 0

    def _pop(self, index: int) -> None:
        while len(self.stack) > index:
            frame = self.stack.pop()
            self.open[frame.tag] -= 1
            self.hidden -= frame.hidden
            self.pre -= frame.is_pre
            self.quote -= frame.is_quote

    # -- parser callbacks

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if (tag in _IMPLIED_CLOSE and self.stack and self.stack[-1].tag == tag) or (
            tag in _BLOCK_1 | _BLOCK_2 and self.stack and self.stack[-1].tag == "p"
        ):
            self._pop(len(self.stack) - 1)
        if tag in _VOID:
            if tag == "br":
                self._newline()
            elif tag == "hr":
                self._break(2)
            return
        frame = _Frame(tag, tag in _ALWAYS_DROPPED or _is_hidden(attrs))
        self.stack.append(frame)
        self.open[tag] = self.open.get(tag, 0) + 1
        self.hidden += frame.hidden
        self.pre += frame.is_pre
        self.quote += frame.is_quote
        if self.hidden:
            return
        if tag in _BLOCK_2:
            self._break(2)
        elif tag in _BLOCK_1:
            self._break(1)
        if tag == "li":
            self._emit("- ")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _VOID:
            self.handle_starttag(tag, attrs)
        # A self-closed non-void tag (``<div/>``) is treated as an open element by browsers; ignore it.

    def handle_endtag(self, tag: str) -> None:
        if tag == "br":
            self._newline()
            return
        if not self.open.get(tag):
            return
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index].tag == tag:
                self._pop(index)
                break
        else:
            return
        if tag in _BLOCK_2:
            self._break(2)
        elif tag in _BLOCK_1 or tag == "tr":
            self._break(1)
        elif tag in {"td", "th"} and not self.hidden and not self.trail:
            self.parts.append(" ")

    def _newline(self) -> None:
        if self.hidden:
            return
        if self.quote and self.trail:
            self._emit("")
        self.parts.append("\n")
        self.trail += 1

    def handle_data(self, data: str) -> None:
        if self.hidden:
            return
        if self.pre:
            if data:
                before = self.trail
                self._emit(data)
                body = data.rstrip("\n")
                self.trail = len(data) - len(body) + (0 if body else before)
            return
        text = _WS.sub(" ", data)
        if self.trail:
            text = text.lstrip(" ")
        if text:
            self._emit(text)

    def handle_entityref(self, name: str) -> None:
        if not self.hidden:
            self._emit(f"&{name};")

    def handle_charref(self, name: str) -> None:
        if not self.hidden:
            self._emit(f"&#{name};")


#: What is kept of HTML the parser gave up on: ``nh3`` can take quadratic time, so it reads only this much.
_UNREADABLE_CHARS = 20_000


def html_to_text(source: str) -> str:
    """Reduce HTML to readable text: hidden parts and markup removed, entities decoded, line breaks kept."""
    builder = _TextBuilder()
    try:
        builder.feed(source)
        builder.close()
        # What was rebuilt is text and character references only, so it needs decoding and nothing else.
        # (``nh3`` over it took quadratic time on many ``&``, and read tags spelled around dropped ones.)
        readable = "".join(builder.parts)
    except Exception:
        readable = nh3.clean(
            source[:_UNREADABLE_CHARS], tags=set(), attributes={}, clean_content_tags={"script", "style"}
        )
    text = _clean(html.unescape(readable)).replace("\xa0", " ")
    out: list[str] = []
    blank = 0
    for raw in text.split("\n"):
        line = _SPACES.sub(" ", raw.strip(_BLANK_CHARS + "\t"))
        if not line:
            blank += 1
            if blank == 1 and out:
                out.append("")
        else:
            blank = 0
            out.append(line)
    return "\n".join(out).strip("\n")


# ---------------------------------------------------------------- quoted history

_ATTRIBUTION_START = re.compile(r"^\s*(?:On|Le|Am|El|Op|Il)\s", re.UNICODE)
_ATTRIBUTION_END = re.compile(
    r"(?:\bwrote|\ba\s+[\xe9e]crit|\bschrieb|\bescribi[\xf3o]|\bschreef|\bha\s+scritto)\s*:\s*$", re.IGNORECASE
)
_MAX_ATTRIBUTION_LINE = 400
_HEADER_LINE = re.compile(
    r"^\s*(From|Sent|Date|To|Cc|Subject|De|Von|Envoy[\xe9e]|Gesendet|Betreff|Objet)\s*:\s*\S", re.I
)
_FROM_LINE = re.compile(r"^\s*(From|De|Von)\s*:\s*\S", re.IGNORECASE)
_SEPARATOR = re.compile(r"^\s*(?:_{5,}|-{3,}\s*Original Message\s*-{3,}|-{3,}\s*Original-Nachricht\s*-{3,})\s*$", re.I)
_ORIGINAL_MESSAGE = re.compile(r"^\s*-{3,}\s*Original Message\s*-{3,}\s*$", re.IGNORECASE)
_FORWARDED = re.compile(r"^\s*-{3,}\s*(?:Forwarded message|Begin forwarded message)\s*-{0,}\s*$", re.IGNORECASE)
_QUOTE_LINE = re.compile(r"^\s*>")


def _attribution_length(lines: list[str], i: int) -> int:
    """Number of lines (1 to 3) of an ``On ... wrote:`` attribution starting at ``i``, or 0."""
    first = lines[i]
    if len(first) > _MAX_ATTRIBUTION_LINE or not _ATTRIBUTION_START.match(first) or _QUOTE_LINE.match(first):
        return 0
    for count in (1, 2, 3):
        chunk = lines[i : i + count]
        if len(chunk) < count or any(not line.strip() or len(line) > _MAX_ATTRIBUTION_LINE for line in chunk):
            return 0
        joined = " ".join(line.strip() for line in chunk)
        if _ATTRIBUTION_END.search(joined) and re.search(r"[\d@]", joined):
            return count
    return 0


def _is_header_block(lines: list[str], i: int) -> bool:
    """An Outlook style ``From:`` line followed by at least two more header lines."""
    if not _FROM_LINE.match(lines[i]):
        return False
    following = 0
    for line in lines[i + 1 : i + 8]:
        if _HEADER_LINE.match(line):
            following += 1
        elif line.strip() and not line.startswith((" ", "\t")):
            break
    return following >= 2


def _previous_nonblank(lines: list[str], i: int) -> int:
    j = i - 1
    while j >= 0 and not lines[j].strip():
        j -= 1
    return j


def _trailing_quote_block(lines: list[str]) -> int | None:
    """Start of a final run of ``>`` lines (blank lines allowed inside), or ``None``."""
    end = len(lines) - 1
    while end >= 0 and not lines[end].strip():
        end -= 1
    if end < 0 or not _QUOTE_LINE.match(lines[end]):
        return None
    start = end
    for j in range(end, -1, -1):
        if _QUOTE_LINE.match(lines[j]):
            start = j
        elif lines[j].strip():
            break
    return start


def _find_quote_start(lines: list[str]) -> int | None:
    for i, line in enumerate(lines):
        if _attribution_length(lines, i):
            return i
        if _ORIGINAL_MESSAGE.match(line):
            return i
        if _is_header_block(lines, i):
            prev = _previous_nonblank(lines, i)
            if prev >= 0 and _FORWARDED.match(lines[prev]):
                continue
            if prev >= 0 and _SEPARATOR.match(lines[prev]):
                return prev
            return i
    return _trailing_quote_block(lines)


def split_quoted(text: str) -> tuple[str, str]:
    """Split a plain body into ``(new text, quoted history)``. Nothing is dropped.

    The history starts at the earliest Gmail style ``On ... wrote:`` line (also when wrapped over up
    to three lines), Outlook header block, ``Original Message`` rule, or final run of ``>`` lines.
    """
    lines = _clean(text).split("\n")
    start = _find_quote_start(lines)
    if start is None:
        return "\n".join(lines).rstrip(), ""
    top = "\n".join(lines[:start]).rstrip()
    quoted = "\n".join(lines[start:]).strip("\n")
    return top, quoted


# ---------------------------------------------------------------- signature

_SIGNATURE_DELIMITER = re.compile(r"^--[ \t]*$")
_MOBILE_SIGNATURE = re.compile(
    r"^\s*(?:Sent from my (?:iPhone|iPad|iPod|Android|Galaxy|BlackBerry|Windows Phone|phone|mobile)\b.*"
    r"|Sent from (?:Mail|Outlook|Yahoo Mail|Proton Mail|Gmail)\b.*"
    r"|Sent with (?:Proton Mail|Spark|Superhuman)\b.*"
    r"|Get Outlook for (?:iOS|Android)\b.*"
    r"|Get Outlook for .*)$",
    re.IGNORECASE,
)


def remove_signature(text: str) -> str:
    """Remove a ``-- `` signature block and a trailing mobile signature line."""
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if _SIGNATURE_DELIMITER.match(line):
            lines = lines[:i]
            break
    while lines and (not lines[-1].strip() or _MOBILE_SIGNATURE.match(lines[-1])):
        lines.pop()
    return "\n".join(lines).rstrip()


# ---------------------------------------------------------------- public API


def message_text(message: GmailMessage, *, strip_signature: bool = False) -> MessageText:
    """The body of one message as text: the plain part, else HTML reduced to text, with history split off.

    ``strip_signature`` removes the signature from ``text`` (classification and the ``done`` rule).
    A message read without bodies (``full=False``) gives empty text.
    """
    plain = message.plain
    source = plain if plain is not None and plain.strip() else None
    body = _clean(source) if source is not None else html_to_text(message.html) if message.html else ""
    text, quoted = split_quoted(body)
    if strip_signature:
        text = remove_signature(text)
    return MessageText(text=text, quoted_text=quoted)


def last_message_text(thread: GmailThread) -> str:
    """New text of the thread's last message, signature removed (classification input)."""
    if not thread.messages:
        return ""
    return message_text(thread.last_message, strip_signature=True).text.strip()


def thread_text(thread: GmailThread) -> str:
    """The whole thread as plain text for a run (oldest first). Quoted history is left out; it repeats."""
    parts: list[str] = []
    for message in thread.messages:
        body = message_text(message).text.strip()
        who = "me" if message.sent_by_owner else message.from_
        parts.append(f"From: {who}\nDate: {message.date.isoformat()}\n\n{body}")
    return "\n\n---\n\n".join(parts)
