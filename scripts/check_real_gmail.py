#!/usr/bin/env python3
"""Check the app's assumptions about Gmail against the real mailbox (docs/runbooks/real-gmail-checks.md).

  .venv/bin/python scripts/check_real_gmail.py --project YOUR_PROJECT --to YOUR_OTHER_ADDRESS --i-own-this-address

It uses the app's own Gmail client and message builders. What it may write is enforced on every request before it
leaves this computer (`Guard`): create one test label, send at most three test messages to `--to`, and add or remove
the test label on the test thread. Nothing is deleted or trashed. It prints counts and ids only: never a subject,
sender, body or token of your mail, and not the `--to` address.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import secrets
import sys
import time
from collections.abc import Awaitable, Callable
from email import message_from_bytes, policy
from email.utils import getaddresses
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # app
sys.path.insert(0, str(Path(__file__).resolve().parent))  # secret_store

import httpx  # noqa: E402
from secret_store import SecretError, read_current  # noqa: E402

from app.api.send import _find_sent  # noqa: E402
from app.core.config import Config  # noqa: E402
from app.domain.mime import _new_message, build_forward, build_reply, validate_recipients  # noqa: E402
from app.domain.models import header_from_thread  # noqa: E402
from app.gmail.base import GmailError, GmailLabel, GmailMessage, GmailNotFound, LabelExists  # noqa: E402
from app.gmail.errors import SendOutcomeUnknown  # noqa: E402
from app.gmail.ratelimit import TokenBucket  # noqa: E402
from app.gmail.real import BASE_URL, RealGmail  # noqa: E402
from app.gmail.sync import BATCH_SIZE, mailbox_address, organized_marker  # noqa: E402
from app.runner.results import _find_label  # noqa: E402

SECRET = "winnowbox-gmail"  # noqa: S105
LABEL_PREFIX = "?winnowbox-check-"
MAX_MESSAGES = 3
MAX_LABEL_POSTS = 2  # check 1 creates the label; check 2 tries the same name again
DEFAULT_LIMIT = int(Config.model_fields["inbox_max_threads"].default)
NAMES = {
    1: 'Gmail accepts a label name that starts with "?"',
    2: "A label name that already exists is handled",
    3: "A reply and a forward stay in the same conversation",
    4: "Gmail's answer to a label change is what the app expects",
    5: "The first full sync of the inbox finishes (read only)",
}

Sleep = Callable[[float], Awaitable[None]]


class Refused(RuntimeError):
    """The safety guard stopped something. The message holds no mail content or addresses."""


class CheckFailed(Exception):
    """A check did not get what the app expects. The message is safe to print."""


class Guard:
    """What this run may write. `check` sees every request before it is sent and refuses anything else."""

    def __init__(self, to: str, label_name: str) -> None:
        self.to = to
        self.label_name = label_name
        self.label_id: str | None = None  # set from Gmail's answer when this run creates the label
        self.thread_id: str | None = None  # the thread of the first message this run sends
        self.message_ids: set[str] = set()  # messages this run sent
        self._raws: set[str] = set()  # distinct messages let through (a retry of one is the same message)
        self._accepted: set[str] = set()  # messages Gmail answered 2xx to: never sent again
        self._label_posts = 0

    def check(self, method: str, path: str, body: Any) -> None:
        if method == "GET":
            return
        if method == "POST" and path == "labels":
            if not isinstance(body, dict) or body.get("name") != self.label_name:
                raise Refused("creating a label other than the test label")
            if self._label_posts >= MAX_LABEL_POSTS:
                raise Refused(f"asking to create a label more than {MAX_LABEL_POSTS} times")
            self._label_posts += 1
            return
        parts = path.split("/")
        if method == "POST" and len(parts) == 3 and parts[0] == "threads" and parts[2] == "modify":
            self._check_modify(parts[1], body)
            return
        if method == "POST" and path == "messages/send":
            self._check_send(body)
            return
        raise Refused(f"{method} {parts[0]}: not something this script does")

    def _check_modify(self, thread_id: str, body: Any) -> None:
        if self.thread_id is None or thread_id != self.thread_id:
            raise Refused("changing a thread this run did not create")
        changed = [*body.get("addLabelIds", []), *body.get("removeLabelIds", [])]
        if self.label_id is None or changed != [self.label_id]:
            raise Refused("changing a label other than the test label")

    def _check_send(self, body: Any) -> None:
        thread_id = body.get("threadId")
        if thread_id is not None and thread_id != self.thread_id:
            raise Refused("sending into a thread this run did not create")
        raw = str(body.get("raw", ""))
        message = message_from_bytes(base64.urlsafe_b64decode(raw), policy=policy.default)
        to = [str(value) for value in message.get_all("To", [])]
        recipients = [a.casefold() for _, a in getaddresses(to)]
        if len(to) != 1 or recipients != [self.to.casefold()] or message.get_all("Cc") or message.get_all("Bcc"):
            raise Refused("sending to anyone but the --to address")
        if raw in self._accepted:
            raise Refused("sending a message Gmail already accepted")
        if len(self._accepted) >= MAX_MESSAGES or (raw not in self._raws and len(self._raws) >= MAX_MESSAGES):
            raise Refused(f"sending more than {MAX_MESSAGES} messages")
        self._raws.add(raw)

    def accepted(self, body: Any) -> None:
        """Gmail took this send."""
        self._accepted.add(str(body.get("raw", "")))


class Stats:
    """What went over the wire: list pages, waits, rate-limit answers and Gmail's last answer to a modify."""

    def __init__(self) -> None:
        self.list_pages = 0
        self.rate_limited = 0
        self.pacing_seconds = 0.0
        self.retry_seconds = 0.0
        self.last_modify: dict[str, Any] | None = None


