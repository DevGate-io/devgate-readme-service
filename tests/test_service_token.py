import base64
import time

import jwt

from app.config import get_settings
from app.infrastructure.security.service_token import generate_service_token


def _secret() -> bytes:
    settings = get_settings()
    return base64.b64decode(settings.jwt_secret_base64) if settings.jwt_secret_base64 else b"dev"


def test_service_token_claims() -> None:
    token = generate_service_token()
    payload = jwt.decode(token, _secret(), algorithms=["HS256"])
    assert payload["sub"] == "readme-worker@devgate.local"
    assert payload["userId"] == "00000000-0000-0000-0000-000000000000"
    assert payload["role"] == "ADMIN"
    assert payload["type"] == "ACCESS"
    assert payload["exp"] > int(time.time())
    assert "aud" not in payload
