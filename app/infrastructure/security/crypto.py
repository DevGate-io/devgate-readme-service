import base64
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import get_settings
from app.domain.errors import CryptoNotConfigured


def _key() -> bytes:
    value = get_settings().readme_credentials_key
    if not value:
        raise CryptoNotConfigured("README_CREDENTIALS_KEY is not configured")

    try:
        key = base64.b64decode(value, validate=True)
    except ValueError as exc:
        raise CryptoNotConfigured("README_CREDENTIALS_KEY is not valid base64") from exc

    if len(key) != 32:
        raise CryptoNotConfigured("README_CREDENTIALS_KEY must decode to 32 bytes")

    return key


def encrypt_secret(plaintext: str) -> str:
    """Encrypt a provider API key as base64(nonce || ciphertext || tag)."""
    nonce = os.urandom(12)
    ciphertext = AESGCM(_key()).encrypt(nonce, plaintext.encode("utf-8"), None)
    return base64.b64encode(nonce + ciphertext).decode("ascii")


def decrypt_secret(value: str) -> str:
    raw = base64.b64decode(value)
    if len(raw) < 13:
        raise CryptoNotConfigured("encrypted value is too short")
    return AESGCM(_key()).decrypt(raw[:12], raw[12:], None).decode("utf-8")


def mask_secret(value: str) -> str:
    if len(value) <= 4:
        return "****"
    return f"****{value[-4:]}"
