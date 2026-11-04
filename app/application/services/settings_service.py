"""README settings use cases."""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.dto.settings import SettingsResponse, SettingsUpsert
from app.application.mappers import (
    generation_summary,
    provider_summary,
    template_summary,
)
from app.domain.constants import (
    DEFAULT_BRANCH,
    DEFAULT_COMMIT_MARKER,
    DEFAULT_COOLDOWN_SECONDS,
    DEFAULT_OUTPUT_PATH,
)
from app.domain.errors import ConflictError, NotFoundError
from app.domain.models import LlmProvider, ReadmeGeneration, ReadmeSettings, ReadmeTemplate
from app.infrastructure.messaging.audit import publish_audit


class SettingsService:
    async def get_settings(self, session: AsyncSession, service_id: uuid.UUID) -> SettingsResponse:
        row = await session.scalar(
            select(ReadmeSettings).where(ReadmeSettings.service_id == service_id)
        )
        if row is None:
            return self.empty_settings(service_id)
        return await self.settings_response(session, row)

    async def upsert_settings(
        self,
        session: AsyncSession,
        service_id: uuid.UUID,
        body: SettingsUpsert,
        *,
        actor: str,
    ) -> SettingsResponse:
        if body.template_id is not None:
            await self._require_active_template(session, body.template_id)
        if body.provider_id is not None:
            await self._require_active_provider(session, body.provider_id)

        row = await session.scalar(
            select(ReadmeSettings).where(ReadmeSettings.service_id == service_id).with_for_update()
        )
        previous_target = None
        if row is None:
            row = ReadmeSettings(
                service_id=service_id,
                created_by=actor,
                updated_by=actor,
            )
            session.add(row)
        else:
            previous_target = (row.integration_id, row.repo_full_name, row.branch, row.output_path)

        values = body.model_dump()
        if values.get("enabled") and (
            not values.get("integration_id") or not values.get("repo_full_name")
        ):
            raise ConflictError("enabled settings require a repository target")

        for key, value in values.items():
            setattr(row, key, value)
        row.updated_by = actor

        new_target = (row.integration_id, row.repo_full_name, row.branch, row.output_path)
        if previous_target is not None and previous_target != new_target:
            row.last_commit_sha = None
            row.latest_seen_sha = None

        await session.commit()
        await session.refresh(row)
        await publish_audit(
            "readme.settings.updated",
            actor,
            "readme-settings",
            row.id,
            row.repo_full_name or str(row.service_id),
            {
                "serviceId": str(row.service_id),
                "enabled": row.enabled,
                "repoFullName": row.repo_full_name,
                "branch": row.branch,
                "outputPath": row.output_path,
                "reviewRequired": row.review_required,
            },
        )
        return await self.settings_response(session, row)

    async def settings_response(
        self, session: AsyncSession, row: ReadmeSettings
    ) -> SettingsResponse:
        template = await session.get(ReadmeTemplate, row.template_id) if row.template_id else None
        provider = await session.get(LlmProvider, row.provider_id) if row.provider_id else None
        last = (
            await session.get(ReadmeGeneration, row.last_generation_id)
            if row.last_generation_id
            else None
        )
        return SettingsResponse(
            service_id=row.service_id,
            configured=bool(row.integration_id and row.repo_full_name),
            enabled=row.enabled,
            integration_id=row.integration_id,
            repo_full_name=row.repo_full_name,
            branch=row.branch,
            output_path=row.output_path,
            review_required=row.review_required,
            auto_commit=row.auto_commit,
            commit_mode=row.commit_mode,
            commit_marker=row.commit_marker,
            skip_ci=row.skip_ci,
            trigger_mode=row.trigger_mode,
            cooldown_seconds=row.cooldown_seconds,
            template=template_summary(template),
            provider=provider_summary(provider),
            last_generation=generation_summary(last) if last else None,
            last_generated_at=row.last_generated_at,
        )

    @staticmethod
    def empty_settings(service_id: uuid.UUID) -> SettingsResponse:
        return SettingsResponse(
            service_id=service_id,
            configured=False,
            enabled=False,
            branch=DEFAULT_BRANCH,
            output_path=DEFAULT_OUTPUT_PATH,
            review_required=True,
            auto_commit=True,
            commit_mode="direct",
            commit_marker=DEFAULT_COMMIT_MARKER,
            skip_ci=True,
            trigger_mode="every_push",
            cooldown_seconds=DEFAULT_COOLDOWN_SECONDS,
        )

    async def _require_active_template(
        self, session: AsyncSession, template_id: uuid.UUID
    ) -> None:
        row = await session.get(ReadmeTemplate, template_id)
        if row is None or not row.is_active:
            raise NotFoundError("template not found")

    async def _require_active_provider(
        self, session: AsyncSession, provider_id: uuid.UUID
    ) -> None:
        row = await session.get(LlmProvider, provider_id)
        if row is None or not row.is_active:
            raise NotFoundError("provider not found")
