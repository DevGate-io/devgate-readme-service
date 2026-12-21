import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.application.services.audit_trail import AuditTrail
from app.application.services.generation import (
    GenerationDispatcher,
    GenerationOrder,
    GenerationOutcomes,
)
from app.application.services.generation.aborts import StepFailed, StepSkipped
from app.application.services.generation.journal import SqlGenerationJournal
from app.domain.errors import GenerationError, GenerationLocked
from app.domain.models import (
    GenerationCommit,
    GenerationEvent,
    GenerationExecution,
    GenerationReview,
    ReadmeGeneration,
    ReadmeSettings,
)
from app.infrastructure.persistence import SqlAlchemyUnitOfWorkFactory


async def _generation(session_factory) -> uuid.UUID:
    generation = ReadmeGeneration(
        service_id=uuid.uuid4(),
        branch="main",
        version=1,
        execution=GenerationExecution(status="queued", trigger="manual"),
        review=GenerationReview(status="none"),
        commit=GenerationCommit(status="none"),
        created_by="admin",
    )
    async with session_factory() as session:
        session.add(generation)
        await session.commit()
        return generation.id


@pytest.mark.asyncio
async def test_repository_adds_and_lists_events_in_order_with_limit(session_factory):
    generation_id = await _generation(session_factory)
    first_at = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    second_at = first_at + timedelta(seconds=1)
    factory = SqlAlchemyUnitOfWorkFactory(session_factory)

    async with factory() as uow:
        uow.generation_events.add(
            GenerationEvent(
                generation_id=generation_id,
                code="worker_started",
                created_at=first_at,
            )
        )
        uow.generation_events.add(
            GenerationEvent(
                generation_id=generation_id,
                code="stage_started",
                stage="context",
                created_at=second_at,
            )
        )
        await uow.commit()

    async with factory() as uow:
        events = await uow.generation_events.list_for_generation(generation_id, limit=10)
        limited = await uow.generation_events.list_for_generation(generation_id, limit=1)

    assert [event.code for event in events] == ["worker_started", "stage_started"]
    assert events[1].stage == "context"
    assert [event.code for event in limited] == ["worker_started"]


@pytest.mark.asyncio
async def test_record_persists_event_and_truncates_long_message(session_factory):
    generation_id = await _generation(session_factory)
    journal = SqlGenerationJournal(SqlAlchemyUnitOfWorkFactory(session_factory))

    await journal.record(generation_id, "failed", level="error", message="x" * 2500)

    async with session_factory() as session:
        event = (await session.scalars(select(GenerationEvent))).one()
    assert (event.code, event.level) == ("failed", "error")
    assert len(event.message or "") == 2000


@pytest.mark.asyncio
async def test_stage_records_started_and_finished_with_duration(session_factory):
    generation_id = await _generation(session_factory)
    journal = SqlGenerationJournal(SqlAlchemyUnitOfWorkFactory(session_factory))

    async with journal.stage(generation_id, "context"):
        pass

    async with session_factory() as session:
        events = (await session.scalars(select(GenerationEvent))).all()
    assert [event.code for event in events] == ["stage_started", "stage_finished"]
    assert events[0].stage == events[1].stage == "context"
    assert events[1].details["duration_ms"] >= 0


@pytest.mark.asyncio
async def test_stage_skipped_does_not_record_stage_failed(session_factory):
    generation_id = await _generation(session_factory)
    journal = SqlGenerationJournal(SqlAlchemyUnitOfWorkFactory(session_factory))

    with pytest.raises(StepSkipped):
        async with journal.stage(generation_id, "finalize"):
            raise StepSkipped("superseded")

    async with session_factory() as session:
        events = (await session.scalars(select(GenerationEvent))).all()
    assert [event.code for event in events] == ["stage_started", "stage_finished"]
    assert events[1].details["aborted"] is True
    assert events[1].details["reason"] == "superseded"
    assert all(event.level != "error" for event in events)


@pytest.mark.asyncio
async def test_stage_failure_records_error_and_propagates(session_factory):
    generation_id = await _generation(session_factory)
    journal = SqlGenerationJournal(SqlAlchemyUnitOfWorkFactory(session_factory))

    with pytest.raises(StepFailed):
        async with journal.stage(generation_id, "compose"):
            raise StepFailed("llm_failed", "ollama unreachable")

    async with session_factory() as session:
        event = (await session.scalars(select(GenerationEvent))).all()[-1]
    assert event.code == "stage_failed"
    assert event.level == "error"
    assert event.message == "ollama unreachable"
    assert event.details["error_type"] == "StepFailed"


@pytest.mark.asyncio
async def test_record_swallows_persistence_error():
    class BrokenFactory:
        def __call__(self):
            raise RuntimeError("db down")

    journal = SqlGenerationJournal(BrokenFactory())  # type: ignore[arg-type]
    await journal.record(uuid.uuid4(), "worker_started")  # не должно бросить


