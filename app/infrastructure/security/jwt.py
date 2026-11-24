"""Shared DevGate JWT contract: HS256 secret and access-token decoding."""

import base64
import binascii
from dataclasses import dataclass

import jwt

from app.domain.errors import AuthenticationError


@dataclass(frozen=True, slots=True)
class AuthenticatedUser:
    sub: str
    user_id: str
    role: str
    token: str | None = None

    @property
    def auth_header(self) -> str:
        return f"Bearer {self.token}" if self.token else ""


class JwtSecret:
    """``JWT_SECRET_BASE64``; outside production an empty value falls back to ``b"dev"``."""

    def __init__(self, secret_base64: str, *, environment: str) -> None:
        self._secret_base64 = secret_base64
        self._environment = environment

    def key(self) -> bytes:
        if not self._secret_base64:
            if self._environment == "production":
                raise RuntimeError("JWT_SECRET_BASE64 is required in production")
            return b"dev"
        return base64.b64decode(self._secret_base64)


class AccessTokenDecoder:
    ALGORITHMS = ("HS256",)

    def __init__(self, secret: JwtSecret) -> None:
        self._secret = secret

    def decode(self, token: str) -> AuthenticatedUser:
        try:
            key = self._secret.key()
        except (binascii.Error, ValueError, TypeError) as exc:
            raise AuthenticationError(401, "JWT secret is misconfigured") from exc
        try:
            payload = jwt.decode(
                token, key, algorithms=list(self.ALGORITHMS), options={"verify_aud": False}
            )
        except jwt.ExpiredSignatureError as exc:
            raise AuthenticationError(401, "Access token expired") from exc
        except jwt.InvalidTokenError as exc:
            raise AuthenticationError(401, "Invalid access token") from exc

        if payload.get("type") not in (None, "ACCESS"):
            raise AuthenticationError(401, "Invalid token type")

        sub, user_id, role = payload.get("sub"), payload.get("userId"), payload.get("role")
        if not isinstance(sub, str) or not isinstance(user_id, str) or not isinstance(role, str):
            raise AuthenticationError(401, "Access token is missing required claims")
        return AuthenticatedUser(sub=sub, user_id=user_id, role=role, token=token)
