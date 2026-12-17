"""Organize hierarchy stages (guide sections 10.4 and 16.1)."""

from __future__ import annotations

import pytest

from app.domain.models import OrganizeInfo
from app.domain.organize import ORGANIZE_MARKER, build_organize_body, organize_info, self_reply_recipients
from tests.unit.domain.factories import OWNER, message, thread

TREE = "- Work\n  - Project A\n    - task 1\n- Home"


@pytest.mark.parametrize(
    ("last_plain", "owner", "expected"),
    [
        (f"{ORGANIZE_MARKER}\n\n{TREE}", True, OrganizeInfo("copy", TREE)),
        (f"{ORGANIZE_MARKER}\n{TREE}", True, OrganizeInfo("copy", TREE)),
        (f"\n  {ORGANIZE_MARKER}  \n\n\n{TREE}\n\n", True, OrganizeInfo("copy", TREE)),
        (f"organized hierarchy:\n\n{TREE}", True, OrganizeInfo("copy", TREE)),
        (f"{ORGANIZE_MARKER}\n\n  indented first\n  second", True, OrganizeInfo("copy", "  indented first\n  second")),
        (
            f"{ORGANIZE_MARKER}\n\n{TREE}\n\nOn Mon, Jan 5, 2026 at 3:04 PM Me <me@example.com> wrote:\n> old",
            True,
            OrganizeInfo("copy", TREE),
        ),
        (f"{ORGANIZE_MARKER}", True, OrganizeInfo("copy", "")),
        # not copy
        (f"{ORGANIZE_MARKER}\n\n{TREE}", False, OrganizeInfo("run")),  # not sent by the owner
        ("Some other reply", True, OrganizeInfo("run")),
        (f"{ORGANIZE_MARKER} extra words\n{TREE}", True, OrganizeInfo("run")),
        (f"Hello\n{ORGANIZE_MARKER}\n{TREE}", True, OrganizeInfo("run")),
        ("", True, OrganizeInfo("run")),
    ],
)
def test_stage_of_the_last_message(last_plain: str, owner: bool, expected: OrganizeInfo) -> None:
    t = thread(message(id="a", plain="- a list"), message(id="b", plain=last_plain, owner=owner, from_=OWNER))
    assert organize_info(t) == expected


def test_a_newer_reply_returns_the_stage_to_run() -> None:
    mine = message(id="b", plain=f"{ORGANIZE_MARKER}\n\n{TREE}", owner=True)
    assert organize_info(thread(message(id="a"), mine)).stage == "copy"
    newer = message(id="c", plain="thanks!", minutes=5)
    assert organize_info(thread(message(id="a"), mine, newer)).stage == "run"


def test_html_only_marker_message_and_empty_thread() -> None:
    html = f"<div>{ORGANIZE_MARKER}</div><div><br></div><div>- Work</div><div>- Home</div>"
    t = thread(message(plain=None, html=html, owner=True))
    assert organize_info(t) == OrganizeInfo("copy", "- Work\n- Home")
    assert organize_info(thread()) == OrganizeInfo("run")
    assert organize_info(thread(message(plain=None, html=None, owner=True))) == OrganizeInfo("run")


def test_build_organize_body_round_trips_through_the_stage_check() -> None:
    body = build_organize_body(TREE)
    assert body == f"{ORGANIZE_MARKER}\n\n{TREE}\n"
    assert organize_info(thread(message(plain=body, owner=True))) == OrganizeInfo("copy", TREE)


@pytest.mark.parametrize(
    ("raw", "expected_text"),
    [
        ("\n\n- a\n- b\n\n", "- a\n- b"),
        ("- a\r\n  - b\r\n", "- a\n  - b"),
        (f"{ORGANIZE_MARKER}\n\n- a", "- a"),
        ("", ""),
    ],
)
def test_build_organize_body_normalises(raw: str, expected_text: str) -> None:
    assert build_organize_body(raw) == f"{ORGANIZE_MARKER}\n\n{expected_text}\n"


def test_self_reply_goes_only_to_the_owner() -> None:
    assert self_reply_recipients(OWNER) == ([OWNER], [])
