"""Apply to jobs: the table of guide section 10.7, the postings reply (section 13.9 item 15)."""

from __future__ import annotations

from typing import Any

import pytest

from app.domain.jobs import clean_job_names, newest_known_postings, parse_job_postings_reply, validate_job_request
from app.domain.models import JobArgs, Posting
from app.runner.base import MAX_POSTINGS
from tests.unit.domain.factories import message, thread

ONE = [Posting(1, "Engineer", "https://example.com/1", "Acme")]
TWO = [*ONE, Posting(2, "Analyst", "https://example.com/2", "Beta")]


def args(**over: Any) -> JobArgs:
    base: dict[str, Any] = {"mode": "full"}
    base.update(over)
    return JobArgs(**base)


NAMES_3 = ("a", "b", "c")
NAMES_10 = tuple(f"job{i}" for i in range(10))
NAMES_11 = tuple(f"job{i}" for i in range(11))


@pytest.mark.parametrize(
    ("jobs", "threshold", "known", "allowed", "on_multiple", "message_part"),
    [
        # jobs given, 1 to 10: allowed whatever else
        (NAMES_3, None, None, True, None, None),
        (NAMES_3, 7, TWO, True, None, None),
        (NAMES_3, None, TWO, True, None, None),
        (("1",), None, ONE, True, None, None),
        (NAMES_10, None, None, True, None, None),
        # more than 10: refused
        (NAMES_11, None, None, False, None, "At most 10"),
        (NAMES_11, 5, ONE, False, None, "At most 10"),
        # no jobs, threshold: bulk
        (None, 8, None, True, None, None),
        (None, 1, TWO, True, None, None),
        (None, 10, ONE, True, None, None),
        ((), 5, TWO, True, None, None),
        # no jobs, no threshold
        (None, None, ONE, True, None, None),
        (None, None, TWO, False, None, "Choose jobs or set a minimum fit"),
        (None, None, [*TWO, Posting(3, "C", "https://example.com/3")], False, None, "Choose jobs"),
        (None, None, None, True, "stop_and_ask", None),
        ((), None, None, True, "stop_and_ask", None),
        (None, None, [], True, "stop_and_ask", None),
    ],
)
def test_the_table(jobs: Any, threshold: Any, known: Any, allowed: bool, on_multiple: Any, message_part: Any) -> None:
    decision = validate_job_request(args(jobs=jobs, threshold=threshold), known)
    assert decision.allowed is allowed
    assert decision.on_multiple == on_multiple
    assert decision.max_jobs == 10
    if message_part is None:
        assert decision.message is None
    else:
        assert message_part in (decision.message or "")


@pytest.mark.parametrize("threshold", [0, -1, 11, 100, 7.5, float("nan"), float("inf"), True, False, "7", [7]])
def test_threshold_must_be_a_whole_number_from_1_to_10(threshold: Any) -> None:
    for jobs in (None, NAMES_3):
        decision = validate_job_request(args(jobs=jobs, threshold=threshold), None)
        assert not decision.allowed and "from 1 to 10" in (decision.message or "")


@pytest.mark.parametrize("threshold", [1, 5, 10, 7.0])
def test_threshold_bounds_are_allowed(threshold: Any) -> None:
    assert validate_job_request(args(threshold=threshold), TWO).allowed


@pytest.mark.parametrize(
    ("jobs", "count_ok"),
    [
        (("a", "A", " a ", "a  "), True),  # repeats collapse to one job
        (tuple(f"j{i % 10}" for i in range(30)), True),  # 30 entries but 10 distinct
        (("", "  ", "\t"), True),  # blank entries are no jobs: falls to the no-jobs rules
        ((*NAMES_10, "  "), True),
        ((*NAMES_10, "JOB0"), True),
        ((*NAMES_10, "extra"), False),
    ],
)
def test_duplicates_and_blanks(jobs: tuple[str, ...], count_ok: bool) -> None:
    assert validate_job_request(args(jobs=jobs), ONE).allowed is count_ok


def test_only_blank_jobs_behave_like_no_jobs() -> None:
    assert not validate_job_request(args(jobs=("", " ")), TWO).allowed
    assert validate_job_request(args(jobs=("", " ")), None).on_multiple == "stop_and_ask"
    assert validate_job_request(args(jobs=("", " "), threshold=5), TWO).allowed


