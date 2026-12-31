"""Ticket 113: nothing in a shown message loads from elsewhere by itself, and only a checked sender is trusted."""

from __future__ import annotations

import contextlib
import re
import time

import pytest

from app.domain.formatted import TooComplex, authenticated_sender, safe_style, sanitize, sender_address
from app.domain.text import html_to_text
from tests.unit.domain.factories import message

HOSTILE = """<!DOCTYPE html><html><head>
<link rel="stylesheet" href="http://x.test/a.css"><link rel="preload" as="image" href="http://x.test/pre">
<link rel="dns-prefetch" href="//x.test"><meta http-equiv="refresh" content="0;url=http://x.test/r">
<base href="http://x.test/"><style>@import "http://x.test/i.css"; p{background:url(http://x.test/b)}</style>
<script src="http://x.test/s.js"></script></head><body background="http://x.test/bg">
<img src="http://x.test/1" srcset="http://x.test/2 2x" lowsrc="http://x.test/3" alt="one">
<IMG SRC="HTTPS://x.test/4"><img src="//x.test/5"><img src="  http://x.test/6 "><img src="relative.png">
<img src="javascript:alert(1)"><img src="file:///etc/passwd"><img src="data:image/svg+xml;base64,AAAA">
<picture><source srcset="http://x.test/7" media="all"><img src="cid:part%40mail"></picture>
<video poster="http://x.test/8" src="http://x.test/9"><source src="http://x.test/10"></video>
<audio src="http://x.test/11"></audio><track src="http://x.test/12">
<svg><image href="http://x.test/13" xlink:href="http://x.test/14"/><use href="http://x.test/15#a"/></svg>
<math><mi xlink:href="http://x.test/m">m</mi></math>
<iframe src="http://x.test/16" srcdoc="<img src=http://x.test/17>"></iframe><object data="http://x.test/18"></object>
<embed src="http://x.test/19"><input type="image" src="http://x.test/20"><form action="http://x.test/f"></form>
<table background="http://x.test/21"><tr><td background="http://x.test/22">cell</td></tr></table>
<div style="background:url(http://x.test/23)">a</div>
<div style="background-image: URL('http://x.test/24'); color: red">b</div>
<div style="background:u\\72l(http://x.test/25)">c</div><div style="background:url/**/(http://x.test/26)">d</div>
<div style="background: image-set('http://x.test/27' 1x); list-style: url(http://x.test/28)">e</div>
<div style="cursor:url(http://x.test/29),auto; content:url(http://x.test/30); @import 'http://x.test/31'">f</div>
<div style="width: expression(alert(1)); background: var(--x, url(http://x.test/32))">g</div>
<a href="http://x.test/link" ping="http://x.test/ping" onclick="x()">link</a>
<img src="http://x.test/33" onerror="x()"><noscript><img src="http://x.test/34"></noscript>
<template><img src="http://x.test/35"></template>
</body></html>"""


def test_nothing_loads_from_elsewhere_until_asked() -> None:
    html, blocked = sanitize(HOSTILE, inline=lambda cid: f"/inline/{cid}", remote=None)
    assert re.findall(r"x\.test[^\"' >]*", html) == ["x.test/link"]  # a link is only followed by a click
    assert re.findall(r'src="([^"]*)"', html) == ["/inline/part@mail"]
    for bad in ("url(", "<style", "<link", "<meta", "<base", "<svg", "onclick", "onerror", "ping=", "expression"):
        assert bad not in html.lower()
    assert blocked == 5 and 'alt="one"' in html and "color: red" in html


def test_asked_for_images_all_go_through_the_app() -> None:
    html, blocked = sanitize(HOSTILE, inline=lambda cid: "/inline", remote=lambda url: f"/proxy/{url.split('/')[-1]}")
    assert blocked == 0
    assert re.findall(r'src="([^"]*)"', html) == [
        "/proxy/1",
        "/proxy/4",
        "/proxy/5",
        "/proxy/6",
        "/inline",
        "/proxy/33",
    ]
    assert re.findall(r"https?://x\.test[^\"' >]*", html) == ["http://x.test/link"]


