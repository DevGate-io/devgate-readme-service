"""One generation run inside the service/branch lock.

Supersede is checked twice: before the expensive context collection and again
after the LLM call (in ``DraftFinalizer``).
"""

import logging
import uuid
from typing import Any

from app.application.observability import log_context, log_stage
from app.application.ports import GenerationJournal, ServiceCredentials, UnitOfWork
from app.application.services.context import ContextRequest, ContextService, RepositoryRef
from app.application.services.generation.aborts import GenerationAborted, StepFailed, StepSkipped
from app.application.services.generation.composer import ReadmeComposer
from app.application.services.generation.finalizer import DraftFinalizer
from app.application.services.generation.followup import FollowUpScheduler
from app.application.services.generation.outcomes import GenerationOutcomes
from app.application.services.generation.resolvers import (
    ProviderResolver,
    ResolvedProvider,
    ResolvedTemplate,
    TemplateResolver,
)
from app.domain.errors import ContextError, GenerationError
from app.domain.models import ReadmeGeneration, ReadmeSettings

logger = logging.getLogger(__name__)


class RunCancelled(Exception):
    """Cancellation was already persisted by the API."""


class GenerationPipeline:
    def __init__(
        self,
        *,
        credentials: ServiceCredentials,
        templates: TemplateResolver,
        providers: ProviderResolver,
        context: ContextService,
        composer: ReadmeComposer,
        finalizer: DraftFinalizer,
        outcomes: GenerationOutcomes,
        followups: FollowUpScheduler,
        journal: GenerationJournal,
    ) -> None:
        self._credentials = credentials
        self._templates = templates
        self._providers = providers
        self._context = context
        self._composer = composer
        self._finalizer = finalizer
        self._outcomes = outcomes
        self._followups = followups
        self._journal = journal

    async def execute(
        self, uow: UnitOfWork, generation_id: uuid.UUID, auth_header: str | None
    ) -> None:
        if await uow.generations.execution_status(generation_id, for_update=True) != "queued":
            return
        generation = await uow.generations.get(generation_id)
        if generation is None or not generation.is_queued:
            return
        generation.start()
        await uow.commit()

        with log_context(
            service_id=generation.service_id,
            branch=generation.branch,
            trigger=generation.execution.trigger,
            version=generation.version,
        ):
            logger.info("generation started")
            try:
                await self._execute_started(uow, generation, auth_header)
            except RunCancelled:
                return
            execution = generation.execution
            logger.info(
                "generation finished",
                extra={
                    "status": execution.status,
                    "reason": execution.skip_reason,
                    "review_status": generation.review.status,
                    "commit_status": generation.commit.status,
                    "duration_ms": execution.duration_ms,
                },
            )
            if execution.status == "succeeded":
                await self._journal.record(
                    generation.id,
                    "succeeded",
                    details={
                        "review_status": generation.review.status,
                        "commit_status": generation.commit.status,
                    },
                )

    async def _execute_started(
        self, uow: UnitOfWork, generation: ReadmeGeneration, auth_header: str | None
    ) -> None:
        settings = await uow.settings.get_by_service(generation.service_id)
        if settings is None:
            if await uow.generations.execution_status(generation.id, for_update=True) != "running":
                raise RunCancelled
            await self._outcomes.fail(
                uow, generation, "settings_not_found", "settings were deleted"
            )
            return

        try:
            await self._produce(uow, generation, settings, auth_header)
        except GenerationAborted as abort:
            if await uow.generations.execution_status(generation.id, for_update=True) != "running":
                raise RunCancelled from abort
            await abort.record(self._outcomes, uow, generation)
        await self._followups.schedule_after(uow, settings, generation)

    async def _produce(
        self,
        uow: UnitOfWork,
        generation: ReadmeGeneration,
        settings: ReadmeSettings,
        auth_header: str | None,
    ) -> None:
        initial_fingerprint = settings.fingerprint()
        if settings.is_stale_for(generation):
            raise StepSkipped("superseded")

        template, provider = await self._resolve(uow, generation, settings)
        auth = auth_header or self._credentials.auth_header()
        try:
            with log_stage(logger, "context"):
                async with self._journal.stage(generation.id, "context"):
                    context = await self._context.collect(
                        ContextRequest(
                            service_id=generation.service_id,
                            repository=RepositoryRef(
                                integration_id=settings.integration_id or uuid.UUID(int=0),
                                repo_full_name=settings.repo_full_name or "",
                                branch=generation.branch,
                            ),
                            output_path=settings.output_path,
                            auth_header=auth,
                            push_commits=await self._push_commits(uow, generation, settings),
                        )
                    )
        except ContextError as exc:
            raise StepFailed("context_failed", str(exc)) from exc

        if await uow.generations.execution_status(generation.id) != "running":
            raise RunCancelled
        with log_stage(logger, "compose"):
            async with self._journal.stage(generation.id, "compose"):
                draft = await self._composer.compose(
                    uow,
                    generation=generation,
                    settings=settings,
                    template=template,
                    provider=provider,
                    context=context,
                )
        # Serialize acceptance of the result (including legacy commit) with cancellation.
        if await uow.generations.execution_status(generation.id, for_update=True) != "running":
            raise RunCancelled
        generation.attach_document(
            content=draft.content,
            output_path=settings.output_path,
            base_content=context.existing_readme,
            base_content_sha=context.base_content_sha,
            previous_content_sha256=await uow.generations.previous_content_sha(generation),
        )
        generation.sources = draft.sources

        with log_stage(logger, "finalize"):
            async with self._journal.stage(generation.id, "finalize"):
                await self._finalizer.finalize(
                    uow,
                    generation,
                    settings,
                    initial_fingerprint=initial_fingerprint,
                    auth_header=auth,
                    target_label=context.display_name or str(generation.service_id),
                )

    async def _resolve(
        self, uow: UnitOfWork, generation: ReadmeGeneration, settings: ReadmeSettings
    ) -> tuple[ResolvedTemplate, ResolvedProvider]:
        try:
            template = await self._templates.resolve(
                uow, settings, generation.requested_template_id
            )
            provider = await self._providers.resolve(
                uow, settings, generation.requested_provider_id, generation.requested_model
            )
        except GenerationError as exc:
            raise StepFailed(exc.code, str(exc)) from exc

        generation.snapshot_template(
            template_id=template.template_id,
            name=template.name,
            content_sha256=template.content_sha256,
        )
        generation.snapshot_llm(
            provider_id=provider.provider_id,
            kind=provider.config.kind,
            model=provider.config.model,
        )
        return template, provider

    @staticmethod
    async def _push_commits(
        uow: UnitOfWork, generation: ReadmeGeneration, settings: ReadmeSettings
    ) -> list[dict[str, Any]] | None:
        source_sha = generation.execution.source_sha
        if not source_sha or not settings.repo_full_name:
            return None
        event = await uow.push_events.latest_for_commit(settings.repo_full_name, source_sha)
        return event.commits if event is not None else None
