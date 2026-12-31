"""``RealGmail``: the Gmail REST API over httpx (guide sections 5.4 to 5.8).

- Auth: a refresh token exchanged by ``google-auth``. That call blocks, so it runs in a
  worker thread. ``invalid_grant`` becomes ``GmailAuthError``; nothing falls back to fake data.
- Quota: every call first takes its cost from a ``TokenBucket`` (4,000 units a minute).
- Retries: reads and label changes retry up to 3 tries on 429, rate-limit 403, 5xx and network
  errors, with exponential backoff and ``Retry-After``. ``messages.send`` is never retried
  after a read timeout or a 5xx, because Gmail may have sent the message: it raises
  ``SendOutcomeUnknown`` instead. (A 429 or a connection that never opened is safe to retry.)
- Permanent deletion is never called. ``_guard`` refuses any DELETE outside ``labels/``.

Nothing here logs or stores message text, subjects, addresses or tokens; error messages
carry HTTP statuses and Gmail's machine reasons only.
"""

from __future__ import annotations

import asyncio
import base64
import random
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from email.message import Message
from email.parser import HeaderParser
from html import unescape
from typing import Any
from urllib.parse import quote

import httpx

from app.gmail._parse import decode_value, message_from_raw, parse_date, split_addresses
from app.gmail.base import (
    SENT,
    GmailAttachment,
    GmailAuthError,
    GmailError,
    GmailLabel,
    GmailMessage,
    GmailNotFound,
    GmailRateLimited,
    GmailThread,
    GmailUnavailable,
    HistoryDelta,
    HistoryExpired,
    LabelExists,
    MailScope,
    Profile,
)
from app.gmail.errors import ChangedButUnread, SendOutcomeUnknown
from app.gmail.ratelimit import (
    COST_ATTACHMENTS_GET,
    COST_HISTORY_LIST,
    COST_LABELS_LIST,
    COST_LABELS_WRITE,
    COST_MESSAGES_GET_FULL,
    COST_MESSAGES_SEND,
    COST_PROFILE,
    COST_THREADS_GET_FULL,
    COST_THREADS_GET_METADATA,
    COST_THREADS_LIST,
    COST_THREADS_MODIFY,
    COST_THREADS_TRASH,
    MAX_TRIES,
    TokenBucket,
    backoff_delay,
)

BASE_URL = "https://gmail.googleapis.com/gmail/v1/users/me/"
TOKEN_URI = "https://oauth2.googleapis.com/token"  # noqa: S105  (a public endpoint, not a secret)
SCOPE = "https://www.googleapis.com/auth/gmail.modify"
_HEADERS = ["From", "To", "Cc", "Reply-To", "Subject", "Date", "Message-ID", "References", "List-Unsubscribe"]
UNLABELLED_QUERY = "has:nouserlabels -in:sent -in:chats -in:drafts -in:spam -in:trash"
_RATE_REASONS = {"rateLimitExceeded", "userRateLimitExceeded", "dailyLimitExceeded", "quotaExceeded"}
_TOKEN_MARGIN = 60.0  # refresh this many seconds before expiry
_AUTH_ERRORS = ("invalid_grant", "invalid_client", "unauthorized_client", "access_denied")

TokenRefresher = Callable[[], tuple[str, float]]
"""Blocking call returning ``(access_token, expiry as epoch seconds)``. Run in a thread."""


def _google_refresher(client_id: str, client_secret: str, refresh_token: str) -> TokenRefresher:
    """The default refresher: ``google-auth`` exchanging the refresh token (blocking, uses ``requests``)."""

    def refresh() -> tuple[str, float]:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials

        creds = Credentials(  # type: ignore[no-untyped-call]
            token=None,
            refresh_token=refresh_token,
            token_uri=TOKEN_URI,
            client_id=client_id,
            client_secret=client_secret,
            scopes=[SCOPE],
        )
        creds.refresh(Request())  # type: ignore[no-untyped-call]
        expiry = creds.expiry
        expires_at = expiry.replace(tzinfo=UTC).timestamp() if expiry else time.time() + 1800
        return str(creds.token), expires_at

    return refresh


def _guard(method: str, path: str) -> None:
    """Refuse anything that could delete mail permanently. Only ``labels/`` may use DELETE."""
    lowered = path.lower()
    if method.upper() == "DELETE" and not lowered.startswith("labels/"):
        raise GmailError("refusing a DELETE outside labels")
    if "batchdelete" in lowered or "emptytrash" in lowered:
        raise GmailError("refusing a permanent delete")
    if method.upper() == "DELETE" and ("threads" in lowered or "messages" in lowered):
        raise GmailError("refusing a permanent delete")


