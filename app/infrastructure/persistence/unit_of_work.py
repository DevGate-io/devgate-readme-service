"""SQLAlchemy unit of work: one session, its repositories and the transaction."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.errors import PersistenceConflictError
from app.infrastructure.persistence.repositories import (
    SqlAlchemyGenerationEventRepository,
    SqlAlchemyGenerationRepository,
    SqlAlchemyLlmCacheRepository,
    SqlAlchemyMetricsRepository,
    SqlAlchemyProviderRepository,
    SqlAlchemyPushEventRepository,
    SqlAlchemySettingsRepository,
    SqlAlchemyTemplateRepository,
)


class SqlAlchemyUnitOfWork:
    """Implements ``UnitOfWork``; integrity violations surface as a domain conflict."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self.generations = SqlAlchemyGenerationRepository(session)
        self.generation_events = SqlAlchemyGenerationEventRepository(session)
        self.settings = SqlAlchemySettingsRepository(session)
        self.push_events = SqlAlchemyPushEventRepository(session)
        self.templates = SqlAlchemyTemplateRepository(session)
        self.providers = SqlAlchemyProviderRepository(session)
        self.llm_cache = SqlAlchemyLlmCacheRepository(session)
        self.metrics = SqlAlchemyMetricsRepository(session)

    async def flush(self) -> None:
        try:
            await self._session.flush()
        except IntegrityError as exc:
            raise PersistenceConflictError(str(exc.orig)) from exc

    async def commit(self) -> None:
        try:
            await self._session.commit()
        except IntegrityError as exc:
            raise PersistenceConflictError(str(exc.orig)) from exc

    async def rollback(self) -> None:
        await self._session.rollback()

    async def refresh(self, entity: object) -> None:
        await self._session.refresh(entity)


class SqlAlchemyUnitOfWorkFactory:
    """Implements ``UnitOfWorkFactory``: a fresh session per unit of work."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    @asynccontextmanager
    async def __call__(self) -> AsyncIterator[SqlAlchemyUnitOfWork]:
        async with self._session_factory() as session:
            yield SqlAlchemyUnitOfWork(session)
