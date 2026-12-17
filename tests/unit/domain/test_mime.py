"""Reply and forward messages (guide sections 5.4 and 16.1)."""

from __future__ import annotations

import base64
from email import message_from_bytes, policy
from email.message import EmailMessage
from typing import Any

import pytest

from app.domain.mime import (
    build_forward,
    build_reply,
    default_reply_recipients,
    forward_subject,
    has_line_break,
    reply_subject,
    send_fingerprint,
    validate_recipients,
)
from tests.unit.domain.factories import OWNER, message, thread


def parse(raw: bytes) -> EmailMessage:
    msg = message_from_bytes(raw, policy=policy.default)
    assert isinstance(msg, EmailMessage)
    return msg


def body_of(msg: EmailMessage) -> str:
    part = msg.get_body(preferencelist=("plain",))
    assert part is not None
    return str(part.get_content()).replace("\r\n", "\n")


# ---------------------------------------------------------------- subjects


@pytest.mark.parametrize(
    ("subject", "expected"),
    [
        ("Hello", "Re: Hello"),
        ("Re: Hello", "Re: Hello"),
        ("RE: Hello", "Re: Hello"),
        ("re:Hello", "Re: Hello"),
        ("Re: Re: Hello", "Re: Hello"),
        ("Re:  RE: re: Hello", "Re: Hello"),
        ("Re[2]: Hello", "Re: Hello"),
        ("AW: Hello", "Re: Hello"),
        ("Re: Fwd: Hello", "Re: Fwd: Hello"),
        ("Reply about it", "Re: Reply about it"),
        ("Research", "Re: Research"),
        ("  padded  ", "Re: padded"),
        ("", "Re:"),
        ("Re:", "Re:"),
        ("Café 日本語", "Re: Café 日本語"),
        ("two\r\nlines", "Re: two lines"),
        ("tab\tand\u2028sep", "Re: tab and sep"),
    ],
)
def test_reply_subject(subject: str, expected: str) -> None:
    assert reply_subject(subject) == expected


@pytest.mark.parametrize(
    ("subject", "expected"),
    [
        ("Hello", "Fwd: Hello"),
        ("Fwd: Hello", "Fwd: Hello"),
        ("FWD: Hello", "Fwd: Hello"),
        ("Fw: Hello", "Fwd: Hello"),
        ("Fwd: Fwd: Fw: Hello", "Fwd: Hello"),
        ("Re: Hello", "Fwd: Re: Hello"),
        ("Forward plans", "Fwd: Forward plans"),
        ("", "Fwd:"),
        ("a\nb", "Fwd: a b"),
    ],
)
def test_forward_subject(subject: str, expected: str) -> None:
    assert forward_subject(subject) == expected


# ---------------------------------------------------------------- default recipients


def test_reply_goes_to_reply_to_else_from() -> None:
    plain = thread(message(from_="Ada Example <ada@example.com>"))
    assert default_reply_recipients(plain, OWNER) == (["ada@example.com"], [])
    with_reply_to = thread(message(from_="Ada <ada@example.com>", reply_to="Support <support@example.com>"))
    assert default_reply_recipients(with_reply_to, OWNER) == (["support@example.com"], [])


def test_reply_is_not_reply_all() -> None:
    t = thread(message(from_="ada@example.com", to=(OWNER, "x@example.com"), cc=("y@example.com",)))
    assert default_reply_recipients(t, OWNER) == (["ada@example.com"], [])


def test_owner_last_message_reuses_its_to_and_cc() -> None:
    mine = message(id="b", owner=True, to=("Ada <ada@example.com>", "bob@example.com"), cc=("Cy <cy@example.com>",))
    t = thread(message(id="a"), mine)
    assert default_reply_recipients(t, OWNER) == (["ada@example.com", "bob@example.com"], ["cy@example.com"])