def _retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("Retry-After")
    try:
        return max(0.0, float(value)) if value else None
    except ValueError:
        return None


def _error_info(response: httpx.Response) -> tuple[str, str]:
    """``(reason, message)`` from a Google error body. The message is only matched, never logged."""
    try:
        error = response.json()["error"]
    except (ValueError, KeyError, TypeError):
        return "", ""
    if not isinstance(error, dict):
        return "", ""
    items = error.get("errors")
    reason = items[0].get("reason", "") if isinstance(items, list) and items and isinstance(items[0], dict) else ""
    return str(reason or error.get("status", "")), str(error.get("message", ""))


class RealGmail:
    """``GmailClient`` for one mailbox. See the module docstring for the retry and delete rules."""

    def __init__(
        self,
        *,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        address: str,
        http: httpx.AsyncClient | None = None,
        base_url: str = BASE_URL,
        token_refresher: TokenRefresher | None = None,
        bucket: TokenBucket | None = None,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        jitter: Callable[[], float] = random.random,
    ) -> None:
        self.address = address
        self._owns_http = http is None
        self._http = http or httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0))
        self._refresher = token_refresher or _google_refresher(client_id, client_secret, refresh_token)
        self._base_url = base_url
        self._bucket = bucket or TokenBucket(clock=time.monotonic)
        self._clock = clock
        self._sleep = sleep
        self._jitter = jitter
        self._token: str | None = None
        self._expires_at = 0.0
        self._token_lock = asyncio.Lock()

    async def aclose(self) -> None:
        """Close the HTTP client when this object created it."""
        if self._owns_http:
            await self._http.aclose()

    # ------------------------------------------------------------ auth

    async def _access_token(self, *, force: bool = False) -> str:
        async with self._token_lock:
            if force or self._token is None or self._clock() >= self._expires_at - _TOKEN_MARGIN:
                try:
                    # google-auth's refresh is blocking: keep it off the event loop.
                    self._token, self._expires_at = await asyncio.to_thread(self._refresher)
                except GmailError:
                    raise
                except Exception as exc:
                    raise self._map_refresh_error(exc) from None
            return self._token

    @staticmethod
    def _map_refresh_error(exc: Exception) -> GmailError:
        from google.auth.exceptions import RefreshError, TransportError

        if isinstance(exc, TransportError):
            return GmailUnavailable("token endpoint unreachable")
        if isinstance(exc, RefreshError):
            text = str(exc)
            if any(code in text for code in _AUTH_ERRORS):
                return GmailAuthError("Gmail refused the refresh token (invalid_grant)")
            if getattr(exc, "retryable", False):
                return GmailUnavailable("token refresh failed, try again")
            return GmailAuthError("Gmail refused the credentials")
        return GmailUnavailable("token refresh failed")

    # ------------------------------------------------------------ requests

    async def _request(
        self,
        method: str,
        path: str,
        *,
        cost: int,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
        is_send: bool = False,
        not_found: type[GmailError] = GmailNotFound,
    ) -> Any:
        """One quota-counted call with auth, retries and error mapping. Returns decoded JSON or ``None``."""
        _guard(method, path)
        attempt = 0
        refreshed = False
        while True:
            attempt += 1
            await self._bucket.acquire(cost)
            token = await self._access_token()
            retry_after: float | None = None
            try:
                response = await self._http.request(
                    method,
                    self._base_url + path,
                    params=params,
                    json=json,
                    headers={"Authorization": f"Bearer {token}"},
                )
            except (httpx.ConnectError, httpx.ConnectTimeout):
                last: GmailError = GmailUnavailable("could not connect to Gmail")  # never sent: safe to retry
            except httpx.HTTPError as exc:
                if is_send:
                    raise SendOutcomeUnknown("the send may or may not have gone through") from exc
                last = GmailUnavailable("network error talking to Gmail")
            else:
                status = response.status_code
                if status < 300:
                    return response.json() if response.content else None
                reason, message = _error_info(response)
                if status == 401 and not refreshed:
                    refreshed = True
                    await self._access_token(force=True)
                    continue
                if status == 429 or (status == 403 and reason in _RATE_REASONS):
                    retry_after = _retry_after(response)
                    last = GmailRateLimited(f"Gmail rate limit ({status})", retry_after=retry_after)
                elif status >= 500:
                    if is_send:
                        raise SendOutcomeUnknown(f"Gmail answered {status} to a send; it may have been sent")
                    last = GmailUnavailable(f"Gmail error {status}")
                else:
                    raise self._map_status(status, reason, message, not_found)
            if attempt >= MAX_TRIES:
                raise last
            await self._sleep(backoff_delay(attempt, retry_after=retry_after, jitter=self._jitter()))

    @staticmethod
    def _map_status(status: int, reason: str, message: str, not_found: type[GmailError]) -> GmailError:
        if status == 401:
            return GmailAuthError("Gmail refused the access token")
        if status == 403 and reason in ("insufficientPermissions", "authError"):
            return GmailAuthError("the token lacks Gmail permission")
        if status == 404:
            return not_found("not found")
        if status == 409:
            return LabelExists("label name taken")
        if status == 400 and "invalid label" in message.lower():
            return GmailNotFound("label not found")
        return GmailError(f"Gmail rejected the request ({status}{', ' + reason if reason else ''})")

    # ------------------------------------------------------------ parsing

    def _message_from_json(self, data: dict[str, Any]) -> GmailMessage:
        payload = data.get("payload") or {}
        headers: dict[str, str] = {}
        for h in payload.get("headers") or []:
            headers.setdefault(str(h.get("name", "")).lower(), str(h.get("value", "")))
        internal = data.get("internalDate")
        if internal is not None:
            date = datetime.fromtimestamp(int(internal) / 1000, UTC)
        else:
            date = parse_date(headers.get("date")) or datetime.fromtimestamp(self._clock(), UTC)
        plain, html = _bodies(payload)
        return GmailMessage(
            id=str(data["id"]),
            thread_id=str(data.get("threadId", "")),
            label_ids=tuple(data.get("labelIds") or ()),
            from_=decode_value(headers.get("from", "")),
            to=split_addresses(headers.get("to")),
            cc=split_addresses(headers.get("cc")),
            reply_to=decode_value(headers["reply-to"]) if headers.get("reply-to") else None,
            subject=decode_value(headers.get("subject", "")),
            date=date,
            rfc_message_id=headers.get("message-id", "").strip(),
            references=" ".join(headers.get("references", "").split()),
            plain=plain,
            html=html,
            snippet=unescape(str(data.get("snippet") or "")),
            unsubscribe=bool(headers.get("list-unsubscribe", "").strip()),
            attachments=_attachments(payload),
            authentication_results=headers.get("authentication-results", ""),
            from_raw=headers.get("from", ""),
        )

    def _thread_from_json(self, data: dict[str, Any]) -> GmailThread:
        messages = tuple(self._message_from_json(m) for m in data.get("messages") or [])
        if not messages:
            raise GmailNotFound("thread has no messages")
        history = data.get("historyId") or "0"
        return GmailThread(id=str(data["id"]), history_id=str(history), messages=messages)

    # ------------------------------------------------------------ GmailClient

    async def profile(self) -> Profile:
        data = await self._request("GET", "profile", cost=COST_PROFILE)
        return Profile(address=str(data["emailAddress"]), history_id=str(data["historyId"]))

    async def list_labels(self) -> list[GmailLabel]:
        data = await self._request("GET", "labels", cost=COST_LABELS_LIST)
        return [
            GmailLabel(str(x["id"]), str(x["name"]), "user" if x.get("type") == "user" else "system")
            for x in (data or {}).get("labels", [])
        ]

    async def create_label(self, name: str) -> GmailLabel:
        body = {"name": name, "labelListVisibility": "labelShow", "messageListVisibility": "show"}
        data = await self._request("POST", "labels", cost=COST_LABELS_WRITE, json=body)
        return GmailLabel(str(data["id"]), str(data["name"]), "user")

    async def rename_label(self, label_id: str, name: str) -> GmailLabel:
        data = await self._request("PATCH", f"labels/{label_id}", cost=COST_LABELS_WRITE, json={"name": name})
        return GmailLabel(str(data["id"]), str(data["name"]), "user" if data.get("type") == "user" else "system")

    async def delete_label(self, label_id: str) -> None:
        await self._request("DELETE", f"labels/{label_id}", cost=COST_LABELS_WRITE)

    async def list_inbox_thread_ids(self, limit: int) -> list[str]:
        return await self._list_threads({"labelIds": "INBOX"}, limit)

    async def list_unlabelled_thread_ids(self, scope: MailScope, limit: int) -> list[str]:
        """``threads.list`` with a fixed search. Up to 500 IDs per page, so 3,000 emails are 6 requests."""
        where: dict[str, Any] = {"labelIds": "INBOX"} if scope == "inbox" else {}
        return await self._list_threads({**where, "q": UNLABELLED_QUERY}, limit)

    async def _list_threads(self, where: dict[str, Any], limit: int) -> list[str]:
        ids: list[str] = []
        token: str | None = None
        while len(ids) < limit:
            params: dict[str, Any] = {**where, "maxResults": min(500, limit - len(ids))}
            if token:
                params["pageToken"] = token
            data = await self._request("GET", "threads", cost=COST_THREADS_LIST, params=params) or {}
            ids.extend(str(t["id"]) for t in data.get("threads", []))
            token = data.get("nextPageToken")
            if not token:
                break
        return ids[:limit]

    async def get_thread(self, thread_id: str, *, full: bool) -> GmailThread:
        params: dict[str, Any] = {"format": "full"} if full else {"format": "metadata", "metadataHeaders": _HEADERS}
        cost = COST_THREADS_GET_FULL if full else COST_THREADS_GET_METADATA
        data = await self._request("GET", f"threads/{thread_id}", cost=cost, params=params)
        return self._thread_from_json(data)

    async def inline_image(self, message_id: str, content_id: str) -> tuple[str, bytes]:
        """Finds the image part by its ``Content-ID``; a large one is read with ``messages.attachments.get``."""
        path = f"messages/{quote(message_id, safe='')}"
        data = await self._request("GET", path, cost=COST_MESSAGES_GET_FULL, params={"format": "full"})
        part = _image_part(data.get("payload") or {}, content_id)
        if part is None:
            raise GmailNotFound("no such image")
        body = part.get("body") or {}
        if int(body.get("size") or 0) > MAX_INLINE_BYTES:
            raise GmailNotFound("image too large")
        encoded = body.get("data")
        if not encoded and body.get("attachmentId"):
            attached = f"{path}/attachments/{quote(str(body['attachmentId']), safe='')}"
            encoded = ((await self._request("GET", attached, cost=COST_ATTACHMENTS_GET)) or {}).get("data")
        if not encoded:
            raise GmailNotFound("image has no content")
        return str(part.get("mimeType", "")).lower(), base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))

    async def get_message(self, message_id: str) -> GmailMessage:
        """``messages.get`` with ``format=full``: one message and its bodies (20 units)."""
        data = await self._request(
            "GET", f"messages/{message_id}", cost=COST_MESSAGES_GET_FULL, params={"format": "full"}
        )
        return self._message_from_json(data)

    async def modify_thread(self, thread_id: str, add: list[str], remove: list[str]) -> GmailThread:
        """One ``threads.modify`` call. Returns the thread as Gmail reports it afterwards.

        Raises ``ChangedButUnread`` when the change went through but the re-read needed for
        header data failed: the change is applied and must not be shown as failed.
        """
        if not add and not remove:
            return await self.get_thread(thread_id, full=False)
        body = {"addLabelIds": list(add), "removeLabelIds": list(remove)}
        data = await self._request("POST", f"threads/{thread_id}/modify", cost=COST_THREADS_MODIFY, json=body)
        if _has_headers(data):
            return self._thread_from_json(data)
        try:  # threads.modify answers with ids and labels only; read the headers
            return await self.get_thread(thread_id, full=False)
        except GmailError as exc:
            raise ChangedButUnread(thread_id, exc) from exc

    async def trash_thread(self, thread_id: str) -> None:
        await self._request("POST", f"threads/{thread_id}/trash", cost=COST_THREADS_TRASH)

    async def send(self, raw_message: bytes, thread_id: str | None) -> GmailMessage:
        """``messages.send``, once. Never retried after a timeout or 5xx: raises ``SendOutcomeUnknown``."""
        body: dict[str, Any] = {"raw": base64.urlsafe_b64encode(raw_message).decode("ascii")}
        if thread_id:
            body["threadId"] = thread_id
        data = await self._request("POST", "messages/send", cost=COST_MESSAGES_SEND, json=body, is_send=True)
        message_id, sent_thread = str(data["id"]), str(data.get("threadId") or thread_id or "")
        try:  # Gmail may rewrite headers such as Message-ID: read the stored ones (best effort)
            got = await self._request(
                "GET",
                f"messages/{message_id}",
                cost=20,
                params={"format": "metadata", "metadataHeaders": _HEADERS},
            )
            if _has_headers({"messages": [got]}):
                return self._message_from_json(got)
        except GmailError:
            pass  # the message was sent; fall back to the headers we sent
        return message_from_raw(
            raw_message,
            message_id=message_id,
            thread_id=sent_thread,
            label_ids=tuple(data.get("labelIds") or (SENT,)),
            fallback_date=datetime.fromtimestamp(self._clock(), UTC),
            fallback_from=self.address,
        )

    async def history_since(self, history_id: str) -> HistoryDelta:
        """Threads that changed since ``history_id``. Threads with permanently deleted messages are
        reported as changed, not deleted: the caller re-reads them and a missing thread is dropped."""
        changed: dict[str, None] = {}
        token: str | None = None
        latest = history_id
        while True:
            params: dict[str, Any] = {"startHistoryId": history_id, "maxResults": 500}
            if token:
                params["pageToken"] = token
            data = (
                await self._request("GET", "history", cost=COST_HISTORY_LIST, params=params, not_found=HistoryExpired)
                or {}
            )
            for record in data.get("history", []):
                for key in ("messagesAdded", "messagesDeleted", "labelsAdded", "labelsRemoved"):
                    for entry in record.get(key, []):
                        thread_id = (entry.get("message") or {}).get("threadId")
                        if thread_id:
                            changed[str(thread_id)] = None
            latest = str(data.get("historyId", latest))
            token = data.get("nextPageToken")
            if not token:
                return HistoryDelta(latest, tuple(changed), ())


