import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.application.services.generation.aborts import StepFailed, StepSkipped
from app.application.services.generation.journal import SqlGenerationJournal
from app.domain.models import (
    GenerationCommit,
    GenerationEvent,
    GenerationExecution,
    GenerationReview,
    ReadmeGeneration,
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
