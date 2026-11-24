import base64

import pytest

from app.domain.errors import CryptoNotConfigured
from app.infrastructure.security import AesGcmSecretCipher

KEY = base64.b64encode(b"k" * 32).decode()
OTHER_KEY = base64.b64encode(b"o" * 32).decode()


def test_round_trip_and_unique_nonce() -> None:
    cipher = AesGcmSecretCipher(KEY)

    first = cipher.encrypt("sk-секрет-123")
    second = cipher.encrypt("sk-секрет-123")

    assert first != second  # random nonce per call
    assert "sk-" not in first
    assert cipher.decrypt(first) == cipher.decrypt(second) == "sk-секрет-123"


def test_decrypt_with_wrong_key_fails() -> None:
    encrypted = AesGcmSecretCipher(KEY).encrypt("sk-secret")

    with pytest.raises(CryptoNotConfigured, match="cannot be decrypted"):
        AesGcmSecretCipher(OTHER_KEY).decrypt(encrypted)


def test_tampered_ciphertext_is_rejected() -> None:
    cipher = AesGcmSecretCipher(KEY)
    raw = bytearray(base64.b64decode(cipher.encrypt("sk-secret")))
    raw[-1] ^= 0x01  # flip a bit in the GCM tag

    with pytest.raises(CryptoNotConfigured, match="cannot be decrypted"):
        cipher.decrypt(base64.b64encode(bytes(raw)).decode())


def test_tampered_nonce_is_rejected() -> None:
    cipher = AesGcmSecretCipher(KEY)
    raw = bytearray(base64.b64decode(cipher.encrypt("sk-secret")))
    raw[0] ^= 0x01

    with pytest.raises(CryptoNotConfigured, match="cannot be decrypted"):
        cipher.decrypt(base64.b64encode(bytes(raw)).decode())


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("%%% not base64 %%%", "not valid base64"),
        (base64.b64encode(b"short").decode(), "too short"),
        ("", "too short"),
    ],
)
def test_malformed_encrypted_value_is_rejected(value: str, message: str) -> None:
    with pytest.raises(CryptoNotConfigured, match=message):
        AesGcmSecretCipher(KEY).decrypt(value)


def test_missing_key_fails_lazily() -> None:
    cipher = AesGcmSecretCipher("")  # constructing must not raise: Ollama needs no key

    with pytest.raises(CryptoNotConfigured, match="not configured"):
        cipher.encrypt("sk-secret")
    with pytest.raises(CryptoNotConfigured, match="not configured"):
        cipher.decrypt("anything")


@pytest.mark.parametrize(
    ("key", "message"),
    [
        ("%%% not base64 %%%", "not valid base64"),
        (base64.b64encode(b"x" * 16).decode(), "32 bytes"),
        (base64.b64encode(b"x" * 33).decode(), "32 bytes"),
    ],
)
def test_invalid_key_is_rejected(key: str, message: str) -> None:
    with pytest.raises(CryptoNotConfigured, match=message):
        AesGcmSecretCipher(key).encrypt("sk-secret")
