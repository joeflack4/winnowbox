"""A message's HTML made safe to show, with every picture under our control (ticket 113). Pure.

Only a short list of tags and attributes survives ``nh3``, so nothing that loads by itself is left except
``<img src>``, and every ``src`` is rewritten here:

- ``cid:`` (a picture inside the email) becomes an address of this app;
- ``http(s)`` (a picture somewhere else) is removed until the person asks, then becomes an address of this app;
- raster ``data:`` pictures stay, everything else goes.

``<style>``, ``<link>``, ``<meta>``, ``<base>``, ``<picture>``/``<source>``, ``<video>``, ``<svg>``, ``srcset``,
``background`` and ``poster`` are all dropped, and ``style`` attributes keep only listed properties with no
``url()`` or other function that can load anything. The page that shows the result adds its own strict policy.

A stranger writes the HTML, and ``nh3`` takes quadratic time or worse on deeply or wrongly nested input. So a
linear pass first rewrites it as properly nested HTML, and refuses (``TooComplex``) what is too big, too deep or
has too many tags; ``nh3`` then only ever reads that rewrite.
"""

from __future__ import annotations

import html
import re
from collections import Counter
from collections.abc import Callable
from html.parser import HTMLParser
from urllib.parse import unquote

import nh3

from app.domain.models import GmailMessage

__all__ = ["MAX_HTML_CHARS", "TooComplex", "authenticated_sender", "safe_style", "sanitize", "sender_address"]

#: Larger HTML is shown as plain text only (Gmail itself clips at about 102 KB).
MAX_HTML_CHARS = 200_000
MAX_TAGS, MAX_DEPTH, MAX_FORMATTING, MAX_ATTRIBUTES = 20_000, 150, 32, 30
MAX_STYLE_CHARS, MAX_VALUE_CHARS = 4000, 500
MAX_URL_CHARS = 4096
MAX_REMOTE_IMAGES = 100
MAX_INLINE_IMAGES = 10

_TAGS = set(
    "a abbr address article aside b bdi bdo big blockquote br caption center cite code col colgroup dd del dfn div dl "  # noqa: SIM905
    "dt em figcaption figure font footer h1 h2 h3 h4 h5 h6 header hr i img ins kbd li main mark nav ol p pre q s samp "
    "section small span strike strong sub sup table tbody td tfoot th thead tr tt u ul var wbr".split()
)
_GONE = set("applet audio frameset iframe math noembed noframes noscript object script select style svg template "  # noqa: SIM905
            "textarea title video".split())  # fmt: skip
_ATTRIBUTES = {
    "*": {"style", "align", "valign", "dir", "lang", "title", "hidden", "width", "height", "bgcolor"},
    "a": {"href"},
    "img": {"src", "alt", "border"},
    "font": {"face", "size", "color"},
    "table": {"border", "cellpadding", "cellspacing"},
    "td": {"colspan", "rowspan", "nowrap"},
    "th": {"colspan", "rowspan", "nowrap"},
    "ol": {"start", "type"},
    "col": {"span"},
    "colgroup": {"span"},
}

_PROPERTY = re.compile(
    r"^(?:color|background|background-color|font(?:-family|-size|-style|-weight|-variant)?|line-height|letter-spacing"
    r"|word-spacing|word-break|word-wrap|overflow-wrap|white-space|text-(?:align|decoration|indent|transform)"
    r"|vertical-align|(?:margin|padding)(?:-(?:top|right|bottom|left))?"
    r"|border(?:-(?:top|right|bottom|left))?(?:-(?:color|style|width))?|border-(?:radius|collapse|spacing)"
    r"|(?:min-|max-)?(?:width|height)|display|float|clear|table-layout|list-style(?:-type)?|direction|visibility"
    r"|opacity|overflow|box-sizing)$"
)
#: The only functions a style value may use: none of them loads anything.
_FUNCTIONS = {"rgb", "rgba", "hsl", "hsla", "calc"}
#: Lengths measured against the window. In a frame that is as tall as its contents they make it grow for ever.
_VIEWPORT = re.compile(r"[\d.](?:[sld]?v(?:h|w|min|max|i|b)|cq(?:w|h|i|b|min|max))(?![a-z])", re.IGNORECASE)
_DATA_IMAGE = re.compile(r"^data:image/(?:png|jpe?g|gif|webp);base64,[A-Za-z0-9+/=\s]*$", re.IGNORECASE)
_EDGES = "".join(chr(n) for n in range(33))


def _only_harmless_calls(content: str) -> bool:
    """Every ``(`` follows one of the allowed function names. One walk back from each, so linear."""
    at = content.find("(")
    while at >= 0:
        end = at
        while end and content[end - 1].isspace():
            end -= 1
        start = end
        while start and (content[start - 1].isalnum() or content[start - 1] in "-_"):
            start -= 1
        if content[start:end].lower() not in _FUNCTIONS:
            return False
        at = content.find("(", at + 1)
    return True


