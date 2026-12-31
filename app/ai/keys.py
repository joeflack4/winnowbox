"""A person's API key, sealed for the database.

AES-256-GCM with a fresh random nonce each time. The person's id and the provider are authenticated along with it,
so a sealed value copied to another person's or provider's row doesn't open. The key for it is derived
(HKDF-SHA256, its own label) from the secret that already protects Gmail connections
(``winnowbox-gmail-connect``), so there is no new secret. Without that secret nothing can be connected.
"""

from __future__ import annotations

import os
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.token_box import decode_key

__all__ = ["KeyBox", "KeyBoxError"]

_VERSION = b"\x01"
_NONCE = 12


class KeyBoxError(Exception):
    """The value can't be opened: another secret, person or provider, or damaged. Never says more."""


class KeyBox:
    def __init__(self, secret: str) -> None:
        derived = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"winnowbox-ai-accounts:seal")
        self._aead = AESGCM(derived.derive(decode_key(secret)))

    def __repr__(self) -> str:
        return "KeyBox(<redacted>)"

    @staticmethod
    def _bound_to(user_id: UUID, provider: str) -> bytes:
        return b"ai-connection:" + user_id.bytes + b":" + provider.encode()

    def seal(self, user_id: UUID, provider: str, key: str) -> bytes:
        nonce = os.urandom(_NONCE)
        return _VERSION + nonce + self._aead.encrypt(nonce, key.encode(), self._bound_to(user_id, provider))

    def open(self, user_id: UUID, provider: str, sealed: bytes) -> str:
        if sealed[:1] != _VERSION or len(sealed) <= 1 + _NONCE:
            raise KeyBoxError("unreadable")
        nonce, data = sealed[1 : 1 + _NONCE], sealed[1 + _NONCE :]
        try:
            return self._aead.decrypt(nonce, data, self._bound_to(user_id, provider)).decode()
        except InvalidTag:
            raise KeyBoxError("unreadable") from None
