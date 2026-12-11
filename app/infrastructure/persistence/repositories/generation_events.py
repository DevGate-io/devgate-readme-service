"""Append-only generation event queries."""

import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models import GenerationEvent


class SqlAlchemyGenerationEventRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, event: GenerationEvent) -> None:
        self._session.add(event)

    async def list_for_generation(
        self, generation_id: uuid.UUID, *, limit: int
    ) -> Sequence[GenerationEvent]:
        query = (
            select(GenerationEvent)
            .where(GenerationEvent.generation_id == generation_id)
            .order_by(GenerationEvent.created_at.asc(), GenerationEvent.id.asc())
            .limit(limit)
        )
        return list((await self._session.scalars(query)).all())