def build_client(
    secret: dict[str, Any], guard: Guard, stats: Stats, *, sleep: Sleep = asyncio.sleep, **extra: Any
) -> tuple[RealGmail, httpx.AsyncClient]:
    """The app's `RealGmail`, with the guard and the counters on its HTTP client."""

    async def on_request(request: httpx.Request) -> None:
        url = str(request.url.copy_with(query=None))
        if not url.startswith(BASE_URL):
            raise Refused("a request somewhere other than the Gmail API")
        path = url[len(BASE_URL) :]
        guard.check(request.method, path, json.loads(request.content) if request.content else None)
        if request.method == "GET" and path == "threads":
            stats.list_pages += 1

    async def on_response(response: httpx.Response) -> None:
        if response.request.url.path.endswith("/messages/send") and response.is_success:
            guard.accepted(json.loads(response.request.content))
        if response.status_code in (403, 429):
            await response.aread()
            if response.status_code == 429 or "ratelimit" in response.text.lower():
                stats.rate_limited += 1
        if response.request.url.path.endswith("/modify") and response.status_code < 300:
            await response.aread()
            stats.last_modify = response.json()

    async def pace(seconds: float) -> None:
        stats.pacing_seconds += seconds
        await sleep(seconds)

    async def back_off(seconds: float) -> None:
        stats.retry_seconds += seconds
        await sleep(seconds)

    http = httpx.AsyncClient(
        timeout=httpx.Timeout(30.0, connect=10.0),
        event_hooks={"request": [on_request], "response": [on_response]},
    )
    gmail = RealGmail(
        client_id=secret["client_id"],
        client_secret=secret["client_secret"],
        refresh_token=secret["refresh_token"],
        address=secret["address"],
        http=http,
        bucket=TokenBucket(clock=time.monotonic, sleep=pace),
        sleep=back_off,
        **extra,
    )
    return gmail, http


def connect(project: str, guard: Guard, stats: Stats) -> tuple[RealGmail, httpx.AsyncClient]:
    secret = read_current(project, SECRET)
    if not all(secret.get(k) for k in ("client_id", "client_secret", "refresh_token", "address")):
        raise SecretError(f"{SECRET} is not complete. Run scripts/gmail_connect.py first.")
    return build_client(secret, guard, stats)


def describe(exc: BaseException) -> str:
    """Safe words for an error: the app's Gmail errors carry statuses and reasons only; others, just the type."""
    if isinstance(exc, SendOutcomeUnknown):
        return f"SendOutcomeUnknown: {exc}. It was not retried; look in Sent mail"
    if isinstance(exc, CheckFailed):
        return str(exc)
    if isinstance(exc, Refused):
        return f"refused by the safety guard: {exc}"
    if isinstance(exc, GmailError):
        return f"{type(exc).__name__}: {exc}"
    return f"unexpected {type(exc).__name__} (details withheld: they could quote your mail)"


