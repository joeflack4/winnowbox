"""``RealGmail`` details that the shared suite cannot show: wire shapes, retries, auth, quota, safety.

All answers come from respx with made-up data. No test contacts Google.
"""

from __future__ import annotations

import base64
import json
import re
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from google.auth.exceptions import RefreshError, TransportError

from app.gmail.base import (
    GmailAuthError,
    GmailError,
    GmailNotFound,
    GmailRateLimited,
    GmailUnavailable,
    HistoryExpired,
    LabelExists,
)
from app.gmail.errors import ChangedButUnread, SendOutcomeUnknown
from app.gmail.ratelimit import TokenBucket
from app.gmail.real import BASE_URL, RealGmail, _guard
from tests.gmail.conftest import far_future_token, never_sleep

URL = BASE_URL


@pytest.fixture
def api() -> Iterator[respx.MockRouter]:
    with respx.MockRouter(assert_all_called=False) as router:
        yield router


def gm(**kwargs: Any) -> RealGmail:
    defaults: dict[str, Any] = {
        "client_id": "id",
        "client_secret": "secret",
        "refresh_token": "refresh",
        "address": "demo.owner@example.com",
        "token_refresher": far_future_token,
        "sleep": never_sleep,
        "jitter": lambda: 0.0,
        "clock": lambda: 1_800_000_000.0,
    }
    return RealGmail(**{**defaults, **kwargs})


def b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def header(name: str, value: str) -> dict[str, str]:
    return {"name": name, "value": value}


def message(mid: str = "m1", labels: list[str] | None = None, *, headers: bool = True, **extra: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": mid,
        "threadId": "t1",
        "labelIds": labels or ["INBOX"],
        "internalDate": "1765000000000",
    }
    if headers:
        data["payload"] = {
            "headers": [
                header("From", "Ada Example <ada@example.com>"),
                header("To", 'Demo Owner <demo.owner@example.com>, "Doe, Jo" <jo@example.com>'),
                header("Subject", "=?UTF-8?B?Q2Fmw6k=?="),
                header("Message-ID", f"<{mid}@mail.example.com>"),
            ]
        }
    data.update(extra)
    return data


def thread(*messages: dict[str, Any], history: str = "55") -> dict[str, Any]:
    return {"id": "t1", "historyId": history, "messages": list(messages)}


def error(status: int, reason: str = "backendError", message_: str = "x") -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": status, "message": message_, "errors": [{"reason": reason}]}})


# ---------------------------------------------------------------- parsing


async def test_get_thread_metadata_request_and_parsing(api: respx.MockRouter) -> None:
    route = api.get(URL + "threads/t1").mock(return_value=httpx.Response(200, json=thread(message())))
    t = await gm().get_thread("t1", full=False)
    request = route.calls.last.request
    assert request.url.params["format"] == "metadata"
    wanted = set(request.url.params.get_list("metadataHeaders"))
    assert {"From", "To", "Cc", "Reply-To", "Subject", "Date", "Message-ID", "References", "List-Unsubscribe"} <= wanted
    assert request.headers["Authorization"] == "Bearer test-token"
    m = t.last_message
    assert m.subject == "Café"  # RFC 2047 decoded
    assert m.unsubscribe is False
    assert m.to == ("Demo Owner <demo.owner@example.com>", '"Doe, Jo" <jo@example.com>')
    assert m.date.isoformat() == "2025-12-06T05:46:40+00:00"  # internalDate, UTC
    assert t.history_id == "55" and m.plain is None


async def test_a_mailing_list_header_is_noticed_and_its_address_is_not_kept(api: respx.MockRouter) -> None:
    listed = message()
    listed["payload"]["headers"].append(header("List-Unsubscribe", "<https://example.com/u/1>"))
    api.get(URL + "threads/t1").mock(return_value=httpx.Response(200, json=thread(listed)))
    m = (await gm().get_thread("t1", full=False)).last_message
    assert m.unsubscribe is True and "example.com/u/1" not in repr(m)


