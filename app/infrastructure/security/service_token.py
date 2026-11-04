"""Self-minted service JWT for listener/worker upstream calls."""

import base64
import time

import jwt

from app.config import get_settings
from app.domain.constants import SYSTEM_ACTOR, SYSTEM_ACTOR_LABEL


def generate_service_token(lifetime_seconds: int | None = None) -> str:
    """Mint an HS256 access token for listener/worker calls to other DevGate services."""
    settings = get_settings()
    if not settings.jwt_secret_base64:
        if settings.environment == "production":
            raise RuntimeError("JWT_SECRET_BASE64 is required in production")
        secret = b"dev"
    else:
        secret = base64.b64decode(settings.jwt_secret_base64)
    ttl = lifetime_seconds or settings.readme_service_token_ttl_s
    now = int(time.time())
    payload = {
        "sub": SYSTEM_ACTOR_LABEL,
        "userId": SYSTEM_ACTOR,
        "role": "ADMIN",
        "type": "ACCESS",
        "iat": now,
        "exp": now + ttl,
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def service_auth_header() -> str:
    return f"Bearer {generate_service_token()}"
