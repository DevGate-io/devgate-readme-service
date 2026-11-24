import base64
import time
import uuid
from typing import Any

import jwt
import pytest

from app.config import get_settings
from app.domain.errors import AuthenticationError
from app.infrastructure.security import AccessTokenDecoder, JwtSecret

SECRET = b"unit-test-secret"
SECRET_B64 = base64.b64encode(SECRET).decode()


def _token(secret: bytes = SECRET, **overrides: Any) -> str:
    claims: dict[str, Any] = {
        "sub": "alice@devgate.local",
        "userId": "11111111-1111-4111-8111-111111111111",
        "role": "MANAGER",
        "type": "ACCESS",
        "exp": int(time.time()) + 600,
    }
    claims.update(overrides)
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, secret, "HS256")


@pytest.fixture
def decoder() -> AccessTokenDecoder:
    return AccessTokenDecoder(JwtSecret(SECRET_B64, environment="test"))


def test_valid_token_is_decoded(decoder: AccessTokenDecoder) -> None:
    token = _token()

    user = decoder.decode(token)

    assert user.sub == "alice@devgate.local"
    assert user.user_id == "11111111-1111-4111-8111-111111111111"
    assert user.role == "MANAGER"
    assert user.auth_header == f"Bearer {token}"


def test_token_without_type_is_accepted(decoder: AccessTokenDecoder) -> None:
    assert decoder.decode(_token(type=None)).role == "MANAGER"


def test_expired_token_is_401(decoder: AccessTokenDecoder) -> None:
    with pytest.raises(AuthenticationError) as exc:
        decoder.decode(_token(exp=int(time.time()) - 10))

    assert exc.value.status_code == 401
    assert "expired" in str(exc.value)


def test_token_signed_with_other_secret_is_401(decoder: AccessTokenDecoder) -> None:
    with pytest.raises(AuthenticationError) as exc:
        decoder.decode(_token(secret=b"another-secret-of-sufficient-len"))

    assert exc.value.status_code == 401


def test_garbage_token_is_401(decoder: AccessTokenDecoder) -> None:
    with pytest.raises(AuthenticationError) as exc:
        decoder.decode("not.a.jwt")

    assert exc.value.status_code == 401


def test_refresh_token_is_rejected(decoder: AccessTokenDecoder) -> None:
    with pytest.raises(AuthenticationError, match="token type"):
        decoder.decode(_token(type="REFRESH"))


@pytest.mark.parametrize("missing", ["sub", "userId", "role"])
def test_missing_claims_are_rejected(decoder: AccessTokenDecoder, missing: str) -> None:
    with pytest.raises(AuthenticationError, match="required claims"):
        decoder.decode(_token(**{missing: None}))


def test_alg_none_token_is_rejected(decoder: AccessTokenDecoder) -> None:
    forged = jwt.encode({"sub": "x", "userId": "y", "role": "ADMIN"}, key="", algorithm="none")

    with pytest.raises(AuthenticationError):
        decoder.decode(forged)


def test_misconfigured_secret_is_401() -> None:
    decoder = AccessTokenDecoder(JwtSecret("%%% not base64", environment="test"))

    with pytest.raises(AuthenticationError, match="misconfigured"):
        decoder.decode(_token())


def test_empty_secret_falls_back_to_dev_key_outside_production() -> None:
    decoder = AccessTokenDecoder(JwtSecret("", environment="development"))

    assert decoder.decode(_token(secret=b"dev")).role == "MANAGER"


def test_empty_secret_is_an_error_in_production() -> None:
    with pytest.raises(RuntimeError, match="JWT_SECRET_BASE64"):
        JwtSecret("", environment="production").key()


# ---- through the real FastAPI dependency chain (no ``require_auth`` override) --------


def _container_token(**overrides: Any) -> str:
    """Signed with the same secret the application container was configured with."""
    settings = get_settings()
    secret = JwtSecret(settings.jwt_secret_base64, environment=settings.environment)
    return _token(secret=secret.key(), **overrides)


@pytest.mark.asyncio
async def test_api_without_authorization_header_is_401(anonymous_client) -> None:
    response = await anonymous_client.get(f"/readme/services/{uuid.uuid4()}/settings")

    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHORIZED"


@pytest.mark.asyncio
async def test_api_with_invalid_token_is_401(anonymous_client) -> None:
    response = await anonymous_client.get(
        f"/readme/services/{uuid.uuid4()}/settings",
        headers={"Authorization": "Bearer not.a.jwt"},
    )

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_api_with_expired_token_is_401(anonymous_client) -> None:
    token = _container_token(exp=int(time.time()) - 60)

    response = await anonymous_client.get(
        f"/readme/services/{uuid.uuid4()}/settings",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_api_non_bearer_scheme_is_401(anonymous_client) -> None:
    response = await anonymous_client.get(
        f"/readme/services/{uuid.uuid4()}/settings",
        headers={"Authorization": "Basic dXNlcjpwYXNz"},
    )

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_api_valid_token_without_admin_role_is_403_on_settings_update(
    anonymous_client,
) -> None:
    token = _container_token(role="MEMBER")

    response = await anonymous_client.put(
        f"/readme/services/{uuid.uuid4()}/settings",
        headers={"Authorization": f"Bearer {token}"},
        json={"enabled": False},
    )

    assert response.status_code == 403
    assert response.json()["code"] == "FORBIDDEN"


@pytest.mark.asyncio
async def test_api_valid_token_reaches_handler(anonymous_client) -> None:
    token = _container_token(role="MEMBER")

    response = await anonymous_client.get(
        f"/readme/services/{uuid.uuid4()}/settings",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code != 401
    assert response.status_code != 403
