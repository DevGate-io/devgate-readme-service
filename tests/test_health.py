import pytest


async def _ok() -> None:
    return None


def _failing(message: str):
    async def probe() -> None:
        raise ConnectionError(message)

    return probe


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/readme/health", "/health"])
async def test_health_is_public(anonymous_client, path) -> None:
    response = await anonymous_client.get(path)

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["service"] == "devgate-readme-service"


@pytest.mark.asyncio
async def test_ready_when_database_and_broker_are_up(anonymous_client, container, monkeypatch):
    monkeypatch.setattr(container.broker_probe, "ping", _ok)

    response = await anonymous_client.get("/readme/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"database": "ok", "rabbitmq": "ok"}}


@pytest.mark.asyncio
async def test_not_ready_when_broker_is_down(anonymous_client, container, monkeypatch):
    monkeypatch.setattr(container.broker_probe, "ping", _failing("rabbit down"))

    response = await anonymous_client.get("/readme/ready")

    assert response.status_code == 503
    assert response.json() == {
        "status": "degraded",
        "checks": {"database": "ok", "rabbitmq": "failed"},
    }


@pytest.mark.asyncio
async def test_not_ready_when_database_is_down(anonymous_client, container, monkeypatch):
    monkeypatch.setattr(container.broker_probe, "ping", _ok)
    monkeypatch.setattr(container.database, "ping", _failing("pg down"))

    response = await anonymous_client.get("/readme/ready")

    assert response.status_code == 503
    assert response.json()["checks"] == {"database": "failed", "rabbitmq": "ok"}


@pytest.mark.asyncio
async def test_readiness_does_not_leak_error_details(anonymous_client, container, monkeypatch):
    monkeypatch.setattr(container.broker_probe, "ping", _failing("amqp://user:secret@rabbit"))

    response = await anonymous_client.get("/readme/ready")

    assert "secret" not in response.text