def _has_headers(data: dict[str, Any] | None) -> bool:
    """True when every message in a thread answer carries From and Message-ID (enough to build a header)."""
    messages = (data or {}).get("messages") or []
    if not messages:
        return False
    for m in messages:
        names = {str(h.get("name", "")).lower() for h in (m.get("payload") or {}).get("headers") or []}
        if not {"from", "message-id"} <= names:
            return False
    return True


#: The largest picture inside an email that is shown.
MAX_INLINE_BYTES = 5 * 1024 * 1024


def _image_part(part: dict[str, Any], content_id: str) -> dict[str, Any] | None:
    for h in part.get("headers") or []:
        named = str(h.get("name", "")).lower() == "content-id" and str(h.get("value", "")).strip("<> \t") == content_id
        if named and str(part.get("mimeType", "")).lower().startswith("image/"):
            return part
    for child in part.get("parts") or []:
        found = _image_part(child, content_id)
        if found is not None:
            return found
    return None


def _decode_part(part: dict[str, Any]) -> str | None:
    data = (part.get("body") or {}).get("data")
    if not data:
        return None
    raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    charset = "utf-8"
    for h in part.get("headers") or []:
        if str(h.get("name", "")).lower() == "content-type":
            probe: Message = HeaderParser().parsestr(f"Content-Type: {h.get('value', '')}\n\n")
            charset = probe.get_content_charset() or charset
    try:
        return raw.decode(charset, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def _bodies(payload: dict[str, Any]) -> tuple[str | None, str | None]:
    """Decoded text/plain and text/html bodies of a message payload. Attachments are skipped."""
    plain: list[str] = []
    html: list[str] = []

    def walk(part: dict[str, Any]) -> None:
        for child in part.get("parts") or []:
            walk(child)
        if part.get("filename"):
            return
        mime = str(part.get("mimeType", "")).lower()
        if mime in ("text/plain", "text/html"):
            text = _decode_part(part)
            if text is not None:
                (plain if mime == "text/plain" else html).append(text)

    walk(payload)
    return ("\n".join(plain) if plain else None, "\n".join(html) if html else None)


def _attachments(payload: dict[str, Any]) -> tuple[GmailAttachment, ...]:
    """Name, type and size of each attached file. The files themselves are never read."""
    found: list[GmailAttachment] = []

    def walk(part: dict[str, Any]) -> None:
        name = decode_value(str(part.get("filename") or ""))
        if name:
            size = (part.get("body") or {}).get("size")
            found.append(
                GmailAttachment(name, str(part.get("mimeType", "")).lower(), size if isinstance(size, int) else 0)
            )
        for child in part.get("parts") or []:
            walk(child)

    walk(payload)
    return tuple(found)