async def _queued_generation(container) -> uuid.UUID:
    async with container.uow_factory() as uow:
        settings = ReadmeSettings(
            service_id=uuid.uuid4(),
            integration_id=uuid.uuid4(),
            repo_full_name="acme/payments-api",
            branch="main",
            output_path="README.md",
            enabled=True,
            created_by="admin",
            updated_by="admin",
        )
        uow.settings.add(settings)
        await uow.flush()
        generation = await container.generation_factory.create(
            uow, settings.id, GenerationOrder.manual("admin")
        )
        await uow.commit()
        return generation.id


@pytest.mark.asyncio
async def test_dispatcher_records_published_task(container):
    generation_id = await _queued_generation(container)

    await container.dispatcher.dispatch(generation_id)

    assert [event["code"] for event in container.journal.events] == ["task_published"]


@pytest.mark.asyncio
async def test_dispatcher_records_publish_failure_without_duplicate_failed(container):
    class FailingQueue:
        async def enqueue_generation(self, _generation_id):
            raise RuntimeError("broker down")

    generation_id = await _queued_generation(container)
    dispatcher = GenerationDispatcher(
        FailingQueue(),
        container.uow_factory,
        container.journal,
        AuditTrail(container.adapters.audit),
    )

    with pytest.raises(GenerationError):
        await dispatcher.dispatch(generation_id, mark_failed=True)

    assert [event["code"] for event in container.journal.events] == ["task_publish_failed"]
    async with container.uow_factory() as uow:
        generation = await uow.generations.get(generation_id)
    assert generation is not None
    assert generation.execution.status == "failed"


@pytest.mark.asyncio
async def test_runner_records_worker_started_and_internal_failure(container, monkeypatch):
    generation_id = await _queued_generation(container)

    async def boom(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(container.generation_runner._pipeline, "execute", boom)

    await container.generation_runner.run(generation_id)

    assert [event["code"] for event in container.journal.events] == [
        "worker_started",
        "failed",
    ]
    assert container.journal.events[1]["details"]["reason"] == "internal_error"


@pytest.mark.asyncio
async def test_outcomes_skip_records_terminal_event(container):
    generation_id = await _queued_generation(container)
    outcomes = GenerationOutcomes(AuditTrail(container.adapters.audit), container.journal)

    async with container.uow_factory() as uow:
        generation = await uow.generations.get(generation_id)
        assert generation is not None
        await outcomes.skip(uow, generation, "superseded")

    assert container.journal.events[-1]["code"] == "skipped"
    assert container.journal.events[-1]["details"] == {"reason": "superseded"}
    assert container.journal.events[-1]["level"] == "warning"


@pytest.mark.asyncio
async def test_runner_records_busy_lock(container, monkeypatch):
    generation_id = await _queued_generation(container)

    async def busy(_lock_key):
        return None

    monkeypatch.setattr(container.generation_runner._locks, "try_acquire", busy)

    with pytest.raises(GenerationLocked):
        await container.generation_runner.run(generation_id)

    assert [event["code"] for event in container.journal.events] == [
        "worker_started",
        "lock_busy",
    ]


@pytest.mark.asyncio
async def test_events_endpoint_returns_ordered_events_and_limit(api_client, session_factory):
    generation_id = await _generation(session_factory)
    first_at = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    async with session_factory() as session:
        session.add_all(
            [
                GenerationEvent(
                    generation_id=generation_id,
                    code="worker_started",
                    created_at=first_at,
                ),
                GenerationEvent(
                    generation_id=generation_id,
                    code="stage_started",
                    stage="context",
                    created_at=first_at + timedelta(seconds=1),
                ),
            ]
        )
        await session.commit()

    response = await api_client.get(f"/readme/generations/{generation_id}/events")

    assert response.status_code == 200
    body = response.json()
    assert [item["code"] for item in body] == ["worker_started", "stage_started"]
    assert body[1]["stage"] == "context"
    assert body[0]["createdAt"]

    limited = await api_client.get(
        f"/readme/generations/{generation_id}/events", params={"limit": 1}
    )
    assert [item["code"] for item in limited.json()] == ["worker_started"]


@pytest.mark.asyncio
async def test_events_endpoint_404_and_400(api_client):
    missing = await api_client.get(f"/readme/generations/{uuid.uuid4()}/events")
    assert missing.status_code == 404
    invalid = await api_client.get("/readme/generations/not-a-uuid/events")
    assert invalid.status_code == 400


@pytest.mark.asyncio
async def test_events_endpoint_returns_empty_list_for_old_generation(api_client, session_factory):
    generation_id = await _generation(session_factory)
    response = await api_client.get(f"/readme/generations/{generation_id}/events")
    assert response.status_code == 200
    assert response.json() == []
