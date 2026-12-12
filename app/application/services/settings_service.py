"""README settings use cases."""

import uuid

from app.application.dto.settings import SettingsResponse, SettingsUpsert
from app.application.mappers import empty_settings_response, settings_response
from app.application.ports import UnitOfWork
from app.application.services.audit_trail import AuditTrail
from app.domain.errors import BadRequestError, NotFoundError
from app.domain.models import ReadmeSettings


class SettingsService:
    def __init__(self, audit: AuditTrail) -> None:
        self._audit = audit

    async def get_settings(self, uow: UnitOfWork, service_id: uuid.UUID) -> SettingsResponse:
        row = await uow.settings.get_by_service(service_id)
        if row is None:
            return empty_settings_response(service_id)
        return await self._response(uow, row)

    async def upsert_settings(
        self,
        uow: UnitOfWork,
        service_id: uuid.UUID,
        body: SettingsUpsert,
        *,
        actor: str,
    ) -> SettingsResponse:
        if (
            body.template_id is not None
            and await uow.templates.get_active(body.template_id) is None
        ):
            raise NotFoundError("template not found")
        if body.provider_id is not None:
            provider = await uow.providers.get_active(body.provider_id)
            if provider is None:
                raise NotFoundError("provider not found")
            if body.model is not None and body.model not in provider.available_models:
                raise BadRequestError("Model is not saved for the selected provider")
        elif body.model is not None:
            raise BadRequestError("Select a provider to set a model")

        row = await uow.settings.get_by_service(service_id, for_update=True)
        if row is None:
            row = ReadmeSettings.create(service_id, actor=actor)
            uow.settings.add(row)
        row.reconfigure(body.model_dump(), actor=actor)

        await uow.commit()
        await uow.refresh(row)
        await self._audit.settings_updated(row, actor=actor)
        return await self._response(uow, row)

    @staticmethod
    async def _response(uow: UnitOfWork, row: ReadmeSettings) -> SettingsResponse:
        return settings_response(
            row,
            template=await uow.templates.get(row.template_id) if row.template_id else None,
            provider=await uow.providers.get(row.provider_id) if row.provider_id else None,
            last_generation=(
                await uow.generations.get(row.last_generation_id)
                if row.last_generation_id
                else None
            ),
        )