class Run:
    def __init__(self, gmail: RealGmail, guard: Guard, stats: Stats, limit: int, run_id: str) -> None:
        self.gmail = gmail
        self.guard = guard
        self.stats = stats
        self.limit = limit
        self.run_id = run_id
        self.label_tried = False
        self.label: GmailLabel | None = None
        self.second_label: GmailLabel | None = None  # only if Gmail accepted the same name twice
        self.send_tried = False
        self.first: GmailMessage | None = None
        self.other_threads: list[str] = []  # where Gmail put a reply or forward that left the test thread

    async def ensure_label(self) -> GmailLabel:
        if self.label is not None:
            return self.label
        if self.label_tried:
            raise CheckFailed("there is no test label (creating it failed above)")
        self.label_tried = True
        self.label = await self.gmail.create_label(self.guard.label_name)
        self.guard.label_id = self.label.id
        return self.label

    async def ensure_thread(self) -> GmailMessage:
        """The first test message, sent once."""
        if self.first is not None:
            return self.first
        if self.send_tried:
            raise CheckFailed("there is no test thread (sending the first message failed above)")
        self.send_tried = True
        owner = await mailbox_address(self.gmail)
        # The app never writes a new message itself, so this borrows the builder its replies and forwards use.
        raw = _new_message(
            from_address=owner,
            to=[self.guard.to],
            cc=[],
            subject=f"Winnowbox check {self.run_id}",
            text="This is a made-up test message from the Winnowbox Gmail check.",
        ).as_bytes()
        sent = await self.gmail.send(raw, None)
        self.guard.thread_id = sent.thread_id
        self.guard.message_ids.add(sent.id)
        self.first = sent
        return sent

    async def check_1(self) -> list[str]:
        label = await self.ensure_label()
        listed = next((x for x in await self.gmail.list_labels() if x.id == label.id), None)
        if label.name != self.guard.label_name or listed is None or listed.name != label.name:
            raise CheckFailed("Gmail stored a different name than the one asked for")
        if listed.type != "user" or label.id == label.name:
            raise CheckFailed("the new label is not a user label with its own id")
        return ["created and listed with the exact name"]

    async def check_2(self) -> list[str]:
        label = await self.ensure_label()
        try:
            self.second_label = await self.gmail.create_label(self.guard.label_name)
        except LabelExists:
            pass
        else:
            raise CheckFailed("Gmail accepted the same name twice (no LabelExists)")
        found = _find_label(await self.gmail.list_labels(), self.guard.label_name)
        if found is None or found.id != label.id:
            raise CheckFailed("LabelExists was raised, but the app could not find the existing label by name")
        return ["the second create raised LabelExists, and the app found the existing label"]

    async def check_3(self) -> list[str]:
        first = await self.ensure_thread()
        thread_id = first.thread_id
        owner = await mailbox_address(self.gmail)
        lines: list[str] = []
        ok = True
        for kind, build in (("reply", build_reply), ("forward", build_forward)):
            text = f"A made-up {kind} from the Winnowbox Gmail check {self.run_id}."
            try:
                thread = await self.gmail.get_thread(thread_id, full=True)
                original = next((m for m in thread.messages if m.id == first.id), None)
                if original is None:
                    raise CheckFailed("the first test message is not in the test thread")
                raw = build(thread, original, from_address=owner, to=[self.guard.to], cc=[], text=text)
                before = {m.id for m in thread.messages}
                sent = await self.gmail.send(raw, thread_id)
                self.guard.message_ids.add(sent.id)
                if sent.thread_id != thread_id:
                    self.other_threads.append(sent.thread_id)
                    raise CheckFailed(f"Gmail put it in another conversation ({sent.thread_id})")
                if await _find_sent(self.gmail, thread_id, before, text) != sent.id:
                    raise CheckFailed("same conversation, but the app's look-up of a sent message did not find it")
            except (GmailError, CheckFailed, Refused) as exc:
                ok = False
                lines.append(f"{kind}: {describe(exc)}")
            else:
                lines.append(f"{kind}: same conversation, and the app's look-up finds it")
        if not ok:
            raise CheckFailed("; ".join(lines))
        return lines

    async def check_4(self) -> list[str]:
        label = await self.ensure_label()
        thread_id = (await self.ensure_thread()).thread_id
        thread = await self.gmail.get_thread(thread_id, full=False)
        if not {m.id for m in thread.messages} <= self.guard.message_ids:
            raise Refused("the test thread holds a message this run did not send; not changing it")
        problems: list[str] = []
        self.stats.last_modify = None
        try:
            changed = await self.gmail.modify_thread(thread_id, [label.id], [])
            answer: dict[str, Any] = self.stats.last_modify or {}
            messages = answer.get("messages") or []
            if answer.get("id") != thread_id or not messages:
                problems.append("the answer to adding has no thread id or no messages")
            if any(label.id not in (m.get("labelIds") or []) for m in messages):
                problems.append("a message in the answer lacks the added label")
            if label.id not in changed.label_ids:  # what `safe_modify` checks
                problems.append("the app would say Gmail did not apply the change")
            header_from_thread(changed)
            headers = any((m.get("payload") or {}).get("headers") for m in messages)
        finally:
            removed = await self.gmail.modify_thread(thread_id, [], [label.id])
        if label.id in removed.label_ids:
            problems.append("the label is still there after removing it")
        if problems:
            raise CheckFailed("; ".join(problems))
        shape = "with headers" if headers else "with ids and labels only, so the app re-reads the headers"
        return [f"added and removed on the test thread; Gmail answers {shape}"]

    async def check_5(self) -> list[str]:
        """The Gmail calls of the app's first full sync, in its order and batch size. Nothing is stored."""
        start = time.monotonic()
        pages, limited = self.stats.list_pages, self.stats.rate_limited
        pacing, retry = self.stats.pacing_seconds, self.stats.retry_seconds
        owner = await mailbox_address(self.gmail)
        history_id = (await self.gmail.profile()).history_id
        await self.gmail.list_labels()
        ids = await self.gmail.list_inbox_thread_ids(self.limit)
        listed_pages = self.stats.list_pages - pages
        print(f"  listed {len(ids)} threads in {listed_pages} page(s); reading their headers", flush=True)

        async def read(thread_id: str) -> bool:
            try:
                thread = await self.gmail.get_thread(thread_id, full=False)
            except GmailNotFound:
                return False
            header_from_thread(thread, marker=organized_marker(thread), owner_address=owner)
            return True

        done = gone = 0
        for i in range(0, len(ids), BATCH_SIZE):
            results = await asyncio.gather(*(read(t) for t in ids[i : i + BATCH_SIZE]), return_exceptions=True)
            for result in results:
                if isinstance(result, BaseException):
                    raise CheckFailed(f"stopped after {done} of {len(ids)} threads: {describe(result)}")
                done += 1
                gone += not result
            if done % 100 == 0:
                print(f"  {done} of {len(ids)}", flush=True)
        delta = await self.gmail.history_since(history_id)
        capped = f" (the app's limit of {self.limit} was reached)" if len(ids) >= self.limit else ""
        return [
            f"{done} threads in {listed_pages} list page(s){capped}; {gone} gone before they were read",
            f"took {time.monotonic() - start:.0f}s; the app's own pacing waited {self.stats.pacing_seconds - pacing:.0f}s",
            f"Gmail rate-limit answers: {self.stats.rate_limited - limited}; "
            f"retry waits: {self.stats.retry_seconds - retry:.0f}s",
            f"catch-up from history worked ({len(delta.changed_thread_ids)} thread(s) changed meanwhile)",
        ]


