"""A made-up Gmail REST server for ``RealGmail`` tests, answering through ``respx``.

It speaks Gmail's JSON shapes (threads, labels, history, send) on top of a ``FakeGmail``, so
the shared contract suite can run the real HTTP adapter against the same mailbox the fake
holds. Notable shapes copied from Gmail: ``threads.modify`` answers with ids and labels only
(no headers), ``messages.send`` answers with ``id``, ``threadId`` and ``labelIds`` only,
``history.list`` carries ids only, and an old history ID is a 404. All data is made up.
"""

from __future__ import annotations

import base64
import html
import json
import re
from dataclasses import dataclass, field
from email.header import Header
from email.utils import format_datetime
from typing import Any

import httpx
import respx

from app.gmail.base import (
    GmailAuthError,
    GmailError,
    GmailMessage,
    GmailNotFound,
    GmailRateLimited,
    GmailUnavailable,
    HistoryExpired,
    LabelExists,
)
from app.gmail.fake import FakeGmail
from app.gmail.real import UNLABELLED_QUERY

PAGE = 10
"""Threads per page of ``threads.list`` (small, so paging is exercised)."""


@dataclass
class Seen:
    method: str
    path: str
    params: dict[str, list[str]]
    body: dict[str, Any] | None


@dataclass
class GmailServer:
    """Routes requests to ``backend``. ``seen`` records every request for assertions."""

    backend: FakeGmail
    seen: list[Seen] = field(default_factory=list)
    modify_returns_headers: bool = False

    def paths(self, method: str | None = None) -> list[str]:
        return [s.path for s in self.seen if method is None or s.method == method]

    # ---------------------------------------------------------------- JSON shapes

    @staticmethod
    def _encode(value: str) -> str:
        return value if value.isascii() else Header(value, "utf-8").encode()

    def message_json(self, m: GmailMessage, *, history_id: str, body: bool) -> dict[str, Any]:
        headers = [
            ("From", m.from_),
            ("Subject", m.subject),
            ("Date", format_datetime(m.date)),
            ("Message-ID", m.rfc_message_id),
        ]
        if m.to:
            headers.append(("To", ", ".join(m.to)))
        if m.cc:
            headers.append(("Cc", ", ".join(m.cc)))
        if m.reply_to:
            headers.append(("Reply-To", m.reply_to))
        if m.references:
            headers.append(("References", m.references))
        payload: dict[str, Any] = {
            "mimeType": "multipart/alternative",
            "headers": [{"name": n, "value": self._encode(v)} for n, v in headers],
        }
        if body:
            parts = []
            for mime, text in (("text/plain", m.plain), ("text/html", m.html)):
                if text is not None:
                    data = base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")
                    parts.append({"mimeType": mime, "filename": "", "body": {"size": len(text), "data": data}})
            payload["parts"] = parts
        return {
            "id": m.id,
            "threadId": m.thread_id,
            "labelIds": list(m.label_ids),
            "historyId": history_id,
            "snippet": html.escape(m.snippet, quote=True),
            "internalDate": str(int(m.date.timestamp() * 1000)),
            "payload": payload,
        }

    async def thread_json(self, thread_id: str, *, body: bool, headers: bool = True) -> dict[str, Any]:
        thread = await self.backend.get_thread(thread_id, full=True)
        messages = []
        for m in thread.messages:
            data = self.message_json(m, history_id=thread.history_id, body=body)
            if not headers:
                data.pop("payload")
            messages.append(data)
        return {"id": thread.id, "historyId": thread.history_id, "messages": messages}

    # ---------------------------------------------------------------- routing

    async def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.split("/gmail/v1/users/me/", 1)[1]
        params: dict[str, list[str]] = {}
        for key, value in request.url.params.multi_items():
            params.setdefault(key, []).append(value)
        body = json.loads(request.content) if request.content else None
        self.seen.append(Seen(request.method, path, params, body))
        try:
            return await self._route(request.method, path, params, body)
        except GmailError as exc:
            return self._error(exc, path)

    @staticmethod
    def _error(exc: GmailError, path: str) -> httpx.Response:
        def err(status: int, reason: str, message: str = "x") -> httpx.Response:
            return httpx.Response(
                status, json={"error": {"code": status, "message": message, "errors": [{"reason": reason}]}}
            )

        if isinstance(exc, LabelExists):
            return err(409, "conflict", "Label name exists or conflicts")
        if isinstance(exc, GmailNotFound):
            if (path.startswith("threads/") and path.endswith("/modify")) or path.startswith("labels"):
                return err(404, "notFound")
            return err(404, "notFound")
        if isinstance(exc, HistoryExpired):
            return err(404, "notFound")
        if isinstance(exc, GmailAuthError):
            return err(401, "authError")
        if isinstance(exc, GmailRateLimited):
            return err(429, "rateLimitExceeded")
        if isinstance(exc, GmailUnavailable):
            return err(503, "backendError")
        return err(400, "failedPrecondition")

    async def _route(
        self, method: str, path: str, params: dict[str, list[str]], body: dict[str, Any] | None
    ) -> httpx.Response:
        b = self.backend
        if path == "profile":
            p = await b.profile()
            return httpx.Response(200, json={"emailAddress": p.address, "historyId": p.history_id})
        if path == "labels" and method == "GET":
            return httpx.Response(
                200, json={"labels": [{"id": x.id, "name": x.name, "type": x.type} for x in await b.list_labels()]}
            )
        if path == "labels" and method == "POST":
            assert body is not None
            x = await b.create_label(body["name"])
            return httpx.Response(200, json={"id": x.id, "name": x.name, "type": "user"})
        if m := re.fullmatch(r"labels/([^/]+)", path):
            if method == "PATCH":
                assert body is not None
                x = await b.rename_label(m[1], body["name"])
                return httpx.Response(200, json={"id": x.id, "name": x.name, "type": x.type})
            if method == "DELETE":
                await b.delete_label(m[1])
                return httpx.Response(204)
        if path == "threads" and method == "GET":
            return await self._list(params)
        if m := re.fullmatch(r"threads/([^/]+)", path):
            full = params.get("format", ["full"])[0] == "full"
            return httpx.Response(200, json=await self.thread_json(m[1], body=full))
        if m := re.fullmatch(r"threads/([^/]+)/modify", path):
            assert body is not None
            thread = await b.modify_thread(m[1], body.get("addLabelIds", []), body.get("removeLabelIds", []))
            data = await self.thread_json(thread.id, body=False, headers=self.modify_returns_headers)
            return httpx.Response(200, json=data)
        if m := re.fullmatch(r"threads/([^/]+)/trash", path):
            await b.trash_thread(m[1])
            return httpx.Response(200, json=await self.thread_json(m[1], body=False))
        if path == "messages/send":
            assert body is not None
            raw = base64.urlsafe_b64decode(body["raw"] + "=" * (-len(body["raw"]) % 4))
            sent = await b.send(raw, body.get("threadId"))
            return httpx.Response(
                200, json={"id": sent.id, "threadId": sent.thread_id, "labelIds": list(sent.label_ids)}
            )
        if m := re.fullmatch(r"messages/([^/]+)", path):
            for messages in b._threads.values():
                for msg in messages:
                    if msg.id == m[1]:
                        full = params.get("format", ["metadata"])[0] == "full"
                        return httpx.Response(200, json=self.message_json(msg, history_id="0", body=full))
            raise GmailNotFound("message")
        if path == "history":
            return await self._history(params)
        raise AssertionError(f"unexpected request {method} {path}")  # also catches any DELETE of mail

    async def _list(self, params: dict[str, list[str]]) -> httpx.Response:
        wanted = int(params["maxResults"][0])
        start = int(params.get("pageToken", ["0"])[0])
        inbox = params.get("labelIds") == ["INBOX"]
        if "q" in params:
            assert params["q"] == [UNLABELLED_QUERY]
            everything = await self.backend.list_unlabelled_thread_ids("inbox" if inbox else "all_mail", 10_000)
        else:
            assert inbox
            everything = await self.backend.list_inbox_thread_ids(10_000)
        size = min(wanted, PAGE)
        page = everything[start : start + size]
        out: dict[str, Any] = {"threads": [{"id": t, "snippet": "", "historyId": "1"} for t in page]}
        if start + size < len(everything):
            out["nextPageToken"] = str(start + size)
        return httpx.Response(200, json=out)

    async def _history(self, params: dict[str, list[str]]) -> httpx.Response:
        delta = await self.backend.history_since(params["startHistoryId"][0])
        records = [
            {"id": delta.history_id, "labelsAdded": [{"message": {"id": "x", "threadId": t}, "labelIds": ["INBOX"]}]}
            for t in delta.changed_thread_ids
        ]
        records += [
            {"id": delta.history_id, "messagesDeleted": [{"message": {"id": "x", "threadId": t}}]}
            for t in delta.deleted_thread_ids
        ]
        out: dict[str, Any] = {"historyId": delta.history_id}
        if records:
            out["history"] = records
        return httpx.Response(200, json=out)


def install(server: GmailServer) -> respx.MockRouter:
    """A started respx router sending every Gmail API request to ``server``. Call ``.stop()`` after."""
    router = respx.MockRouter(assert_all_called=False)
    router.route(host="gmail.googleapis.com").mock(side_effect=server.handle)
    router.start()
    return router
