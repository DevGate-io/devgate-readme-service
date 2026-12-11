"""Inbound SCM push use case (listener side)."""

import logging
import uuid
from collections.abc import Sequence

from app.application.dto.scm import ScmPushMessage
from app.application.observability import log_context
from app.application.ports import UnitOfWork, UnitOfWorkFactory
from app.application.services.generation.dispatcher import GenerationDispatcher
from app.application.services.push.planner import PushTargetPlanner
from app.domain.errors import GenerationError, PersistenceConflictError, TaskPublishError
from app.domain.models import PushEvent, ReadmeSettings

logger = logging.getLogger(__name__)

type PendingDispatch = tuple[uuid.UUID, uuid.UUID]  # (target_id, generation_id)


class PushService:
    """Records the push, evaluates every matching settings row and enqueues generations.

    The DB transaction is committed **before** tasks are published. A publish
    failure marks the target ``failed`` and raises ``TaskPublishError`` so the
    listener requeues; the redelivery republishes only unpublished/failed work.
    """

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        planner: PushTargetPlanner,
        dispatcher: GenerationDispatcher,
    ) -> None:
        self._uow_factory = uow_factory
        self._planner = planner
        self._dispatcher = dispatcher

    async def process(self, payload: ScmPushMessage) -> None:
        with log_context(
            delivery_id=payload.delivery_id,
            repo=payload.repository.full_name,
            branch=payload.branch,
        ):
            await self._process(payload)

    async def _process(self, payload: ScmPushMessage) -> None:
        async with self._uow_factory() as uow:
            try:
                event = await self._find_event(uow, payload)
                if event is not None:
                    await uow.rollback()
                    await self._redispatch_after_duplicate(payload)
                    return
                event = self._new_event(payload)
                uow.push_events.add(event)
                await uow.flush()

                queued: list[PendingDispatch] = []
                with log_context(push_event_id=event.id):
                    for settings in await self._matching_settings(uow, payload):
                        target, generation_id = await self._planner.plan(
                            uow, settings, event, payload
                        )
                        logger.info(
                            "push evaluated",
                            extra={
                                "service_id": str(settings.service_id),
                                "status": target.status,
                                "reason": target.reason,
                                "generation_id": str(generation_id) if generation_id else None,
                            },
                        )
                        if generation_id is not None:
                            queued.append((target.id, generation_id))
                await uow.commit()
            except PersistenceConflictError:
                await uow.rollback()
                logger.info("Duplicate push delivery")
                await self._redispatch_after_duplicate(payload)
                return
            except Exception:
                await uow.rollback()
                raise

        if not await self._publish(queued, requeue_on_success=False):
            raise TaskPublishError("one or more generation tasks could not be published")

    async def _redispatch_after_duplicate(self, payload: ScmPushMessage) -> None:
        """Republish only ``queued`` generations whose task was never published (or failed)."""
        pending: list[PendingDispatch] = []
        async with self._uow_factory() as uow:
            event = await self._find_event(uow, payload)
            if event is None:
                return

            for settings in await self._matching_settings(uow, payload):
                target = await uow.push_events.find_target(event.id, settings.service_id)
                if target is None:
                    # A previous transaction may have died before creating the target.
                    target, generation_id = await self._planner.plan(uow, settings, event, payload)
                    if generation_id is not None:
                        pending.append((target.id, generation_id))
                    continue
                if target.generation_id is None:
                    continue
                generation = await uow.generations.get(target.generation_id)
                if (
                    generation is not None
                    and generation.is_queued
                    and (not generation.is_task_published or target.has_failed)
                ):
                    target.queue()
                    pending.append((target.id, generation.id))
            await uow.commit()

        if not await self._publish(pending, requeue_on_success=True):
            raise TaskPublishError("one or more generation tasks could not be republished")

    async def _publish(
        self, pending: Sequence[PendingDispatch], *, requeue_on_success: bool
    ) -> bool:
        """Dispatch every task; return ``False`` if any of them failed to publish."""
        ok = True
        for target_id, generation_id in pending:
            try:
                await self._dispatcher.dispatch(generation_id)
            except GenerationError:
                ok = False
                logger.exception("Failed to dispatch generation %s", generation_id)
                await self._update_target(target_id, failed_reason="task_publish_failed")
                continue
            if requeue_on_success:
                await self._update_target(target_id, failed_reason=None)
        return ok

    async def _update_target(self, target_id: uuid.UUID, *, failed_reason: str | None) -> None:
        async with self._uow_factory() as uow:
            target = await uow.push_events.get_target(target_id)
            if target is None:
                return
            if target.generation_id is not None:
                status = await uow.generations.execution_status(
                    target.generation_id, for_update=True
                )
                if status == "cancelled":
                    return
            if failed_reason is None:
                target.queue()
            else:
                target.fail(failed_reason)
            await uow.commit()

    @staticmethod
    async def _find_event(uow: UnitOfWork, payload: ScmPushMessage) -> PushEvent | None:
        return await uow.push_events.find_delivery(
            delivery_id=payload.delivery_id or None,
            integration_id=payload.integration_id,
            repo_full_name=payload.repository.full_name,
            ref=payload.ref,
            after_sha=payload.after,
        )

    @staticmethod
    async def _matching_settings(
        uow: UnitOfWork, payload: ScmPushMessage
    ) -> Sequence[ReadmeSettings]:
        return await uow.settings.list_for_repository(
            payload.integration_id, payload.repository.full_name
        )

    @staticmethod
    def _new_event(payload: ScmPushMessage) -> PushEvent:
        pusher = payload.pusher
        return PushEvent(
            delivery_id=payload.delivery_id or None,
            integration_id=payload.integration_id,
            repo_full_name=payload.repository.full_name,
            ref=payload.ref,
            branch=payload.branch,
            before_sha=payload.before or None,
            after_sha=payload.after,
            pusher=(pusher.login or pusher.name) if pusher else None,
            sender=payload.sender.login if payload.sender else None,
            commits=[commit.model_dump(by_alias=True, mode="json") for commit in payload.commits],
        )
