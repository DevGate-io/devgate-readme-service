"""Audit events of README use cases.

One place knows the payload shape of every ``readme.*`` action (they are
consumed by audit-service, whose ``Action`` enum mirrors these values).
"""

from typing import Any
from uuid import UUID

from app.application.ports import AuditEvent, AuditPublisher
from app.domain.constants import (
    AUDIT_GENERATED,
    AUDIT_GENERATION_FAILED,
    AUDIT_REVIEW_APPROVED,
    AUDIT_REVIEW_EDITED,
    AUDIT_REVIEW_REJECTED,
    AUDIT_REVIEW_REQUESTED,
    AUDIT_SETTINGS_UPDATED,
    AUDIT_TEMPLATE_CREATED,
    AUDIT_TEMPLATE_DELETED,
    AUDIT_TEMPLATE_UPDATED,
    SYSTEM_ACTOR,
)
from app.domain.models import ReadmeGeneration, ReadmeSettings, ReadmeTemplate


class AuditTrail:
    def __init__(self, publisher: AuditPublisher) -> None:
        self._publisher = publisher

    # ---- configuration -------------------------------------------------------------

    async def settings_updated(self, settings: ReadmeSettings, *, actor: str) -> None:
        await self._publish(
            AUDIT_SETTINGS_UPDATED,
            actor,
            "readme-settings",
            settings.id,
            settings.repo_full_name or str(settings.service_id),
            {
                "serviceId": str(settings.service_id),
                "enabled": settings.enabled,
                "repoFullName": settings.repo_full_name,
                "branch": settings.branch,
                "outputPath": settings.output_path,
                "reviewRequired": settings.review_required,
            },
        )

    async def template_created(self, template: ReadmeTemplate, *, actor: str) -> None:
        await self._template_event(
            AUDIT_TEMPLATE_CREATED,
            template,
            actor,
            {"name": template.name, "isDefault": template.is_default},
        )

    async def template_updated(self, template: ReadmeTemplate, *, actor: str) -> None:
        await self._template_event(
            AUDIT_TEMPLATE_UPDATED,
            template,
            actor,
            {
                "name": template.name,
                "isDefault": template.is_default,
                "isActive": template.is_active,
            },
        )

    async def template_deleted(self, template: ReadmeTemplate, *, actor: str) -> None:
        await self._template_event(
            AUDIT_TEMPLATE_DELETED, template, actor, {"name": template.name}
        )

    # ---- generation run ------------------------------------------------------------

    async def generation_finished(
        self, generation: ReadmeGeneration, *, target_label: str | None = None
    ) -> None:
        if not generation.is_finished or generation.execution.trigger not in {"manual", "retry"}:
            return
        try:
            initiator_id = str(UUID(generation.created_by))
        except ValueError:
            return
        if initiator_id == SYSTEM_ACTOR:
            return

        await self._publisher.publish(
            AuditEvent(
                action=f"readme.run.{generation.execution.status}",
                actor_id=initiator_id,
                target_type="service",
                target_id=generation.service_id,
                target_label=target_label or str(generation.service_id),
                notification_id=generation.id,
            )
        )

    async def generation_failed(
        self, generation: ReadmeGeneration, *, stage: str, error: str
    ) -> None:
        await self._service_event(
            AUDIT_GENERATION_FAILED,
            generation,
            generation.created_by,
            str(generation.service_id),
            {
                "generationId": str(generation.id),
                "stage": stage,
                "branch": generation.branch,
                **self._llm(generation),
                "error": error[:1000],
            },
        )

    async def internal_failure(self, generation: ReadmeGeneration) -> None:
        await self._service_event(
            AUDIT_GENERATION_FAILED,
            generation,
            generation.created_by,
            str(generation.service_id),
            {
                "generationId": str(generation.id),
                "stage": "internal",
                "branch": generation.branch,
                "error": generation.execution.error,
            },
        )

    async def draft_generated(self, generation: ReadmeGeneration, *, target_label: str) -> None:
        await self._service_event(
            AUDIT_GENERATED,
            generation,
            generation.created_by,
            target_label,
            {
                "generationId": str(generation.id),
                "branch": generation.branch,
                **self._llm(generation),
                "reviewStatus": generation.review.status,
                "commitStatus": "none",
                "commitSha": None,
                "commitUrl": None,
                "committed": False,
                "contentLength": self._content_length(generation),
            },
        )

    async def review_requested(self, generation: ReadmeGeneration, *, target_label: str) -> None:
        await self._service_event(
            AUDIT_REVIEW_REQUESTED,
            generation,
            generation.created_by,
            target_label,
            {
                "generationId": str(generation.id),
                "serviceId": str(generation.service_id),
                "branch": generation.branch,
                "version": generation.version,
                "trigger": generation.execution.trigger,
                "contentLength": self._content_length(generation),
            },
        )

    # ---- commit --------------------------------------------------------------------

    async def committed(
        self, generation: ReadmeGeneration, *, actor_id: str, target_label: str
    ) -> None:
        await self._service_event(
            AUDIT_GENERATED,
            generation,
            actor_id,
            target_label,
            {
                "generationId": str(generation.id),
                "serviceId": str(generation.service_id),
                "branch": generation.branch,
                **self._llm(generation),
                "reviewStatus": generation.review.status,
                "commitStatus": "committed",
                "commitSha": generation.commit.sha,
                "commitUrl": generation.commit.url,
                "committed": True,
                "contentLength": self._content_length(generation),
            },
        )

    async def commit_failed(
        self, generation: ReadmeGeneration, *, actor_id: str, target_label: str, reason: str
    ) -> None:
        await self._service_event(
            AUDIT_GENERATION_FAILED,
            generation,
            actor_id,
            target_label,
            {
                "generationId": str(generation.id),
                "stage": "commit",
                "reason": reason,
                "branch": generation.branch,
                **self._llm(generation),
                "reviewStatus": generation.review.status,
                "error": generation.execution.error,
            },
        )

    # ---- review --------------------------------------------------------------------

    async def review_edited(self, generation: ReadmeGeneration, *, actor: str) -> None:
        await self._review_event(
            AUDIT_REVIEW_EDITED,
            generation,
            actor,
            {"contentLength": self._content_length(generation)},
        )

    async def review_approved(self, generation: ReadmeGeneration, *, actor: str) -> None:
        await self._review_event(
            AUDIT_REVIEW_APPROVED,
            generation,
            actor,
            {
                "comment": generation.review.comment,
                "commitStatus": generation.commit.status,
                "commitSha": generation.commit.sha,
            },
        )

    async def review_rejected(self, generation: ReadmeGeneration, *, actor: str) -> None:
        await self._review_event(
            AUDIT_REVIEW_REJECTED, generation, actor, {"comment": generation.review.comment}
        )

    # ---- helpers -------------------------------------------------------------------

    async def _service_event(
        self,
        action: str,
        generation: ReadmeGeneration,
        actor_id: str,
        target_label: str,
        payload: dict[str, Any],
    ) -> None:
        await self._publish(
            action, actor_id, "service", generation.service_id, target_label, payload
        )

    async def _review_event(
        self,
        action: str,
        generation: ReadmeGeneration,
        actor: str,
        extra: dict[str, Any],
    ) -> None:
        await self._publish(
            action,
            actor,
            "readme-generation",
            generation.id,
            str(generation.service_id),
            {
                "generationId": str(generation.id),
                "serviceId": str(generation.service_id),
                "branch": generation.branch,
                "version": generation.version,
                **extra,
            },
        )

    async def _template_event(
        self, action: str, template: ReadmeTemplate, actor: str, payload: dict[str, Any]
    ) -> None:
        await self._publish(action, actor, "readme-template", template.id, template.name, payload)

    async def _publish(
        self,
        action: str,
        actor_id: str,
        target_type: str,
        target_id: object,
        target_label: str,
        payload: dict[str, Any],
    ) -> None:
        await self._publisher.publish(
            AuditEvent(
                action=action,
                actor_id=actor_id,
                target_type=target_type,
                target_id=str(target_id),
                target_label=target_label,
                payload=payload,
            )
        )

    @staticmethod
    def _llm(generation: ReadmeGeneration) -> dict[str, Any]:
        return {"provider": generation.llm_kind, "model": generation.llm_model}

    @staticmethod
    def _content_length(generation: ReadmeGeneration) -> int:
        document = generation.document
        return len(document.content) if document is not None and document.content else 0
