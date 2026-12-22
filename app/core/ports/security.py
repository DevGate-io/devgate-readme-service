"""Credential ports: secret encryption at rest and service-to-service auth."""

from typing import Protocol


class SecretCipher(Protocol):
    def encrypt(self, plaintext: str) -> str:
        """Raise ``CryptoNotConfigured`` when no key is configured."""
        ...

    def decrypt(self, value: str) -> str:
        """Raise ``CryptoNotConfigured`` when the key is missing or the value is invalid."""
        ...


class ServiceCredentials(Protocol):
    def auth_header(self) -> str:
        """``Authorization`` header for listener/worker calls to other services."""
        ...