async def test_get_thread_full_decodes_bodies_and_skips_attachments(api: respx.MockRouter) -> None:
    payload = {
        "headers": message()["payload"]["headers"],
        "mimeType": "multipart/mixed",
        "parts": [
            {
                "mimeType": "multipart/alternative",
                "parts": [
                    {
                        "mimeType": "text/plain",
                        "headers": [header("Content-Type", 'text/plain; charset="ISO-8859-1"')],
                        "body": {"data": base64.urlsafe_b64encode("café".encode("latin-1")).decode()},
                    },
                    {"mimeType": "text/html", "body": {"data": b64("<p>Hi</p>")}},
                ],
            },
            {
                "mimeType": "text/plain",
                "filename": "notes.txt",
                "body": {"attachmentId": "a1", "data": b64("secret attachment")},
            },
        ],
    }
    route = api.get(URL + "threads/t1").mock(
        return_value=httpx.Response(200, json=thread({**message(headers=False), "payload": payload}))
    )
    t = await gm().get_thread("t1", full=True)
    assert route.calls.last.request.url.params["format"] == "full"
    assert t.last_message.plain == "café" and t.last_message.html == "<p>Hi</p>"


async def test_thread_without_messages_is_not_found(api: respx.MockRouter) -> None:
    api.get(URL + "threads/t1").mock(return_value=httpx.Response(200, json={"id": "t1", "historyId": "1"}))
    with pytest.raises(GmailNotFound):
        await gm().get_thread("t1", full=False)


async def test_labels_are_typed_and_inbox_list_pages(api: respx.MockRouter) -> None:
    api.get(URL + "labels").mock(
        return_value=httpx.Response(
            200,
            json={
                "labels": [
                    {"id": "INBOX", "name": "INBOX", "type": "system"},
                    {"id": "Label_1", "name": "news", "type": "user"},
                ]
            },
        )
    )
    labels = await gm().list_labels()
    assert [(x.id, x.type) for x in labels] == [("INBOX", "system"), ("Label_1", "user")]
    pages = [
        httpx.Response(200, json={"threads": [{"id": "a"}, {"id": "b"}], "nextPageToken": "p2"}),
        httpx.Response(200, json={"threads": [{"id": "c"}]}),
    ]
    route = api.get(URL + "threads").mock(side_effect=pages)
    assert await gm().list_inbox_thread_ids(10) == ["a", "b", "c"]
    assert route.calls[0].request.url.params["labelIds"] == "INBOX"
    assert route.calls[1].request.url.params["pageToken"] == "p2"


async def test_label_conflict_maps_to_label_exists(api: respx.MockRouter) -> None:
    api.post(URL + "labels").mock(return_value=error(409, "conflict", "Label name exists or conflicts"))
    with pytest.raises(LabelExists):
        await gm().create_label("news")


# ---------------------------------------------------------------- modify


async def test_modify_is_one_call_with_both_lists_then_rereads_headers(api: respx.MockRouter) -> None:
    mod = api.post(URL + "threads/t1/modify").mock(
        return_value=httpx.Response(200, json=thread(message(headers=False, labels=["Label_2"])))
    )
    get = api.get(URL + "threads/t1").mock(return_value=httpx.Response(200, json=thread(message(labels=["Label_2"]))))
    t = await gm().modify_thread("t1", ["Label_2"], ["INBOX"])
    assert json.loads(mod.calls.last.request.content) == {"addLabelIds": ["Label_2"], "removeLabelIds": ["INBOX"]}
    assert mod.call_count == 1 and get.call_count == 1
    assert t.last_message.from_ and t.label_ids == {"Label_2"}


async def test_modify_uses_the_answer_when_it_has_enough_headers(api: respx.MockRouter) -> None:
    api.post(URL + "threads/t1/modify").mock(return_value=httpx.Response(200, json=thread(message(labels=["Label_2"]))))
    get = api.get(URL + "threads/t1").mock(return_value=httpx.Response(500))
    t = await gm().modify_thread("t1", ["Label_2"], [])
    assert get.call_count == 0 and t.label_ids == {"Label_2"}


