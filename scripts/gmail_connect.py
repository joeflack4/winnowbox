#!/usr/bin/env python3
"""Connect Winnowbox to your Gmail mailbox, once, from your own computer.

  python3 scripts/gmail_connect.py --project YOUR_PROJECT --client-file PATH_TO_CLIENT_FILE.json

You need the "Desktop app" OAuth client file from Google Cloud (docs/SETUP.md). The script asks which mailbox you
expect, opens Google's consent page in your browser, and receives the answer on a loopback address of this computer
(127.0.0.1, a random port, with a one-time `state` check and PKCE). It asks for one permission only, `gmail.modify`.

It then asks Gmail who signed in and compares that with the address you typed. If they differ, nothing is saved.
If they match, the OAuth client ID and secret, the refresh token and the address are saved as one JSON value in the
Secret Manager secret `winnowbox-gmail` (through `gcloud`, on standard input), older versions are disabled and then
destroyed, and the script prints `Saved. Mailbox matches.` Nothing secret is printed, logged or written to disk, and
only the standard library is needed. It offers to delete the client file at the end.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import http.server
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))  # secret_store

from secret_store import SecretError, write_secret

SCOPE = "https://www.googleapis.com/auth/gmail.modify"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105
PROFILE_URL = "https://gmail.googleapis.com/gmail/v1/users/me/profile"
SECRET = "winnowbox-gmail"  # noqa: S105
WAIT_SECONDS = 300
HTTP_SECONDS = 30


class ConnectError(Exception):
    """A user-facing failure. The message never holds a token, code or address."""


def read_client_file(path: Path) -> tuple[str, str]:
    """(client_id, client_secret) from the downloaded file. Only a Desktop ("installed") client is accepted."""
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise ConnectError("Could not read the client file as JSON.") from exc
    block = data.get("installed") if isinstance(data, dict) else None
    if not isinstance(block, dict):
        raise ConnectError('The client file is not of type "Desktop app" (it has no "installed" section).')
    client_id, client_secret = block.get("client_id"), block.get("client_secret")
    if not isinstance(client_id, str) or not isinstance(client_secret, str) or not client_id or not client_secret:
        raise ConnectError("The client file has no client_id or client_secret.")
    return client_id, client_secret


def make_pkce() -> tuple[str, str]:
    """(verifier, S256 challenge)."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


class _Receiver(http.server.HTTPServer):
    """Loopback server that keeps the first request carrying the right `state`."""

    expected_state = ""
    result: dict[str, str] | None = None


class _Handler(http.server.BaseHTTPRequestHandler):
    server: _Receiver

    def log_message(self, format: str, *args: Any) -> None:  # the request line holds the code: no logging at all
        return

    def _reply(self, status: int, text: str) -> None:
        body = text.encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        query = {key: values[0] for key, values in urllib.parse.parse_qs(parsed.query).items()}
        state = query.get("state", "")
        if parsed.path != "/" or not hmac.compare_digest(state.encode(), self.server.expected_state.encode()):
            self._reply(400, "Not the expected request.")  # a stray or forged request: ignore it and keep waiting
            return
        if self.server.result is not None:
            self._reply(400, "Already used.")
            return
        self.server.result = query
        self._reply(
            200,
            "Winnowbox: Google has answered. Go back to the terminal to see whether it worked; you can close this tab.",
        )


def authorize(client_id: str, client_secret: str, *, mailbox: str = "", timeout: float | None = None) -> dict[str, Any]:
    """Run the consent flow; return Google's token answer. Raises ConnectError."""
    state = secrets.token_urlsafe(32)
    verifier, challenge = make_pkce()
    server = _Receiver(("127.0.0.1", 0), _Handler)
    server.expected_state = state
    redirect_uri = f"http://127.0.0.1:{server.server_address[1]}/"
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": SCOPE,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "access_type": "offline",
        "prompt": "consent",
    }
    try:
        if mailbox:
            params["login_hint"] = mailbox  # Google offers this account first; the address is still checked afterwards
        if not webbrowser.open(f"{AUTH_URL}?{urllib.parse.urlencode(params)}"):
            raise ConnectError("Could not open a browser on this computer.")
        deadline = time.monotonic() + (WAIT_SECONDS if timeout is None else timeout)
        while server.result is None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ConnectError("Timed out waiting for the Google consent page. Nothing was saved.")
            server.timeout = min(remaining, 1.0)
            server.handle_request()
        result = server.result
    finally:
        server.server_close()
    if "error" in result:
        raise ConnectError("Google did not grant access (the consent page was refused or closed).")
    code = result.get("code")
    if not code:
        raise ConnectError("Google's answer had no code.")
    return _post_token(
        {
            "grant_type": "authorization_code",
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
        }
    )