@pytest.mark.parametrize(
    ("jobs", "cleaned"),
    [
        (None, ()),
        (["  Acme   Engineer ", "3", "acme engineer"], ("Acme Engineer", "3")),
        ("1, 2,, 3 ,", ("1", "2", "3")),
        ([1, 2.0, "3"], ("1", "2", "3")),
        ([], ()),
    ],
)
def test_clean_job_names(jobs: Any, cleaned: tuple[str, ...]) -> None:
    assert clean_job_names(jobs) == cleaned


@pytest.mark.parametrize("jobs", [[True], [False], [1.5], [float("nan")], [None], [["x"]], [{"a": 1}], [b"x"]])
def test_clean_job_names_refuses_odd_entries(jobs: Any) -> None:
    with pytest.raises(ValueError, match="names or numbers"):
        clean_job_names(jobs)


@pytest.mark.parametrize("jobs", [[True], [1.5], [None], [[1]]])
def test_odd_job_entries_make_the_request_invalid(jobs: Any) -> None:
    decision = validate_job_request(args(jobs=jobs), None)
    assert not decision.allowed and decision.message


@pytest.mark.parametrize(
    ("mode", "step", "allowed"),
    [
        ("full", None, True),
        ("full", "ignored", True),
        ("step", "resume", True),
        ("step", None, False),
        ("step", "  ", False),
        ("bogus", None, False),
    ],
)
def test_mode_and_step(mode: Any, step: Any, allowed: bool) -> None:
    assert validate_job_request(JobArgs(mode=mode, step=step, threshold=5), None).allowed is allowed


# ---------------------------------------------------------------- postings reply

GOOD = "Job postings:\n1. Senior Engineer | Acme | https://example.com/jobs/1\n2. Data Analyst | Beta Corp | https://example.com/jobs/2"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            GOOD,
            [
                Posting(1, "Senior Engineer", "https://example.com/jobs/1", "Acme"),
                Posting(2, "Data Analyst", "https://example.com/jobs/2", "Beta Corp"),
            ],
        ),
        ("job postings:\n\n1. A | B | http://example.com/x\n", [Posting(1, "A", "http://example.com/x", "B")]),
        ("  Job postings:  \r\n1) A | B | https://example.com/x", [Posting(1, "A", "https://example.com/x", "B")]),
        ("\n\nJob postings:\n3. A | B | https://example.com/x", [Posting(3, "A", "https://example.com/x", "B")]),
        ("Job postings:\n1. A | - | https://example.com/x", [Posting(1, "A", "https://example.com/x", None)]),
        ("Job postings:\n1. A | https://example.com/x", [Posting(1, "A", "https://example.com/x", None)]),
        ("Job postings:\n1. A | B | C | https://example.com/x", [Posting(1, "A | B", "https://example.com/x", "C")]),
        # bad rows are skipped, rows after a non-row end the list
        (
            "Job postings:\nnote\n1. A | B | https://example.com/x\nBest,\nJoe\n2. C | D | https://example.com/y",
            [Posting(1, "A", "https://example.com/x", "B")],
        ),
        (
            "Job postings:\n1. A | B | ftp://example.com/x\n2. C | D | https://example.com/y",
            [Posting(2, "C", "https://example.com/y", "D")],
        ),
        ("Job postings:\n1. A | B | javascript:alert(1)", None),
        (
            "Job postings:\n1. A | B | https://example.com/x\n1. C | D | https://example.com/y",
            [Posting(1, "A", "https://example.com/x", "B")],
        ),
        # not a postings reply
        ("Hello\nJob postings:\n1. A | B | https://example.com/x", None),
        ("Job postings: 1. A | B | https://example.com/x", None),
        ("Job postings:", None),
        ("Job postings:\nnothing found", None),
        ("", None),
    ],
)
def test_parse_job_postings_reply(text: str, expected: list[Posting] | None) -> None:
    assert parse_job_postings_reply(text) == expected