async def test_modify_applied_but_reread_failed_is_not_reported_as_failed(api: respx.MockRouter) -> None:
    mod = api.post(URL + "threads/t1/modify").mock(
        return_value=httpx.Response(200, json=thread(message(headers=False)))
    )
    api.get(URL + "threads/t1").mock(return_value=error(503))
    with pytest.raises(ChangedButUnread) as caught:
        await gm().modify_thread("t1", ["Label_2"], [])
    assert caught.value.thread_id == "t1" and isinstance(caught.value.cause, GmailUnavailable)
    assert mod.call_count == 1  # the change was not repeated
    assert not isinstance(caught.value, GmailUnavailable)  # a handler for "Gmail failed" does not catch it


async def test_modify_applied_but_thread_gone_on_reread(api: respx.MockRouter) -> None:
    api.post(URL + "threads/t1/modify").mock(return_value=httpx.Response(200, json=thread(message(headers=False))))
    api.get(URL + "threads/t1").mock(return_value=error(404, "notFound"))
    with pytest.raises(ChangedButUnread) as caught:
        await gm().modify_thread("t1", [], ["INBOX"])
    assert isinstance(caught.value.cause, GmailNotFound)


async def test_modify_failure_itself_is_a_plain_error(api: respx.MockRouter) -> None:
    api.post(URL + "threads/t1/modify").mock(return_value=error(404, "notFound"))
    with pytest.raises(GmailNotFound):
        await gm().modify_thread("t1", [], ["INBOX"])
    api.post(URL + "threads/t1/modify").mock(return_value=error(400, "invalidArgument", "Invalid label: Label_9"))
    with pytest.raises(GmailNotFound):
        await gm().modify_thread("t1", ["Label_9"], [])


async def test_modify_with_nothing_to_change_only_reads(api: respx.MockRouter) -> None:
    mod = api.post(URL + "threads/t1/modify").mock(return_value=httpx.Response(200, json={}))
    api.get(URL + "threads/t1").mock(return_value=httpx.Response(200, json=thread(message())))
    await gm().modify_thread("t1", [], [])
    assert mod.call_count == 0


# ---------------------------------------------------------------- send


def sent_ok(thread_id: str = "t1") -> httpx.Response:
    return httpx.Response(200, json={"id": "sent1", "threadId": thread_id, "labelIds": ["SENT"]})


RAW = b"From: Demo Owner <demo.owner@example.com>\r\nTo: Ben <ben@example.com>\r\nSubject: Re: Hi\r\nMessage-ID: <mine@mail.example.com>\r\nReferences: <a@x>\r\n\r\nhello\r\n"


async def test_send_posts_base64url_raw_and_thread_id_then_reads_stored_headers(api: respx.MockRouter) -> None:
    send = api.post(URL + "messages/send").mock(return_value=sent_ok())
    api.get(URL + "messages/sent1").mock(return_value=httpx.Response(200, json=message("sent1", ["SENT"])))
    sent = await gm().send(RAW, "t1")
    body = json.loads(send.calls.last.request.content)
    assert body["threadId"] == "t1"
    assert base64.urlsafe_b64decode(body["raw"] + "==") == RAW and "+" not in body["raw"] and "/" not in body["raw"]
    assert sent.id == "sent1" and sent.rfc_message_id == "<sent1@mail.example.com>"  # Gmail's own Message-ID


async def test_send_without_thread_omits_thread_id_and_falls_back_to_sent_headers(api: respx.MockRouter) -> None:
    send = api.post(URL + "messages/send").mock(return_value=sent_ok("t9"))
    api.get(URL + "messages/sent1").mock(return_value=error(503))
    sent = await gm().send(RAW, None)
    assert "threadId" not in json.loads(send.calls.last.request.content)
    assert send.call_count == 1  # a failed look-up never repeats the send
    assert sent.thread_id == "t9" and sent.label_ids == ("SENT",)
    assert sent.references == "<a@x>" and sent.subject == "Re: Hi" and sent.rfc_message_id == "<mine@mail.example.com>"


