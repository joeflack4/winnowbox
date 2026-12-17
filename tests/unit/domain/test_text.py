"""Message text: plain or HTML, quoted history, signatures (guide sections 11.4 and 16.1)."""

from __future__ import annotations

import pytest

from app.domain.text import html_to_text, last_message_text, message_text, remove_signature, split_quoted
from tests.unit.domain.factories import message, thread

GMAIL_WRAPPED = (
    "Thanks, will do.\n\n"
    "On Mon, Jan 5, 2026 at 3:04 PM Ada Example <ada.example.with.a.long.name@example.com>\n"
    "wrote:\n\n> earlier text\n> more"
)
OUTLOOK = (
    "Sounds good.\n\n"
    "From: Ada Example <ada@example.com>\n"
    "Sent: Monday, January 5, 2026 3:04 PM\n"
    "To: Owner <owner@example.com>\n"
    "Subject: Re: Plans\n\n"
    "Earlier text"
)


@pytest.mark.parametrize(
    ("body", "new", "quoted_starts"),
    [
        ("Hello\nworld", "Hello\nworld", None),
        ("Hi\n\nOn Mon, Jan 5, 2026 at 3:04 PM Ada <ada@example.com> wrote:\n> q", "Hi", "On Mon"),
        ("Hi\n\nOn 5 Jan 2026, at 15:04, Ada Example wrote:\n> q", "Hi", "On 5 Jan"),
        (GMAIL_WRAPPED, "Thanks, will do.", "On Mon"),
        ("Hi\nOn Mon, Jan 5, 2026 at 3:04 PM Ada Example\n<ada@example.com>\nwrote:\n> q", "Hi", "On Mon"),
        (OUTLOOK, "Sounds good.", "From: Ada"),
        (
            "Ok\n\n________________________________\nFrom: Ada <a@example.com>\nSent: Monday\nSubject: x\n\nold",
            "Ok",
            "____",
        ),
        ("Ok\n\n-----Original Message-----\nsome old text", "Ok", "-----Original"),
        ("Ok\n\n> a\n> b\n\n> c", "Ok", "> a"),
        ("> only a quote", "", "> only"),
        ("Le 5 janv. 2026 a 15:04, Ada <a@example.com> a écrit :\n> x", "", "Le 5"),
        # not history
        ("On Monday we talked.\nShe wrote: hello", "On Monday we talked.\nShe wrote: hello", None),
        ("On the other hand she wrote:\nbut no numbers", "On the other hand she wrote:\nbut no numbers", None),
        ("From: me\nthat is all", "From: me\nthat is all", None),
        ("Inline\n> quoted\nreply under it\nmore", "Inline\n> quoted\nreply under it\nmore", None),
        (
            "see below\n\n---------- Forwarded message ---------\nFrom: A <a@example.com>\nDate: Mon\nSubject: s\nTo: b@example.com\n\nbody",
            None,
            None,
        ),
    ],
)
def test_split_quoted(body: str, new: str | None, quoted_starts: str | None) -> None:
    text, quoted = split_quoted(body)
    if new is not None:
        assert text == new
    if quoted_starts is None:
        assert quoted == ""
    else:
        assert quoted.startswith(quoted_starts)
    # nothing is lost: every line is in text or quoted_text, in order
    assert (text + "\n" + quoted).split() == body.split()


def test_split_never_loses_text_for_random_shapes() -> None:
    pieces = [
        "hi",
        "",
        "> q",
        "On Mon, 5 Jan 2026 Ada wrote:",
        "From: a@example.com",
        "Sent: x",
        "To: y",
        "Subject: z",
        "-- ",
        "done",
    ]
    import itertools

    for combo in itertools.product(pieces, repeat=4):
        body = "\n".join(combo)
        text, quoted = split_quoted(body)
        assert (text + "\n" + quoted).split() == body.split()


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("Done\n\n-- \nJoe Example\nexample.com", "Done"),
        ("done\n--\nJoe", "done"),
        ("done\n\nSent from my iPhone", "done"),
        ("done\nGet Outlook for iOS", "done"),
        ("no signature here", "no signature here"),
        ("a -- b\nsecond line", "a -- b\nsecond line"),
        ("-- \njust a signature", ""),
    ],
)
def test_remove_signature(body: str, expected: str) -> None:
    assert remove_signature(body) == expected


def test_plain_part_is_preferred_over_html() -> None:
    m = message(plain="plain words", html="<p>html words</p>")
    assert message_text(m).text == "plain words"


@pytest.mark.parametrize("plain", [None, "", "   \n "])
def test_html_used_when_plain_is_missing_or_blank(plain: str | None) -> None:
    assert message_text(message(plain=plain, html="<p>html words</p>")).text == "html words"


def test_message_without_bodies_gives_empty_text() -> None:
    assert message_text(message(plain=None, html=None)).text == ""


def test_message_text_splits_and_strips_on_request() -> None:
    m = message(plain="done\n\n-- \nJoe\n\nOn Mon, Jan 5, 2026 at 3:04 PM Ada <a@example.com> wrote:\n> hi")
    kept = message_text(m)
    assert "Joe" in kept.text and kept.quoted_text.startswith("On Mon")
    stripped = message_text(m, strip_signature=True)
    assert stripped.text == "done" and stripped.quoted_text == kept.quoted_text


