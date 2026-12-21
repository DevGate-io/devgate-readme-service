"""User-initiated generation commands: manual run and retry."""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from app.application.dto.generations import GenerationRequest
from app.application.ports import GenerationJournal, UnitOfWork
from app.application.services.audit_trail import AuditTrail
from app.application.services.generation.dispatcher import GenerationDispatcher
from app.application.services.generation.factory import GenerationFactory
from app.application.services.generation.followup import FollowUpScheduler
from app.application.services.generation.order import GenerationOrder
from app.domain.errors import (
    ConflictError,
    ForbiddenError,
    GenerationError,
    NotFoundError,
    ServiceUnavailableError,
)
from app.domain.models import ReadmeGeneration


class ManualGenerationService:
    """Creates a pending-review draft on demand; ``force``/``commit`` are ADMIN-only."""

    def __init__(
        self,
        factory: GenerationFactory,
        dispatcher: GenerationDispatcher,
        followups: FollowUpScheduler,
        journal: GenerationJournal,
        audit: AuditTrail,
    ) -> None:
        self._followups = followups
        self._factory = factory
        self._dispatcher = dispatcher
        self._journal = journal
        self._audit = audit

    async def start(
        self,
        uow: UnitOfWork,
        service_id: uuid.UUID,
        body: GenerationRequest,
        *,
        actor: str,
        role: str,
    ) -> ReadmeGeneration:
        if body.commit and role != "ADMIN":
            raise ForbiddenError("Only ADMIN can commit a generated README")
        if body.force and role != "ADMIN":
            raise ForbiddenError("Only ADMIN can force a generation")

        settings = await uow.settings.get_by_service(service_id)
        if settings is None:
            raise NotFoundError("README settings not found")
        if not settings.has_repository_target:
            raise ConflictError("repository target is not configured")
        if body.commit and settings.review_required:
            raise ConflictError("review is required; generate a draft and approve it in review")
        if not settings.enabled and not body.force:
            raise ConflictError("README generation is disabled; an ADMIN may use force=true")
        if body.branch is not None and body.branch != settings.branch:
            raise ConflictError(
                "branch override is not supported; change the service branch in settings"
            )
        if (
            body.template_id is not None
            and await uow.templates.get_active(body.template_id) is None
        ):
            raise NotFoundError("template not found")
        if (
            body.provider_id is not None
            and await uow.providers.get_active(body.provider_id) is None
        ):
            raise NotFoundError("provider not found")

        order = GenerationOrder.manual(
            actor,
            commit=body.commit,
            template_id=body.template_id,
            provider_id=body.provider_id,
            model=body.model,
            branch=body.branch,
        )
        return await self._create_and_dispatch(uow, settings.id, order)

    async def cancel(
        self, uow: UnitOfWork, generation_id: uuid.UUID, *, actor: str, role: str
    ) -> None:
        status = await uow.generations.execution_status(generation_id, for_update=True)
        generation = await uow.generations.get(generation_id)
        if generation is None or (role != "ADMIN" and generation.created_by != actor):
            raise NotFoundError("generation not found")
        if status == "cancelled":
            return
        generation.cancel()
        target = await uow.push_events.target_for_generation(generation_id)
        if target is not None:
            target.sync_with(generation)
        await uow.commit()
        await self._journal.record(generation.id, "cancelled", level="warning")
        await self._audit.generation_finished(generation)
        if generation.is_push_triggered:
            settings = await uow.settings.get_by_service(generation.service_id)
            if settings is not None:
                await self._followups.schedule_after(uow, settings, generation)

    async def retry(
        self, uow: UnitOfWork, generation_id: uuid.UUID, *, actor: str
    ) -> ReadmeGeneration:
        generation = await uow.generations.get(generation_id)
        if generation is None:
            raise NotFoundError("generation not found")
        with self._as_conflict():
            settings_id, order = await self._retry_order(uow, generation, actor)
        return await self._create_and_dispatch(uow, settings_id, order)

    @staticmethod
    async def _retry_order(
        uow: UnitOfWork, generation: ReadmeGeneration, actor: str
    ) -> tuple[uuid.UUID, GenerationOrder]:
        if not generation.is_retryable:
            raise GenerationError("generation_not_retryable")
        settings = await uow.settings.get_by_service(generation.service_id)
        if settings is None:
            raise GenerationError("settings_not_found")
        if settings.branch != generation.branch:
            raise GenerationError("branch_changed")
        order = GenerationOrder.retry(
            generation,
            actor=actor,
            source_sha=settings.latest_seen_sha or generation.execution.source_sha,
        )
        return settings.id, order

    async def _create_and_dispatch(
        self, uow: UnitOfWork, settings_id: uuid.UUID, order: GenerationOrder
    ) -> ReadmeGeneration:
        with self._as_conflict():
            generation = await self._factory.create(uow, settings_id, order)
            await uow.commit()

        try:
            await self._dispatcher.dispatch(generation.id, mark_failed=True)
        except GenerationError as exc:
            raise ServiceUnavailableError(
                f"generation {generation.id} was created but could not be enqueued"
            ) from exc
        return generation

    @staticmethod
    @contextmanager
    def _as_conflict() -> Iterator[None]:
        """Creation-time ``GenerationError`` becomes an HTTP 409 with ``code: message``."""
        try:
            yield
        except GenerationError as exc:
            raise ConflictError(f"{exc.code}: {exc}") from exc
