"""Inbound SCM push use cases and push-event query helpers."""

import logging
import re
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.dto.push_events import PushEventResponse, PushEventTargetResponse
from app.application.dto.scm import ScmPushMessage
from app.application.services.generation_service import GenerationService
from app.config import get_settings
from app.domain.constants import SYSTEM_ACTOR
from app.domain.errors import GenerationError, TaskPublishError
from app.domain.models import (
    GenerationExecution,
    PushEvent,
    PushEventTarget,
    ReadmeGeneration,
    ReadmeSettings,
)
from app.infrastructure.persistence.database import SessionLocal

logger = logging.getLogger(__name__)

_RELEVANT_PATTERNS = [
    re.compile(r"(^|/)readme[^/]*\.md$", re.IGNORECASE),
    re.compile(
        r"(^|/)(pyproject\.toml|package\.json|requirements[^/]*\.txt|go\.mod|Cargo\.toml|"
        r"pom\.xml|build\.gradle(\.kts)?|settings\.gradle(\.kts)?|Makefile|Dockerfile|"
        r"docker-compose[^/]*|compose[^/]*|openapi[^/]*|swagger[^/]*|mkdocs\.yml)$",
        re.IGNORECASE,
    ),
    re.compile(r"(^|/)\.env[^/]*$", re.IGNORECASE),
    re.compile(r"^docs/.*\.md$", re.IGNORECASE),
    re.compile(r"^(src|app|services)/", re.IGNORECASE),
    re.compile(r"^\.github/workflows/.*\.ya?ml$", re.IGNORECASE),
    re.compile(r"^\.gitlab-ci\.ya?ml$", re.IGNORECASE),
]


