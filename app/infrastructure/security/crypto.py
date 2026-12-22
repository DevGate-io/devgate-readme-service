"""AES-256-GCM encryption of provider API keys: ``base64(nonce || ciphertext || tag)``."""

import base64
import binascii
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.domain.errors import CryptoNotConfigured


class AesGcmSecretCipher:
    """Implements ``SecretCipher``. The key is validated lazily, so Ollama providers
    without an API key keep working when ``README_CREDENTIALS_KEY`` is unset."""

    NONCE_BYTES = 12

    def __init__(self, key_base64: str) -> None:
        self._key_base64 = key_base64

    def encrypt(self, plaintext: str) -> str:
        nonce = os.urandom(self.NONCE_BYTES)
        ciphertext = AESGCM(self._key()).encrypt(nonce, plaintext.encode("utf-8"), None)

        return base64.b64encode(nonce + ciphertext).decode("ascii")

    def decrypt(self, value: str) -> str:
        key = self._key()
        try:
            raw = base64.b64decode(value)
        except (binascii.Error, ValueError) as exc:
            raise CryptoNotConfigured("encrypted value is not valid base64") from exc
        if len(raw) <= self.NONCE_BYTES:
            raise CryptoNotConfigured("encrypted value is too short")
        try:
            plaintext = AESGCM(key).decrypt(raw[: self.NONCE_BYTES], raw[self.NONCE_BYTES :], None)
        except InvalidTag as exc:
            raise CryptoNotConfigured("encrypted value cannot be decrypted with this key") from exc
        return plaintext.decode("utf-8")

    def _key(self) -> bytes:
        if not self._key_base64:
            raise CryptoNotConfigured("README_CREDENTIALS_KEY is not configured")
        try:
            key = base64.b64decode(self._key_base64, validate=True)
        except ValueError as exc:
            raise CryptoNotConfigured("README_CREDENTIALS_KEY is not valid base64") from exc
        if len(key) != 32:
            raise CryptoNotConfigured("README_CREDENTIALS_KEY must decode to 32 bytes")
        return key
