"""Publishing generation tasks to the worker queue."""

import logging
import uuid

from app.application.ports import GenerationJournal, TaskQueue, UnitOfWorkFactory
from app.application.services.audit_trail import AuditTrail
from app.domain.errors import GenerationError

logger = logging.getLogger(__name__)


class GenerationDispatcher:
    """Enqueue after the DB commit; ``task_published_at`` is set in a separate transaction."""

    def __init__(
        self,
        queue: TaskQueue,
        uow_factory: UnitOfWorkFactory,
        journal: GenerationJournal,
        audit: AuditTrail,
    ) -> None:
        self._queue = queue
        self._uow_factory = uow_factory
        self._journal = journal
        self._audit = audit

    async def dispatch(self, generation_id: uuid.UUID, *, mark_failed: bool = False) -> None:
        try:
            await self._queue.enqueue_generation(generation_id)
        except Exception as exc:
            logger.exception("Failed to enqueue generation %s", generation_id)
            if mark_failed:
                await self._mark_publish_failed(generation_id)
            await self._journal.record(
                generation_id, "task_publish_failed", level="error", message=str(exc)
            )
            raise GenerationError("task_publish_failed", str(exc)) from exc

        async with self._uow_factory() as uow:
            generation = await uow.generations.get(generation_id)
            if generation is not None and generation.is_queued:
                generation.mark_task_published()
                await uow.commit()
                await self._journal.record(generation_id, "task_published")

    async def _mark_publish_failed(self, generation_id: uuid.UUID) -> None:
        async with self._uow_factory() as uow:
            await uow.generations.execution_status(generation_id, for_update=True)
            generation = await uow.generations.get(generation_id)
            if generation is not None and generation.is_queued:
                generation.fail(None, "task_publish_failed")
                await uow.commit()
                await self._audit.generation_finished(generation)
