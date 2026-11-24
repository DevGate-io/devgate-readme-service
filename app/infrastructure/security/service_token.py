"""Self-minted service JWT for listener/worker upstream calls."""

import time

import jwt

from app.domain.constants import SYSTEM_ACTOR, SYSTEM_ACTOR_LABEL
from app.infrastructure.security.jwt import JwtSecret


class ServiceTokenIssuer:
    """Implements ``ServiceCredentials``: an HS256 ADMIN access token for the system actor."""

    def __init__(self, secret: JwtSecret, *, ttl_seconds: int) -> None:
        self._secret = secret
        self._ttl_seconds = ttl_seconds

    def issue(self, lifetime_seconds: int | None = None) -> str:
        now = int(time.time())
        payload = {
            "sub": SYSTEM_ACTOR_LABEL,
            "userId": SYSTEM_ACTOR,
            "role": "ADMIN",
            "type": "ACCESS",
            "iat": now,
            "exp": now + (lifetime_seconds or self._ttl_seconds),
        }
        return jwt.encode(payload, self._secret.key(), algorithm="HS256")

    def auth_header(self) -> str:
        return f"Bearer {self.issue()}"
