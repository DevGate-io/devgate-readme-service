"""Last step of a run: re-check staleness, then commit (legacy) or hand off to review."""

from typing import Any

from app.application.ports import GenerationJournal, UnitOfWork
from app.application.services.audit_trail import AuditTrail
from app.application.services.commit.service import CommitService
from app.application.services.generation.aborts import StepSkipped
from app.application.services.generation.outcomes import GenerationOutcomes
from app.domain.models import ReadmeGeneration, ReadmeSettings


class DraftFinalizer:
    def __init__(
        self,
        commits: CommitService,
        outcomes: GenerationOutcomes,
        audit: AuditTrail,
        journal: GenerationJournal,
    ) -> None:
        self._commits = commits
        self._outcomes = outcomes
        self._audit = audit
        self._journal = journal

    async def finalize(
        self,
        uow: UnitOfWork,
        generation: ReadmeGeneration,
        settings: ReadmeSettings,
        *,
        initial_fingerprint: tuple[Any, ...],
        auth_header: str,
        target_label: str,
    ) -> None:
        await uow.flush()
        # Settings may have changed while the LLM was running.
        await uow.refresh(settings)

        if settings.is_stale_for(generation):
            raise StepSkipped("superseded")

        commit_now = settings.should_auto_commit(generation)
        settings_changed = initial_fingerprint != settings.fingerprint()
        if settings_changed and (commit_now or generation.is_push_triggered):
            raise StepSkipped("stale_settings")
        if commit_now and settings.commit_mode != "direct":
            raise StepSkipped("commit_mode_not_supported")

        if commit_now:
            await self._commits.commit(
                uow,
                generation,
                settings,
                auth_header=auth_header,
                actor_id=generation.created_by,
                target_label=target_label,
            )
            await self._outcomes.sync_push_target(uow, generation)
        else:
            await self._complete_draft(uow, generation, settings, target_label)
        await uow.commit()
        await self._audit.generation_finished(generation, target_label=target_label)

    async def _complete_draft(
        self,
        uow: UnitOfWork,
        generation: ReadmeGeneration,
        settings: ReadmeSettings,
        target_label: str,
    ) -> None:
        """``review_required=true``: never commit, leave a pending review."""
        if await uow.generations.newer_exists(generation):
            raise StepSkipped("superseded")
        await uow.generations.supersede_older(generation)
        generation.complete_draft(review_required=settings.review_required)
        settings.record_draft(generation.id)
        await self._outcomes.sync_push_target(uow, generation)
        await uow.flush()

        await self._audit.draft_generated(generation, target_label=target_label)
        if generation.is_pending_review:
            await self._audit.review_requested(generation, target_label=target_label)
            await self._journal.record(generation.id, "review_requested")
