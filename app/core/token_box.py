"""Encryption of what a connected mailbox needs kept: Google's refresh token and the mailbox's address.

AES-256-GCM with a fresh random nonce each time. The person's id is authenticated along with it, so a sealed value
that is copied to another person's row doesn't open. Two keys are derived from the one in the secret
``winnowbox-gmail-connect`` (HKDF-SHA256): one to encrypt, one for the keyed hash of an address.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import os
from dataclasses import dataclass
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

__all__ = ["MailboxKey", "TokenBox", "TokenBoxError", "decode_key"]

_VERSION = b"\x01"
_NONCE = 12


class TokenBoxError(Exception):
    """The value can't be opened: another key, another person, or damaged. Never says more."""


@dataclass(frozen=True, repr=False)
class MailboxKey:
    """What opens one person's Gmail."""

    refresh_token: str
    address: str

    def __repr__(self) -> str:
        return "MailboxKey(<redacted>)"


def decode_key(text: str) -> bytes:
    """The key as bytes. ``ValueError`` unless it is base64url of exactly 32 bytes."""
    try:
        raw = base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("not a key") from None
    if len(raw) != 32:
        raise ValueError("not a key")
    return raw


def _derive(key: bytes, what: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"winnowbox-gmail-connect:" + what).derive(key)


class TokenBox:
    def __init__(self, key: str) -> None:
        raw = decode_key(key)
        self._aead = AESGCM(_derive(raw, b"seal"))
        self._hash_key = _derive(raw, b"address")

    def __repr__(self) -> str:
        return "TokenBox(<redacted>)"

    @staticmethod
    def _bound_to(user_id: UUID) -> bytes:
        return b"gmail-connection:" + user_id.bytes

    def seal(self, user_id: UUID, value: MailboxKey) -> bytes:
        nonce = os.urandom(_NONCE)
        plain = json.dumps({"refresh_token": value.refresh_token, "address": value.address}).encode()
        return _VERSION + nonce + self._aead.encrypt(nonce, plain, self._bound_to(user_id))

    def open(self, user_id: UUID, sealed: bytes) -> MailboxKey:
        if sealed[:1] != _VERSION or len(sealed) <= 1 + _NONCE:
            raise TokenBoxError("unreadable")
        try:
            plain = self._aead.decrypt(sealed[1 : 1 + _NONCE], sealed[1 + _NONCE :], self._bound_to(user_id))
        except InvalidTag:
            raise TokenBoxError("unreadable") from None
        data = json.loads(plain)
        return MailboxKey(refresh_token=data["refresh_token"], address=data["address"])

    def address_hash(self, address: str) -> str:
        """The same for the same mailbox, and useless without the key."""
        return hmac.new(self._hash_key, address.strip().lower().encode(), hashlib.sha256).hexdigest()
