"""The calls to the help service, ``{HELP_URL}/v1/help/...``, and keeping its copy of the documentation up to date.

Nothing here knows about people, sessions or mail: the routes (``app/api/help.py``) decide who may ask what and give
a made-up user id. Failures are logged by status or exception type only, never with a question, a body or the key.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx

from app.help.pages import Documents

__all__ = ["CHECKSUMS", "CLIENT", "STATIC_FILES", "HelpService", "Unavailable", "read_checksums"]

logger = logging.getLogger("winnowbox.help")

#: The client name the help service knows this app by.
CLIENT = "winnowbox"
STATIC_FILES = frozenset({"widget.js", "desk.js", "pages.js", "markdown.js"})
#: The SHA-256 of each script as it was reviewed, in ``sha256sum``'s format (``scripts/help_checksums.py``).
CHECKSUMS = Path(__file__).with_name("scripts.sha256")
TIMEOUT_SECONDS = 10.0
#: The service makes its search data for every page before it answers.
SEND_SECONDS = 140.0
#: Between tries to send the documentation; doubled after each failure, up to the second number.
RETRY_SECONDS = 30.0
RETRY_MAX_SECONDS = 600.0
#: How long the robot's scripts and its settings are kept.
KEEP_SECONDS = 600.0
#: How long a failed try for the settings is remembered, so that a service that is down isn't asked on every page.
FAILED_SECONDS = 30.0


class Unavailable(Exception):
    """The help service didn't answer, or answered with something that is about us and not about the caller."""


def read_checksums(path: Path = CHECKSUMS) -> dict[str, str]:
    """``{file name: hex digest}``."""
    lines = (line.split() for line in path.read_text(encoding="ascii").splitlines() if line.strip())
    return {name: digest for digest, name in lines}


class HelpService:
    def __init__(
        self,
        url: str,
        app_key: str,
        documents: Documents | None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        retry_seconds: float = RETRY_SECONDS,
        checksums: Mapping[str, str] | None = None,
    ) -> None:
        self.documents = documents
        self._checksums = read_checksums() if checksums is None else checksums
        self._retry_seconds = retry_seconds
        # Redirects are not followed: the key goes to the service and nowhere it might send us on to.
        self._http = httpx.AsyncClient(
            base_url=f"{url}/v1/help/",
            headers={"Authorization": f"Bearer {app_key}", "X-Org-Id": CLIENT},
            transport=transport,
            follow_redirects=False,
            trust_env=False,  # no proxy from the environment sees the key
        )
        self._sending: asyncio.Task[None] | None = None
        self._config: tuple[float, dict[str, Any]] | None = None
        self._config_failed: float | None = None
        self._static: dict[str, tuple[float, bytes]] = {}

    async def close(self) -> None:
        if self._sending is not None:
            self._sending.cancel()
            await asyncio.gather(self._sending, return_exceptions=True)
        await self._http.aclose()

    async def _request(self, method: str, path: str, *, seconds: float, **more: Any) -> httpx.Response:
        try:
            response = await self._http.request(method, path, timeout=seconds, **more)
        except httpx.HTTPError as error:
            logger.warning("help: the service can't be reached (%s)", type(error).__name__)
            raise Unavailable from None
        # 401 and 403 are about this app's key, which is not the caller's business; a redirect is never right.
        if response.status_code >= 500 or response.status_code in (401, 403) or 300 <= response.status_code < 400:
            logger.warning("help: the service answered %s", response.status_code)
            raise Unavailable
        return response

    async def call(
        self,
        method: str,
        path: str,
        *,
        user_id: str | None = None,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
        seconds: float = TIMEOUT_SECONDS,
    ) -> tuple[int, Any]:
        """One request: the status, and the JSON of a successful answer (``None`` for a refusal)."""
        headers = {"X-User-Id": user_id} if user_id else {}
        response = await self._request(method, path, seconds=seconds, headers=headers, params=params, json=body)
        if not response.is_success:
            return response.status_code, None
        try:
            return response.status_code, response.json()
        except ValueError:
            logger.warning("help: the service's answer was not JSON")
            raise Unavailable from None

    async def config(self) -> dict[str, Any]:
        """What the robot shows. Also notices that the service's documentation isn't this version's."""
        stale = self._config is None or time.monotonic() - self._config[0] > KEEP_SECONDS
        failed = self._config_failed is not None and time.monotonic() - self._config_failed < FAILED_SECONDS
        if stale and not failed:
            try:
                status, found = await self.call("GET", "config")
            except Unavailable:
                status, found = 0, None
            self._config_failed = None if status == 200 and isinstance(found, dict) else time.monotonic()
            if status == 200 and isinstance(found, dict):
                self._config = (time.monotonic(), found)
                there = found.get("docs")
                if self.documents and isinstance(there, dict) and there.get("revision") != self.documents.revision:
                    self.start_sync()
        return self._config[1] if self._config else {}

    async def static(self, name: str) -> bytes:
        """One of the service's scripts, kept a while. An old copy serves while the service can't be asked.

        Only a script with the reviewed checksum is ever passed on or kept: it runs in the signed-in page."""
        kept = self._static.get(name)
        if kept and time.monotonic() - kept[0] < KEEP_SECONDS:
            return kept[1]
        try:
            response = await self._request("GET", f"static/{name}", seconds=TIMEOUT_SECONDS)
            if response.status_code != 200:
                raise Unavailable
        except Unavailable:
            if kept:
                return kept[1]
            raise
        if hashlib.sha256(response.content).hexdigest() != self._checksums.get(name):
            logger.error("help: %s from the service doesn't have the reviewed checksum, so it is not passed on", name)
            raise Unavailable
        self._static[name] = (time.monotonic(), response.content)
        return response.content

    def start_sync(self) -> None:
        """Send the documentation in the background, unless that is under way."""
        if self.documents and (self._sending is None or self._sending.done()):
            self._sending = asyncio.create_task(self._sync_until_done())

    async def _sync_until_done(self) -> None:
        delay = self._retry_seconds
        while not await self.sync():
            await asyncio.sleep(delay)
            delay = min(delay * 2, max(RETRY_MAX_SECONDS, self._retry_seconds))

    async def sync(self) -> bool:
        """One try: send the pages when the service has another revision. ``True`` when it has this one."""
        if self.documents is None:
            return True
        try:
            status, there = await self.call("GET", "docs")
            if status == 200 and isinstance(there, dict) and there.get("revision") == self.documents.revision:
                return True
            if status != 200:
                logger.warning("help: the documentation was not sent, the service answered %s", status)
                return False
            status, _ = await self.call("PUT", "docs", body=self.documents.body, seconds=SEND_SECONDS)
        except Unavailable:
            return False
        if status != 200:
            logger.warning("help: the service didn't take the documentation (%s)", status)
            return False
        logger.info("help: sent the documentation, revision %s", self.documents.revision)
        self._config = None  # its count of pages has changed
        return True