async def run_checks(run: Run, selected: list[int]) -> int:
    """Run the checks, print the results and what was left behind. 0 if every one passed."""
    failed = 0
    for number in selected:
        try:
            lines = await getattr(run, f"check_{number}")()
        except Exception as exc:  # `describe` keeps mail content out; no traceback is ever printed
            failed += 1
            print(f"FAIL {number}. {NAMES[number]}: {describe(exc)}", flush=True)
        else:
            print(f"PASS {number}. {NAMES[number]}")
            for line in lines:
                print(f"  {line}", flush=True)
    print(f"\n{len(selected) - failed} passed, {failed} failed.")
    if run.label_tried:
        note = "" if run.label else " (creating it failed; it may not exist)"
        print(f"Left behind, label: {run.guard.label_name}{note}")
        if run.label and run.second_label:
            print(f"Left behind, two labels with that name, ids: {run.label.id}, {run.second_label.id}")
    if run.first:
        print(f"Left behind, test thread: {run.first.thread_id}")
        if run.other_threads:
            print(f"Left behind, other test threads: {', '.join(run.other_threads)}")
    elif run.send_tried:
        print(f'A test message may have been sent. Look for "Winnowbox check {run.run_id}" in Sent mail.')
    return 1 if failed else 0


def parse_only(value: str) -> list[int]:
    try:
        numbers = sorted({int(x) for x in value.split(",")})
    except ValueError:
        raise argparse.ArgumentTypeError("use numbers such as 1,2") from None
    if not set(numbers) <= set(NAMES):
        raise argparse.ArgumentTypeError("checks are numbered 1 to 5")
    return numbers


