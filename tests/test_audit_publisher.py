import json
import re
import uuid
from unittest.mock import AsyncMock

import pytest

from app.application.ports import AuditEvent
from app.domain.constants import SYSTEM_ACTOR
from app.infrastructure.messaging import RabbitAuditPublisher


def _event(**overrides) -> AuditEvent:
    values = {
        "action": "readme.generated",
        "actor_id": "11111111-1111-4111-8111-111111111111",
        "target_type": "service",
        "target_id": uuid.UUID("22222222-2222-4222-8222-222222222222"),
        "target_label": "Payments API",
        "payload": {"generationId": "g-1", "version": 3, "committed": False},
    }
    values.update(overrides)
    return AuditEvent(**values)


def test_serialize_matches_audit_service_contract() -> None:
    body = RabbitAuditPublisher.serialize(_event())

    assert body["action"] == "readme.generated"
    assert body["actorId"] == "11111111-1111-4111-8111-111111111111"
    assert body["target"] == {
        "type": "service",
        "id": "22222222-2222-4222-8222-222222222222",
        "label": "Payments API",
    }
    # audit-service reads ``payload`` as a JSON *string*
    assert isinstance(body["payload"], str)
    assert json.loads(body["payload"]) == {"generationId": "g-1", "version": 3, "committed": False}


def test_created_at_is_local_date_time_without_offset() -> None:
    created_at = RabbitAuditPublisher.serialize(_event())["createdAt"]

    # Kotlin LocalDateTime cannot deserialize "Z" / "+00:00"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}", created_at)


@pytest.mark.parametrize("actor", ["admin@devgate.local", "", "not-a-uuid"])
def test_non_uuid_actor_falls_back_to_system_actor(actor: str) -> None:
    assert RabbitAuditPublisher.serialize(_event(actor_id=actor))["actorId"] == SYSTEM_ACTOR


def test_payload_keeps_non_ascii_readable() -> None:
    body = RabbitAuditPublisher.serialize(_event(payload={"reason": "ошибка"}))

    assert "ошибка" in body["payload"]


@pytest.mark.parametrize("direct", [True, False])
async def test_publish_uses_separate_routing_for_direct_notification(monkeypatch, direct) -> None:
    notification_id = uuid.uuid4() if direct else None
    exchange = AsyncMock()
    connection = AsyncMock()
    connection.channel.return_value.declare_exchange.return_value = exchange
    monkeypatch.setattr(
        "app.infrastructure.messaging.audit.aio_pika.connect_robust",
        AsyncMock(return_value=connection),
    )

    await RabbitAuditPublisher("amqp://localhost/").publish(
        _event(notification_id=notification_id)
    )

    exchange.publish.assert_awaited_once()
    published = exchange.publish.await_args
    assert published.kwargs["routing_key"] == (
        "readme.notification" if direct else "audit.routingKey"
    )
    body = json.loads(published.args[0].body)
    if notification_id is not None:
        assert body["notificationId"] == str(notification_id)
    else:
        assert "notificationId" not in body


@pytest.mark.asyncio
async def test_publish_failure_is_swallowed(monkeypatch) -> None:
    """Audit is best-effort: an unreachable broker must never fail a generation."""

    async def refuse(_url: str):
        raise ConnectionRefusedError("broker down")

    monkeypatch.setattr("app.infrastructure.messaging.audit.aio_pika.connect_robust", refuse)

    await RabbitAuditPublisher("amqp://localhost/").publish(_event())