def _json_request(request: urllib.request.Request) -> dict[str, Any]:
    try:
        with urllib.request.urlopen(request, timeout=HTTP_SECONDS) as response:  # noqa: S310 (fixed https hosts)
            data = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        label = ""
        try:
            error = json.loads(exc.read()).get("error")
            label = f" ({error})" if isinstance(error, str) and error.replace("_", "").isalnum() else ""
        except (ValueError, AttributeError):
            pass
        raise ConnectError(f"Google refused the request with status {exc.code}{label}.") from None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        raise ConnectError("Could not reach Google.") from None
    if not isinstance(data, dict):
        raise ConnectError("Google gave an unexpected answer.")
    return data


def _post_token(form: dict[str, str]) -> dict[str, Any]:
    request = urllib.request.Request(TOKEN_URL, data=urllib.parse.urlencode(form).encode(), method="POST")
    return _json_request(request)


def mailbox_address(access_token: str) -> str:
    """The signed-in mailbox, from users.getProfile."""
    request = urllib.request.Request(PROFILE_URL, headers={"Authorization": f"Bearer {access_token}"})
    address = _json_request(request).get("emailAddress")
    if not isinstance(address, str) or not address:
        raise ConnectError("Gmail did not say which mailbox this is.")
    return address


def check_token_answer(tokens: dict[str, Any]) -> None:
    """The grant must be exactly gmail.modify and include a refresh token."""
    granted = set(str(tokens.get("scope", "")).split())
    if granted != {SCOPE}:
        raise ConnectError("Google granted different permissions than the one requested. Nothing was saved.")
    if not tokens.get("refresh_token") or not tokens.get("access_token"):
        raise ConnectError(
            "Google gave no refresh token. Remove this app at myaccount.google.com/permissions, then run it again."
        )


def connect(project: str, client_file: Path, *, keep_old: bool = False, timeout: float | None = None) -> bool:
    """The whole flow. Returns True if the client file may be offered for deletion (saved)."""
    client_id, client_secret = read_client_file(client_file)
    typed = input("Which mailbox are you connecting? Type its address: ").strip().lower()
    if not typed or "@" not in typed:
        raise ConnectError("That doesn't look like an email address.")
    tokens = authorize(client_id, client_secret, mailbox=typed, timeout=timeout)
    check_token_answer(tokens)
    actual = mailbox_address(str(tokens["access_token"])).strip().lower()
    if not hmac.compare_digest(actual.encode(), typed.encode()):
        raise ConnectError("You signed in to a different mailbox than the one you typed. Nothing was saved.")
    value = {
        "client_id": client_id,
        "client_secret": client_secret,
        "refresh_token": str(tokens["refresh_token"]),
        "address": actual,
    }
    try:
        write_secret(project, SECRET, value, replace=True, keep_old=keep_old)
    except SecretError as exc:
        raise ConnectError(str(exc)) from None
    print("Saved. Mailbox matches.")
    return True


def offer_to_delete(client_file: Path) -> None:
    """Offer to delete the downloaded client file (it holds the client secret)."""
    answer = input("Delete the downloaded client file now? [y/N] ").strip().lower()
    if answer in ("y", "yes"):
        try:
            os.remove(client_file)
        except OSError:
            print("Could not delete it. Delete it yourself.", file=sys.stderr)
        else:
            print("Deleted the client file.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Connect Winnowbox to your Gmail mailbox.")
    parser.add_argument("--project", required=True, help="the Google Cloud project that holds the secrets")
    parser.add_argument("--client-file", required=True, type=Path, help="the downloaded Desktop-app client JSON")
    parser.add_argument(
        "--keep-old-versions", action="store_true", help="disable older secret versions but don't destroy them"
    )
    args = parser.parse_args(argv)
    try:
        saved = connect(args.project, args.client_file, keep_old=args.keep_old_versions)
    except ConnectError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Error: stopped. Nothing was saved.", file=sys.stderr)
        return 1
    if saved:
        offer_to_delete(args.client_file)
    return 0


if __name__ == "__main__":
    sys.exit(main())
