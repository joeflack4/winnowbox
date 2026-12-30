"""A message's HTML made safe to show, with every picture under our control (ticket 113). Pure.

Only a short list of tags and attributes survives ``nh3``, so nothing that loads by itself is left except
``<img src>``, and every ``src`` is rewritten here:

- ``cid:`` (a picture inside the email) becomes an address of this app;
- ``http(s)`` (a picture somewhere else) is removed until the person asks, then becomes an address of this app;
- raster ``data:`` pictures stay, everything else goes.

``<style>``, ``<link>``, ``<meta>``, ``<base>``, ``<picture>``/``<source>``, ``<video>``, ``<svg>``, ``srcset``,
``background`` and ``poster`` are all dropped, and ``style`` attributes keep only listed properties with no
``url()`` or other function that can load anything. The page that shows the result adds its own strict policy.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from urllib.parse import unquote

import nh3

from app.domain.models import GmailMessage

__all__ = ["MAX_HTML_CHARS", "authenticated_sender", "safe_style", "sanitize", "sender_address"]

#: Larger HTML is shown as plain text only (Gmail itself clips at about 102 KB).
MAX_HTML_CHARS = 1_000_000
MAX_URL_CHARS = 4096
MAX_REMOTE_IMAGES = 100
MAX_INLINE_IMAGES = 30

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
_CALL = re.compile(r"([-\w]*)\s*\(")
_DATA_IMAGE = re.compile(r"^data:image/(?:png|jpe?g|gif|webp);base64,[A-Za-z0-9+/=\s]*$", re.IGNORECASE)
_EDGES = "".join(chr(n) for n in range(33))


def safe_style(value: str) -> str:
    """The declarations of a ``style`` attribute that cannot load anything. Escapes, comments and at-rules
    are refused outright, so there is no second spelling of ``url(`` to look for."""
    kept = []
    for declaration in value.split(";"):
        name, colon, content = declaration.partition(":")
        name, content = name.strip().lower(), content.strip()
        if not colon or not content or not _PROPERTY.match(name):
            continue
        if any(bad in content for bad in ("\\", "@", "/*", "<")):
            continue
        if any(call.lower() not in _FUNCTIONS for call in _CALL.findall(content)):
            continue
        kept.append(f"{name}: {content}")
    return "; ".join(kept)


def sanitize(
    source: str, *, inline: Callable[[str], str | None], remote: Callable[[str], str | None] | None
) -> tuple[str, int]:
    """``(safe HTML, remote pictures left out)``.

    ``inline`` gives the address for a Content-ID; ``remote`` the address for a picture elsewhere, or is
    ``None`` to leave those out."""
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
        source,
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
_QUOTED = re.compile(r'"(?:\\.|[^"\\])*"')
_COMMENT = re.compile(r"\([^()]*\)")


def sender_address(from_header: str) -> str | None:
    """The one address a ``From`` header names, lower case, or ``None`` when it isn't clear."""
    text = from_header.strip()
    found = _ANGLE.search(text)
    address = found.group(1) if found else text
    return address.lower() if _BARE.match(address) else None


def authenticated_sender(message: GmailMessage) -> bool:
    """True when Gmail's own check says the message passed DMARC for the ``From`` address's domain.

    Only the first ``Authentication-Results`` header counts (Gmail puts its own on top) and only when
    ``mx.google.com`` wrote it. Comments and quoted text, where a sender's own words can appear, are removed
    before it is read."""
    address = sender_address(message.from_)
    if address is None:
        return False
    header = _QUOTED.sub('""', message.authentication_results)
    previous = None
    while header != previous:  # nested comments
        previous, header = header, _COMMENT.sub(" ", header)
    server, *results = header.split(";")
    if server.strip().lower() != "mx.google.com":
        return False
    dmarc = [r.split() for r in results if r.strip().lower().startswith("dmarc=")]
    if len(dmarc) != 1 or dmarc[0][0].lower() != "dmarc=pass":
        return False
    domain = address.rpartition("@")[2]
    return [w.lower() for w in dmarc[0] if w.lower().startswith("header.from=")] == [f"header.from={domain}"]