def test_header_values_with_several_addresses_and_repeats() -> None:
    mine = message(id="b", owner=True, to=("a@example.com, B <b@example.com>", "A@example.com"), cc=("b@example.com",))
    assert default_reply_recipients(thread(mine), OWNER) == (["a@example.com", "b@example.com"], [])


def test_owner_message_with_no_recipients_answers_the_last_other_sender() -> None:
    mine = message(id="b", owner=True, to=(), cc=("c@example.com",))
    t = thread(message(id="a", from_="Ada <ada@example.com>", reply_to="r@example.com"), mine)
    assert default_reply_recipients(t, OWNER) == (["r@example.com"], [])
    assert default_reply_recipients(thread(mine), OWNER) == ([], ["c@example.com"])


def test_owner_note_to_self_keeps_the_owner_as_recipient() -> None:
    mine = message(owner=True, to=(OWNER,))
    assert default_reply_recipients(thread(mine), OWNER) == ([OWNER], [])


def test_unusable_reply_to_falls_back_to_from() -> None:
    t = thread(message(from_="ada@example.com", reply_to="not an address"))
    assert default_reply_recipients(t, OWNER) == (["ada@example.com"], [])
    assert default_reply_recipients(thread(), OWNER) == ([], [])


# ---------------------------------------------------------------- recipients

OK = [
    "a@example.com",
    "Ada Example <ada@example.com>",
    '"Doe, John" <john@example.com>',
    "x+tag@sub.example.co.uk",
    "o'brien@example.com",
]
UNICODE_OK = ["José 日本 <jose@example.com>", "user@bücher.example", "Åsa <asa@example.com>"]


@pytest.mark.parametrize("entry", [*OK, *UNICODE_OK])
def test_valid_recipients(entry: str) -> None:
    assert validate_recipients([entry], []) == []
    assert validate_recipients(["z@example.com"], [entry]) == []


INJECTIONS = [
    "a@example.com\r\nBcc: evil@example.com",
    "a@example.com\nBcc: evil@example.com",
    "a@example.com\rBcc: evil@example.com",
    "a@example.com\u2028Bcc: evil@example.com",
    "a@example.com\u2029Bcc: evil@example.com",
    "a@example.com\x85Bcc: evil@example.com",
    "a@example.com\x0bBcc: evil@example.com",
    "a@example.com\x0cBcc: evil@example.com",
    "Name\r\n <a@example.com>",
    "a@example.com%0d%0aBcc: evil@example.com",
    "a@example.com%0ABcc:evil@example.com",
    "a@example.com&#10;Bcc: evil@example.com",
    "a@example.com&#x0d;&#x0a;Bcc: evil@example.com",
    "=?utf-8?b?" + base64.b64encode(b"x\r\nBcc: evil@example.com").decode() + "?= <a@example.com>",
    "=?utf-8?q?x=0D=0ABcc:_evil@example.com?= <a@example.com>",
    "=?iso-8859-1?q?a=0Ab?= <a@example.com>",
    "a@example.com\x00",
    "%250d%250a",  # double encoded: not decoded by anything, but not an address either
]


@pytest.mark.parametrize("entry", INJECTIONS)
def test_header_injection_is_refused_in_to_and_cc(entry: str) -> None:
    assert validate_recipients([entry], [])
    assert validate_recipients(["ok@example.com"], [entry])
    with pytest.raises(ValueError, match=r"recipient|line break|valid"):
        build_reply(thread(message()), message(), from_address=OWNER, to=[entry], cc=[], text="x")


