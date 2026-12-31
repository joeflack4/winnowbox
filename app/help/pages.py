"""The pages the help assistant answers from, made from the documentation in this repository when the app starts.

Only pages for people who use Winnowbox: the user parts of the README, the setup guide, the privacy policy and terms,
the help assistant's own page and the user parts of the desktop and phone apps' READMEs. Plans, research, the
implementation guide and other internals are left out. The image has these files (``Dockerfile``, ``.dockerignore``),
so nothing is read from GitHub while the app runs.

A long file becomes several pages by its ``##`` headings. Links between included files are changed to links between
pages (``slug.md#anchor``), links to anything else lead to the file on GitHub, and pictures are served by the app.
Videos and animations are left out.
"""

from __future__ import annotations

import hashlib
import json
import logging
import posixpath
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__all__ = ["IMAGE_URL", "PAGES", "SECTION_URL", "Documents", "anchor_of", "build"]

logger = logging.getLogger("winnowbox.help")

ROOT = Path(__file__).resolve().parents[2]
SECTION_URL = "/help/{slug}/{anchor}"
IMAGE_URL = "/api/help/media/{name}"
PAGE_URL = "/help/{slug}"
SOURCE_URL = "https://github.com/joeflack4/winnowbox/blob/main/"
MAX_IMAGE_BYTES = 10 * 1024 * 1024
IMAGE_SUFFIXES = (".webp", ".png", ".jpg", ".jpeg")


@dataclass(frozen=True)
class Page:
    """One page: ``parts`` are the ``##`` headings it takes from ``source`` (``""`` is the text before the first).
    ``parts`` of ``None`` means the whole file."""

    slug: str
    title: str
    source: str
    parts: tuple[str, ...] | None = None


PAGES: tuple[Page, ...] = (
    Page("winnowbox", "About Winnowbox", "README.md", ("", "Where it stands")),
    Page("what-you-can-do", "What you can do", "README.md", ("What you can do",)),
    Page("safety", "How it stays safe", "README.md", ("How it stays safe",)),
    Page("help-assistant", "Help assistant", "docs/help-assistant.md"),
    Page("desktop-app", "Desktop app", "apps/desktop/README.md", ("", "Install", "Use")),
    Page("phone-app", "Phone app", "apps/mobile/README.md", ("", "Get the app", "Use it")),
    Page("privacy", "Privacy policy", "docs/PRIVACY.md"),
    Page("terms", "Terms of use", "docs/TERMS.md"),
    Page(
        "setup",
        "Set up your own Winnowbox",
        "docs/SETUP.md",
        (
            "",
            "1. What you need",
            "2. Make the database",
            "3. Copy the repository and sign in to Google",
            "4. Create the Google Cloud side with Terraform",
            "5. Add the secrets",
            "6. Give GitHub the settings",
            "7. Deploy and sign in",
        ),
    ),
    Page("connect-gmail", "Connect Gmail", "docs/SETUP.md", ("8. Connect Gmail",)),
    Page("connect-claude", "Connect Claude and switch modes", "docs/SETUP.md",
         ("9. Connect Claude (optional)", "10. Switching modes")),
    Page("accounts-and-sign-in", "Accounts and sign-in", "docs/SETUP.md", ("11. Sign-in address and password",)),
    Page("local-ai", "A model on your own computer", "docs/SETUP.md", ("A model on your own computer",)),
    Page("error-alerts", "Error alerts and the error log", "docs/SETUP.md", ("12. Error alerts and the error log",)),
    Page("remove-everything", "Remove everything", "docs/SETUP.md", ("13. Remove everything",)),
    Page("help-assistant-setup", "Turn on the help assistant", "docs/SETUP.md", ("The help assistant (optional)",)),
)  # fmt: skip


@dataclass(frozen=True)
class Documents:
    """The body of ``PUT /v1/help/docs``, and the pictures its pages show, by name."""

    body: dict[str, Any]
    images: dict[str, Path] = field(default_factory=dict)

    @property
    def revision(self) -> str:
        return str(self.body["revision"])


