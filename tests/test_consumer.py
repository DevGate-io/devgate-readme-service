import json
import uuid

import pytest

from app.domain.errors import TaskPublishError
from app.infrastructure.messaging import ScmPushConsumer, ScmQueueBinding

BINDING = ScmQueueBinding(
    amqp_url="amqp://guest:guest@localhost/",
    exchange="scm.events",
    routing_key="scm.push",
    queue="q",
)


def _body(**overrides) -> bytes:
    message = {
        "eventId": "evt-1",
        "deliveryId": "delivery-1",
        "provider": "github",
        "integrationId": str(uuid.uuid4()),
        "repository": {"fullName": "acme/payments-api"},
        "ref": "refs/heads/main",
        "branch": "main",
        "before": "0" * 40,
        "after": "a" * 40,
    }
    message.update(overrides)
    return json.dumps(message).encode()


class FakeMessage:
    def __init__(self, body: bytes, *, redelivered: bool = False) -> None:
        self.body = body
        self.redelivered = redelivered
        self.outcome: str | None = None
        self.requeue: bool | None = None

    async def ack(self) -> None:
        self.outcome = "ack"

    async def nack(self, requeue: bool = True) -> None:
        self.outcome, self.requeue = "nack", requeue

    async def reject(self, requeue: bool = False) -> None:
        self.outcome, self.requeue = "reject", requeue


class FakePushService:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.processed = []

    async def process(self, payload) -> None:
        if self.error is not None:
            raise self.error
        self.processed.append(payload)


def _consumer(service: FakePushService) -> ScmPushConsumer:
    return ScmPushConsumer(service, BINDING)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_valid_message_is_processed_and_acked() -> None:
    service = FakePushService()
    message = FakeMessage(_body())

    await _consumer(service)._handle(message)  # type: ignore[arg-type]

    assert message.outcome == "ack"
    assert len(service.processed) == 1
    assert service.processed[0].after == "a" * 40
    assert service.processed[0].repository.full_name == "acme/payments-api"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [b"not json at all", b"{}", b'{"eventId": "x"}', _body(integrationId="not-a-uuid"), b""],
)
async def test_malformed_message_is_rejected_without_requeue(body: bytes) -> None:
    service = FakePushService()
    message = FakeMessage(body)

    await _consumer(service)._handle(message)  # type: ignore[arg-type]

    assert message.outcome == "reject"
    assert message.requeue is False
    assert service.processed == []


@pytest.mark.asyncio
async def test_first_processing_failure_is_requeued() -> None:
    service = FakePushService(error=TaskPublishError("broker is down"))
    message = FakeMessage(_body(), redelivered=False)

    await _consumer(service)._handle(message)  # type: ignore[arg-type]

    assert message.outcome == "nack"
    assert message.requeue is True


@pytest.mark.asyncio
async def test_redelivered_failure_is_rejected_not_requeued_forever() -> None:
    service = FakePushService(error=RuntimeError("db is down"))
    message = FakeMessage(_body(), redelivered=True)

    await _consumer(service)._handle(message)  # type: ignore[arg-type]

    assert message.outcome == "reject"
    assert message.requeue is False


@pytest.mark.asyncio
async def test_processing_failure_does_not_crash_the_consumer_loop() -> None:
    service = FakePushService(error=RuntimeError("boom"))
    consumer = _consumer(service)

    for _ in range(3):
        await consumer._handle(FakeMessage(_body()))  # type: ignore[arg-type]