@pytest.mark.parametrize(
    "entry",
    [
        "",
        "   ",
        "plain",
        "a@",
        "@example.com",
        "a@b",
        "a@@example.com",
        "a b@example.com",
        "a@exa mple.com",
        "a@example..com",
        ".a@example.com",
        "a.@example.com",
        "a..b@example.com",
        "a@-example.com",
        "a@example-.com",
        "a@example.c_m",
        "a@127.0.0.1",
        "a@example.com, b@example.com",
        "a@example.com b@example.com",
        "<a@example.com",
        "Ada <a@example.com> extra",
        "Ada <a@example.com><b@example.com>",
        "jürgen@example.com",
        "a@" + "x" * 64 + ".com",
        "a" * 65 + "@example.com",
        "a@example.com" + " " * 600,
    ],
)
def test_invalid_addresses(entry: str) -> None:
    assert validate_recipients([entry], [])


def test_non_string_entries_are_invalid() -> None:
    assert validate_recipients([None], [])  # type: ignore[list-item]


def test_error_messages_never_repeat_addresses() -> None:
    errors = validate_recipients(["secret.person@example.com\r\nBcc: x"], ["bad address secret"])
    assert errors and not any("secret" in e for e in errors)


@pytest.mark.parametrize(
    ("to", "cc", "ok"),
    [
        (20, 0, True),
        (1, 19, True),
        (10, 10, True),
        (21, 0, False),
        (1, 20, False),
        (11, 10, False),
        (0, 0, False),
        (0, 5, False),
    ],
)
def test_at_most_20_recipients_in_total(to: int, cc: int, ok: bool) -> None:
    to_list = [f"to{i}@example.com" for i in range(to)]
    cc_list = [f"cc{i}@example.com" for i in range(cc)]
    errors = validate_recipients(to_list, cc_list)
    assert (errors == []) is ok
    if not ok and to + cc > 20:
        assert any("20" in e for e in errors)


# ---------------------------------------------------------------- build_reply


def reply_fixture(**over: Any) -> tuple[Any, Any]:
    first = message(id="m1", subject="Plans", rfc_id="<m1@mail.example.com>", references="")
    last = message(
        id="m2",
        subject="Re: Plans",
        rfc_id="<m2@mail.example.com>",
        references="<m0@mail.example.com> <m1@mail.example.com>",
        minutes=5,
        **over,
    )
    return thread(first, last), last


def test_reply_headers() -> None:
    t, last = reply_fixture()
    msg = parse(
        build_reply(
            t, last, from_address=OWNER, to=["Ada <ada@example.com>"], cc=["cy@example.com"], text="Sounds good."
        )
    )
    assert msg["In-Reply-To"] == "<m2@mail.example.com>"
    assert msg["References"] == "<m0@mail.example.com> <m1@mail.example.com> <m2@mail.example.com>"
    assert msg["Subject"] == "Re: Plans"
    assert msg["From"] == OWNER
    assert [a.addr_spec for a in msg["To"].addresses] == ["ada@example.com"]
    assert msg["To"].addresses[0].display_name == "Ada"
    assert [a.addr_spec for a in msg["Cc"].addresses] == ["cy@example.com"]
    assert body_of(msg) == "Sounds good.\n"
    assert msg["Date"] is None and msg["Message-ID"] is None  # left for Gmail
    assert msg.get_content_type() == "text/plain" and msg.get_content_charset() == "utf-8"


@pytest.mark.parametrize(
    ("subject", "expected"),
    [("Plans", "Re: Plans"), ("Re: Plans", "Re: Plans"), ("RE: RE: Plans", "Re: Plans"), ("", "Re:")],
)
def test_reply_never_doubles_re(subject: str, expected: str) -> None:
    m = message(subject=subject)
    msg = parse(build_reply(thread(m), m, from_address=OWNER, to=["a@example.com"], cc=[], text="x"))
    assert msg["Subject"] == expected


