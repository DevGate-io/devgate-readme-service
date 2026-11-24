"""Follow-up generation for a push that arrived while the previous run was busy."""

import logging

from app.application.ports import UnitOfWork
from app.application.services.generation.dispatcher import GenerationDispatcher
from app.application.services.generation.factory import GenerationFactory
from app.application.services.generation.order import GenerationOrder
from app.domain.errors import GenerationError
from app.domain.models import PushEventTarget, ReadmeGeneration, ReadmeSettings

logger = logging.getLogger(__name__)


class FollowUpScheduler:
    def __init__(self, factory: GenerationFactory, dispatcher: GenerationDispatcher) -> None:
        self._factory = factory
        self._dispatcher = dispatcher

    async def schedule_after(
        self, uow: UnitOfWork, settings: ReadmeSettings, generation: ReadmeGeneration
    ) -> None:
        if not generation.is_push_triggered:
            return
        # Reload: a newer push may have moved latest_seen_sha in another transaction
        # while this generation was running (without it that push would be lost).
        fresh = await uow.settings.reload(settings.id)
        if fresh is None or not fresh.repo_full_name:
            return
        source_sha = fresh.unprocessed_push_after(generation)
        if source_sha is None:
            return
        if await uow.generations.exists_for_source(
            generation.service_id, generation.branch, source_sha
        ):
            return

        event = await uow.push_events.latest_for_commit(fresh.repo_full_name, source_sha)
        if event is None:
            return

        try:
            followup = await self._factory.create(
                uow,
                fresh.id,
                GenerationOrder.push(
                    source_sha=source_sha,
                    trigger_ref=event.delivery_id or f"follow-up:{generation.id}",
                    commit_requested=fresh.push_commit_requested,
                ),
            )
            target = await uow.push_events.find_target(event.id, fresh.service_id)
            if target is None:
                target = PushEventTarget.for_settings(
                    push_event_id=event.id, service_id=fresh.service_id, settings_id=fresh.id
                )
                uow.push_events.add_target(target)
            target.queue(followup.id)
            await uow.commit()
        except GenerationError:
            await uow.rollback()
            return

        try:
            await self._dispatcher.dispatch(followup.id, mark_failed=True)
        except GenerationError:
            logger.exception("Failed to dispatch follow-up generation %s", followup.id)