def safe_style(value: str) -> str:
    """The declarations of a ``style`` attribute that cannot load anything. Escapes, comments and at-rules
    are refused outright, so there is no second spelling of ``url(`` to look for."""
    if len(value) > MAX_STYLE_CHARS:
        return ""
    kept = []
    for declaration in value.split(";"):
        name, colon, content = declaration.partition(":")
        name, content = name.strip().lower(), content.strip()
        if not colon or not content or len(content) > MAX_VALUE_CHARS or not _PROPERTY.match(name):
            continue
        if any(bad in content for bad in ("\\", "@", "/*", "<")):
            continue
        if _VIEWPORT.search(content) or not _only_harmless_calls(content):
            continue
        kept.append(f"{name}: {content}")
    return "; ".join(kept)


# ---------------------------------------------------------------- properly nested, and not too much of it


class TooComplex(Exception):
    """The HTML is too big or too tangled to format safely. The message is shown as plain text."""


_VOID = {"br", "col", "hr", "img", "wbr"}
_FORMATTING = {"b", "big", "code", "em", "font", "i", "s", "small", "strike", "strong", "tt", "u"}
_ENDS_PARAGRAPH = set(
    "address article aside blockquote center dd div dl dt figure footer h1 h2 h3 h4 h5 h6 header hr li main nav ol "  # noqa: SIM905
    "p pre section table ul".split()
)
#: A new one of the first ends an open one of the same kind, unless one of the second is nearer.
_SIBLINGS = {
    "li": ({"li"}, {"ol", "ul"}),
    "dt": ({"dt", "dd"}, {"dl"}),
    "dd": ({"dt", "dd"}, {"dl"}),
    "tr": ({"tr"}, {"table"}),
    "td": ({"td", "th"}, {"table", "tr"}),
    "th": ({"td", "th"}, {"table", "tr"}),
}
_ATTRIBUTE_NAME = re.compile(r"^[a-zA-Z][-\w:]*$")