@pytest.mark.parametrize(
    "failure", [error(500), error(503), error(502, "x"), httpx.ReadTimeout("slow"), httpx.RemoteProtocolError("cut")]
)
async def test_send_is_never_retried_after_a_timeout_or_5xx(api: respx.MockRouter, failure: Any) -> None:
    send = api.post(URL + "messages/send").mock(side_effect=[failure, sent_ok()])
    with pytest.raises(SendOutcomeUnknown) as caught:
        await gm().send(RAW, "t1")
    assert isinstance(caught.value, GmailUnavailable)
    assert send.call_count == 1


async def test_send_retries_when_the_request_never_left_or_was_rate_limited(api: respx.MockRouter) -> None:
    send = api.post(URL + "messages/send").mock(
        side_effect=[httpx.ConnectError("no route"), error(429, "rateLimitExceeded"), sent_ok()]
    )
    api.get(URL + "messages/sent1").mock(return_value=httpx.Response(200, json=message("sent1", ["SENT"])))
    assert (await gm().send(RAW, "t1")).id == "sent1"
    assert send.call_count == 3


async def test_send_client_error_is_a_plain_error(api: respx.MockRouter) -> None:
    api.post(URL + "messages/send").mock(return_value=error(400, "invalidArgument"))
    with pytest.raises(GmailError) as caught:
        await gm().send(RAW, "t1")
    assert not isinstance(caught.value, SendOutcomeUnknown)


# ---------------------------------------------------------------- retries


async def test_reads_retry_on_5xx_then_succeed(api: respx.MockRouter) -> None:
    sleeps: list[float] = []

    async def sleep(s: float) -> None:
        sleeps.append(s)

    route = api.get(URL + "threads/t1").mock(
        side_effect=[error(503), httpx.ConnectError("x"), httpx.Response(200, json=thread(message()))]
    )
    await gm(sleep=sleep).get_thread("t1", full=False)
    assert route.call_count == 3 and sleeps == [1.0, 2.0]


async def test_reads_give_up_after_three_tries(api: respx.MockRouter) -> None:
    route = api.get(URL + "threads/t1").mock(return_value=error(500))
    with pytest.raises(GmailUnavailable):
        await gm().get_thread("t1", full=False)
    assert route.call_count == 3
    route2 = api.get(URL + "profile").mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(GmailUnavailable):
        await gm().profile()
    assert route2.call_count == 3


@pytest.mark.parametrize(
    "response", [error(429, "rateLimitExceeded"), error(403, "userRateLimitExceeded"), error(403, "rateLimitExceeded")]
)
async def test_rate_limits_back_off_honour_retry_after_and_end_in_rate_limited(
    api: respx.MockRouter, response: httpx.Response
) -> None:
    sleeps: list[float] = []

    async def sleep(s: float) -> None:
        sleeps.append(s)

    limited = httpx.Response(response.status_code, headers={"Retry-After": "7"}, json=response.json())
    route = api.get(URL + "profile").mock(return_value=limited)
    with pytest.raises(GmailRateLimited) as caught:
        await gm(sleep=sleep).profile()
    assert route.call_count == 3 and sleeps == [7.0, 7.0] and caught.value.retry_after == 7.0


async def test_jitter_is_added_to_the_backoff(api: respx.MockRouter) -> None:
    sleeps: list[float] = []

    async def sleep(s: float) -> None:
        sleeps.append(s)

    api.get(URL + "profile").mock(
        side_effect=[
            error(429),
            error(429),
            httpx.Response(200, json={"emailAddress": "a@example.com", "historyId": "1"}),
        ]
    )
    await gm(sleep=sleep, jitter=lambda: 0.5).profile()
    assert sleeps == [1.5, 3.0]


async def test_other_errors_are_not_retried_and_are_mapped(api: respx.MockRouter) -> None:
    route = api.get(URL + "threads/t1").mock(return_value=error(404, "notFound"))
    with pytest.raises(GmailNotFound):
        await gm().get_thread("t1", full=False)
    assert route.call_count == 1
    api.get(URL + "profile").mock(return_value=error(403, "insufficientPermissions"))
    with pytest.raises(GmailAuthError):
        await gm().profile()
    api.get(URL + "labels").mock(return_value=error(400, "invalidArgument"))
    with pytest.raises(GmailError) as caught:
        await gm().list_labels()
    assert type(caught.value) is GmailError


