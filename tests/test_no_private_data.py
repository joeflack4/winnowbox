"""Fail on private data shapes in tracked-looking files (guide section 11.6).

It looks for consumer email addresses, home-folder paths, 12-digit project numbers and token
shapes. The patterns are built from fragments so that this file does not match itself, and no
real value appears here. The lead runs a separate private check with the real values.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

CONSUMER_DOMAINS = [
    "gmail" + ".com",
    "googlemail" + ".com",
    "outlook" + ".com",
    "hotmail" + ".com",
    "yahoo" + ".com",
    "icloud" + ".com",
    "proton" + ".me",
    "protonmail" + ".com",
    "aol" + ".com",
    "live" + ".com",
]
PATTERNS: dict[str, re.Pattern[str]] = {
    "consumer email address": re.compile(
        r"[\w.+-]+@(?:" + "|".join(re.escape(d) for d in CONSUMER_DOMAINS) + r")\b", re.I
    ),
    "home path": re.compile(r"(?:/Users/|/home/|C:\\Users\\)(?!runner\b|user\b|app\b|you\b|name\b)[A-Za-z][\w.-]+"),
    "12-digit number": re.compile(r"(?<![\w.\-/])\d{12}(?![\w.\-/])"),
    "Anthropic key": re.compile("sk" + r"-ant-[\w-]{6,}"),
    "Google client secret": re.compile("GOC" + r"SPX-[\w-]{6,}"),
    "Google refresh token": re.compile(r"(?<![\w/])1/" + r"/[\w-]{20,}"),
    "Neon password": re.compile("np" + r"g_[A-Za-z0-9]{8,}"),
    "private key block": re.compile("-----BEGIN [A-Z ]*PRIVATE" + " KEY-----"),
}
SKIP_DIRS = {
    ".git",
    ".venv",
    "node_modules",
    "dist",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "test-results",
    "playwright-report",
    ".terraform",
}
SKIP_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".woff", ".woff2", ".pdf", ".lock", ".tsbuildinfo"}
SKIP_FILES = {"package-lock.json"}  # hashes can look like long digit runs


def candidate_files() -> list[Path]:
    git = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT, capture_output=True, text=True)
    if git.returncode == 0 and git.stdout.strip():
        paths = [ROOT / p for p in git.stdout.splitlines()]
    else:
        paths = [p for p in ROOT.rglob("*") if p.is_file()]
    return [
        p
        for p in paths
        if p.is_file()
        and not (SKIP_DIRS & set(p.relative_to(ROOT).parts))
        and p.suffix not in SKIP_SUFFIXES
        and p.name not in SKIP_FILES
    ]


def scan(text: str) -> list[str]:
    return [name for name, rx in PATTERNS.items() if rx.search(text)]


def test_repository_has_no_private_data() -> None:
    hits: list[str] = []
    for path in candidate_files():
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        hits += [f"{path.relative_to(ROOT)}: {name}" for name in scan(text)]
    assert not hits, "private-looking data found:\n" + "\n".join(hits)


@pytest.mark.parametrize(
    ("sample", "expected"),
    [
        ("someone@" + "gmail" + ".com", "consumer email address"),
        ("/Users/" + "alice/projects", "home path"),
        ("project " + "1234" + "56789012 here", "12-digit number"),
        ("key sk" + "-ant-api03-abcdef", "Anthropic key"),
        ("GOC" + "SPX-abcdef123456", "Google client secret"),
        ("token 1/" + "/0gAbCdEfGhIjKlMnOpQrStUv", "Google refresh token"),
        ("np" + "g_abcdefgh1234", "Neon password"),
    ],
)
def test_patterns_catch_samples(sample: str, expected: str) -> None:
    assert expected in scan(sample)


@pytest.mark.parametrize(
    "sample",
    ["demo.owner@example.com", "/Users/runner/work", "build 1234567", "https://x.example.com/p/123456789012345"],
)
def test_patterns_allow_safe_text(sample: str) -> None:
    assert scan(sample) == []