class _Nested(HTMLParser):
    """Writes the allowed tags out again, every one closed in order. Text is escaped; comments and
    declarations are left out, as is everything inside the elements that are dropped with their contents."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.stack: list[str] = []
        self.open: Counter[str] = Counter()
        self.tags = self.formatting = self.gone_depth = self.extra_links = 0
        self.gone = ""

    def _count(self) -> None:
        self.tags += 1
        if self.tags > MAX_TAGS:
            raise TooComplex

    def _close_to(self, tag: str) -> None:
        while self.stack:
            name = self.stack.pop()
            self.open[name] -= 1
            self.formatting -= name in _FORMATTING
            self.out.append(f"</{name}>")
            if name == tag:
                return

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._count()
        if self.gone:
            self.gone_depth += tag == self.gone
            return
        if tag in _GONE:
            self.gone, self.gone_depth = tag, 1
            return
        if tag not in _TAGS:
            return
        if tag in _ENDS_PARAGRAPH and self.open["p"]:
            self._close_to("p")
        if tag in _SIBLINGS:
            same, stop = _SIBLINGS[tag]
            for name in reversed(self.stack):
                if name in same:
                    self._close_to(name)
                if name in same or name in stop:
                    break
        if tag == "a" and self.open["a"]:
            if self.stack[-1] != "a":
                self.extra_links += 1  # a link inside a link: its words stay, the inner link goes
                return
            self._close_to("a")
        written: dict[str, str] = {}
        for name, value in attrs:
            if len(written) < MAX_ATTRIBUTES and _ATTRIBUTE_NAME.match(name):
                written.setdefault(name, value or "")
        self.out.append(f"<{tag}" + "".join(f' {k}="{html.escape(v)}"' for k, v in written.items()) + ">")
        if tag in _VOID:
            return
        self.stack.append(tag)
        self.open[tag] += 1
        self.formatting += tag in _FORMATTING
        if len(self.stack) > MAX_DEPTH or self.formatting > MAX_FORMATTING:
            raise TooComplex

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _GONE:
            self._count()  # ``<svg/>``: nothing inside to drop
        else:
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        self._count()
        if self.gone:
            if tag == self.gone:
                self.gone_depth -= 1
                if not self.gone_depth:
                    self.gone = ""
            return
        if tag == "br":
            self.out.append("<br>")
        elif tag == "a" and self.extra_links:
            self.extra_links -= 1
        elif self.open[tag]:
            self._close_to(tag)

    def handle_data(self, data: str) -> None:
        if not self.gone:
            self.out.append(html.escape(data, quote=False))


def _nested(source: str) -> str:
    if len(source) > MAX_HTML_CHARS:
        raise TooComplex
    writer = _Nested()
    writer.feed(source)
    writer.close()
    while writer.stack:
        writer._close_to(writer.stack[0])
    return "".join(writer.out)


def sanitize(
    source: str, *, inline: Callable[[str], str | None], remote: Callable[[str], str | None] | None
) -> tuple[str, int]:
    """``(safe HTML, remote pictures left out)``.

    ``inline`` gives the address for a Content-ID; ``remote`` the address for a picture elsewhere, or is
    ``None`` to leave those out. Raises ``TooComplex``."""
    blocked = 0
    inline_count = remote_count = 0

    def image(value: str) -> str | None:
        nonlocal blocked, inline_count, remote_count
        value = value.strip(_EDGES)
        lowered = value.lower()
        if lowered.startswith("cid:"):
            inline_count += 1
            content_id = unquote(value[4:]).strip("<> ")
            return inline(content_id) if content_id and inline_count <= MAX_INLINE_IMAGES else None
        if lowered.startswith("data:"):
            return value if _DATA_IMAGE.match(value) else None
        if value.startswith("//"):
            value = "https:" + value
        elif not lowered.startswith(("http://", "https://")):
            return None
        remote_count += 1
        if remote is None:
            blocked += 1
            return None
        value = value.replace("\t", "").replace("\r", "").replace("\n", "")
        return remote(value) if remote_count <= MAX_REMOTE_IMAGES and len(value) <= MAX_URL_CHARS else None

    def attribute(tag: str, name: str, value: str) -> str | None:
        try:  # an exception here would leave the attribute as it was
            if name == "style":
                return safe_style(value) or None
            if name == "src":
                return image(value) if tag == "img" else None
            if name == "href":
                link = value.strip(_EDGES)
                return link if link.lower().startswith(("http://", "https://", "mailto:")) else None
            return value
        except Exception:
            return None

    clean = nh3.clean(
        _nested(source),
        tags=_TAGS,
        clean_content_tags=_GONE,
        attributes=_ATTRIBUTES,
        attribute_filter=attribute,
        url_schemes={"http", "https", "mailto", "cid", "data"},
        set_tag_attribute_values={"a": {"target": "_blank"}},
        link_rel="noopener noreferrer",
        strip_comments=True,
    )
    return clean, blocked


# ---------------------------------------------------------------- who sent it

_ANGLE = re.compile(r"<([^<>\s\"]+@[^<>\s\"@]+)>\s*$")
_BARE = re.compile(r"^[^<>\s\"@,;]+@[^<>\s\"@,;]+$")
_COMMENT = re.compile(r"\([^()]*\)")
_MAX_RESULTS_CHARS = 8000
_ATEXT = r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~.-]"
_QUOTED_BOUNCE = re.compile(
    rf'(?<=\ssmtp\.mailfrom=)(?:"{_ATEXT}+@[A-Za-z0-9.-]+"|"{_ATEXT}+"@[A-Za-z0-9.-]+)(?=\s|;|$)'
)
_RESULT = re.compile(r"^(?:arc|dara|dkim|dkim-atps|dmarc|iprev|spf)=[a-z]+(?:\s|$)", re.IGNORECASE)


def sender_address(from_header: str) -> str | None:
    """The one address a ``From`` header names, lower case, or ``None`` when it isn't clear.

    Give it the header as it arrived: decoding encoded words first would let a display name add an address."""
    text = from_header.strip()
    if len(text) > 2000:
        return None
    found = _ANGLE.search(text)
    address = found.group(1) if found else text
    return address.lower() if _BARE.match(address) else None


def _from(message: GmailMessage) -> str:
    return message.from_raw or message.from_


def authenticated_sender(message: GmailMessage) -> bool:
    """True when Gmail's own check says the message passed DMARC for the ``From`` address's domain.

    Only the first ``Authentication-Results`` header counts (Gmail puts its own on top) and only when
    ``mx.google.com`` wrote it. A sender's own words can appear in it (in addresses and comments), so it is
    read strictly: after the comments, no quote, bracket or backslash may be left, every part must be a known
    result, and the one ``dmarc`` result must be where Gmail writes it, last (only ``dara`` follows it)."""
    address = sender_address(_from(message))
    header = message.authentication_results
    if address is None or len(header) > _MAX_RESULTS_CHARS:
        return False
    for _ in range(5):  # nested comments
        header = _COMMENT.sub(" ", header)
    # A bounce address with "=" in it is written in quotes. One such address, of the characters an address may
    # have (no space, ";" or bracket, so nothing can hide in it), is allowed as that value and nowhere else.
    header = _QUOTED_BOUNCE.sub("smtp.mailfrom=bounce", header, count=1)
    if any(odd in header for odd in ('"', "(", ")", "\\", "<", ">")):
        return False
    server, *results = [part.strip() for part in header.split(";")]
    if results and not results[-1]:
        results.pop()
    if server.lower() != "mx.google.com" or not all(_RESULT.match(r) for r in results):
        return False
    while results and results[-1].lower().startswith("dara="):
        results.pop()
    if not results or sum(r.lower().startswith("dmarc=") for r in results) != 1:
        return False
    domain = address.rpartition("@")[2]
    return results[-1].lower().split() == ["dmarc=pass", f"header.from={domain}"]