async def test_error_messages_never_carry_gmail_text(api: respx.MockRouter) -> None:
    api.get(URL + "labels").mock(return_value=error(400, "invalidArgument", "Invalid label name: Secret Project"))
    with pytest.raises(GmailError) as caught:
        await gm().list_labels()
    assert "Secret" not in str(caught.value)


# ---------------------------------------------------------------- history


async def test_history_pages_collects_every_kind_of_change_and_reports_latest_id(api: respx.MockRouter) -> None:
    pages = [
        httpx.Response(
            200,
            json={
                "history": [
                    {"id": "5", "messagesAdded": [{"message": {"id": "m1", "threadId": "tA"}}]},
                    {"id": "6", "labelsAdded": [{"message": {"id": "m2", "threadId": "tB"}, "labelIds": ["INBOX"]}]},
                ],
                "nextPageToken": "n",
                "historyId": "20",
            },
        ),
        httpx.Response(
            200,
            json={
                "history": [
                    {"id": "7", "labelsRemoved": [{"message": {"id": "m3", "threadId": "tA"}, "labelIds": ["INBOX"]}]},
                    {"id": "8", "messagesDeleted": [{"message": {"id": "m4", "threadId": "tC"}}]},
                ],
                "historyId": "21",
            },
        ),
    ]
    route = api.get(URL + "history").mock(side_effect=pages)
    delta = await gm().history_since("4")
    assert (
        delta.changed_thread_ids == ("tA", "tB", "tC") and delta.deleted_thread_ids == () and delta.history_id == "21"
    )
    assert route.calls[0].request.url.params["startHistoryId"] == "4"
    assert route.calls[1].request.url.params["pageToken"] == "n"


async def test_history_with_no_changes_and_expired_history(api: respx.MockRouter) -> None:
    api.get(URL + "history").mock(return_value=httpx.Response(200, json={"historyId": "9"}))
    delta = await gm().history_since("9")
    assert delta.changed_thread_ids == () and delta.history_id == "9"
    api.get(URL + "history").mock(return_value=error(404, "notFound"))
    with pytest.raises(HistoryExpired):
        await gm().history_since("1")


# ---------------------------------------------------------------- auth


class CountingRefresher:
    def __init__(self, tokens: list[str] | None = None) -> None:
        self.calls = 0
        self.tokens = tokens or ["tok-1", "tok-2", "tok-3"]
        self.threads: list[int] = []

    def __call__(self) -> tuple[str, float]:
        self.threads.append(threading.get_ident())
        self.calls += 1
        return self.tokens[self.calls - 1], 4_000_000_000.0


async def test_token_is_fetched_once_and_reused_even_for_concurrent_calls(api: respx.MockRouter) -> None:
    import asyncio

    refresher = CountingRefresher()
    api.get(URL + "profile").mock(
        return_value=httpx.Response(200, json={"emailAddress": "a@example.com", "historyId": "1"})
    )
    client = gm(token_refresher=refresher)
    await asyncio.gather(*(client.profile() for _ in range(5)))
    assert refresher.calls == 1


async def test_expired_token_is_refreshed(api: respx.MockRouter) -> None:
    now = [1_800_000_000.0]
    expiring = iter([("tok-1", now[0] + 100), ("tok-2", now[0] + 5000)])
    api.get(URL + "profile").mock(
        return_value=httpx.Response(200, json={"emailAddress": "a@example.com", "historyId": "1"})
    )
    client = gm(token_refresher=lambda: next(expiring), clock=lambda: now[0])
    await client.profile()
    now[0] += 50  # inside the 60-second margin: refresh
    await client.profile()
    assert api.calls.last.request.headers["Authorization"] == "Bearer tok-2"


