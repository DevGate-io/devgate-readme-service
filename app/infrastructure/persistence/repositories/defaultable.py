"""Templates and LLM providers share one shape: soft-deletable rows with one default."""

import uuid
from collections.abc import Sequence

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models import LlmProvider, ReadmeTemplate


class _DefaultableRepository[EntityT: (ReadmeTemplate, LlmProvider)]:
    """Template Method base: subclasses only bind the mapped entity class."""

    entity: type[EntityT]

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, entity_id: uuid.UUID) -> EntityT | None:
        return await self._session.get(self.entity, entity_id)

    async def get_active(self, entity_id: uuid.UUID) -> EntityT | None:
        row = await self.get(entity_id)
        return row if row is not None and row.is_active else None

    async def find_default(self) -> EntityT | None:
        return await self._session.scalar(
            select(self.entity)
            .where(self.entity.is_default.is_(True), self.entity.is_active.is_(True))
            .order_by(self.entity.updated_at.desc())
            .limit(1)
        )

    async def list_all(self, *, include_inactive: bool) -> Sequence[EntityT]:
        stmt = select(self.entity)
        if not include_inactive:
            stmt = stmt.where(self.entity.is_active.is_(True))
        return (
            await self._session.scalars(
                stmt.order_by(self.entity.is_default.desc(), self.entity.name)
            )
        ).all()

    async def name_taken(self, name: str, *, exclude_id: uuid.UUID | None = None) -> bool:
        stmt = select(self.entity.id).where(self.entity.name == name)
        if exclude_id is not None:
            stmt = stmt.where(self.entity.id != exclude_id)
        return await self._session.scalar(stmt) is not None

    async def clear_default(self) -> None:
        await self._session.execute(update(self.entity).values(is_default=False))

    def add(self, row: EntityT) -> None:
        self._session.add(row)


class SqlAlchemyTemplateRepository(_DefaultableRepository[ReadmeTemplate]):
    entity = ReadmeTemplate


class SqlAlchemyProviderRepository(_DefaultableRepository[LlmProvider]):
    entity = LlmProvider