@pytest.mark.parametrize(
    ("rfc_id", "references", "in_reply_to", "refs"),
    [
        ("<b@x.example>", "", "<b@x.example>", "<b@x.example>"),
        ("<b@x.example>", "<a@x.example>", "<b@x.example>", "<a@x.example> <b@x.example>"),
        ("<b@x.example>", "<a@x.example> <b@x.example>", "<b@x.example>", "<a@x.example> <b@x.example>"),
        (
            "<b@x.example>",
            "  <a@x.example>\r\n\t<c@x.example>  ",
            "<b@x.example>",
            "<a@x.example> <c@x.example> <b@x.example>",
        ),
        ("<b@x.example>", "junk <a@x.example> more junk", "<b@x.example>", "<a@x.example> <b@x.example>"),
        ("<b@x.example>", "<a@x.example>\r\nBcc: evil@example.com", "<b@x.example>", "<a@x.example> <b@x.example>"),
        ("b@x.example", "<a@x.example>", None, None),  # no angle brackets: no threading headers
        ("", "", None, None),
        ("<b@x.example> <c@x.example>", "", None, None),
        ("<b@x\r\n.example>", "", None, None),
    ],
)
def test_threading_headers(rfc_id: str, references: str, in_reply_to: str | None, refs: str | None) -> None:
    m = message(rfc_id=rfc_id, references=references)
    msg = parse(build_reply(thread(m), m, from_address=OWNER, to=["a@example.com"], cc=[], text="x"))
    assert msg["In-Reply-To"] == in_reply_to
    assert msg["References"] == refs
    assert "Bcc" not in msg


def test_long_references_keep_the_first_and_the_newest() -> None:
    chain = " ".join(f"<r{i}@x.example>" for i in range(60))
    m = message(rfc_id="<last@x.example>", references=chain)
    msg = parse(build_reply(thread(m), m, from_address=OWNER, to=["a@example.com"], cc=[], text="x"))
    ids = msg["References"].split()
    assert (
        len(ids) == 25 and ids[0] == "<r0@x.example>" and ids[-1] == "<last@x.example>" and ids[-2] == "<r59@x.example>"
    )


def test_reply_uses_the_thread_subject() -> None:
    first = message(id="a", subject="Original")
    last = message(id="b", subject="Something else entirely")
    msg = parse(build_reply(thread(first, last), last, from_address=OWNER, to=["a@example.com"], cc=[], text="x"))
    assert msg["Subject"] == "Re: Original"


def test_non_ascii_subject_names_and_body() -> None:
    m = message(subject="Café ☕ 日本語")
    text = "Grüße, 你好 \U0001f600\n\nzweite Zeile"
    raw = build_reply(
        thread(m),
        m,
        from_address="José Owner <owner@example.com>",
        to=["Åsa 日本 <asa@example.com>", "user@bücher.example"],
        cc=[],
        text=text,
    )
    assert raw.isascii()  # headers are RFC 2047 encoded, the body is encoded for transport
    msg = parse(raw)
    assert msg["Subject"] == "Re: Café ☕ 日本語"
    assert msg["From"].addresses[0].display_name == "José Owner"
    assert msg["To"].addresses[0].display_name == "Åsa 日本"
    assert msg["To"].addresses[1].domain == "xn--bcher-kva.example"
    assert body_of(msg) == text + "\n"


def test_display_names_with_specials_stay_one_recipient() -> None:
    raw = build_reply(
        thread(message()),
        message(),
        from_address=OWNER,
        to=['"Doe, John" <john@example.com>', "Eve (x) <eve@example.com>"],
        cc=[],
        text="x",
    )
    addresses = parse(raw)["To"].addresses
    assert [a.addr_spec for a in addresses] == ["john@example.com", "eve@example.com"]
    assert addresses[0].display_name == "Doe, John"


def test_recipients_are_deduplicated_and_cc_skips_to() -> None:
    raw = build_reply(
        thread(message()),
        message(),
        from_address=OWNER,
        to=["a@example.com", "A@Example.com"],
        cc=["a@example.com", "b@example.com", "B@example.com"],
        text="x",
    )
    msg = parse(raw)
    assert [a.addr_spec for a in msg["To"].addresses] == ["a@example.com"]
    assert [a.addr_spec for a in msg["Cc"].addresses] == ["b@example.com"]


