"""Read side of generations for the API."""

import uuid

from app.application.dto.generations import (
    CurrentReadmeResponse,
    GenerationEventResponse,
    GenerationResponse,
    GenerationSummary,
)
from app.application.mappers import (
    current_readme_response,
    generation_event_response,
    generation_response,
    generation_summary,
)
from app.application.ports import UnitOfWork
from app.domain.errors import NotFoundError
from app.domain.models import ReadmeGeneration


class GenerationQueryService:
    async def current_readme(
        self, uow: UnitOfWork, service_id: uuid.UUID
    ) -> CurrentReadmeResponse:
        """Only a README that reached the repository, never a pending review draft."""
        row = await uow.generations.latest_published(service_id)
        if row is None:
            raise NotFoundError("README has not been generated yet")
        return current_readme_response(service_id, row)

    async def list_generations(
        self, uow: UnitOfWork, service_id: uuid.UUID, *, limit: int = 20, offset: int = 0
    ) -> list[GenerationSummary]:
        rows = await uow.generations.list_for_service(service_id, limit=limit, offset=offset)
        return [generation_summary(row) for row in rows]

    async def count_generations(self, uow: UnitOfWork, service_id: uuid.UUID) -> int:
        return await uow.generations.count_for_service(service_id)

    async def get(self, uow: UnitOfWork, generation_id: uuid.UUID) -> GenerationResponse:
        return generation_response(await self._load(uow, generation_id))

    async def diff(self, uow: UnitOfWork, generation_id: uuid.UUID) -> str:
        document = (await self._load(uow, generation_id)).document
        return document.diff or "" if document is not None else ""

    async def events(
        self, uow: UnitOfWork, generation_id: uuid.UUID, *, limit: int = 200
    ) -> list[GenerationEventResponse]:
        await self._load(uow, generation_id)
        rows = await uow.generation_events.list_for_generation(generation_id, limit=limit)
        return [generation_event_response(row) for row in rows]

    @staticmethod
    async def _load(uow: UnitOfWork, generation_id: uuid.UUID) -> ReadmeGeneration:
        row = await uow.generations.get(generation_id)
        if row is None:
            raise NotFoundError("generation not found")
        return row
