"""Fetching a picture from an address a stranger chose (ticket 113).

The address comes from somebody's email, so the sender picks it. What keeps that from reaching anything
it shouldn't:

- only ``http`` and ``https``, on ports 80 and 443, with no user name or password in the address;
- the name is looked up here, **every** answer must be a public address, and the connection is made to the
  very address that was checked, so a name that answers differently a moment later gains nothing;
- redirects are followed by hand (at most ``MAX_REDIRECTS``), each one checked the same way;
- one deadline for the whole fetch, a size limit, and limits on how many run at once and how often;
- only raster images, recognised by their first bytes (never SVG or HTML);
- nothing about the person goes along: no cookies, no referrer, a fixed ``User-Agent``.

Addresses are never logged: they often hold ids that tell the sender who opened what.
"""

from __future__ import annotations

import asyncio
import base64
import hmac
import ipaddress
import json
import logging
import secrets
import socket
import time
from collections import Counter, deque
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from functools import partial
from typing import Any
from urllib.parse import quote, urljoin, urlsplit
from uuid import UUID

import httpcore
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

__all__ = ["MAX_BYTES", "Fetcher", "ImageRefused", "Limits", "Tokens", "is_public", "raster_type"]

logger = logging.getLogger("winnowbox.images")

MAX_BYTES = 5 * 1024 * 1024
MAX_REDIRECTS = 3
DEADLINE = 10.0
#: At once, for everyone and for one person, and how long a request waits for a place.
AT_ONCE, AT_ONCE_EACH, WAIT = 8, 4, 20.0
#: How many more may wait, in all and for one person.
QUEUE, QUEUE_EACH = 8, 6
#: Fetches for one person in ``PERIOD`` seconds.
MOST, PERIOD = 600, 600.0
_REDIRECTS = {301, 302, 303, 307, 308}
#: Cloud platform addresses that look public.
_ALSO_BLOCKED = {ipaddress.ip_address("168.63.129.16")}
_GLOBAL_V6 = ipaddress.ip_network("2000::/3")

Resolve = Callable[[str, int], Awaitable[list[str]]]
Dial = Callable[[str, int], tuple[str, int]]


class ImageRefused(Exception):
    """Why a picture was not fetched: a short word that is safe to log."""


def is_public(address: str) -> bool:
    """True only for an address on the public internet: not private, loopback, link-local (cloud metadata),
    carrier-grade NAT, multicast, reserved, or an IPv6 form that carries an IPv4 address inside it."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and (
        ip.scope_id or ip not in _GLOBAL_V6 or ip.ipv4_mapped or ip.sixtofour or ip.teredo
    ):
        return False
    return ip.is_global and not ip.is_multicast and not ip.is_reserved and ip not in _ALSO_BLOCKED


def raster_type(data: bytes) -> str | None:
    """The type of a raster image by its first bytes, or ``None``."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith(b"BM"):
        return "image/bmp"
    if data.startswith(b"\x00\x00\x01\x00"):
        return "image/x-icon"
    if data[4:12] in (b"ftypavif", b"ftypavis"):
        return "image/avif"
    return None


#: Name lookups for pictures have threads of their own: a sender's slow name server must not fill the pool that
#: signing in (and everything else) uses. A lookup can't be stopped, only waited for.
_LOOKUPS = ThreadPoolExecutor(max_workers=4, thread_name_prefix="image-dns")


async def _resolve(host: str, port: int) -> list[str]:
    look = partial(socket.getaddrinfo, host, port, type=socket.SOCK_STREAM)
    found = await asyncio.get_running_loop().run_in_executor(_LOOKUPS, look)
    return list(dict.fromkeys(str(item[4][0]) for item in found))