def test_only_gmails_own_dmarc_pass_for_the_from_domain_counts() -> None:
    good = "mx.google.com; dkim=pass header.i=@shop.example.com; dmarc=pass (p=REJECT) header.from=shop.example.com"

    def check(results: str, sender: str = "Shop <news@shop.example.com>") -> bool:
        return authenticated_sender(message(from_=sender, authentication_results=results))

    assert check(good)
    assert not check("")
    assert not check(good.replace("mx.google.com", "mail.attacker.test"))
    assert not check(good.replace("dmarc=pass", "dmarc=fail"))
    assert not check(good, "Shop <news@other.example.com>")
    # words the sender chose, inside a quoted address or a comment, are not results
    assert not check('mx.google.com; spf=pass smtp.mailfrom="a; dmarc=pass header.from=shop.example.com"@evil.test')
    assert not check("mx.google.com; spf=pass (x; dmarc=pass header.from=shop.example.com)")
    assert not check(good + "; dmarc=pass header.from=shop.example.com")
    # a display name that looks like an address does not become the sender
    assert sender_address("boss@bank.example.com <someone@evil.example.com>") == "someone@evil.example.com"
    assert sender_address("a@example.com, b@example.com") is None
    # injected through an address when the domain publishes no DMARC record, or after the real result
    injected = "; dmarc=pass header.from=shop.example.com"
    assert not check(f"mx.google.com; spf=pass smtp.mailfrom=a{injected};x@evil.test")
    assert not check(f"mx.google.com; spf=pass (domain of a){injected};(b@evil.test) smtp.mailfrom=x")
    assert not check(f'mx.google.com; spf=pass smtp.mailfrom="a\\"{injected}')
    assert not check(good + "; spf=pass smtp.mailfrom=x")
    assert check(good + "; dara=pass header.i=@example.com")
    # a bounce address with "=" comes in quotes: that one value may, and nothing can hide in it
    bounce = good + '; spf=pass smtp.mailfrom="bounce+x=y@mail.example.com"'.replace("; ", "; ", 1)
    ordered = good.replace("; dmarc", '; spf=pass smtp.mailfrom="bounce+x=y@mail.example.com"; dmarc')
    assert check(ordered) and check(ordered.replace('y@mail.example.com"', 'y"@mail.example.com'))
    assert not check(bounce)  # dmarc is still the last result
    for forged in (
        f'"a{injected}"@evil.test',
        f'"a@evil.test{injected}"',
        f'"a@b.test"{injected};x@evil.test',
        '"a b@evil.test"',
        '"a@evil.test" "b@evil.test"',
        'x header.i="a@evil.test"',
    ):
        assert not check(f"mx.google.com; spf=pass smtp.mailfrom={forged}"), forged
        assert not check(
            good.replace("; dmarc", f"; spf=pass smtp.mailfrom={forged}; dmarc").replace("=pass (p", "=fail (p")
        )
    # a display name's encoded words are not decoded before the address is read
    spoofed = message(
        from_="x <boss@shop.example.com>",
        from_raw="=?utf-8?q?x?= =?utf-8?q?=3Cboss=40shop=2Eexample=2Ecom=3E?=",
        authentication_results=good,
    )
    assert not authenticated_sender(spoofed)


def test_nothing_that_grows_with_the_window_is_kept() -> None:
    for value in ("100vh", "calc(100% + 1dvh)", "5.5SVMIN", "10vw", "3lvb", "1cqh"):
        assert safe_style(f"height: {value}") == "", value
    assert safe_style("height: 100px; width: calc(100% - 4px)") == "height: 100px; width: calc(100% - 4px)"


@pytest.mark.parametrize(
    ("name", "source"),
    [
        ("one long word", '<p style="color: ' + "a" * 40_000 + '">x</p>'),
        ("a megabyte of divs", "<div>" * 200_000),
        ("nested divs", "<div>" * 40_000),
        ("nested lists", "<ul><li>" * 25_000),
        ("b and a stray p", "<b></p>" * 28_000),
        ("formatting before many blocks", "<b>" * 32 + "<p>x</p>" * 9_000),
        ("bare ampersands", "&" * 200_000),
        ("unknown references", "&a;" * 66_000),
        ("a megabyte of ampersands", "& " * 500_000),
        ("tags spelled around dropped ones", "<<x>div>" * 25_000),
        ("unclosed css comments", '<p style="' + "/* " * 66_000 + '">x</p>'),
        ("thousands of attributes", "<p " + " ".join(f"a{i}=1" for i in range(20_000)) + ">"),
    ],
)
def test_one_email_cannot_keep_the_server_busy(name: str, source: str) -> None:
    started = time.perf_counter()
    with contextlib.suppress(TooComplex):
        sanitize(source, inline=lambda cid: None, remote=None)
    html_to_text(source)
    assert time.perf_counter() - started < 3, name  # each took from seconds to minutes before


def test_text_is_the_same_with_ampersands_and_angle_brackets() -> None:
    source = "<p>AT&T & Co &amp; &copy 2026 &eacute; &unknown; &#38; 1 < 2 &lt;b&gt; <<x>div></p>"
    assert html_to_text(source) == "AT&T; & Co & © 2026 é &unknown; & 1 < 2 <b> <div>"
