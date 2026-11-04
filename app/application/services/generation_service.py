"""README generation use cases: enqueue, run, supersede, retry and commit gate."""

import asyncio
import hashlib
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app.application.dto.generations import GenerationRequest, GenerationSummary
from app.application.mappers import generation_summary
from app.application.services.commit_service import CommitResult, CommitService
from app.application.services.context_service import ContextService
from app.config import get_settings
from app.domain.constants import SYSTEM_ACTOR  # noqa: F401 - public worker identity
from app.domain.content import (
    MarkdownLimits,
    content_sha256,
    make_diff,
    normalize_markdown,
    validate_markdown,
)
from app.domain.errors import (
    ConflictError,
    ContextError,
    CryptoNotConfigured,
    ForbiddenError,
    GenerationError,
    GenerationLocked,
    NotFoundError,
    ServiceUnavailableError,
    ValidationError,
)
from app.domain.models import (
    GenerationCommit,
    GenerationDocument,
    GenerationExecution,
    GenerationLlmSnapshot,
    GenerationReview,
    GenerationTemplateSnapshot,
    LlmProvider,
    PushEvent,
    PushEventTarget,
    ReadmeGeneration,
    ReadmeSettings,
    ReadmeTemplate,
)
from app.domain.policies import (
    is_stale_push,
    mark_generation_finished,
    settings_fingerprint,
    should_commit,
)
from app.domain.templates import (
    DEFAULT_REQUIRED_SECTIONS,
    builtin_template,
    render_template,
)
from app.infrastructure.llm import (
    SYSTEM_PROMPT,
    LlmConfig,
    LlmError,
    build_repair_prompt,
    build_user_prompt,
    chat,
    get_cached,
    prompt_hash,
    put_cached,
)
from app.infrastructure.messaging.audit import publish_audit
from app.infrastructure.persistence.database import SessionLocal, engine
from app.infrastructure.security.crypto import decrypt_secret
from app.infrastructure.security.service_token import service_auth_header

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class _AdvisoryLock:
    connection: AsyncConnection | None
    key: str

    async def release(self) -> None:
        if self.connection is None:
            return
        try:
            await self.connection.execute(
                text("SELECT pg_advisory_unlock(hashtextextended(:key, 0))"),
                {"key": self.key},
            )
        finally:
            await self.connection.close()


@dataclass(slots=True)
class ResolvedTemplate:
    content: str
    name: str
    required_sections: list[str]
    language: str
    template_id: uuid.UUID | None
    source: str


@dataclass(slots=True)
class ResolvedProvider:
    config: LlmConfig
    provider_id: uuid.UUID | None
    provider_name: str
    source: str


