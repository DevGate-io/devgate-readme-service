import uuid
from datetime import UTC, datetime, timedelta

import pytest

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
