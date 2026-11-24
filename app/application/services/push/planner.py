"""Per-settings evaluation of a push: skip with a reason or queue a generation."""

import uuid

from app.application.dto.scm import ScmPushMessage
from app.application.ports import UnitOfWork
from app.application.services.generation.factory import GenerationFactory
from app.application.services.generation.order import GenerationOrder
from app.application.services.push.policy import PushTriggerPolicy
from app.domain.errors import GenerationError
from app.domain.models import PushEvent, PushEventTarget, ReadmeSettings

# Reasons that still move ``latest_seen_sha``: a new generation, or one that a
# running generation will pick up as a follow-up (so the push is never lost).
_COALESCING_REASONS = (None, "generation_in_progress")


class PushTargetPlanner:
    def __init__(self, policy: PushTriggerPolicy, factory: GenerationFactory) -> None:
        self._policy = policy
        self._factory = factory

    async def plan(
        self,
        uow: UnitOfWork,
        settings: ReadmeSettings,
        event: PushEvent,
        payload: ScmPushMessage,
    ) -> tuple[PushEventTarget, uuid.UUID | None]:
        target = await self._target(uow, settings, event)

        reason = self._policy.skip_reason(settings, payload)
        if reason is None and await uow.generations.has_active(
            settings.service_id, settings.branch
        ):
            reason = "generation_in_progress"
        if reason is None and await self._in_cooldown(uow, settings):
            reason = "cooldown"

        if reason in _COALESCING_REASONS:
            settings.observe_push(payload.after)

        if reason is not None:
            target.skip(reason)
            return target, None
        if not settings.has_repository_target:
            target.skip("repository_not_configured")
            return target, None

        try:
            generation = await self._factory.create(
                uow,
                settings.id,
                GenerationOrder.push(
                    source_sha=payload.after,
                    trigger_ref=payload.delivery_id or str(event.id),
                    commit_requested=settings.push_commit_requested,
                ),
            )
        except GenerationError as exc:
            target.fail(exc.code)
            return target, None

        target.queue(generation.id)
        return target, generation.id

    @staticmethod
    async def _target(
        uow: UnitOfWork, settings: ReadmeSettings, event: PushEvent
    ) -> PushEventTarget:
        target = await uow.push_events.find_target(event.id, settings.service_id)
        if target is None:
            target = PushEventTarget.for_settings(
                push_event_id=event.id, service_id=settings.service_id, settings_id=settings.id
            )
            uow.push_events.add_target(target)
            await uow.flush()
        return target

    @staticmethod
    async def _in_cooldown(uow: UnitOfWork, settings: ReadmeSettings) -> bool:
        """Counted from the latest generation of any trigger."""
        if not settings.has_cooldown:
            return False
        last = await uow.generations.last_created_at(settings.service_id, settings.branch)
        return settings.cooldown_active(last)
