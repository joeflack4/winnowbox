"""A stand-in for Google for the end-to-end tests: the consent pages, the token and revoke endpoints, an "apps with
access" page, and the Gmail REST API for two made-up accounts. It listens on localhost only and all data is made up.

The Gmail answers come from ``tests/gmail/gmail_server.py`` (the same stand-in the ``RealGmail`` tests use), with one
``FakeGmail`` per account. Started by ``serve.py``.
"""

from __future__ import annotations

import base64
import hashlib
import html
import secrets
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlencode

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from app.gmail.fake import FakeGmail
from app.gmail.fixtures import INLINE_IMAGES
from tests.gmail.gmail_server import GmailServer

SCOPE = "https://www.googleapis.com/auth/gmail.modify"

# Each account's own mail: (thread id, subject, text). Nothing here is in the sample mailbox.
ACCOUNTS: dict[str, list[tuple[str, str, str]]] = {
    "robin.tester@example.com": [
        ("robin1", "Robin: kayak club meets on Saturday", "Bring your own paddle. See you at the slipway."),
        ("robin2", "Robin: your library book is due", "Please return it by Friday."),
    ],
    "sam.tester@example.com": [("sam1", "Sam: pottery class moved to Tuesday", "Same room, one hour later.")],
}


def _mailbox(address: str) -> GmailServer:
    box = FakeGmail(owner_address=address, clock=lambda: datetime.now(UTC))
    for thread_id in list(box._threads):
        box.drop_thread(thread_id)
    for thread_id, subject, text in ACCOUNTS[address]:
        box.add_message(thread_id, from_owner=False, subject=subject, text=text)
    return GmailServer(box)


def _page(title: str, body: str) -> HTMLResponse:
    return HTMLResponse(
        '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
        f'<title>{title} (test stand-in)</title><link rel="icon" href="data:,"></head><body>'
        f"<p><strong>Stand-in for Google (test)</strong>. Made-up accounts only.</p><main><h1>{title}</h1>{body}</main></body></html>"
    )


def _hidden(values: dict[str, str]) -> str:
    return "".join(f'<input type="hidden" name="{html.escape(k)}" value="{html.escape(v)}">' for k, v in values.items())


def _refused(reason: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"error": reason}, status_code=status)


async def _form(request: Request) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs((await request.body()).decode(), keep_blank_values=True).items()}


