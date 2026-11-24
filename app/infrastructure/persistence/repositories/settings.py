"""README settings queries."""

import uuid
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models import ReadmeSettings


class SqlAlchemySettingsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(
        self, settings_id: uuid.UUID, *, for_update: bool = False
    ) -> ReadmeSettings | None:
        stmt = select(ReadmeSettings).where(ReadmeSettings.id == settings_id)
        return await self._session.scalar(stmt.with_for_update() if for_update else stmt)

    async def get_by_service(
        self, service_id: uuid.UUID, *, for_update: bool = False
    ) -> ReadmeSettings | None:
        stmt = select(ReadmeSettings).where(ReadmeSettings.service_id == service_id)
        return await self._session.scalar(stmt.with_for_update() if for_update else stmt)

    async def reload(self, settings_id: uuid.UUID) -> ReadmeSettings | None:
        return await self._session.scalar(
            select(ReadmeSettings)
            .where(ReadmeSettings.id == settings_id)
            .execution_options(populate_existing=True)
        )

    async def list_for_repository(
        self, integration_id: uuid.UUID, repo_full_name: str
    ) -> Sequence[ReadmeSettings]:
        return (
            await self._session.scalars(
                select(ReadmeSettings).where(
                    ReadmeSettings.integration_id == integration_id,
                    func.lower(ReadmeSettings.repo_full_name) == repo_full_name.lower(),
                )
            )
        ).all()

    def add(self, settings: ReadmeSettings) -> None:
        self._session.add(settings)
