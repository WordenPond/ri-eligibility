"""Field-level protection for high-risk identifiers (SSN, ITIN, A-number, MBI, ...).

* **Encryption:** AES-256-GCM with a versioned key ring. Each ciphertext records the key id
  that produced it, so keys can rotate without re-encrypting everything at once. Ciphertexts
  are bound by *associated data* to their context (e.g. table, identifier type and person), so
  a value copied onto another person's row fails to decrypt.
* **Blind index:** a keyed HMAC-SHA256 of the normalized value, with a separate key, for
  exact-match lookup without decrypting. Domain-separated by identifier type.

Keys come from a :class:`KeyProvider`. The default reads them from settings (environment);
a cloud-KMS provider can replace it without changing callers.
"""

import base64
import hashlib
import hmac
import os
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import KEY_BYTES, decode_key, get_settings

FORMAT_VERSION = "v1"
NONCE_BYTES = 12


class CryptoError(Exception):
    """Decryption failed: wrong context, tampered ciphertext, or unknown key."""


class KeyProvider(Protocol):
    @property
    def active_key_id(self) -> str: ...

    def encryption_key(self, key_id: str) -> bytes: ...

    def blind_index_key(self) -> bytes: ...


@dataclass(frozen=True)
class StaticKeyProvider:
    """Keys held in memory (from settings). Suitable for dev/test and env-injected secrets."""

    keys: dict[str, bytes]
    active: str
    index_key: bytes

    def __post_init__(self) -> None:
        if self.active not in self.keys:
            raise ValueError(f"active key id {self.active!r} is not in the key ring")
        for raw in [*self.keys.values(), self.index_key]:
            if len(raw) != KEY_BYTES:
                raise ValueError(f"keys must be {KEY_BYTES} bytes")
        if self.index_key in self.keys.values():
            raise ValueError("the blind-index key must differ from every encryption key")

    @property
    def active_key_id(self) -> str:
        return self.active

    def encryption_key(self, key_id: str) -> bytes:
        try:
            return self.keys[key_id]
        except KeyError as exc:
            raise CryptoError(f"unknown key id {key_id!r}") from exc

    def blind_index_key(self) -> bytes:
        return self.index_key


@lru_cache
def default_key_provider() -> StaticKeyProvider:
    s = get_settings()
    return StaticKeyProvider(
        keys={k: decode_key(v.get_secret_value()) for k, v in s.pii_keys.items()},
        active=s.pii_active_key_id,
        index_key=decode_key(s.blind_index_key.get_secret_value()),
    )


class FieldCipher:
    def __init__(self, keys: KeyProvider | None = None) -> None:
        self._keys = keys or default_key_provider()

    def encrypt(self, plaintext: str, context: str) -> str:
        """Encrypt ``plaintext`` bound to ``context``.

        Returns ``v1:<key id>:<base64 nonce>:<base64 ciphertext+tag>``.
        """
        key_id = self._keys.active_key_id
        nonce = os.urandom(NONCE_BYTES)
        ct = AESGCM(self._keys.encryption_key(key_id)).encrypt(
            nonce, plaintext.encode("utf-8"), context.encode("utf-8")
        )
        return ":".join(
            [
                FORMAT_VERSION,
                key_id,
                base64.b64encode(nonce).decode(),
                base64.b64encode(ct).decode(),
            ]
        )

    def decrypt(self, token: str, context: str) -> str:
        try:
            version, key_id, nonce_b64, ct_b64 = token.split(":")
        except ValueError as exc:
            raise CryptoError("malformed ciphertext") from exc
        if version != FORMAT_VERSION:
            raise CryptoError(f"unsupported ciphertext version {version!r}")
        try:
            plain = AESGCM(self._keys.encryption_key(key_id)).decrypt(
                base64.b64decode(nonce_b64), base64.b64decode(ct_b64), context.encode("utf-8")
            )
        except (InvalidTag, ValueError) as exc:
            raise CryptoError("ciphertext failed authentication for this context") from exc
        return plain.decode("utf-8")

    def key_id_of(self, token: str) -> str:
        return token.split(":")[1]

    def needs_rotation(self, token: str) -> bool:
        return self.key_id_of(token) != self._keys.active_key_id

    def blind_index(self, normalized_value: str, domain: str) -> str:
        """Deterministic keyed digest for exact-match lookup. Never reversible."""
        msg = f"{domain}\x1f{normalized_value}".encode()
        return hmac.new(self._keys.blind_index_key(), msg, hashlib.sha256).hexdigest()
