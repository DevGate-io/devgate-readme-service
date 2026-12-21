"""Worker entry point for ``readme.generate``: locking and last-resort failure handling."""

import logging
import uuid

from app.application.observability import log_context
from app.application.ports import GenerationJournal, LockManager, UnitOfWorkFactory
from app.application.services.audit_trail import AuditTrail
from app.application.services.generation.outcomes import GenerationOutcomes
from app.application.services.generation.pipeline import GenerationPipeline
from app.domain.errors import GenerationLocked

logger = logging.getLogger(__name__)


class GenerationRunner:
    """Runs one generation per ``service_id:branch`` lock.

    ``GenerationLocked`` propagates so Celery can retry; any other error marks
    the generation ``failed`` instead of leaving it ``running`` forever.
    """

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        locks: LockManager,
        pipeline: GenerationPipeline,
        outcomes: GenerationOutcomes,
        audit: AuditTrail,
        journal: GenerationJournal,
    ) -> None:
        self._uow_factory = uow_factory
        self._locks = locks
        self._pipeline = pipeline
        self._outcomes = outcomes
        self._audit = audit
        self._journal = journal

    async def run(self, generation_id: uuid.UUID, auth_header: str | None = None) -> None:
        with log_context(generation_id=generation_id):
            await self._journal.record(generation_id, "worker_started")
            try:
                await self._run_locked(generation_id, auth_header)
            except GenerationLocked:
                logger.info("generation lock is busy, the task will be retried")
                await self._journal.record(
                    generation_id,
                    "lock_busy",
                    level="warning",
                    details={"retry_in_s": 60},
                )
                raise
            except Exception as exc:
                logger.exception("Unhandled generation failure")
                await self._record_internal_failure(generation_id, exc)

    async def mark_failed(self, generation_id: uuid.UUID, reason: str, error: str) -> None:
        """Fail an orphaned queued/running generation (e.g. lock retries exhausted)."""
        async with self._uow_factory() as uow:
            await uow.generations.execution_status(generation_id, for_update=True)
            generation = await uow.generations.get(generation_id)
            if generation is None or not generation.is_active:
                return
            await self._outcomes.fail(uow, generation, reason, error[:2000])

    async def _run_locked(self, generation_id: uuid.UUID, auth_header: str | None) -> None:
        async with self._uow_factory() as uow:
            generation = await uow.generations.get(generation_id)
            if generation is None or not generation.is_queued:
                return
            lock_key = generation.lock_key

        lock = await self._locks.try_acquire(lock_key)
        if lock is None:
            raise GenerationLocked(lock_key)
        try:
            async with self._uow_factory() as uow:
                await self._pipeline.execute(uow, generation_id, auth_header)
        finally:
            await lock.release()

    async def _record_internal_failure(self, generation_id: uuid.UUID, exc: Exception) -> None:
        async with self._uow_factory() as uow:
            await uow.generations.execution_status(generation_id, for_update=True)
            generation = await uow.generations.get(generation_id)
            if generation is None or generation.is_finished:
                return
            generation.fail(None, f"internal error: {exc}")
            await self._outcomes.sync_push_target(uow, generation)
            await uow.commit()
            await self._journal.record(
                generation_id,
                "failed",
                level="error",
                message=f"internal error: {exc}",
                details={"reason": "internal_error"},
            )
            await self._audit.internal_failure(generation)
            await self._audit.generation_finished(generation)
