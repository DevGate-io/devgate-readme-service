"""Access-token decoding for the shared DevGate JWT contract."""

import base64
from dataclasses import dataclass

import jwt

from app.config import get_settings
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


def _secret() -> bytes:
    settings = get_settings()
    if not settings.jwt_secret_base64:
        if settings.environment == "production":
            raise RuntimeError("JWT_SECRET_BASE64 is required in production")
        return b"dev"
    try:
        return base64.b64decode(settings.jwt_secret_base64)
    except (ValueError, TypeError) as exc:
        raise AuthenticationError(401, "JWT secret is misconfigured") from exc


def decode_access_token(token: str) -> AuthenticatedUser:
    try:
        payload = jwt.decode(
            token,
            _secret(),
            algorithms=["HS256"],
            options={"verify_aud": False},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationError(401, "Access token expired") from exc
    except jwt.InvalidTokenError as exc:
        raise AuthenticationError(401, "Invalid access token") from exc

    if payload.get("type") not in (None, "ACCESS"):
        raise AuthenticationError(401, "Invalid token type")

    sub = payload.get("sub")
    user_id = payload.get("userId")
    role = payload.get("role")

    if not isinstance(sub, str) or not isinstance(user_id, str) or not isinstance(role, str):
        raise AuthenticationError(401, "Access token is missing required claims")

    return AuthenticatedUser(sub=sub, user_id=user_id, role=role, token=token)
