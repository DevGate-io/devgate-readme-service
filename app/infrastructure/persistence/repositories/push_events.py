"""Push events and their per-service targets."""

import uuid
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models import PushEvent, PushEventTarget


class SqlAlchemyPushEventRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_delivery(
        self,
        *,
        delivery_id: str | None,
        integration_id: uuid.UUID,
        repo_full_name: str,
        ref: str,
        after_sha: str,
    ) -> PushEvent | None:
        """By delivery id first, then by the natural key of the push."""
        if delivery_id:
            event = await self._session.scalar(
                select(PushEvent).where(PushEvent.delivery_id == delivery_id)
            )
            if event is not None:
                return event
        return await self._session.scalar(
            select(PushEvent).where(
                PushEvent.integration_id == integration_id,
                PushEvent.repo_full_name == repo_full_name,
                PushEvent.ref == ref,
                PushEvent.after_sha == after_sha,
            )
        )

    async def latest_for_commit(self, repo_full_name: str, after_sha: str) -> PushEvent | None:
        return await self._session.scalar(
            select(PushEvent)
            .where(
                PushEvent.repo_full_name == repo_full_name,
                PushEvent.after_sha == after_sha,
            )
            .order_by(PushEvent.created_at.desc())
            .limit(1)
        )

    def add(self, event: PushEvent) -> None:
        self._session.add(event)

    async def search(
        self,
        *,
        repo: str | None,
        service_id: uuid.UUID | None,
        target_status: str | None,
        limit: int,
        offset: int,
    ) -> Sequence[PushEvent]:
        stmt = select(PushEvent).order_by(PushEvent.created_at.desc()).limit(limit).offset(offset)
        if repo:
            stmt = stmt.where(func.lower(PushEvent.repo_full_name) == repo.lower())
        if service_id or target_status:
            target_filters = []
            if service_id:
                target_filters.append(PushEventTarget.service_id == service_id)
            if target_status:
                target_filters.append(PushEventTarget.status == target_status)
            event_ids = select(PushEventTarget.push_event_id).where(*target_filters)
            stmt = stmt.where(PushEvent.id.in_(event_ids))
        return (await self._session.scalars(stmt)).all()

    async def targets_for(self, event_ids: Sequence[uuid.UUID]) -> Sequence[PushEventTarget]:
        return (
            await self._session.scalars(
                select(PushEventTarget).where(PushEventTarget.push_event_id.in_(event_ids))
            )
        ).all()

    async def get_target(self, target_id: uuid.UUID) -> PushEventTarget | None:
        return await self._session.get(PushEventTarget, target_id)

    async def find_target(
        self, push_event_id: uuid.UUID, service_id: uuid.UUID
    ) -> PushEventTarget | None:
        return await self._session.scalar(
            select(PushEventTarget).where(
                PushEventTarget.push_event_id == push_event_id,
                PushEventTarget.service_id == service_id,
            )
        )

    async def target_for_generation(self, generation_id: uuid.UUID) -> PushEventTarget | None:
        return await self._session.scalar(
            select(PushEventTarget).where(PushEventTarget.generation_id == generation_id)
        )

    def add_target(self, target: PushEventTarget) -> None:
        self._session.add(target)