def print_plan(selected: list[int], label_name: str, limit: int) -> None:
    print("Dry run: nothing is read or called. It would:")
    print(f"  read the secret {SECRET} and check that Gmail's mailbox matches it")
    if {1, 2, 4} & set(selected):
        print(f"  create one label named {label_name}")
    if 3 in selected:
        print("  send 3 test messages to the --to address (a message, a reply and a forward)")
    elif 4 in selected:
        print("  send 1 test message to the --to address")
    if 4 in selected:
        print("  add the test label to the test thread, then remove it")
    if 5 in selected:
        print(f"  read the headers of up to {limit} inbox threads, storing nothing")
    for number in selected:
        print(f"  check {number}: {NAMES[number]}")


async def amain(
    args: argparse.Namespace, make: Callable[[str, Guard, Stats], tuple[RealGmail, httpx.AsyncClient]]
) -> int:
    run_id = secrets.token_hex(4)
    guard = Guard(args.to, LABEL_PREFIX + run_id)
    stats = Stats()
    gmail, http = make(args.project, guard, stats)
    try:
        try:
            same = (await gmail.profile()).address.casefold() == gmail.address.casefold()
        except Exception as exc:  # any odd first answer: safe words, no traceback
            print(f"FAIL could not reach the mailbox: {describe(exc)}")
            return 1
        if not same:
            print("Error: the signed-in mailbox is not the one saved in the secret. Nothing was done.", file=sys.stderr)
            return 1
        return await run_checks(Run(gmail, guard, stats, args.limit, run_id), args.only)
    finally:
        await http.aclose()


def main(
    argv: list[str] | None = None,
    *,
    make: Callable[[str, Guard, Stats], tuple[RealGmail, httpx.AsyncClient]] = connect,
) -> int:
    parser = argparse.ArgumentParser(description="Check the app's assumptions against the real Gmail mailbox.")
    parser.add_argument("--project", help="the Google Cloud project that holds the secrets")
    parser.add_argument("--to", required=True, help="one of your own addresses, for the test messages")
    parser.add_argument("--i-own-this-address", action="store_true", help="needed before anything is sent")
    parser.add_argument("--only", type=parse_only, default=sorted(NAMES), help="checks to run, such as 1,2")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help="inbox threads for check 5 (app's default)")
    parser.add_argument("--dry-run", action="store_true", help="print what would happen and do nothing")
    args = parser.parse_args(argv)
    if validate_recipients([args.to], []) or "<" in args.to:
        parser.error("--to must be one bare email address")
    if args.limit < 1:
        parser.error("--limit must be at least 1")
    if args.dry_run:
        print_plan(args.only, f"{LABEL_PREFIX}<8 random hex>", args.limit)
        return 0
    if not args.project:
        parser.error("--project is required")
    if {3, 4} & set(args.only) and not args.i_own_this_address:
        parser.error("checks 3 and 4 send mail: add --i-own-this-address if --to is yours")
    try:
        return asyncio.run(amain(args, make))
    except SecretError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(f"Error: stopped. Look for a label starting {LABEL_PREFIX} and test messages.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