class PushService:
    def __init__(self, generations: GenerationService) -> None:
        self._generations = generations

    async def process(self, payload: ScmPushMessage) -> None:
        async with SessionLocal() as session:
            try:
                event, created = await self._find_or_create_event(session, payload)
                if not created:
                    await session.rollback()
                    await self._redispatch_after_duplicate(payload)
                    return
                if event.created_at is None:
                    event.created_at = datetime.now(UTC)

                settings_rows = (
                    await session.scalars(
                        select(ReadmeSettings).where(
                            ReadmeSettings.integration_id == payload.integration_id,
                            func.lower(ReadmeSettings.repo_full_name)
                            == payload.repository.full_name.lower(),
                        )
                    )
                ).all()

                queued: list[tuple[uuid.UUID, uuid.UUID]] = []
                for settings in settings_rows:
                    target, generation_id = await self._evaluate_settings(
                        session, settings, event, payload
                    )
                    if generation_id is not None:
                        queued.append((target.id, generation_id))

                await session.commit()
            except IntegrityError:
                await session.rollback()
                logger.info("Duplicate push delivery %s", payload.delivery_id)
                await self._redispatch_after_duplicate(payload)
                return
            except Exception:
                await session.rollback()
                raise

        failed = False
        for target_id, generation_id in queued:
            try:
                await self._generations.dispatch(generation_id)
            except GenerationError:
                failed = True
                logger.exception("Failed to dispatch generation %s", generation_id)
                await self._mark_target_failed(target_id, "task_publish_failed")

        if failed:
            # Requeue so the duplicate-delivery path can retry publishing the task.
            raise TaskPublishError("one or more generation tasks could not be published")

    async def list_events(
        self,
        session: AsyncSession,
        *,
        repo: str | None = None,
        service_id: uuid.UUID | None = None,
        target_status: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> list[PushEventResponse]:
        stmt = select(PushEvent).order_by(PushEvent.created_at.desc()).limit(limit).offset(offset)
        if repo:
            stmt = stmt.where(func.lower(PushEvent.repo_full_name) == repo.lower())
        if service_id or target_status:
            target_filters = []
            if service_id:
                target_filters.append(PushEventTarget.service_id == service_id)
            if target_status:
                target_filters.append(PushEventTarget.status == target_status)
            event_ids = select(PushEventTarget.push_event_id).where(*target_filters)
            stmt = stmt.where(PushEvent.id.in_(event_ids))

        events = (await session.scalars(stmt)).all()
        if not events:
            return []

        targets = (
            await session.scalars(
                select(PushEventTarget).where(
                    PushEventTarget.push_event_id.in_([event.id for event in events])
                )
            )
        ).all()
        by_event: dict[uuid.UUID, list[PushEventTarget]] = {}
        for target in targets:
            by_event.setdefault(target.push_event_id, []).append(target)

        result: list[PushEventResponse] = []
        for event in events:
            result.append(
                PushEventResponse(
                    id=event.id,
                    delivery_id=event.delivery_id,
                    integration_id=event.integration_id,
                    repo_full_name=event.repo_full_name,
                    ref=event.ref,
                    branch=event.branch,
                    before_sha=event.before_sha,
                    after_sha=event.after_sha,
                    pusher=event.pusher,
                    sender=event.sender,
                    created_at=event.created_at,
                    targets=[
                        PushEventTargetResponse(
                            service_id=target.service_id,
                            settings_id=target.settings_id,
                            status=target.status,
                            reason=target.reason,
                            generation_id=target.generation_id,
                        )
                        for target in by_event.get(event.id, [])
                    ],
                )
            )
        return result

    async def _find_event(
        self, session: AsyncSession, payload: ScmPushMessage
    ) -> PushEvent | None:
        event: PushEvent | None = None
        if payload.delivery_id:
            event = await session.scalar(
                select(PushEvent).where(PushEvent.delivery_id == payload.delivery_id)
            )
        if event is None:
            event = await session.scalar(
                select(PushEvent).where(
                    PushEvent.integration_id == payload.integration_id,
                    PushEvent.repo_full_name == payload.repository.full_name,
                    PushEvent.ref == payload.ref,
                    PushEvent.after_sha == payload.after,
                )
            )
        return event

    async def _find_or_create_event(
        self, session: AsyncSession, payload: ScmPushMessage
    ) -> tuple[PushEvent, bool]:
        event = await self._find_event(session, payload)
        if event is not None:
            return event, False

        event = PushEvent(
            delivery_id=payload.delivery_id or None,
            integration_id=payload.integration_id,
            repo_full_name=payload.repository.full_name,
            ref=payload.ref,
            branch=payload.branch,
            before_sha=payload.before or None,
            after_sha=payload.after,
            pusher=(payload.pusher.login or payload.pusher.name) if payload.pusher else None,
            sender=payload.sender.login if payload.sender else None,
            commits=[commit.model_dump(by_alias=True, mode="json") for commit in payload.commits],
        )
        session.add(event)
        await session.flush()
        return event, True

    async def _evaluate_settings(
        self,
        session: AsyncSession,
        settings: ReadmeSettings,
        event: PushEvent,
        payload: ScmPushMessage,
    ) -> tuple[PushEventTarget, uuid.UUID | None]:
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
            await session.flush()

        reason = self._skip_reason(settings, payload)

        running = False
        if reason is None:
            running = (
                await session.scalar(
                    select(ReadmeGeneration.id)
                    .join(ReadmeGeneration.execution)
                    .where(
                        ReadmeGeneration.service_id == settings.service_id,
                        ReadmeGeneration.branch == settings.branch,
                        GenerationExecution.status.in_(("queued", "running")),
                    )
                    .limit(1)
                )
                is not None
            )
            if running:
                reason = "generation_in_progress"

        if reason is None and await self._cooldown_active(session, settings):
            reason = "cooldown"

        # Coalescing: only a new generation or an in-progress one may move the marker.
        if reason in (None, "generation_in_progress"):
            settings.latest_seen_sha = payload.after

        if reason is not None:
            target.status = "skipped"
            target.reason = reason
            return target, None

        if not settings.integration_id or not settings.repo_full_name:
            target.status = "skipped"
            target.reason = "repository_not_configured"
            return target, None

        try:
            generation = await self._generations.create_generation(
                session,
                settings.id,
                trigger="push",
                source_sha=payload.after,
                trigger_ref=payload.delivery_id or str(event.id),
                created_by=SYSTEM_ACTOR,
                commit_requested=settings.auto_commit and not settings.review_required,
            )
        except GenerationError as exc:
            target.status = "failed"
            target.reason = exc.code
            return target, None

        target.status = "queued"
        target.reason = None
        target.generation_id = generation.id
        return target, generation.id

    @staticmethod
    def _skip_reason(settings: ReadmeSettings, payload: ScmPushMessage) -> str | None:
        if not settings.enabled:
            return "disabled"
        if settings.branch != payload.branch:
            return "other_branch"
        if payload.deleted or not payload.after or set(payload.after) == {"0"}:
            return "branch_deleted"
        if settings.last_commit_sha and settings.last_commit_sha == payload.after:
            return "own_commit"

        head_message = payload.head_commit.message if payload.head_commit else ""
        commit_messages = [head_message, *(commit.message for commit in payload.commits)]
        if settings.commit_marker and any(
            settings.commit_marker in message for message in commit_messages
        ):
            return "bot_commit"

        cfg = get_settings()
        bot_emails = {cfg.readme_commit_author_email.lower()}
        bot_names = {cfg.readme_commit_author_name.lower()}
        actors = [payload.pusher, payload.sender]
        for commit in payload.commits:
            actors.append(commit.author)
        for actor in actors:
            if actor is None:
                continue
            if actor.email and actor.email.lower() in bot_emails:
                return "bot_actor"
            if actor.name and actor.name.lower() in bot_names:
                return "bot_actor"

        if settings.trigger_mode == "manual":
            return "manual_only"
        if settings.trigger_mode == "relevant_changes" and not PushService._has_relevant_changes(
            payload
        ):
            return "no_relevant_changes"
        return None

    @staticmethod
    def _has_relevant_changes(payload: ScmPushMessage) -> bool:
        for commit in payload.commits:
            for path in [*commit.added, *commit.modified, *commit.removed]:
                clean = path.replace("\\", "/")
                if any(pattern.search(clean) for pattern in _RELEVANT_PATTERNS):
                    return True
        return False

    async def _cooldown_active(self, session: AsyncSession, settings: ReadmeSettings) -> bool:
        if settings.cooldown_seconds <= 0:
            return False
        last_created = await session.scalar(
            select(ReadmeGeneration.created_at)
            .where(
                ReadmeGeneration.service_id == settings.service_id,
                ReadmeGeneration.branch == settings.branch,
            )
            .order_by(ReadmeGeneration.created_at.desc())
            .limit(1)
        )
        if last_created is None:
            return False
        if last_created.tzinfo is None:
            last_created = last_created.replace(tzinfo=UTC)
        return datetime.now(UTC) - last_created < timedelta(seconds=settings.cooldown_seconds)

    async def _set_target_status(
        self, target_id: uuid.UUID, status: str, reason: str | None
    ) -> None:
        async with SessionLocal() as session:
            target = await session.get(PushEventTarget, target_id)
            if target is not None:
                target.status = status
                target.reason = reason
                await session.commit()

    async def _mark_target_failed(self, target_id: uuid.UUID, reason: str) -> None:
        await self._set_target_status(target_id, "failed", reason)

    async def _redispatch_after_duplicate(self, payload: ScmPushMessage) -> None:
        pending: list[tuple[uuid.UUID, uuid.UUID]] = []
        async with SessionLocal() as session:
            event = await self._find_event(session, payload)
            if event is None:
                return

            settings_rows = (
                await session.scalars(
                    select(ReadmeSettings).where(
                        ReadmeSettings.integration_id == payload.integration_id,
                        func.lower(ReadmeSettings.repo_full_name)
                        == payload.repository.full_name.lower(),
                    )
                )
            ).all()
            for settings in settings_rows:
                target = await session.scalar(
                    select(PushEventTarget).where(
                        PushEventTarget.push_event_id == event.id,
                        PushEventTarget.service_id == settings.service_id,
                    )
                )
                if target is None:
                    # A previous transaction may have died before creating the target.
                    target, generation_id = await self._evaluate_settings(
                        session, settings, event, payload
                    )
                    if generation_id is not None:
                        pending.append((target.id, generation_id))
                    continue
                if target.generation_id is None:
                    continue
                generation = await session.get(ReadmeGeneration, target.generation_id)
                if (
                    generation is not None
                    and generation.execution.status == "queued"
                    and (
                        generation.execution.task_published_at is None or target.status == "failed"
                    )
                ):
                    target.status = "queued"
                    target.reason = None
                    pending.append((target.id, generation.id))

            await session.commit()

        failed = False
        for target_id, generation_id in pending:
            try:
                await self._generations.dispatch(generation_id)
                await self._set_target_status(target_id, "queued", None)
            except GenerationError:
                failed = True
                logger.exception("Failed to redispatch generation %s", generation_id)
                await self._mark_target_failed(target_id, "task_publish_failed")

        if failed:
            raise TaskPublishError("one or more generation tasks could not be republished")