def anchor_of(heading: str, used: set[str]) -> str:
    """The anchor GitHub gives a heading: the service makes them the same way."""
    base = re.sub(r"[^\w\- ]", "", _plain(heading).strip().lower()).replace(" ", "-")
    anchor, n = base, 0
    while anchor in used:
        n += 1
        anchor = f"{base}-{n}"
    used.add(anchor)
    return anchor


_LINK = re.compile(r"(!?)\[((?:[^\[\]]|\[[^\[\]]*\])*)\]\(([^()\s]+)\)")
_HEADING = re.compile(r"^(#{1,6})[ \t]+(.*?)[ \t]*$")
_FENCE = re.compile(r"^[ \t]*(```|~~~)")


def _plain(text: str) -> str:
    """A heading as it reads: links as their words, without code and emphasis marks."""
    text = _LINK.sub(lambda m: m[2], text)
    return re.sub(r"`|\*+", "", text)


def _lines(markdown: str) -> Iterator[tuple[str, re.Match[str] | None]]:
    """Each line, with its heading if it is one (a ``#`` inside a block of code is not)."""
    fence = ""
    for line in markdown.split("\n"):
        mark = _FENCE.match(line)
        if fence:
            if mark and mark[1] == fence:
                fence = ""
            yield line, None
        elif mark:
            fence = mark[1]
            yield line, None
        else:
            yield line, _HEADING.match(line)


def _without_html(markdown: str) -> str:
    """The README's HTML: pictures become Markdown's, and the centred header block goes (logo, video, links)."""
    markdown = re.sub(r'<p align="center">.*?</p>\n?', "", markdown, flags=re.S)
    markdown = re.sub(r"<h1\b.*?</h1>\n?", "", markdown, flags=re.S)
    markdown = re.sub(r'<img src="([^"]+)" alt="([^"]*)"[^>]*>', r"![\2](\1)", markdown)
    markdown = re.sub(r"</?p\b[^>]*>\n?", "", markdown)
    # "Click a clip to open the full video": there are no videos in the app.
    return re.sub(r"^\*Every picture and clip on this page.*\*\n\n?", "", markdown, flags=re.M)


def _parts(markdown: str) -> dict[str, str]:
    """The file cut at its ``##`` headings. ``""``: the text before the first, without the file's title."""
    parts: dict[str, list[str]] = {"": []}
    current = ""
    for line, heading in _lines(markdown):
        if heading and len(heading[1]) == 1:
            continue  # the file's title: each page has its own
        if heading and len(heading[1]) == 2:
            current = heading[2]
            parts[current] = []
        parts[current].append(line)
    return {name: "\n".join(lines).strip("\n") for name, lines in parts.items()}


def _anchors(markdown: str, *, title: str | None = None) -> list[str]:
    used: set[str] = set()
    found = [anchor_of(title, used)] if title else []
    return found + [anchor_of(h[2], used) for _, h in _lines(markdown) if h]


@dataclass
class _Source:
    """Where each anchor of each included file ended up: ``(file, anchor in the file) -> (slug, anchor in the page)``."""

    anchors: dict[tuple[str, str], tuple[str, str]] = field(default_factory=dict)
    first: dict[str, str] = field(default_factory=dict)


def _rewrite(markdown: str, page: Page, where: _Source, root: Path, images: dict[str, Path]) -> str:
    folder = posixpath.dirname(page.source)

    def target_of(target: str) -> str:
        if re.match(r"[a-z][a-z0-9+.-]*:|//|/", target, flags=re.I):
            return target
        path, _, anchor = target.partition("#")
        file = posixpath.normpath(posixpath.join(folder, path)) if path else page.source
        if file in where.first and (not anchor or (file, anchor) in where.anchors):
            slug, there = where.anchors[file, anchor] if anchor else (where.first[file], "")
            if slug == page.slug and there:
                return f"#{there}"
            return f"{slug}.md#{there}" if there else f"{slug}.md"
        return f"{SOURCE_URL}{file}" + (f"#{anchor}" if anchor else "")

    def one(match: re.Match[str]) -> str:
        image, words, target = match.groups()
        words = _LINK.sub(one, words)
        if image:
            path = posixpath.normpath(posixpath.join(folder, target))
            file = root / path
            if not path.startswith("docs/media/") or file.suffix not in IMAGE_SUFFIXES or not file.is_file():
                return ""
            images[file.name] = file
            return f"![{words}]({file.name})"
        if target.endswith((".mp4", ".gif")):  # a picture that opened its video
            return words
        return f"[{words}]({target_of(target)})"

    out: list[str] = []
    block: list[str] = []
    fence = ""

    def flush() -> None:
        if block:
            out.append(_LINK.sub(one, "\n".join(block)))
            block.clear()

    for line in markdown.split("\n"):  # nothing inside a block of code is a link
        mark = _FENCE.match(line)
        if fence:
            out.append(line)
            if mark and mark[1] == fence:
                fence = ""
        elif mark:
            flush()
            fence = mark[1]
            out.append(line)
        else:
            block.append(line)
    flush()
    return "\n".join(out)


