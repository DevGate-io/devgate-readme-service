"""Human review use cases: edit, approve (→ commit) and reject."""

import uuid

from app.application.dto.generations import GenerationResponse, ReviewContentUpdate
from app.application.mappers import generation_response
from app.application.ports import GenerationJournal, UnitOfWork
from app.application.services.audit_trail import AuditTrail
from app.application.services.commit.gate import CommitGate
from app.domain.content import MarkdownValidator
from app.domain.errors import (
    BadRequestError,
    ConflictError,
    GenerationError,
    NotFoundError,
    ValidationError,
)
from app.domain.models import ReadmeGeneration, ReadmeSettings


class ReviewService:
    """Editing resets a previous decision; approving commits through ``CommitGate``.

    A failed commit leaves ``approved`` + ``failed/commit_failed`` so the reviewer
    can approve again without losing the text.
    """

    def __init__(
        self,
        commit_gate: CommitGate,
        validator: MarkdownValidator,
        audit: AuditTrail,
        journal: GenerationJournal,
    ) -> None:
        self._commit_gate = commit_gate
        self._validator = validator
        self._audit = audit
        self._journal = journal

    async def update_content(
        self,
        uow: UnitOfWork,
        generation_id: uuid.UUID,
        body: ReviewContentUpdate,
        *,
        actor: str,
    ) -> GenerationResponse:
        generation = await self._load(uow, generation_id)
        generation.ensure_editable()

        settings = await self._settings_for(uow, generation)
        try:
            content = self._validator.validate_reviewed(body.content)
        except ValidationError as exc:
            raise BadRequestError(str(exc)) from exc

        generation.edit_content(
            content,
            output_path=settings.output_path,
            actor=actor,
            review_required=settings.review_required,
            comment=body.comment,
        )
        await uow.commit()
        await uow.refresh(generation)
        await self._audit.review_edited(generation, actor=actor)
        await self._journal.record(generation.id, "content_edited", details={"actor": actor})
        return generation_response(generation)

    async def approve(
        self, uow: UnitOfWork, generation_id: uuid.UUID, *, actor: str, comment: str | None
    ) -> GenerationResponse:
        generation = await self._load(uow, generation_id)
        generation.approve(actor, comment)
        try:
            await self._commit_gate.commit(uow, generation, actor_id=actor)
        except GenerationError:
            await uow.rollback()
            raise

        await uow.refresh(generation)
        await self._audit.review_approved(generation, actor=actor)
        await self._journal.record(generation.id, "review_approved", details={"actor": actor})
        return generation_response(generation)

    async def reject(
        self, uow: UnitOfWork, generation_id: uuid.UUID, *, actor: str, comment: str | None
    ) -> GenerationResponse:
        generation = await self._load(uow, generation_id)
        generation.reject(actor, comment)
        await uow.commit()
        await uow.refresh(generation)
        await self._audit.review_rejected(generation, actor=actor)
        await self._journal.record(
            generation.id,
            "review_rejected",
            level="warning",
            details={"actor": actor},
        )
        return generation_response(generation)

    @staticmethod
    async def _load(uow: UnitOfWork, generation_id: uuid.UUID) -> ReadmeGeneration:
        generation = await uow.generations.get(generation_id)
        if generation is None:
            raise NotFoundError("generation not found")
        return generation

    @staticmethod
    async def _settings_for(uow: UnitOfWork, generation: ReadmeGeneration) -> ReadmeSettings:
        settings = await uow.settings.get_by_service(generation.service_id)
        if settings is None:
            raise ConflictError("settings_not_found")
        return settings