def test_last_message_text() -> None:
    t = thread(message(id="a", plain="first"), message(id="b", plain="  done \n-- \nJoe\n> q", owner=True))
    assert last_message_text(t) == "done"
    assert last_message_text(thread()) == ""


# ---------------------------------------------------------------- HTML


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        ("<p>Hello</p><p>World</p>", "Hello\n\nWorld"),
        ("<div>one</div><div>two</div>", "one\ntwo"),
        ("a<br>b<br/>c<BR>d", "a\nb\nc\nd"),
        ("<ul><li>x</li><li>y</li></ul>", "- x\n- y"),
        ("<p>one<p>two", "one\n\ntwo"),
        ("A &amp; B &lt;tag&gt; &copy; &#233; &nbsp;end", "A & B <tag> © é end"),
        ("<b>bold</b> <i>it</i>alic", "bold italic"),
        ("<table><tr><td>a</td><td>b</td></tr><tr><td>c</td></tr></table>", "a b\nc"),
        ("<script>alert(1)</script>visible<style>p{color:red}</style>", "visible"),
        ("<head><title>Title</title><style>x{}</style></head><body>text</body>", "text"),
        ("<p>Hi <span style='display:none'>SECRET</span>there</p>", "Hi there"),
        ("<p>Hi <span style='color:red; DISPLAY : NONE'>SECRET</span>there</p>", "Hi there"),
        ("<div style='font-size:0px'>hidden</div>shown", "shown"),
        ("<div style='max-height:0;opacity:0'>hidden</div>shown", "shown"),
        ("<div hidden>hidden</div>shown", "shown"),
        ("<div style='display:none'><p>a</p><div>b</div></div>shown", "shown"),
        ("<p style='display:none'>one<p>visible after implied close", "visible after implied close"),
        ("<span style='dis/**/play:none'>x</span>shown", "shown"),
        ("a<!-- comment -->b", "ab"),
        ("x &lt;script&gt;alert(1)&lt;/script&gt; y", "x <script>alert(1)</script> y"),
        ("1 < 2 and 3 > 2", "1 < 2 and 3 > 2"),
        ("<p>unclosed <b>bold <i>both", "unclosed bold both"),
        ("</div></span>stray end tags", "stray end tags"),
        ("<img src='x' alt='pic'>text<input value='v'>", "text"),
        ("<div>\u200c\xa0\u200c\xa0</div>real", "real"),
        ("text&zwnj;&nbsp;&zwnj;", "text"),
        ("<a href='http://x.example.com'>link text</a>", "link text"),
        ("", ""),
    ],
)
def test_html_to_text(html: str, expected: str) -> None:
    assert html_to_text(html) == expected


def test_html_blockquote_is_marked_and_split_as_history() -> None:
    html = (
        "<div>Reply text</div><div class='gmail_quote'><div>On Mon, Jan 5, 2026 at 3:04 PM Ada "
        "&lt;ada@example.com&gt; wrote:</div><blockquote><p>old line</p><p>older line</p></blockquote></div>"
    )
    result = message_text(message(plain=None, html=html))
    assert result.text == "Reply text"
    assert "old line" in result.quoted_text and "older line" in result.quoted_text
    assert result.quoted_text.startswith("On Mon")


def test_html_blockquote_without_attribution_is_still_folded() -> None:
    result = message_text(message(plain=None, html="<p>Mine</p><blockquote><p>theirs</p></blockquote>"))
    assert result.text == "Mine" and "theirs" in result.quoted_text


def test_html_text_and_quote_keep_everything() -> None:
    html = "<p>A</p><blockquote><p>B</p></blockquote><p>On Mon 5 Jan 2026 Ada wrote:</p><blockquote>C</blockquote>"
    result = message_text(message(plain=None, html=html))
    joined = result.text + result.quoted_text
    assert all(token in joined for token in "ABC")


@pytest.mark.parametrize(
    "html",
    [
        "<" * 200,
        "<div" * 100,
        '<a href="' + "x" * 5000,
        "<!--" + "a" * 1000,
        "<![CDATA[ x ]]>text",
        "<?php echo 1 ?>text",
        "<div>" * 3000 + "deep" + "</div>" * 3000,
        "&" * 50 + "#" * 50 + ";" * 50,
        "<svg><script>x</script><text>t</text></svg>visible",
        "\x00\x01<b>ctrl</b>\x7f",
        "<div style=>x</div><div style='display'>y</div><p =x>z</p>",
    ],
)
def test_odd_markup_never_raises(html: str) -> None:
    text = html_to_text(html)
    assert isinstance(text, str)
    assert "\x00" not in text and "\x7f" not in text


def test_script_content_is_dropped_even_inside_svg() -> None:
    assert html_to_text("<svg><script>x()</script><text>t</text></svg>visible") == "tvisible"


def test_deeply_nested_hidden_stack_unwinds() -> None:
    html = "<div style='display:none'>" * 50 + "secret" + "</div>" * 50 + "after"
    assert html_to_text(html) == "after"


@pytest.mark.parametrize(
    ("plain", "expected"),
    [
        ("a\r\nb\rc", "a\nb\nc"),
        ("a\u2028b\u2029c", "a\nb\nc"),
        ("a\x00b\x07c", "abc"),
        ("zero\u200bwidth\ufeff", "zerowidth"),
    ],
)
def test_plain_text_is_cleaned(plain: str, expected: str) -> None:
    assert message_text(message(plain=plain)).text == expected
