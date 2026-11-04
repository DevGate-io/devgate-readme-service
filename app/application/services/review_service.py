"""Human review use cases: edit, approve (commit) and reject."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.dto.generations import GenerationResponse, ReviewContentUpdate
from app.application.mappers import generation_response
from app.application.services.generation_service import GenerationService
from app.config import get_settings
from app.domain.content import (
    MarkdownLimits,
    content_sha256,
    make_diff,
    validate_review_content,
)
from app.domain.errors import (
    BadRequestError,
    ConflictError,
    GenerationError,
    NotFoundError,
    ValidationError,
)
from app.domain.models import (
    GenerationDocument,
    ReadmeGeneration,
    ReadmeSettings,
)
from app.domain.policies import review_conflict
from app.infrastructure.messaging.audit import publish_audit


class ReviewService:
    def __init__(self, generations: GenerationService) -> None:
        self._generations = generations

    async def get_generation(
        self, session: AsyncSession, generation_id: uuid.UUID
    ) -> ReadmeGeneration:
        generation = await session.get(ReadmeGeneration, generation_id)
        if generation is None:
            raise NotFoundError("generation not found")
        return generation

    async def update_content(
        self,
        session: AsyncSession,
        generation: ReadmeGeneration,
        body: ReviewContentUpdate,
        *,
        actor: str,
    ) -> GenerationResponse:
        self._ensure_editable(generation)

        settings = await self._settings_for_generation(session, generation)
        cfg = get_settings()
        try:
            content = validate_review_content(
                body.content,
                MarkdownLimits(cfg.readme_min_length, cfg.readme_max_length),
            )
        except ValidationError as exc:
            raise BadRequestError(str(exc)) from exc

        generation.document = generation.document or GenerationDocument()
        generation.document.content = content
        generation.document.content_sha256 = content_sha256(content)
        generation.document.diff = make_diff(
            settings.output_path, generation.document.base_content, content
        )
        generation.review.edited_by = actor
        generation.review.edited_at = datetime.now(UTC)
        if generation.review.status in ("approved", "rejected") or (
            generation.review.status == "none" and settings.review_required
        ):
            generation.review.status = "pending"
            generation.review.reviewed_by = None
            generation.review.reviewed_at = None
        if body.comment is not None:
            generation.review.comment = body.comment

        await session.commit()
        await session.refresh(generation)
        await publish_audit(
            "readme.review.edited",
            actor,
            "readme-generation",
            generation.id,
            str(generation.service_id),
            {
                "generationId": str(generation.id),
                "serviceId": str(generation.service_id),
                "branch": generation.branch,
                "version": generation.version,
                "contentLength": len(content),
            },
        )
        return generation_response(generation)

    async def approve_generation(
        self,
        session: AsyncSession,
        generation: ReadmeGeneration,
        *,
        actor: str,
        comment: str | None,
    ) -> GenerationResponse:
        conflict = review_conflict(generation)
        if conflict is not None:
            raise ConflictError(conflict)

        generation.review.status = "approved"
        generation.review.reviewed_by = actor
        generation.review.reviewed_at = datetime.now(UTC)
        generation.review.comment = comment

        try:
            await self._generations.commit_existing_generation(session, generation, actor_id=actor)
        except GenerationError:
            await session.rollback()
            raise

        await session.refresh(generation)
        await publish_audit(
            "readme.review.approved",
            actor,
            "readme-generation",
            generation.id,
            str(generation.service_id),
            {
                "generationId": str(generation.id),
                "serviceId": str(generation.service_id),
                "branch": generation.branch,
                "version": generation.version,
                "comment": generation.review.comment,
                "commitStatus": generation.commit.status,
                "commitSha": generation.commit.sha,
            },
        )
        return generation_response(generation)

    async def reject_generation(
        self,
        session: AsyncSession,
        generation: ReadmeGeneration,
        *,
        actor: str,
        comment: str | None,
    ) -> GenerationResponse:
        conflict = review_conflict(generation)
        if conflict is not None:
            raise ConflictError(conflict)

        generation.review.status = "rejected"
        generation.review.reviewed_by = actor
        generation.review.reviewed_at = datetime.now(UTC)
        generation.review.comment = comment
        await session.commit()
        await session.refresh(generation)
        await publish_audit(
            "readme.review.rejected",
            actor,
            "readme-generation",
            generation.id,
            str(generation.service_id),
            {
                "generationId": str(generation.id),
                "serviceId": str(generation.service_id),
                "branch": generation.branch,
                "version": generation.version,
                "comment": generation.review.comment,
            },
        )
        return generation_response(generation)

    @staticmethod
    def _ensure_editable(generation: ReadmeGeneration) -> None:
        if generation.review.status == "superseded":
            raise ConflictError("generation_superseded")
        if generation.execution.status == "failed":
            if generation.commit.status != "failed":
                raise ConflictError("generation_not_ready")
        elif generation.execution.status != "succeeded":
            raise ConflictError("generation_not_ready")
        if generation.commit.status == "committed":
            raise ConflictError("already_committed")
        if generation.commit.status == "pending":
            raise ConflictError("commit_in_progress")

    @staticmethod
    async def _settings_for_generation(
        session: AsyncSession, generation: ReadmeGeneration
    ) -> ReadmeSettings:
        settings = await session.scalar(
            select(ReadmeSettings).where(ReadmeSettings.service_id == generation.service_id)
        )
        if settings is None:
            raise ConflictError("settings_not_found")
        return settings
