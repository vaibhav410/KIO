"""Fernet encryption for secrets at rest (GitHub tokens). Never log inputs or outputs."""

from __future__ import annotations

import hashlib
import hmac

from cryptography.fernet import Fernet, InvalidToken


class TokenCipher:
    """Symmetric cipher around a Fernet key. Instantiated once per process."""

    def __init__(self, key: str) -> None:
        if not key:
            raise ValueError("TOKEN_ENCRYPTION_KEY is not set")
        try:
            self._fernet = Fernet(key.encode("ascii"))
        except (ValueError, TypeError) as exc:
            raise ValueError("TOKEN_ENCRYPTION_KEY is not a valid Fernet key") from exc
        self._key = key

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")

    def decrypt(self, ciphertext: str) -> str:
        try:
            return self._fernet.decrypt(ciphertext.encode("ascii")).decode("utf-8")
        except InvalidToken as exc:
            raise ValueError("ciphertext could not be decrypted with the current key") from exc

    def derive_hmac_key(self, purpose: str) -> bytes:
        """Derive a purpose-bound HMAC key so no second secret is needed in the env."""
        return hashlib.sha256(f"{self._key}:{purpose}".encode()).digest()

    def sign(self, purpose: str, payload: bytes) -> str:
        return hmac.new(self.derive_hmac_key(purpose), payload, hashlib.sha256).hexdigest()

    def verify_signature(self, purpose: str, payload: bytes, signature: str) -> bool:
        return hmac.compare_digest(self.sign(purpose, payload), signature)


def generate_key() -> str:
    return Fernet.generate_key().decode("ascii")
