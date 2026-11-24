"""Commit of an existing (reviewed) generation: every guard before the repository write."""

from app.application.ports import ServiceCredentials, UnitOfWork
from app.application.services.commit.service import CommitResult, CommitService
from app.application.services.generation.outcomes import GenerationOutcomes
from app.domain.errors import GenerationError
from app.domain.models import ReadmeGeneration


class CommitGate:
    """Approve → commit path.

    Refuses when the generation is not committable, settings moved to another
    branch, review is required but missing, or a newer push/version superseded it
    (the stale generation is then marked ``superseded``).
    """

    def __init__(
        self,
        commits: CommitService,
        outcomes: GenerationOutcomes,
        credentials: ServiceCredentials,
    ) -> None:
        self._commits = commits
        self._outcomes = outcomes
        self._credentials = credentials

    async def commit(
        self, uow: UnitOfWork, generation: ReadmeGeneration, *, actor_id: str
    ) -> CommitResult:
        generation.ensure_ready_for_commit()

        settings = await uow.settings.get_by_service(generation.service_id, for_update=True)
        if settings is None:
            raise GenerationError("settings_not_found")
        settings.ensure_can_commit(generation)

        if settings.is_stale_for(generation) or await uow.generations.newer_exists(generation):
            await self._outcomes.skip(uow, generation, "superseded")
            raise GenerationError("superseded")

        result = await self._commits.commit(
            uow,
            generation,
            settings,
            auth_header=self._credentials.auth_header(),
            actor_id=actor_id,
            target_label=str(generation.service_id),
        )
        await self._outcomes.sync_push_target(uow, generation)
        await uow.commit()
        return result
