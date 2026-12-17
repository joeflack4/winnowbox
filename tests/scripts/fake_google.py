"""A fake Google for the Gmail connection tests: the consent page, the token endpoint and users.getProfile.

It checks what a real Google would: the single scope, offline access, a state, the S256 challenge, and that the code
exchange carries the verifier that matches the challenge. It runs on 127.0.0.1 in a thread.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import threading
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

SCOPE = "https://www.googleapis.com/auth/gmail.modify"
CLIENT_ID = "client-id-for-tests.apps.example.com"
CLIENT_SECRET = "client-secret-for-tests"
REFRESH_TOKEN = "refresh-token-for-tests"
ACCESS_TOKEN = "access-token-for-tests"
CODE = "one-time-code-for-tests"
ADDRESS = "owner@example.com"


class FakeGoogle:
    """Start it, point the script's URLs at ``base``, and read what it saw."""

    def __init__(self) -> None:
        self.mode = "ok"  # ok | wrong_state | wrong_state_then_ok | denied
        self.granted_scope = SCOPE
        self.refresh_token: str | None = REFRESH_TOKEN
        self.address = ADDRESS
        self.auth_params: list[dict[str, str]] = []
        self.token_forms: list[dict[str, str]] = []
        self.profile_auth: list[str] = []
        self.token_error: str | None = None
        self._challenge = ""
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _send(self, status: int, body: dict[str, Any], headers: dict[str, str] | None = None) -> None:
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                for key, value in (headers or {}).items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                parsed = urllib.parse.urlsplit(self.path)
                if parsed.path == "/auth":
                    params = {k: v[0] for k, v in urllib.parse.parse_qs(parsed.query).items()}
                    outer.auth_params.append(params)
                    outer._challenge = params.get("code_challenge", "")
                    redirect = params["redirect_uri"]
                    state = params["state"]
                    if outer.mode == "denied":
                        target = f"{redirect}?error=access_denied&state={state}"
                    elif outer.mode == "wrong_state":
                        target = f"{redirect}?code={CODE}&state=not-the-state"
                    elif outer.mode == "wrong_state_then_ok":
                        # a forged request first (the script must ignore it), then the real answer
                        with contextlib.suppress(Exception):
                            urllib.request.urlopen(f"{redirect}?code=forged&state=forged", timeout=5)  # noqa: S310
                        target = f"{redirect}?code={CODE}&state={state}"
                    else:
                        target = f"{redirect}?code={CODE}&state={state}"
                    self._send(302, {}, {"Location": target})
                elif parsed.path == "/profile":
                    header = self.headers.get("Authorization", "")
                    outer.profile_auth.append(header)
                    if header != f"Bearer {ACCESS_TOKEN}":
                        self._send(401, {"error": {"message": "bad token"}})
                    else:
                        self._send(200, {"emailAddress": outer.address})
                else:
                    self._send(404, {})

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                form = {k: v[0] for k, v in urllib.parse.parse_qs(self.rfile.read(length).decode()).items()}
                outer.token_forms.append(form)
                digest = hashlib.sha256(form.get("code_verifier", "").encode()).digest()
                challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
                if outer.token_error:
                    self._send(400, {"error": outer.token_error})
                elif (
                    form.get("code") != CODE
                    or form.get("client_id") != CLIENT_ID
                    or form.get("client_secret") != CLIENT_SECRET
                    or challenge != outer._challenge
                ):
                    self._send(400, {"error": "invalid_grant"})
                else:
                    body: dict[str, Any] = {"access_token": ACCESS_TOKEN, "scope": outer.granted_scope}
                    if outer.refresh_token:
                        body["refresh_token"] = outer.refresh_token
                    self._send(200, body)

        self._server = HTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def __enter__(self) -> FakeGoogle:
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)
