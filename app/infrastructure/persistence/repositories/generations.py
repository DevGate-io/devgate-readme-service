"""Generation aggregate queries (state lives in 1:1 child tables)."""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models import (
    GenerationCommit,
    GenerationDocument,
    GenerationExecution,
    GenerationReview,
    ReadmeGeneration,
)


class SqlAlchemyGenerationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, generation_id: uuid.UUID) -> ReadmeGeneration | None:
        return await self._session.get(ReadmeGeneration, generation_id)

    async def execution_status(
        self, generation_id: uuid.UUID, *, for_update: bool = False
    ) -> str | None:
        query = select(GenerationExecution.status).where(
            GenerationExecution.generation_id == generation_id
        )
        if for_update:
            query = query.with_for_update()
        return await self._session.scalar(query)

    def add(self, generation: ReadmeGeneration) -> None:
        self._session.add(generation)

    async def next_version(self, service_id: uuid.UUID, branch: str) -> int:
        current = await self._session.scalar(
            select(func.coalesce(func.max(ReadmeGeneration.version), 0)).where(
                ReadmeGeneration.service_id == service_id,
                ReadmeGeneration.branch == branch,
            )
        )
        return int(current or 0) + 1

    async def newer_exists(self, generation: ReadmeGeneration) -> bool:
        newer = await self._session.scalar(
            select(ReadmeGeneration.id)
            .where(
                ReadmeGeneration.service_id == generation.service_id,
                ReadmeGeneration.branch == generation.branch,
                ReadmeGeneration.version > generation.version,
                ReadmeGeneration.id != generation.id,
            )
            .limit(1)
        )
        return newer is not None

    async def supersede_older(self, generation: ReadmeGeneration) -> None:
        target_ids = (
            await self._session.scalars(
                select(ReadmeGeneration.id)
                .join(ReadmeGeneration.execution)
                .join(ReadmeGeneration.commit)
                .join(ReadmeGeneration.document)
                .where(
                    ReadmeGeneration.service_id == generation.service_id,
                    ReadmeGeneration.branch == generation.branch,
                    ReadmeGeneration.version < generation.version,
                    ReadmeGeneration.id != generation.id,
                    GenerationExecution.status.in_(("succeeded", "failed")),
                    GenerationCommit.status.in_(("none", "failed")),
                    GenerationDocument.content.is_not(None),
                )
            )
        ).all()
        if not target_ids:
            return
        now = datetime.now(UTC)
        await self._session.execute(
            update(GenerationExecution)
            .where(GenerationExecution.generation_id.in_(target_ids))
            .values(status="skipped", skip_reason="superseded", finished_at=now)
        )
        await self._session.execute(
            update(GenerationCommit)
            .where(GenerationCommit.generation_id.in_(target_ids))
            .values(status="skipped")
        )
        await self._session.execute(
            update(GenerationReview)
            .where(GenerationReview.generation_id.in_(target_ids))
            .values(status="superseded")
        )

    async def previous_content_sha(self, generation: ReadmeGeneration) -> str | None:
        value = await self._session.scalar(
            select(GenerationDocument.content_sha256)
            .join(ReadmeGeneration, GenerationDocument.generation_id == ReadmeGeneration.id)
            .where(
                ReadmeGeneration.service_id == generation.service_id,
                ReadmeGeneration.branch == generation.branch,
                ReadmeGeneration.id != generation.id,
                GenerationDocument.content_sha256.is_not(None),
            )
            .order_by(ReadmeGeneration.created_at.desc())
            .limit(1)
        )
        return str(value) if value else None

    async def latest_published(self, service_id: uuid.UUID) -> ReadmeGeneration | None:
        committed = and_(
            ReadmeGeneration.execution.has(GenerationExecution.status == "succeeded"),
            ReadmeGeneration.commit.has(GenerationCommit.status == "committed"),
        )
        unchanged = and_(
            ReadmeGeneration.execution.has(GenerationExecution.status == "skipped"),
            ReadmeGeneration.commit.has(GenerationCommit.status == "skipped"),
            ReadmeGeneration.execution.has(GenerationExecution.skip_reason == "no_changes"),
        )
        return await self._session.scalar(
            select(ReadmeGeneration)
            .where(
                ReadmeGeneration.service_id == service_id,
                ReadmeGeneration.document.has(GenerationDocument.content.is_not(None)),
                or_(committed, unchanged),
            )
            .order_by(ReadmeGeneration.created_at.desc())
            .limit(1)
        )

    async def list_for_service(
        self, service_id: uuid.UUID, *, limit: int, offset: int
    ) -> Sequence[ReadmeGeneration]:
        return (
            await self._session.scalars(
                select(ReadmeGeneration)
                .where(ReadmeGeneration.service_id == service_id)
                .order_by(ReadmeGeneration.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
        ).all()

    async def count_for_service(self, service_id: uuid.UUID) -> int:
        count = await self._session.scalar(
            select(func.count(ReadmeGeneration.id)).where(
                ReadmeGeneration.service_id == service_id
            )
        )
        return int(count or 0)

    async def has_active(self, service_id: uuid.UUID, branch: str) -> bool:
        found = await self._session.scalar(
            select(ReadmeGeneration.id)
            .join(ReadmeGeneration.execution)
            .where(
                ReadmeGeneration.service_id == service_id,
                ReadmeGeneration.branch == branch,
                GenerationExecution.status.in_(("queued", "running")),
            )
            .limit(1)
        )
        return found is not None

    async def last_created_at(self, service_id: uuid.UUID, branch: str) -> datetime | None:
        return await self._session.scalar(
            select(ReadmeGeneration.created_at)
            .where(
                ReadmeGeneration.service_id == service_id,
                ReadmeGeneration.branch == branch,
            )
            .order_by(ReadmeGeneration.created_at.desc())
            .limit(1)
        )

    async def exists_for_source(self, service_id: uuid.UUID, branch: str, source_sha: str) -> bool:
        count = await self._session.scalar(
            select(func.count(ReadmeGeneration.id))
            .join(ReadmeGeneration.execution)
            .where(
                ReadmeGeneration.service_id == service_id,
                ReadmeGeneration.branch == branch,
                GenerationExecution.source_sha == source_sha,
            )
        )
        return bool(count)
