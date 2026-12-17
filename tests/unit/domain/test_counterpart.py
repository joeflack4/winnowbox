"""Whom an inbox row shows when the owner wrote last (issue 15). Headers only."""

from __future__ import annotations

import pytest

from app.domain.models import address_key, counterpart_for, header_from_thread
from tests.unit.domain.factories import OWNER, message, thread


def test_someone_else_last_shows_no_counterpart() -> None:
    t = thread(message(id="a", owner=True, to=("Cara <cara@example.com>",)), message(id="b", minutes=1))
    assert counterpart_for(t, OWNER) == (None, None)
    assert header_from_thread(t).sender_kind is None


def test_owner_last_shows_the_newest_other_sender() -> None:
    t = thread(
        message(id="a", from_="Dan <dan@example.com>", minutes=0),
        message(id="b", from_="Cara <cara@example.com>", minutes=1),
        message(id="c", owner=True, from_=OWNER, minutes=2),
    )
    assert counterpart_for(t, OWNER) == ("you_and", "Cara <cara@example.com>")


def test_only_owner_messages_use_the_first_recipient() -> None:
    t = thread(message(id="a", owner=True, from_=OWNER, to=("Cara <cara@example.com>", "dan@example.com")))
    assert counterpart_for(t, OWNER) == ("to", "Cara <cara@example.com>")


def test_a_note_to_self_is_you_whatever_the_case_or_plus_tag() -> None:
    t = thread(message(id="a", owner=True, from_=OWNER, to=("Me <Owner+notes@Example.COM>",), cc=(OWNER,)))
    assert counterpart_for(t, OWNER) == ("you", None)
    assert counterpart_for(t, None) == ("you", None)  # the From of the SENT message identifies the owner


def test_the_owner_is_the_sent_label_first_then_the_address() -> None:
    # a message from an address that is not the mailbox, but labelled SENT, is the owner's: not "the other person"
    t = thread(
        message(id="a", from_="Alias <alias@example.com>", owner=True, to=(OWNER,)),
        message(id="b", from_=OWNER, owner=True, to=("alias@example.com",)),
    )
    assert counterpart_for(t, OWNER) == ("you", None)
    # an unlabelled message from the mailbox address (a copy) is not another person either
    t2 = thread(
        message(id="a", from_="Owner <OWNER+x@example.com>"),
        message(id="b", owner=True, from_=OWNER, to=("x@example.com",)),
    )
    assert counterpart_for(t2, OWNER) == ("to", "x@example.com")


@pytest.mark.parametrize(
    ("raw", "key"),
    [
        ("Ada <Ada+News@Example.com>", "ada@example.com"),
        ("ada@example.com", "ada@example.com"),
        ('"Smith, Ada" <ada@example.com>', "ada@example.com"),
        ("not-an-address", "not-an-address"),
        ("", ""),
    ],
)
def test_address_key(raw: str, key: str) -> None:
    assert address_key(raw) == key
