"""Terminal outcomes of a run: persisted, mirrored to push targets and audited."""

from app.application.ports import GenerationJournal, UnitOfWork
from app.application.services.audit_trail import AuditTrail
from app.domain.models import ReadmeGeneration


class GenerationOutcomes:
    def __init__(self, audit: AuditTrail, journal: GenerationJournal) -> None:
        self._audit = audit
        self._journal = journal

    async def sync_push_target(self, uow: UnitOfWork, generation: ReadmeGeneration) -> None:
        target = await uow.push_events.target_for_generation(generation.id)
        if target is not None:
            target.sync_with(generation)

    async def fail(
        self, uow: UnitOfWork, generation: ReadmeGeneration, reason: str, error: str
    ) -> None:
        generation.fail(reason, error)
        await self.sync_push_target(uow, generation)
        await uow.commit()
        await self._journal.record(
            generation.id, "failed", level="error", message=error, details={"reason": reason}
        )
        await self._audit.generation_failed(generation, stage=reason, error=error)
        await self._audit.generation_finished(generation)

    async def skip(self, uow: UnitOfWork, generation: ReadmeGeneration, reason: str) -> None:
        generation.skip(reason)
        await self.sync_push_target(uow, generation)
        await uow.commit()
        await self._journal.record(
            generation.id, "skipped", level="warning", message=reason, details={"reason": reason}
        )
        await self._audit.generation_finished(generation)