def build(root: Path) -> Documents | None:
    """The documents under ``root``, or ``None`` when there are none: sending no pages would remove them all."""
    texts: dict[str, dict[str, str]] = {}
    for source in {page.source for page in PAGES}:
        try:
            text = (root / source).read_text(encoding="utf-8")
        except OSError:
            logger.warning("help: %s is missing, so its pages are left out", source)
            continue
        texts[source] = _parts(_without_html(text) if source == "README.md" else text)

    where = _Source()
    bodies: list[tuple[Page, str]] = []
    for page in PAGES:
        parts = texts.get(page.source)
        if parts is None:
            continue
        chosen = [parts.get(name, "") for name in page.parts] if page.parts is not None else list(parts.values())
        body = "\n\n".join(part for part in chosen if part)
        if not body:
            logger.warning("help: the page %s is empty, so it is left out", page.slug)
            continue
        # A page that is one section of the same name doesn't need the heading twice.
        first, _, rest = body.partition("\n")
        if (same := _HEADING.match(first)) and same[2].casefold() == page.title.casefold():
            body = rest.lstrip("\n")
            where.anchors[page.source, anchor_of(same[2], set())] = (page.slug, "")
        bodies.append((page, body))
        where.first.setdefault(page.source, page.slug)

    # Where each heading of each file went: its anchor in the file (GitHub numbers repeats over the whole file) and
    # its anchor in the page that has it, found by the heading's words.
    for source in texts:
        original = (root / source).read_text(encoding="utf-8")
        headings = [h[2] for _, h in _lines(original) if h]
        in_file = dict(zip(_anchors(original), headings, strict=True))
        for page, body in bodies:
            if page.source != source:
                continue
            in_page = [h[2] for _, h in _lines(body) if h]
            there = dict(zip(in_page, _anchors(body, title=page.title)[1:], strict=True))
            for anchor, heading in in_file.items():
                if heading in there:
                    where.anchors.setdefault((source, anchor), (page.slug, there[heading]))
        if headings and source in where.first:  # a link to the file's title leads to its first page
            where.anchors.setdefault((source, next(iter(in_file))), (where.first[source], ""))

    images: dict[str, Path] = {}
    pages: list[dict[str, Any]] = []
    for position, (page, body) in enumerate(bodies):
        markdown = f"# {page.title}\n\n{_rewrite(body, page, where, root, images)}\n"
        pages.append(
            {"slug": page.slug, "title": page.title, "url": PAGE_URL.replace("{slug}", page.slug),
             "markdown": markdown, "parent": None, "position": position}
        )  # fmt: skip
    if not pages:
        return None
    if sum(path.stat().st_size for path in images.values()) > MAX_IMAGE_BYTES:
        logger.warning("help: the pictures are too large, so they are left out")
        names = "|".join(re.escape(name) for name in images)
        for entry in pages:
            entry["markdown"] = re.sub(rf"!\[[^\]]*\]\((?:{names})\)", "", entry["markdown"])
        images = {}
    sent = {"section_url": SECTION_URL, "image_url": IMAGE_URL, "pages": pages}
    revision = hashlib.sha256(json.dumps(sent, sort_keys=True).encode()).hexdigest()[:32]
    return Documents(body={"revision": revision, **sent}, images=images)