def test_no_cc_header_when_cc_is_empty() -> None:
    msg = parse(build_reply(thread(message()), message(), from_address=OWNER, to=["a@example.com"], cc=[], text="x"))
    assert msg["Cc"] is None


@pytest.mark.parametrize(
    "sender", ["", "not an address", f"{OWNER}\r\nBcc: evil@example.com", "a@example.com, b@example.com"]
)
def test_invalid_sender_is_refused(sender: str) -> None:
    with pytest.raises(ValueError, match="sender"):
        build_reply(thread(message()), message(), from_address=sender, to=["a@example.com"], cc=[], text="x")


def test_too_many_or_no_recipients_is_refused() -> None:
    many = [f"u{i}@example.com" for i in range(21)]
    with pytest.raises(ValueError, match="20"):
        build_reply(thread(message()), message(), from_address=OWNER, to=many, cc=[], text="x")
    with pytest.raises(ValueError, match="recipient"):
        build_reply(thread(message()), message(), from_address=OWNER, to=[], cc=[], text="x")


@pytest.mark.parametrize(
    ("text", "expected"),
    [("one\r\ntwo", "one\ntwo\n"), ("tail\n", "tail\n"), ("a\rb", "a\nb\n"), ("nul\x00gone", "nulgone\n"), ("", "\n")],
)
def test_body_line_endings(text: str, expected: str) -> None:
    msg = parse(build_reply(thread(message()), message(), from_address=OWNER, to=["a@example.com"], cc=[], text=text))
    assert body_of(msg) == expected


def test_body_that_looks_like_headers_stays_in_the_body() -> None:
    text = "hello\r\nBcc: evil@example.com\r\n\r\nSubject: nope"
    msg = parse(build_reply(thread(message()), message(), from_address=OWNER, to=["a@example.com"], cc=[], text=text))
    assert msg["Bcc"] is None and "Bcc: evil@example.com" in body_of(msg)


def test_every_line_of_the_raw_message_is_crlf_terminated() -> None:
    raw = build_reply(thread(message()), message(), from_address=OWNER, to=["a@example.com"], cc=[], text="a\nb")
    assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")


# ---------------------------------------------------------------- build_forward


def test_forward_message() -> None:
    original = message(
        id="o1",
        from_="Ada Example <ada@example.com>",
        to=(OWNER, "bob@example.com"),
        cc=("cy@example.com",),
        subject="Plans for Friday",
        plain="Let's meet at noon.\n\nOn Mon, Jan 5, 2026 at 3:04 PM Bob <bob@example.com> wrote:\n> earlier",
    )
    t = thread(original)
    msg = parse(build_forward(t, original, from_address=OWNER, to=["dee@example.com"], cc=[], text="FYI"))
    assert msg["Subject"] == "Fwd: Plans for Friday"
    assert msg["In-Reply-To"] is None and msg["References"] is None
    body = body_of(msg)
    assert body.startswith("FYI\n\n---------- Forwarded message ----------\nFrom: Ada Example <ada@example.com>\n")
    assert "Date: Mon, 05 Jan 2026 12:00:00 +0000" in body
    assert "Subject: Plans for Friday" in body
    assert "To: owner@example.com, bob@example.com\nCc: cy@example.com\n\nLet's meet at noon." in body
    assert "> earlier" in body  # the quoted history is part of the copy


@pytest.mark.parametrize(
    ("subject", "expected"),
    [
        ("Hello", "Fwd: Hello"),
        ("Fwd: Hello", "Fwd: Hello"),
        ("Fw: Fwd: Hello", "Fwd: Hello"),
        ("Re: Hello", "Fwd: Re: Hello"),
    ],
)
def test_forward_never_doubles_fwd(subject: str, expected: str) -> None:
    m = message(subject=subject)
    msg = parse(build_forward(thread(m), m, from_address=OWNER, to=["a@example.com"], cc=[], text=""))
    assert msg["Subject"] == expected


