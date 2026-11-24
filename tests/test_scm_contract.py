"""Wire contract with integration-service (``scm.events`` / ``scm.push``).

``tests/fixtures/scm_push_message.json`` is a copy of the golden file that
``ScmPushMessageContractTest`` (Kotlin) checks the publisher against, so the two services
cannot drift apart unnoticed. Change both together.
"""

import json
import uuid
from pathlib import Path

import pytest

from app.application.dto.scm import ScmPushMessage
from app.infrastructure.messaging import ScmPushConsumer, ScmQueueBinding

GOLDEN = Path(__file__).parent / "fixtures" / "scm_push_message.json"


def _golden() -> bytes:
    return GOLDEN.read_bytes()


def test_golden_message_parses_into_the_listener_dto() -> None:
    message = ScmPushMessage.model_validate_json(_golden())

    assert message.event_id == "delivery-1"
    assert message.delivery_id == "delivery-1"
    assert message.provider == "github"
    assert message.integration_id == uuid.UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
    assert message.repository.full_name == "acme/payments-api"
    assert message.repository.html_url == "https://github.com/acme/payments-api"
    assert message.repository.default_branch == "main"
    assert message.repository.private is True
    assert message.ref == "refs/heads/main"
    assert message.branch == "main"
    assert message.before == "a1b2c3d4a1b2c3d4a1b2c3d4a1b2c3d4a1b2c3d4"
    assert message.after == "c3d4e5f6c3d4e5f6c3d4e5f6c3d4e5f6c3d4e5f6"
    assert (message.forced, message.deleted, message.truncated) == (False, False, False)
    assert message.received_at == "2026-10-23T10:00:01Z"


def test_golden_actors_and_commits_are_mapped() -> None:
    message = ScmPushMessage.model_validate_json(_golden())

    assert message.pusher is not None
    assert (message.pusher.name, message.pusher.email, message.pusher.login) == (
        "Ivan",
        "ivan@acme.dev",
        None,
    )
    assert message.sender is not None and message.sender.login == "ivan"

    assert len(message.commits) == 1
    commit = message.commits[0]
    assert commit.message == "feat: add refund endpoint"
    assert commit.timestamp == "2026-10-23T10:00:00Z"
    assert commit.author is not None and commit.author.email == "ivan@acme.dev"
    assert commit.modified == ["src/api/refunds.py", "pyproject.toml"]
    assert commit.added == [] and commit.removed == []

    assert message.head_commit is not None
    assert message.head_commit.id == message.after
    assert message.head_commit.author is None


def test_every_golden_field_is_known_to_the_dto() -> None:
    """A field added on the Kotlin side must be added to the DTO (or consciously ignored)."""
    raw = json.loads(_golden())
    dumped = ScmPushMessage.model_validate_json(_golden()).model_dump(by_alias=True)

    assert set(raw) <= set(dumped)
    assert set(raw["repository"]) <= set(dumped["repository"])
    assert set(raw["commits"][0]) <= set(dumped["commits"][0])
    assert set(raw["pusher"]) <= set(dumped["pusher"])


@pytest.mark.asyncio
async def test_consumer_accepts_the_golden_message() -> None:
    class Service:
        def __init__(self) -> None:
            self.processed: list[ScmPushMessage] = []

        async def process(self, payload: ScmPushMessage) -> None:
            self.processed.append(payload)

    class Message:
        body = _golden()
        redelivered = False
        outcome: str | None = None

        async def ack(self) -> None:
            self.outcome = "ack"

        async def reject(self, requeue: bool = False) -> None:
            self.outcome = "reject"

        async def nack(self, requeue: bool = True) -> None:
            self.outcome = "nack"

    service = Service()
    consumer = ScmPushConsumer(service, ScmQueueBinding("amqp://x", "scm.events", "scm.push", "q"))  # type: ignore[arg-type]
    message = Message()

    await consumer._handle(message)  # type: ignore[arg-type]

    assert message.outcome == "ack"
    assert [m.after for m in service.processed] == ["c3d4e5f6c3d4e5f6c3d4e5f6c3d4e5f6c3d4e5f6"]