async def test_401_refreshes_once_and_retries_then_gives_up(api: respx.MockRouter) -> None:
    refresher = CountingRefresher()
    route = api.get(URL + "profile").mock(
        side_effect=[
            error(401, "authError"),
            httpx.Response(200, json={"emailAddress": "a@example.com", "historyId": "1"}),
        ]
    )
    await gm(token_refresher=refresher).profile()
    assert refresher.calls == 2 and route.calls.last.request.headers["Authorization"] == "Bearer tok-2"
    route.mock(return_value=error(401, "authError"))
    with pytest.raises(GmailAuthError):
        await gm(token_refresher=CountingRefresher()).profile()


async def test_invalid_grant_is_an_auth_error_and_nothing_is_called_or_faked(api: respx.MockRouter) -> None:
    def refuse() -> tuple[str, float]:
        raise RefreshError("invalid_grant: Token has been expired or revoked.", {"error": "invalid_grant"})  # type: ignore[no-untyped-call]

    route = api.route().mock(return_value=httpx.Response(200, json={}))
    client = gm(token_refresher=refuse)
    for call in (client.profile(), client.list_inbox_thread_ids(5), client.get_thread("t1", full=False)):
        with pytest.raises(GmailAuthError):
            await call
    assert route.call_count == 0  # no Gmail request, and no data of any kind came back


async def test_token_endpoint_trouble_is_unavailable_not_auth(api: respx.MockRouter) -> None:
    def down() -> tuple[str, float]:
        raise TransportError("connection reset")  # type: ignore[no-untyped-call]

    with pytest.raises(GmailUnavailable):
        await gm(token_refresher=down).profile()

    def transient() -> tuple[str, float]:
        err = RefreshError("server error", {})  # type: ignore[no-untyped-call]
        err._retryable = True
        raise err

    with pytest.raises(GmailError) as caught:
        await gm(token_refresher=transient).profile()
    assert isinstance(caught.value, GmailAuthError | GmailUnavailable)


