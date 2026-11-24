import base64
import time

import jwt

from app.config import get_settings
from app.infrastructure.security import JwtSecret, ServiceTokenIssuer


def _secret() -> bytes:
    settings = get_settings()
    return base64.b64decode(settings.jwt_secret_base64) if settings.jwt_secret_base64 else b"dev"


def test_service_token_claims() -> None:
    settings = get_settings()
    issuer = ServiceTokenIssuer(
        JwtSecret(settings.jwt_secret_base64, environment=settings.environment),
        ttl_seconds=settings.readme_service_token_ttl_s,
    )
    token = issuer.issue()
    payload = jwt.decode(token, _secret(), algorithms=["HS256"])
    assert payload["sub"] == "readme-worker@devgate.local"
    assert payload["userId"] == "00000000-0000-0000-0000-000000000000"
    assert payload["role"] == "ADMIN"
    assert payload["type"] == "ACCESS"
    assert payload["exp"] > int(time.time())
    assert "aud" not in payload