def create_fake_google(*, client_id: str, client_secret: str, redirect_uri: str) -> FastAPI:
    app = FastAPI()
    mail: dict[str, GmailServer] = {}
    asked: dict[str, dict[str, str]] = {}  # consent in progress
    codes: dict[str, dict[str, str]] = {}  # one-time authorization codes
    refresh_tokens: dict[str, str] = {}  # token -> account
    access_tokens: dict[str, str] = {}

    def reset() -> None:
        for store in (asked, codes, refresh_tokens, access_tokens):
            store.clear()
        mail.clear()
        mail.update({address: _mailbox(address) for address in ACCOUNTS})

    def revoke(account: str) -> None:
        for tokens in (refresh_tokens, access_tokens):
            for token in [t for t, owner in tokens.items() if owner == account]:
                del tokens[token]

    reset()

    pictures: list[dict[str, str]] = []

    @app.get("/banner.png")
    @app.get("/p.gif")
    async def picture(request: Request) -> Response:
        """The pictures demo emails load from elsewhere, and a record of who asked, with what."""
        pictures.append({"path": request.url.path, **dict(request.headers)})
        return Response(INLINE_IMAGES["logo@example.com"][1], media_type="image/png")

    @app.get("/test/pictures")
    async def asked_for() -> list[dict[str, str]]:
        return pictures

    @app.post("/test/pictures/clear")
    async def forget() -> None:
        pictures.clear()

    @app.post("/test/reset")
    async def test_reset() -> Response:
        reset()
        return Response(status_code=204)

    # ------------------------------------------------------------ consent

    @app.get("/o/oauth2/v2/auth")
    async def authorize(request: Request) -> Response:
        q = dict(request.query_params)
        wanted = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "code_challenge_method": "S256",
            "scope": SCOPE,
            "access_type": "offline",
        }
        wrong = [name for name, value in wanted.items() if q.get(name) != value]
        wrong += [name for name in ("state", "code_challenge") if not q.get(name)]
        if wrong:
            return _page("Request refused", f"<p>Wrong or missing: {html.escape(', '.join(wrong))}</p>")
        flow = secrets.token_urlsafe(12)
        asked[flow] = q
        choices = "".join(f'<p><button name="account" value="{address}">{address}</button></p>' for address in ACCOUNTS)
        return _page(
            "Choose an account",
            f'<form method="get" action="/warning">{_hidden({"flow": flow})}{choices}</form>{_cancel(flow)}',
        )

    def _cancel(flow: str) -> str:
        return f'<form method="post" action="/cancel">{_hidden({"flow": flow})}<button>Cancel</button></form>'

    @app.get("/warning")
    async def warning(flow: str, account: str) -> Response:
        body = (
            f"<p>{html.escape(account)}: this app isn't verified. Continue only if you know who made it.</p>"
            f'<form method="get" action="/permission">{_hidden({"flow": flow, "account": account})}<button>Continue</button></form>'
        )
        return _page("Warning", body + _cancel(flow))

    @app.get("/permission")
    async def permission(flow: str, account: str) -> Response:
        body = (
            f"<p>Winnowbox asks for access to {html.escape(account)}.</p>"
            f'<form method="post" action="/allow">{_hidden({"flow": flow, "account": account})}'
            '<p><label><input type="checkbox" name="granted" value="1" checked> Read, label, archive and send mail</label></p>'
            "<button>Continue</button></form>"
        )
        return _page("Permission", body + _cancel(flow))

    @app.post("/cancel")
    async def cancel(request: Request) -> Response:
        q = asked.pop((await _form(request)).get("flow", ""), None)
        if q is None:
            return _page("Request refused", "<p>Unknown request.</p>")
        return RedirectResponse(
            f"{q['redirect_uri']}?{urlencode({'error': 'access_denied', 'state': q['state']})}", 303
        )

    @app.post("/allow")
    async def allow(request: Request) -> Response:
        form = await _form(request)
        q = asked.pop(form.get("flow", ""), None)
        if q is None or form.get("account") not in ACCOUNTS:
            return _page("Request refused", "<p>Unknown request.</p>")
        code = secrets.token_urlsafe(24)
        codes[code] = {**q, "account": form["account"], "scope": SCOPE if form.get("granted") else ""}
        return RedirectResponse(f"{q['redirect_uri']}?{urlencode({'code': code, 'state': q['state']})}", 303)

    # ------------------------------------------------------------ tokens

    def access_token(account: str) -> str:
        token = secrets.token_urlsafe(24)
        access_tokens[token] = account
        return token

    @app.post("/token")
    async def token(request: Request) -> Response:
        form = await _form(request)
        if form.get("client_id") != client_id or form.get("client_secret") != client_secret:
            return _refused("invalid_client", 401)
        if form.get("grant_type") == "refresh_token":
            account = refresh_tokens.get(form.get("refresh_token", ""))
            if account is None:
                return _refused("invalid_grant")
            return JSONResponse(
                {"access_token": access_token(account), "expires_in": 3600, "scope": SCOPE, "token_type": "Bearer"}
            )
        if form.get("grant_type") != "authorization_code":
            return _refused("unsupported_grant_type")
        grant = codes.pop(form.get("code", ""), None)  # once only
        if grant is None or form.get("redirect_uri") != grant["redirect_uri"]:
            return _refused("invalid_grant")
        digest = hashlib.sha256(form.get("code_verifier", "").encode()).digest()
        if base64.urlsafe_b64encode(digest).decode().rstrip("=") != grant["code_challenge"]:
            return _refused("invalid_grant")
        refresh = secrets.token_urlsafe(24)
        refresh_tokens[refresh] = grant["account"]
        return JSONResponse(
            {
                "access_token": access_token(grant["account"]),
                "refresh_token": refresh,
                "expires_in": 3600,
                "scope": grant["scope"],
                "token_type": "Bearer",
            }
        )

    @app.post("/revoke")
    async def revoke_token(request: Request) -> Response:
        value = (await _form(request)).get("token") or request.query_params.get("token", "")
        account = refresh_tokens.get(value) or access_tokens.get(value)
        if account is None:
            return _refused("invalid_token")
        revoke(account)
        return JSONResponse({})

    # ------------------------------------------------------------ the account's "apps with access" page

    @app.get("/connections")
    async def connections() -> Response:
        rows = ""
        for address in ACCOUNTS:
            has = address in refresh_tokens.values()
            button = (
                f'<form method="post" action="/connections/remove">{_hidden({"account": address})}<button>Remove access</button></form>'
                if has
                else ""
            )
            state = "Winnowbox has access" if has else "Winnowbox has no access"
            rows += f'<section aria-label="{address}"><h2>{address}</h2><p>{state}</p>{button}</section>'
        return _page("Apps with access", rows)

    @app.post("/connections/remove")
    async def remove(request: Request) -> Response:
        revoke((await _form(request)).get("account", ""))
        return RedirectResponse("/connections", 303)

    # ------------------------------------------------------------ Gmail

    @app.api_route("/gmail/v1/users/me/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    async def gmail(path: str, request: Request) -> Response:
        account = access_tokens.get(request.headers.get("authorization", "").removeprefix("Bearer "))
        if account is None:
            return JSONResponse(
                {"error": {"code": 401, "message": "Invalid Credentials", "errors": [{"reason": "authError"}]}}, 401
            )
        copy = httpx.Request(request.method, str(request.url), content=await request.body())
        answer = await mail[account].handle(copy)
        return Response(answer.content, answer.status_code, media_type=answer.headers.get("content-type"))

    return app