async def test_default_refresh_runs_off_the_event_loop_thread(
    api: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import datetime, timedelta

    from google.oauth2.credentials import Credentials

    seen: list[int] = []

    def fake_refresh(self: Credentials, request: object) -> None:
        seen.append(threading.get_ident())
        self.token = "from-google-auth"
        self.expiry = datetime(2099, 1, 1) + timedelta(seconds=0)

    monkeypatch.setattr(Credentials, "refresh", fake_refresh)
    api.get(URL + "profile").mock(
        return_value=httpx.Response(200, json={"emailAddress": "a@example.com", "historyId": "1"})
    )
    client = RealGmail(client_id="id", client_secret="s", refresh_token="r", address="a@example.com", sleep=never_sleep)
    await client.profile()
    assert seen and seen[0] != threading.get_ident()
    assert api.calls.last.request.headers["Authorization"] == "Bearer from-google-auth"
    await client.aclose()


async def test_default_refresh_maps_invalid_grant(api: respx.MockRouter, monkeypatch: pytest.MonkeyPatch) -> None:
    from google.oauth2.credentials import Credentials

    def refuse(self: Credentials, request: object) -> None:
        raise RefreshError("invalid_grant: Bad Request", {"error": "invalid_grant"})  # type: ignore[no-untyped-call]

    monkeypatch.setattr(Credentials, "refresh", refuse)
    client = RealGmail(client_id="id", client_secret="s", refresh_token="r", address="a@example.com", sleep=never_sleep)
    with pytest.raises(GmailAuthError):
        await client.profile()
    await client.aclose()


# ---------------------------------------------------------------- quota


async def test_each_call_takes_its_documented_cost_from_the_bucket(api: respx.MockRouter) -> None:
    ticks = [0.0]
    bucket = TokenBucket(clock=lambda: ticks[0], sleep=never_sleep)
    api.get(URL + "threads/t1").mock(return_value=httpx.Response(200, json=thread(message())))
    api.post(URL + "threads/t1/modify").mock(return_value=httpx.Response(200, json=thread(message())))
    api.post(URL + "threads/t1/trash").mock(return_value=httpx.Response(200, json={}))
    api.get(URL + "history").mock(return_value=httpx.Response(200, json={"historyId": "1"}))
    client = gm(bucket=bucket)
    spent: list[float] = []

    async def cost(coro: Any) -> None:
        before = bucket.available
        await coro
        spent.append(before - bucket.available)

    await cost(client.get_thread("t1", full=False))
    await cost(client.get_thread("t1", full=True))
    await cost(client.modify_thread("t1", ["L"], []))
    await cost(client.trash_thread("t1"))
    await cost(client.history_since("1"))
    assert spent == [40, 120, 10, 20, 2]


async def test_a_retry_pays_again(api: respx.MockRouter) -> None:
    bucket = TokenBucket(clock=lambda: 0.0, sleep=never_sleep)
    api.get(URL + "threads/t1").mock(side_effect=[error(503), httpx.Response(200, json=thread(message()))])
    await gm(bucket=bucket).get_thread("t1", full=False)
    assert bucket.available == 4000 - 80


# ---------------------------------------------------------------- never delete permanently


@pytest.mark.parametrize(
    "path",
    ["threads/t1", "messages/m1", "messages/batchDelete", "threads/t1/delete", "trash"],
)
def test_guard_refuses_permanent_delete_paths(path: str) -> None:
    with pytest.raises(GmailError):
        _guard("DELETE", path)


def test_guard_allows_only_label_deletes() -> None:
    _guard("DELETE", "labels/Label_1")
    with pytest.raises(GmailError):
        _guard("POST", "messages/batchDelete")
    with pytest.raises(GmailError):
        _guard("POST", "trash/emptyTrash")


async def test_real_client_cannot_be_made_to_delete_mail(api: respx.MockRouter) -> None:
    route = api.route(method="DELETE").mock(return_value=httpx.Response(204))
    client = gm()
    with pytest.raises(GmailError):
        await client._request("DELETE", "threads/t1", cost=20)
    assert route.call_count == 0
    await client.delete_label("Label_1")
    assert route.call_count == 1 and route.calls.last.request.url.path.endswith("/labels/Label_1")


def test_no_permanent_delete_endpoint_exists_in_the_code() -> None:
    """Scans app/gmail for any way to reach threads.delete, messages.delete, batchDelete or emptyTrash."""
    source_dir = Path(__file__).resolve().parents[2] / "app" / "gmail"
    forbidden = [
        re.compile(r"batchDelete", re.I),
        re.compile(r"empty_?trash", re.I),
        re.compile(r"""["']DELETE["'][^\n]*(threads|messages)""", re.I),
        re.compile(r"""\.delete\(\s*f?["'][^"']*(threads|messages)""", re.I),
        re.compile(r"""f?["'](threads|messages)/[^"']*/delete["']""", re.I),
        re.compile(r"""\.(threads|messages)\(\)\.delete\(""", re.I),
    ]
    allowed_mentions = {"real.py"}  # _guard names the forbidden words in order to refuse them
    for path in sorted(source_dir.glob("*.py")):
        text = path.read_text()
        if path.name in allowed_mentions:
            text = text[: text.index("def _guard")] + text[text.index("def _retry_after") :]
        for pattern in forbidden:
            assert not pattern.search(text), f"{path.name} matches {pattern.pattern}"
    # and every DELETE the adapter issues is for labels
    real = (source_dir / "real.py").read_text()
    assert re.findall(r'"DELETE", f?"([a-z]+)/', real) == ["labels"]


async def test_snippet_is_entity_decoded_and_present_on_header_reads(api: respx.MockRouter) -> None:
    api.get(URL + "threads/t1").mock(
        return_value=httpx.Response(200, json=thread(message(snippet="Organized hierarchy: Tom &amp; Jerry&#39;s")))
    )
    last = (await gm().get_thread("t1", full=False)).last_message
    assert last.snippet == "Organized hierarchy: Tom & Jerry's"
    assert "Jerry" not in repr(last)
    api.get(URL + "threads/t2").mock(return_value=httpx.Response(200, json=thread(message())))
    assert (await gm().get_thread("t2", full=False)).last_message.snippet == ""