class GenerationService:
    """Generation lifecycle.

    Request-scoped use cases take the caller's session; worker entry points
    (`run`, `mark_failed`, `dispatch`) open their own sessions.
    """

    def __init__(
        self,
        commit: CommitService,
        context: ContextService,
    ) -> None:
        self._commit = commit
        self._context = context

    # ---- request-scoped use cases -------------------------------------------------

    async def resolve_template(
        self,
        session: AsyncSession,
        settings: ReadmeSettings,
        requested_id: uuid.UUID | None = None,
    ) -> ResolvedTemplate:
        if requested_id is not None:
            row = await session.get(ReadmeTemplate, requested_id)
            if row is None or not row.is_active:
                raise GenerationError("template_not_found", f"template {requested_id} not found")
            return self._template_from_row(row, "explicit")

        if settings.template_id is not None:
            row = await session.get(ReadmeTemplate, settings.template_id)
            if row is not None and row.is_active:
                return self._template_from_row(row, "settings")

        row = await session.scalar(
            select(ReadmeTemplate)
            .where(ReadmeTemplate.is_default.is_(True), ReadmeTemplate.is_active.is_(True))
            .order_by(ReadmeTemplate.updated_at.desc())
            .limit(1)
        )
        if row is not None:
            return self._template_from_row(row, "default")

        return ResolvedTemplate(
            content=builtin_template(),
            name="builtin-default",
            required_sections=list(DEFAULT_REQUIRED_SECTIONS),
            language="ru",
            template_id=None,
            source="builtin",
        )

    @staticmethod
    def _template_from_row(row: ReadmeTemplate, source: str) -> ResolvedTemplate:
        return ResolvedTemplate(
            content=row.content,
            name=row.name,
            required_sections=list(row.required_sections or []),
            language=row.language or "ru",
            template_id=row.id,
            source=source,
        )

    async def resolve_provider(
        self,
        session: AsyncSession,
        settings: ReadmeSettings,
        requested_id: uuid.UUID | None = None,
    ) -> ResolvedProvider:
        row: LlmProvider | None = None
        source = "env"

        if requested_id is not None:
            row = await session.get(LlmProvider, requested_id)
            if row is None or not row.is_active:
                raise GenerationError("provider_not_found", f"provider {requested_id} not found")
            source = "explicit"
        elif settings.provider_id is not None:
            candidate = await session.get(LlmProvider, settings.provider_id)
            if candidate is not None and candidate.is_active:
                row = candidate
                source = "settings"

        if row is None:
            row = await session.scalar(
                select(LlmProvider)
                .where(LlmProvider.is_default.is_(True), LlmProvider.is_active.is_(True))
                .order_by(LlmProvider.updated_at.desc())
                .limit(1)
            )
            if row is not None:
                source = "default"

        if row is not None:
            api_key: str | None = None
            if row.api_key_encrypted:
                try:
                    api_key = decrypt_secret(row.api_key_encrypted)
                except CryptoNotConfigured as exc:
                    raise GenerationError("provider_key_invalid", str(exc)) from exc
            return ResolvedProvider(
                config=LlmConfig(
                    kind=row.kind,
                    base_url=row.base_url,
                    model=row.model,
                    api_key=api_key,
                    provider_id=str(row.id),
                    provider_name=row.name,
                ),
                provider_id=row.id,
                provider_name=row.name,
                source=source,
            )

        cfg = get_settings()
        kind = cfg.llm_default_provider
        if kind not in ("ollama", "openai"):
            raise GenerationError(
                "provider_not_configured", f"unsupported default provider {kind}"
            )

        base_url = cfg.llm_ollama_base_url if kind == "ollama" else cfg.llm_api_base_url
        model = cfg.llm_ollama_model if kind == "ollama" else cfg.llm_api_model
        api_key = None if kind == "ollama" else (cfg.llm_api_key or None)

        return ResolvedProvider(
            config=LlmConfig(kind=kind, base_url=base_url, model=model, api_key=api_key),
            provider_id=None,
            provider_name="env",
            source="env",
        )

    async def create_generation(
        self,
        session: AsyncSession,
        settings_id: uuid.UUID,
        *,
        trigger: str,
        source_sha: str | None,
        trigger_ref: str | None,
        created_by: str,
        commit_requested: bool,
        template_id: uuid.UUID | None = None,
        provider_id: uuid.UUID | None = None,
        branch: str | None = None,
    ) -> ReadmeGeneration:
        settings = await session.scalar(
            select(ReadmeSettings).where(ReadmeSettings.id == settings_id).with_for_update()
        )
        if settings is None:
            raise GenerationError("settings_not_found")

        if not settings.integration_id or not settings.repo_full_name:
            raise GenerationError("repository_not_configured")

        target_branch = branch or settings.branch
        if not target_branch:
            raise GenerationError("branch_not_configured")

        current_max = await session.scalar(
            select(func.coalesce(func.max(ReadmeGeneration.version), 0)).where(
                ReadmeGeneration.service_id == settings.service_id,
                ReadmeGeneration.branch == target_branch,
            )
        )
        generation = ReadmeGeneration(
            service_id=settings.service_id,
            branch=target_branch,
            version=int(current_max or 0) + 1,
            execution=GenerationExecution(
                status="queued",
                trigger=trigger,
                trigger_ref=trigger_ref,
                source_sha=source_sha,
            ),
            commit=GenerationCommit(
                requested=commit_requested and not settings.review_required,
            ),
            review=GenerationReview(),
            template=(
                GenerationTemplateSnapshot(template_id=template_id or settings.template_id)
                if (template_id or settings.template_id)
                else None
            ),
            llm=(
                GenerationLlmSnapshot(provider_id=provider_id or settings.provider_id)
                if (provider_id or settings.provider_id)
                else None
            ),
            created_by=created_by,
        )
        session.add(generation)
        await session.flush()
        # A new generation makes any uncommitted output of the same service/branch stale.
        # Keep the old content for history, but block an accidental commit of outdated text
        # (including approved generations whose previous commit failed).
        await self._supersede_older_generations(session, generation)
        return generation

    async def commit_existing_generation(
        self,
        session: AsyncSession,
        generation: ReadmeGeneration,
        *,
        actor_id: str,
    ) -> CommitResult:
        if generation.review.status == "superseded":
            raise GenerationError("generation_superseded")
        if generation.document is None or not generation.document.content:
            raise GenerationError("generation_has_no_content")
        if generation.execution.status == "failed":
            if generation.commit.status != "failed":
                raise GenerationError("generation_not_ready")
        elif generation.execution.status != "succeeded":
            raise GenerationError("generation_not_ready")
        if generation.commit.status == "committed":
            raise GenerationError("already_committed")
        if generation.commit.status == "pending":
            raise GenerationError("commit_in_progress")

        settings = await session.scalar(
            select(ReadmeSettings)
            .where(ReadmeSettings.service_id == generation.service_id)
            .with_for_update()
        )
        if settings is None:
            raise GenerationError("settings_not_found")
        if not settings.integration_id or not settings.repo_full_name:
            raise GenerationError("repository_not_configured")
        if settings.commit_mode != "direct":
            raise GenerationError("commit_mode_not_supported")
        if settings.branch != generation.branch:
            raise GenerationError("branch_changed")
        if settings.review_required and generation.review.status != "approved":
            raise GenerationError("review_required")

        if is_stale_push(settings, generation) or await self._newer_generation_exists(
            session, generation
        ):
            await self._skip(session, generation, "superseded")
            raise GenerationError("superseded")

        result = await self._commit.commit(
            session,
            generation,
            settings,
            auth_header=service_auth_header(),
            actor_id=actor_id,
            target_label=str(generation.service_id),
        )
        mark_generation_finished(generation)
        await self._update_push_target(session, generation)
        await session.commit()
        return result

    async def retry_generation(
        self,
        session: AsyncSession,
        generation: ReadmeGeneration,
        *,
        actor_id: str,
    ) -> ReadmeGeneration:
        if generation.execution.status not in ("failed", "skipped"):
            raise GenerationError("generation_not_retryable")

        settings = await session.scalar(
            select(ReadmeSettings).where(ReadmeSettings.service_id == generation.service_id)
        )
        if settings is None:
            raise GenerationError("settings_not_found")
        if settings.branch != generation.branch:
            raise GenerationError("branch_changed")

        return await self.create_generation(
            session,
            settings.id,
            trigger="retry",
            source_sha=settings.latest_seen_sha or generation.execution.source_sha,
            trigger_ref=str(generation.id),
            created_by=actor_id,
            commit_requested=generation.commit.requested,
            template_id=(
                generation.template.template_id if generation.template is not None else None
            ),
            provider_id=generation.llm.provider_id if generation.llm is not None else None,
            branch=generation.branch,
        )

    async def latest_readme(
        self, session: AsyncSession, service_id: uuid.UUID
    ) -> ReadmeGeneration | None:
        return await session.scalar(
            select(ReadmeGeneration)
            .where(
                ReadmeGeneration.service_id == service_id,
                ReadmeGeneration.document.has(GenerationDocument.content.is_not(None)),
                or_(
                    and_(
                        ReadmeGeneration.execution.has(GenerationExecution.status == "succeeded"),
                        ReadmeGeneration.commit.has(GenerationCommit.status == "committed"),
                    ),
                    and_(
                        ReadmeGeneration.execution.has(GenerationExecution.status == "skipped"),
                        ReadmeGeneration.commit.has(GenerationCommit.status == "skipped"),
                        ReadmeGeneration.execution.has(
                            GenerationExecution.skip_reason == "no_changes"
                        ),
                    ),
                ),
            )
            .order_by(ReadmeGeneration.created_at.desc())
            .limit(1)
        )

    async def list_generations(
        self,
        session: AsyncSession,
        service_id: uuid.UUID,
        *,
        limit: int = 20,
        offset: int = 0,
    ) -> list[GenerationSummary]:
        rows = (
            await session.scalars(
                select(ReadmeGeneration)
                .where(ReadmeGeneration.service_id == service_id)
                .order_by(ReadmeGeneration.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
        ).all()
        return [generation_summary(row) for row in rows]

    async def get_generation_by_id(
        self, session: AsyncSession, generation_id: uuid.UUID
    ) -> ReadmeGeneration:
        row = await session.get(ReadmeGeneration, generation_id)
        if row is None:
            raise NotFoundError("generation not found")
        return row

    async def start_manual_generation(
        self,
        session: AsyncSession,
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

        settings = await session.scalar(
            select(ReadmeSettings).where(ReadmeSettings.service_id == service_id)
        )
        if settings is None:
            raise NotFoundError("README settings not found")
        if not settings.integration_id or not settings.repo_full_name:
            raise ConflictError("repository target is not configured")
        if body.commit and settings.review_required:
            raise ConflictError("review is required; generate a draft and approve it in review")
        if not settings.enabled and not body.force:
            raise ConflictError("README generation is disabled; an ADMIN may use force=true")
        if body.branch is not None and body.branch != settings.branch:
            raise ConflictError(
                "branch override is not supported; change the service branch in settings"
            )

        if body.template_id is not None:
            template = await session.get(ReadmeTemplate, body.template_id)
            if template is None or not template.is_active:
                raise NotFoundError("template not found")
        if body.provider_id is not None:
            provider = await session.get(LlmProvider, body.provider_id)
            if provider is None or not provider.is_active:
                raise NotFoundError("provider not found")

        try:
            generation = await self.create_generation(
                session,
                settings.id,
                trigger="manual",
                source_sha=None,
                trigger_ref=actor,
                created_by=actor,
                commit_requested=body.commit,
                template_id=body.template_id,
                provider_id=body.provider_id,
                branch=body.branch,
            )
            await session.commit()
        except GenerationError as exc:
            raise ConflictError(f"{exc.code}: {exc}") from exc

        try:
            await self.dispatch(generation.id, mark_failed=True)
        except GenerationError as exc:
            raise ServiceUnavailableError(
                f"generation {generation.id} was created but could not be enqueued"
            ) from exc

        return generation

    async def retry_and_dispatch(
        self,
        session: AsyncSession,
        generation: ReadmeGeneration,
        *,
        actor: str,
    ) -> ReadmeGeneration:
        try:
            new_generation = await self.retry_generation(session, generation, actor_id=actor)
            await session.commit()
        except GenerationError as exc:
            raise ConflictError(f"{exc.code}: {exc}") from exc

        try:
            await self.dispatch(new_generation.id, mark_failed=True)
        except GenerationError as exc:
            raise ServiceUnavailableError(
                f"generation {new_generation.id} was created but could not be enqueued"
            ) from exc

        return new_generation

    # ---- queue and worker entry points (own their sessions) -----------------------

    async def dispatch(self, generation_id: uuid.UUID, *, mark_failed: bool = False) -> None:
        from app.workers.tasks import generate_readme_task

        try:
            await asyncio.to_thread(generate_readme_task.delay, str(generation_id))
        except Exception as exc:
            logger.exception("Failed to enqueue generation %s", generation_id)
            if mark_failed:
                async with SessionLocal() as session:
                    generation = await session.get(ReadmeGeneration, generation_id)
                    if generation is not None and generation.execution.status == "queued":
                        generation.execution.status = "failed"
                        generation.execution.error = "task_publish_failed"
                        mark_generation_finished(generation)
                        await session.commit()
            raise GenerationError("task_publish_failed", str(exc)) from exc

        async with SessionLocal() as session:
            generation = await session.get(ReadmeGeneration, generation_id)
            if generation is not None and generation.execution.status == "queued":
                generation.execution.task_published_at = datetime.now(UTC)
                await session.commit()

    async def run(self, generation_id: uuid.UUID, auth_header: str | None = None) -> None:
        try:
            await self._run_generation(generation_id, auth_header)
        except GenerationLocked:
            raise
        except Exception as exc:
            logger.exception("Unhandled generation failure for %s", generation_id)
            async with SessionLocal() as session:
                generation = await session.get(ReadmeGeneration, generation_id)
                if generation is not None and generation.execution.status not in (
                    "succeeded",
                    "skipped",
                    "failed",
                ):
                    mark_generation_finished(generation)
                    generation.execution.status = "failed"
                    generation.execution.error = f"internal error: {exc}"
                    await self._update_push_target(session, generation)
                    await session.commit()
                    await publish_audit(
                        "readme.generation.failed",
                        generation.created_by,
                        "service",
                        generation.service_id,
                        str(generation.service_id),
                        {
                            "generationId": str(generation.id),
                            "stage": "internal",
                            "branch": generation.branch,
                            "error": generation.execution.error,
                        },
                    )

    async def mark_failed(self, generation_id: uuid.UUID, reason: str, error: str) -> None:
        """Mark an orphaned queued/running generation as failed (worker-side failures)."""
        async with SessionLocal() as session:
            generation = await session.get(ReadmeGeneration, generation_id)
            if generation is None or generation.execution.status not in ("queued", "running"):
                return
            mark_generation_finished(generation)
            generation.execution.status = "failed"
            if generation.commit.status == "pending":
                generation.commit.status = "failed"
            generation.execution.skip_reason = reason
            generation.execution.error = error[:2000]
            await self._update_push_target(session, generation)
            await session.commit()
            await publish_audit(
                "readme.generation.failed",
                generation.created_by,
                "service",
                generation.service_id,
                str(generation.service_id),
                {
                    "generationId": str(generation.id),
                    "stage": reason,
                    "branch": generation.branch,
                    "provider": generation.llm.kind if generation.llm is not None else None,
                    "model": generation.llm.model if generation.llm is not None else None,
                    "error": generation.execution.error,
                },
            )

    async def _run_generation(self, generation_id: uuid.UUID, auth_header: str | None) -> None:
        async with SessionLocal() as session:
            generation = await session.get(ReadmeGeneration, generation_id)
            if generation is None or generation.execution.status != "queued":
                return
            lock_key = f"{generation.service_id}:{generation.branch}"

        lock = await self._acquire_lock(lock_key)
        if lock is None:
            raise GenerationLocked(lock_key)

        try:
            await self._run_generation_body(generation_id, auth_header)
        finally:
            await lock.release()

    @staticmethod
    async def _acquire_lock(lock_key: str) -> _AdvisoryLock | None:
        if engine.dialect.name != "postgresql":
            return _AdvisoryLock(connection=None, key=lock_key)
        connection = await engine.connect()
        try:
            acquired = await connection.scalar(
                text("SELECT pg_try_advisory_lock(hashtextextended(:key, 0))"),
                {"key": lock_key},
            )
        except Exception:
            await connection.close()
            raise
        if not acquired:
            await connection.close()
            return None
        return _AdvisoryLock(connection=connection, key=lock_key)

    async def _run_generation_body(
        self, generation_id: uuid.UUID, auth_header: str | None
    ) -> None:
        async with SessionLocal() as session:
            generation = await session.get(ReadmeGeneration, generation_id)
            if generation is None or generation.execution.status != "queued":
                return

            generation.execution.status = "running"
            generation.execution.started_at = datetime.now(UTC)
            await session.commit()

            settings = await session.scalar(
                select(ReadmeSettings).where(ReadmeSettings.service_id == generation.service_id)
            )
            if settings is None:
                await self._fail(
                    session, generation, None, "settings_not_found", "settings were deleted"
                )
                return

            initial_fingerprint = settings_fingerprint(settings)
            cfg = get_settings()
            limits = MarkdownLimits(cfg.readme_min_length, cfg.readme_max_length)

            if is_stale_push(settings, generation):
                await self._skip(session, generation, "superseded")
                await self._maybe_followup_and_dispatch(session, settings, generation)
                return

            try:
                template = await self.resolve_template(
                    session,
                    settings,
                    (generation.template.template_id if generation.template is not None else None),
                )
                provider = await self.resolve_provider(
                    session,
                    settings,
                    generation.llm.provider_id if generation.llm is not None else None,
                )
            except GenerationError as exc:
                await self._fail(session, generation, settings, exc.code, str(exc))
                await self._maybe_followup_and_dispatch(session, settings, generation)
                return

            generation.template = GenerationTemplateSnapshot(
                template_id=template.template_id,
                name=template.name,
                sha256=hashlib.sha256(template.content.encode("utf-8")).hexdigest(),
            )
            llm_snapshot = GenerationLlmSnapshot(
                provider_id=provider.provider_id,
                kind=provider.config.kind,
                model=provider.config.model,
                prompt_hash=generation.llm.prompt_hash if generation.llm is not None else None,
            )
            generation.llm = llm_snapshot

            push = await self._load_push_commits(session, settings, generation)
            auth = auth_header or service_auth_header()

            try:
                collected = await self._context.collect(
                    service_id=generation.service_id,
                    integration_id=settings.integration_id or uuid.UUID(int=0),
                    repo_full_name=settings.repo_full_name or "",
                    branch=generation.branch,
                    output_path=settings.output_path,
                    auth_header=auth,
                    push_commits=push,
                )
            except ContextError as exc:
                await self._fail(session, generation, settings, "context_failed", str(exc))
                await self._maybe_followup_and_dispatch(session, settings, generation)
                return

            sources = dict(collected.sources)
            try:
                rendered = render_template(template.content, collected.facts)
            except ValueError as exc:
                if template.source in ("explicit", "settings"):
                    await self._fail(
                        session, generation, settings, "template_render_failed", str(exc)
                    )
                    await self._maybe_followup_and_dispatch(session, settings, generation)
                    return
                rendered = render_template(builtin_template(), collected.facts)
                sources.setdefault("notes", []).append(
                    f"Шаблон не отрендерился, использован встроенный: {exc}"
                )

            context_payload = ContextService.build_prompt_context(
                collected,
                service_id=generation.service_id,
                repo_full_name=settings.repo_full_name or "",
                branch=generation.branch,
                output_path=settings.output_path,
                language=template.language,
            )
            if context_payload.get("existingReadme"):
                context_payload["existingReadme"] = str(context_payload["existingReadme"])[:20_000]

            user_prompt = build_user_prompt(
                context_payload, rendered.content, rendered.instructions
            )
            key = prompt_hash(SYSTEM_PROMPT, user_prompt, provider.config)
            llm_snapshot.prompt_hash = key

            cached = await get_cached(session, key)
            content: str | None = None
            if cached is not None:
                try:
                    content = validate_markdown(cached, template.required_sections, limits=limits)
                    sources["llm"] = {
                        "provider": provider.provider_name,
                        "kind": provider.config.kind,
                        "model": provider.config.model,
                        "cached": True,
                        "promptHash": key,
                    }
                except ValidationError:
                    content = None

            if content is None:
                try:
                    raw = await chat(provider.config, SYSTEM_PROMPT, user_prompt)
                except LlmError as exc:
                    await self._fail(session, generation, settings, "llm_failed", str(exc))
                    await self._maybe_followup_and_dispatch(session, settings, generation)
                    return

                try:
                    content = validate_markdown(raw, template.required_sections, limits=limits)
                except ValidationError as first_error:
                    repair_prompt = build_repair_prompt(
                        raw, str(first_error), template.required_sections, template.language
                    )
                    try:
                        repaired = await chat(provider.config, SYSTEM_PROMPT, repair_prompt)
                        content = validate_markdown(
                            repaired, template.required_sections, limits=limits
                        )
                    except (LlmError, ValidationError) as exc:
                        await self._fail(
                            session, generation, settings, "validation_failed", str(exc)
                        )
                        await self._maybe_followup_and_dispatch(session, settings, generation)
                        return

                sources["llm"] = {
                    "provider": provider.provider_name,
                    "kind": provider.config.kind,
                    "model": provider.config.model,
                    "cached": False,
                    "promptHash": key,
                }
                await put_cached(session, key, provider.config, content)

            content = normalize_markdown(content)
            generation.document = GenerationDocument(
                content=content,
                content_sha256=content_sha256(content),
                original_content=content,
                base_content=collected.existing_readme,
                base_content_sha=collected.base_content_sha,
                previous_content_sha256=await self._previous_content_sha(session, generation),
                diff=make_diff(settings.output_path, collected.existing_readme, content),
            )
            generation.sources = {**sources, "context": collected.sources}

            await session.flush()
            await session.refresh(settings)

            if is_stale_push(settings, generation):
                await self._skip(session, generation, "superseded")
                await self._maybe_followup_and_dispatch(session, settings, generation)
                return

            commit_now = should_commit(settings, generation)
            settings_changed = initial_fingerprint != settings_fingerprint(settings)

            if settings_changed and (commit_now or generation.execution.trigger == "push"):
                await self._skip(session, generation, "stale_settings")
                await self._maybe_followup_and_dispatch(session, settings, generation)
                return

            if commit_now and settings.commit_mode != "direct":
                await self._skip(session, generation, "commit_mode_not_supported")
                await self._maybe_followup_and_dispatch(session, settings, generation)
                return

            if commit_now:
                result = await self._commit.commit(
                    session,
                    generation,
                    settings,
                    auth_header=auth,
                    actor_id=generation.created_by,
                    target_label=collected.facts.get("name") or str(generation.service_id),
                )
                mark_generation_finished(generation)
                await self._update_push_target(session, generation)
                if result.outcome == "failed":
                    await session.commit()
                    await self._maybe_followup_and_dispatch(session, settings, generation)
                    return
            else:
                if await self._newer_generation_exists(session, generation):
                    await self._skip(session, generation, "superseded")
                    await self._maybe_followup_and_dispatch(session, settings, generation)
                    return
                await self._supersede_older_generations(session, generation)
                generation.execution.status = "succeeded"
                generation.commit.status = "none"
                generation.review.status = "pending" if settings.review_required else "none"
                mark_generation_finished(generation)
                settings.last_generation_id = generation.id
                settings.last_generated_at = datetime.now(UTC)
                await self._update_push_target(session, generation)
                await session.flush()
                target_label = collected.facts.get("name") or str(generation.service_id)
                await publish_audit(
                    "readme.generated",
                    generation.created_by,
                    "service",
                    generation.service_id,
                    target_label,
                    {
                        "generationId": str(generation.id),
                        "branch": generation.branch,
                        "provider": generation.llm.kind if generation.llm is not None else None,
                        "model": generation.llm.model if generation.llm is not None else None,
                        "reviewStatus": generation.review.status,
                        "commitStatus": "none",
                        "commitSha": None,
                        "commitUrl": None,
                        "committed": False,
                        "contentLength": len(content),
                    },
                )
                if generation.review.status == "pending":
                    await publish_audit(
                        "readme.review.requested",
                        generation.created_by,
                        "service",
                        generation.service_id,
                        target_label,
                        {
                            "generationId": str(generation.id),
                            "serviceId": str(generation.service_id),
                            "branch": generation.branch,
                            "version": generation.version,
                            "trigger": generation.execution.trigger,
                            "contentLength": len(content),
                        },
                    )

            await session.commit()
            await self._maybe_followup_and_dispatch(session, settings, generation)

    # ---- shared helpers (operate on the caller's session) -------------------------

    @staticmethod
    async def _load_push_commits(
        session: AsyncSession, settings: ReadmeSettings, generation: ReadmeGeneration
    ) -> list[dict[str, Any]] | None:
        if not generation.execution.source_sha or not settings.repo_full_name:
            return None
        event = await session.scalar(
            select(PushEvent)
            .where(
                PushEvent.after_sha == generation.execution.source_sha,
                PushEvent.repo_full_name == settings.repo_full_name,
            )
            .order_by(PushEvent.created_at.desc())
            .limit(1)
        )
        return event.commits if event is not None else None

    @staticmethod
    async def _previous_content_sha(
        session: AsyncSession, generation: ReadmeGeneration
    ) -> str | None:
        value = await session.scalar(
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

    @staticmethod
    async def _update_push_target(session: AsyncSession, generation: ReadmeGeneration) -> None:
        target = await session.scalar(
            select(PushEventTarget).where(PushEventTarget.generation_id == generation.id)
        )
        if target is None:
            return
        if generation.execution.status == "succeeded":
            target.status = "done"
            target.reason = None
        elif generation.execution.status == "skipped":
            target.status = "skipped"
            target.reason = generation.execution.skip_reason or "skipped"
        elif generation.execution.status == "failed":
            target.status = "failed"
            target.reason = generation.execution.skip_reason or "generation_failed"

    async def _skip(
        self, session: AsyncSession, generation: ReadmeGeneration, reason: str
    ) -> None:
        mark_generation_finished(generation)
        generation.execution.status = "skipped"
        generation.commit.status = "skipped"
        generation.execution.skip_reason = reason
        if reason == "superseded":
            generation.review.status = "superseded"
        await self._update_push_target(session, generation)
        await session.commit()

    @staticmethod
    async def _newer_generation_exists(
        session: AsyncSession, generation: ReadmeGeneration
    ) -> bool:
        newer = await session.scalar(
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

    @staticmethod
    async def _supersede_older_generations(
        session: AsyncSession, generation: ReadmeGeneration
    ) -> None:
        target_ids = (
            await session.scalars(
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
        await session.execute(
            update(GenerationExecution)
            .where(GenerationExecution.generation_id.in_(target_ids))
            .values(status="skipped", skip_reason="superseded", finished_at=now)
        )
        await session.execute(
            update(GenerationCommit)
            .where(GenerationCommit.generation_id.in_(target_ids))
            .values(status="skipped")
        )
        await session.execute(
            update(GenerationReview)
            .where(GenerationReview.generation_id.in_(target_ids))
            .values(status="superseded")
        )

    async def _fail(
        self,
        session: AsyncSession,
        generation: ReadmeGeneration,
        settings: ReadmeSettings | None,
        reason: str,
        error: str,
    ) -> None:
        mark_generation_finished(generation)
        generation.execution.status = "failed"
        generation.execution.skip_reason = reason
        generation.execution.error = error
        if generation.commit.status == "pending":
            generation.commit.status = "failed"
        await self._update_push_target(session, generation)
        await session.commit()
        await publish_audit(
            "readme.generation.failed",
            generation.created_by,
            "service",
            generation.service_id,
            str(settings.service_id) if settings is not None else str(generation.service_id),
            {
                "generationId": str(generation.id),
                "stage": reason,
                "branch": generation.branch,
                "provider": generation.llm.kind if generation.llm is not None else None,
                "model": generation.llm.model if generation.llm is not None else None,
                "error": error[:1000],
            },
        )

    async def _maybe_followup_and_dispatch(
        self,
        session: AsyncSession,
        settings: ReadmeSettings,
        generation: ReadmeGeneration,
    ) -> None:
        if generation.execution.trigger != "push":
            return
        # Reload because a newer push may have updated latest_seen_sha while the
        # generation was running in another transaction.
        fresh_settings = await session.scalar(
            select(ReadmeSettings)
            .where(ReadmeSettings.id == settings.id)
            .execution_options(populate_existing=True)
        )
        if fresh_settings is None:
            return
        settings = fresh_settings
        if not settings.enabled or settings.branch != generation.branch:
            return
        if settings.trigger_mode == "manual":
            return
        if not settings.latest_seen_sha or (
            settings.latest_seen_sha == generation.execution.source_sha
        ):
            return

        existing = await session.scalar(
            select(func.count(ReadmeGeneration.id))
            .join(ReadmeGeneration.execution)
            .where(
                ReadmeGeneration.service_id == generation.service_id,
                ReadmeGeneration.branch == generation.branch,
                GenerationExecution.source_sha == settings.latest_seen_sha,
            )
        )
        if existing:
            return

        event = await session.scalar(
            select(PushEvent)
            .where(
                PushEvent.repo_full_name == settings.repo_full_name,
                PushEvent.after_sha == settings.latest_seen_sha,
            )
            .order_by(PushEvent.created_at.desc())
            .limit(1)
        )
        if event is None:
            return
        trigger_ref = event.delivery_id or f"follow-up:{generation.id}"

        try:
            followup = await self.create_generation(
                session,
                settings.id,
                trigger="push",
                source_sha=settings.latest_seen_sha,
                trigger_ref=trigger_ref,
                created_by=SYSTEM_ACTOR,
                commit_requested=settings.auto_commit and not settings.review_required,
            )
            target = await session.scalar(
                select(PushEventTarget).where(
                    PushEventTarget.push_event_id == event.id,
                    PushEventTarget.service_id == settings.service_id,
                )
            )
            if target is None:
                target = PushEventTarget(
                    push_event_id=event.id,
                    service_id=settings.service_id,
                    settings_id=settings.id,
                    status="queued",
                )
                session.add(target)
            target.status = "queued"
            target.reason = None
            target.generation_id = followup.id
            await session.commit()
        except GenerationError:
            await session.rollback()
            return

        try:
            await self.dispatch(followup.id, mark_failed=True)
        except GenerationError:
            logger.exception("Failed to dispatch follow-up generation %s", followup.id)