def test_forward_with_no_text_and_html_only_original() -> None:
    m = message(plain=None, html="<p>Hi <b>there</b></p>", subject="S")
    msg = parse(build_forward(thread(m), m, from_address=OWNER, to=["a@example.com"], cc=[], text=""))
    body = body_of(msg)
    assert body.startswith("---------- Forwarded message") and body.rstrip().endswith("Hi there")


def test_forward_header_lines_cannot_inject() -> None:
    m = message(from_="Eve <eve@example.com>\r\nBcc: evil@example.com", subject="x\r\nBcc: evil@example.com")
    msg = parse(build_forward(thread(m), m, from_address=OWNER, to=["a@example.com"], cc=[], text="t"))
    assert msg["Bcc"] is None
    assert "\r\nBcc:" not in body_of(msg).replace("\n", "\r\n").replace("\r\r", "\r")
    assert "\nBcc:" not in body_of(msg)


def test_forward_non_ascii() -> None:
    m = message(subject="Übersicht", plain="Grüße ☃", from_="Jürgen <j@example.com>")
    msg = parse(build_forward(thread(m), m, from_address=OWNER, to=["a@example.com"], cc=[], text="Siehe unten ✓"))
    assert msg["Subject"] == "Fwd: Übersicht"
    assert "Siehe unten ✓" in body_of(msg) and "Grüße ☃" in body_of(msg)


def test_forward_validates_recipients() -> None:
    with pytest.raises(ValueError, match="valid"):
        build_forward(thread(message()), message(), from_address=OWNER, to=["bad"], cc=[], text="")


# ---------------------------------------------------------------- fingerprint


def test_send_fingerprint_is_stable_and_order_and_case_insensitive_for_recipients() -> None:
    base = send_fingerprint("t1", ["a@example.com", "b@example.com"], ["c@example.com"], "hello")
    assert len(base) == 64 and int(base, 16) >= 0
    assert base == send_fingerprint("t1", ["B@Example.com", "Ada <a@example.com>"], ["c@example.com"], "hello")
    assert base == send_fingerprint(
        "t1", ["a@example.com", "b@example.com", "a@example.com"], ["c@example.com"], "hello\r\n"
    )


@pytest.mark.parametrize(
    "other",
    [
        ("t2", ["a@example.com", "b@example.com"], ["c@example.com"], "hello"),
        ("t1", ["a@example.com"], ["c@example.com"], "hello"),
        ("t1", ["a@example.com", "b@example.com"], [], "hello"),
        ("t1", ["a@example.com", "b@example.com", "c@example.com"], [], "hello"),  # cc moved to to
        ("t1", ["a@example.com", "b@example.com"], ["c@example.com"], "hello!"),
        ("t1", ["a@example.com", "b@example.com"], ["c@example.com"], "Hello"),
    ],
)
def test_send_fingerprint_differs(other: tuple[str, list[str], list[str], str]) -> None:
    assert send_fingerprint("t1", ["a@example.com", "b@example.com"], ["c@example.com"], "hello") != send_fingerprint(
        *other
    )


def test_send_fingerprint_has_no_ambiguity_between_fields() -> None:
    assert send_fingerprint("t1", ["a@example.com"], [], "x") != send_fingerprint("t1a@example.com", [], [], "x")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("plain", False),
        ("a\nb", True),
        ("a\u2028b", True),
        ("a%0Ab", True),
        ("a&#10;b", True),
        ("=?utf-8?q?a=0Ab?=", True),
        ("=?utf-8?q?caf=C3=A9?=", False),
        ("=?bogus-charset?q?abc?=", False),
        ("=?utf-8?b?!!!?=", False),
        ("100%", False),
    ],
)
def test_has_line_break(value: str, expected: bool) -> None:
    assert has_line_break(value) is expected