SKILL_HEADER = "Job postings in this email:\n"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # angle-bracket link, bare link, "link in email"
        (
            SKILL_HEADER + "1. Acme: Senior Engineer - <https://example.com/jobs/1>",
            [Posting(1, "Senior Engineer", "https://example.com/jobs/1", "Acme")],
        ),
        (
            SKILL_HEADER + "1. Acme: Senior Engineer - https://example.com/jobs/1",
            [Posting(1, "Senior Engineer", "https://example.com/jobs/1", "Acme")],
        ),
        (SKILL_HEADER + "2. Beta Corp: Data Analyst - link in email", [Posting(2, "Data Analyst", "", "Beta Corp")]),
        (SKILL_HEADER + "2. Beta Corp: Data Analyst - Link In Email", [Posting(2, "Data Analyst", "", "Beta Corp")]),
        (SKILL_HEADER + "2. Beta Corp: Data Analyst - (link in email)", [Posting(2, "Data Analyst", "", "Beta Corp")]),
        # titles with " - " and ":" in them
        (
            SKILL_HEADER + "1. Acme: Engineer - Platform: Core - Remote - <https://example.com/a?x=1&y=2>",
            [Posting(1, "Engineer - Platform: Core - Remote", "https://example.com/a?x=1&y=2", "Acme")],
        ),
        (SKILL_HEADER + "1. Acme: Lead - Data - link in email", [Posting(1, "Lead - Data", "", "Acme")]),
        # several rows, a ")" after the number, blank lines, case and spacing of the header, CRLF
        (
            "\n  job postings IN this email :\r\n\r\n1) Acme: A - <https://example.com/1>\r\n2. Beta: B - link in email\r\n",
            [Posting(1, "A", "https://example.com/1", "Acme"), Posting(2, "B", "", "Beta")],
        ),
        # an unusable link drops that row only; a non-row line ends the list
        (
            SKILL_HEADER + "1. Acme: A - <javascript:alert(1)>\n2. Beta: B - <https://example.com/2>",
            [Posting(2, "B", "https://example.com/2", "Beta")],
        ),
        (SKILL_HEADER + "1. Acme: A - Remote", None),
        (
            SKILL_HEADER + "1. Acme: A - <https://example.com/1>\nNote\n2. Beta: B - <https://example.com/2>",
            [Posting(1, "A", "https://example.com/1", "Acme")],
        ),
        (
            SKILL_HEADER + "1. Acme: A - <https://example.com/1>\n1. Beta: B - <https://example.com/2>",
            [Posting(1, "A", "https://example.com/1", "Acme")],
        ),
        # the app's own rows still work under the skill's header
        (SKILL_HEADER + "1. A | B | https://example.com/x", [Posting(1, "A", "https://example.com/x", "B")]),
        # not a postings reply
        ("Hello\n" + SKILL_HEADER + "1. Acme: A - <https://example.com/1>", None),
        ("Job postings in this email: 1. Acme: A - <https://example.com/1>", None),
        ("Job postings in this email:", None),
        ("Job postings in this email:\nnone found", None),
    ],
)
def test_parse_job_postings_reply_skill_format(text: str, expected: list[Posting] | None) -> None:
    assert parse_job_postings_reply(text) == expected


def test_skill_format_counts_only_in_an_owner_message() -> None:
    text = SKILL_HEADER + "1. Acme: A - <https://example.com/1>"
    assert newest_known_postings(thread(message(id="a", plain=text, owner=False))) is None
    assert newest_known_postings(thread(message(id="a", plain=text, owner=True))) == [
        Posting(1, "A", "https://example.com/1", "Acme")
    ]


def test_parse_is_capped_at_max_postings() -> None:
    rows = "\n".join(f"{i}. T{i} | C | https://example.com/{i}" for i in range(1, MAX_POSTINGS + 30))
    result = parse_job_postings_reply("Job postings:\n" + rows)
    assert result is not None and len(result) == MAX_POSTINGS and result[-1].number == MAX_POSTINGS


def test_newest_known_postings_uses_the_newest_owner_reply() -> None:
    old = message(id="a", plain=GOOD.replace("Acme", "Old"), owner=True, minutes=1)
    new = message(id="b", plain="Job postings:\n1. Only | One | https://example.com/z", owner=True, minutes=2)
    result = newest_known_postings(thread(message(id="c", plain="hi"), old, new))
    assert result == [Posting(1, "Only", "https://example.com/z", "One")]


def test_postings_from_other_senders_are_ignored() -> None:
    forged = message(id="a", plain=GOOD, owner=False)
    assert newest_known_postings(thread(forged)) is None


def test_newest_known_postings_skips_unparsable_owner_messages() -> None:
    good = message(id="a", plain=GOOD, owner=True)
    later = message(id="b", plain="Job postings:\nnone today", owner=True, minutes=3)
    chatty = message(id="c", plain="thanks", owner=True, minutes=4)
    assert newest_known_postings(thread(good, later, chatty)) is not None
    assert newest_known_postings(thread(message(id="d", plain="hi"))) is None
    assert newest_known_postings(thread()) is None


def test_newest_known_postings_ignores_quoted_text_and_signature() -> None:
    body = GOOD + "\n\n-- \nJoe\n\nOn Mon, Jan 5, 2026 at 3:04 PM Ada <a@example.com> wrote:\n> hi"
    result = newest_known_postings(thread(message(plain=body, owner=True)))
    assert result is not None and len(result) == 2