class _Guarded(httpcore.AsyncNetworkBackend):
    """Looks a name up, checks every address, and connects to the checked address itself. TLS still checks
    the certificate against the name."""

    def __init__(self, resolve: Resolve, dial: Dial) -> None:
        self._resolve = resolve
        self._dial = dial
        self._inner = httpcore.AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109 (httpcore's interface)
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        addresses = await self._resolve(host, port)
        if not addresses or not all(is_public(a) for a in addresses):
            raise ImageRefused("address")
        address, port = self._dial(addresses[0], port)
        return await self._inner.connect_tcp(address, port, timeout, local_address, socket_options)

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,  # noqa: ASYNC109
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        raise ImageRefused("address")

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


def _target(url: str) -> tuple[httpcore.URL, bytes]:
    """The request's address and ``Host`` header, or ``ImageRefused``."""
    try:
        parts = urlsplit(url)
        port = parts.port
        host = parts.hostname
    except ValueError:
        raise ImageRefused("url") from None
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise ImageRefused("scheme")
    if not host or parts.username is not None or parts.password is not None or "\\" in parts.netloc:
        raise ImageRefused("url")
    if port not in (None, 80, 443):
        raise ImageRefused("port")
    try:
        name = host.encode("ascii") if ":" in host else host.encode("idna")
    except UnicodeError:
        raise ImageRefused("url") from None
    if any(b <= 32 or b == 127 for b in name) or b"%" in name:
        raise ImageRefused("url")
    path = quote(parts.path or "/", safe="/%:@!$&'()*+,;=-._~")
    query = quote(parts.query, safe="/?%:@!$&'()*+,;=-._~")
    target = f"{path}?{query}" if query else path
    header = b"[" + name + b"]" if b":" in name else name
    if port is not None:
        header += f":{port}".encode()
    where = httpcore.URL(
        scheme=scheme.encode(), host=name, port=port or (443 if scheme == "https" else 80), target=target.encode()
    )
    return where, header


class Limits:
    """How many pictures are got at once, for everyone and for one person, and how often for one person.

    Only so many may wait for a place as well (``held``: running and waiting); more are refused at once. A waiting
    request is still a request the server holds, and there are only so many of those."""

    def __init__(
        self, at_once: int, each: int, most: int, *, held: int | None = None, held_each: int | None = None
    ) -> None:
        self.most = most
        self.held = held if held is not None else at_once + QUEUE
        self.held_each = held_each if held_each is not None else each + QUEUE_EACH
        self._holding: Counter[UUID] = Counter()
        self._each_size = each
        self._all = asyncio.Semaphore(at_once)
        self._each: dict[UUID, asyncio.Semaphore] = {}
        self._recent: dict[UUID, deque[float]] = {}

    @asynccontextmanager
    async def place(self, user_id: UUID) -> AsyncIterator[None]:
        now = time.monotonic()
        recent = self._recent.setdefault(user_id, deque())
        while recent and now - recent[0] > PERIOD:
            recent.popleft()
        if len(recent) >= self.most or self._holding[user_id] >= self.held_each or self._holding.total() >= self.held:
            raise ImageRefused("busy")
        recent.append(now)
        self._holding[user_id] += 1
        try:
            async with self._waited(user_id):
                yield
        finally:
            self._holding[user_id] -= 1

    @asynccontextmanager
    async def _waited(self, user_id: UUID) -> AsyncIterator[None]:
        mine = self._each.setdefault(user_id, asyncio.Semaphore(self._each_size))
        try:
            async with asyncio.timeout(WAIT):
                await mine.acquire()
                try:
                    await self._all.acquire()
                except BaseException:
                    mine.release()
                    raise
        except TimeoutError:
            raise ImageRefused("busy") from None
        try:
            yield
        finally:
            self._all.release()
            mine.release()


class Fetcher:
    """One per process. ``resolve`` and ``dial`` are replaced only by tests and the local demo stand-in: the
    check on the address is the same either way."""

    def __init__(self, *, resolve: Resolve = _resolve, dial: Dial = lambda a, p: (a, p), deadline: float = DEADLINE):
        self._backend = _Guarded(resolve, dial)
        self.deadline = deadline
        self.limits = Limits(AT_ONCE, AT_ONCE_EACH, MOST)

    async def fetch(self, user_id: UUID, url: str) -> tuple[str, bytes]:
        """``(content type, bytes)`` of the picture at ``url``, or ``ImageRefused``."""
        async with self.limits.place(user_id):
            try:
                async with asyncio.timeout(self.deadline):
                    return await self._follow(url)
            except ImageRefused:
                raise
            except TimeoutError:
                raise ImageRefused("slow") from None
            except Exception as exc:  # the message can hold the address: only the type is kept
                raise ImageRefused(type(exc).__name__) from None

    async def _follow(self, url: str) -> tuple[str, bytes]:
        for _ in range(MAX_REDIRECTS + 1):
            where, host = _target(url)
            headers = [
                (b"Host", host),
                (b"User-Agent", b"Winnowbox-image-proxy"),
                (b"Accept", b"image/avif,image/webp,image/png,image/jpeg,image/gif,image/*;q=0.8"),
                (b"Accept-Encoding", b"identity"),
                (b"Connection", b"close"),
            ]
            # A pool for each step: nothing is reused, so every connection goes through the address check.
            async with (
                httpcore.AsyncConnectionPool(network_backend=self._backend) as pool,
                pool.stream("GET", where, headers=headers) as response,
            ):
                reply = {k.lower(): v for k, v in response.headers}
                if response.status in _REDIRECTS:
                    location = reply.get(b"location", b"").decode("latin-1")
                    if not location:
                        raise ImageRefused("redirect")
                    url = urljoin(url, location)
                    continue
                if response.status != 200:
                    raise ImageRefused("status")
                declared = reply.get(b"content-type", b"").split(b";")[0].strip().lower()
                if not declared.startswith(b"image/") or declared.startswith(b"image/svg"):
                    raise ImageRefused("type")
                if reply.get(b"content-encoding", b"identity").strip().lower() != b"identity":
                    raise ImageRefused("type")
                length = reply.get(b"content-length", b"0").strip()
                if not length.isdigit() or int(length) > MAX_BYTES:
                    raise ImageRefused("size")
                body = bytearray()
                async for chunk in response.aiter_stream():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        raise ImageRefused("size")
                kind = raster_type(bytes(body[:16]))
                if kind is None:
                    raise ImageRefused("type")
                return kind, bytes(body)
        raise ImageRefused("redirects")


class Tokens:
    """What an ``<img>`` of a shown message asks for: encrypted, and tied to one person.

    Only the server can make one, so the proxy fetches nothing but addresses it found itself in that
    person's own mail. Being encrypted, the address doesn't show in request logs.

    The same picture gets the same token for a day, so a message read again is the same HTML and the page doesn't
    load its pictures again (which would tell the sender again). The nonce is therefore made from what is sealed:
    it repeats only when the whole input does."""

    LIFE = 7 * 24 * 3600

    def __init__(self, secret: str | None) -> None:
        material = secret.encode() if secret else secrets.token_bytes(32)
        keys = HKDF(algorithm=SHA256(), length=64, salt=None, info=b"winnowbox mail images").derive(material)
        self._box, self._nonce_key = AESGCM(keys[:32]), keys[32:]

    def seal(self, user_id: UUID, what: dict[str, str], *, now: float) -> str:
        until = int(now) // 86400 * 86400 + self.LIFE
        data = json.dumps({**what, "until": until}, separators=(",", ":")).encode()
        nonce = hmac.digest(self._nonce_key, user_id.bytes + data, "sha256")[:12]
        return base64.urlsafe_b64encode(nonce + self._box.encrypt(nonce, data, user_id.bytes)).decode().rstrip("=")

    def open(self, user_id: UUID, token: str, *, now: float) -> dict[str, Any]:
        try:
            raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
            data = json.loads(self._box.decrypt(raw[:12], raw[12:], user_id.bytes))
        except (ValueError, InvalidTag):
            raise ImageRefused("token") from None
        if data.pop("until", 0) < now:
            raise ImageRefused("token")
        return dict(data)
