"""LLM provider use cases. API keys are encrypted at rest and only ever shown masked."""

import uuid

from app.application.dto.providers import (
    ProviderCreate,
    ProviderDiscovery,
    ProviderResponse,
    ProviderTestResponse,
    ProviderUpdate,
)
from app.application.mappers import provider_response
from app.application.ports import LlmClient, SecretCipher, UnitOfWork
from app.domain.errors import (
    BadRequestError,
    CryptoNotConfigured,
    DuplicateEntityError,
    LlmError,
    NotFoundError,
)
from app.domain.models import LlmProvider
from app.domain.secrets import mask_secret
from app.domain.value_objects import LlmConfig


class ProviderService:
    def __init__(self, cipher: SecretCipher, llm: LlmClient) -> None:
        self._cipher = cipher
        self._llm = llm

    async def list_providers(
        self, uow: UnitOfWork, *, include_inactive: bool = False
    ) -> list[ProviderResponse]:
        rows = await uow.providers.list_all(include_inactive=include_inactive)
        return [self._response(row) for row in rows]

    async def get_provider(self, uow: UnitOfWork, provider_id: uuid.UUID) -> ProviderResponse:
        return self._response(await self._get_row(uow, provider_id))

    async def create_provider(self, uow: UnitOfWork, body: ProviderCreate) -> ProviderResponse:
        if await uow.providers.name_taken(body.name):
            raise DuplicateEntityError("provider name already exists")
        encrypted = self._encrypt(body.api_key) if body.api_key else None
        if body.is_default:
            await uow.providers.clear_default()

        row = LlmProvider(
            name=body.name,
            kind=body.kind,
            base_url=body.base_url.rstrip("/"),
            model=body.model,
            models=self._additional_models(body.models, body.model),
            api_key_encrypted=encrypted,
            api_key_header=body.api_key_header,
            chat_path=body.chat_path,
            is_default=body.is_default,
            is_active=True,
        )
        uow.providers.add(row)
        await uow.commit()
        await uow.refresh(row)
        return self._response(row)

    async def update_provider(
        self, uow: UnitOfWork, provider_id: uuid.UUID, body: ProviderUpdate
    ) -> ProviderResponse:
        row = await self._get_row(uow, provider_id, include_inactive=True)
        values = body.model_dump(exclude_unset=True)

        if (
            "name" in values
            and values["name"] != row.name
            and await uow.providers.name_taken(values["name"], exclude_id=row.id)
        ):
            raise DuplicateEntityError("provider name already exists")
        if body.clear_api_key:
            row.replace_api_key(None)
        if values.get("api_key"):
            row.replace_api_key(self._encrypt(values["api_key"]))
        if values.get("is_default") is True and not row.is_default:
            await uow.providers.clear_default()

        model = body.model or row.model
        if body.model is None:
            values.pop("model", None)
        if "models" in values:
            values["models"] = self._additional_models(body.models, model)
        row.update(values)
        await uow.commit()
        await uow.refresh(row)
        return self._response(row)

    async def delete_provider(self, uow: UnitOfWork, provider_id: uuid.UUID) -> None:
        row = await self._get_row(uow, provider_id, include_inactive=True)
        row.deactivate()
        await uow.commit()

    async def discover_models(self, uow: UnitOfWork, body: ProviderDiscovery) -> list[str]:
        api_key = body.api_key
        header = body.api_key_header
        if body.provider_id:
            row = await self._get_row(uow, body.provider_id, include_inactive=True)
            if row.kind == body.kind and row.base_url.rstrip("/") == body.base_url:
                if "api_key_header" not in body.model_fields_set:
                    header = row.api_key_header
                if not api_key and not body.clear_api_key and (body.kind != "ollama" or header):
                    try:
                        api_key = self._decrypt(row)
                    except CryptoNotConfigured as exc:
                        raise BadRequestError(str(exc)) from exc

        config = LlmConfig(
            kind=body.kind,
            base_url=body.base_url,
            model="",
            api_key=api_key,
            api_key_header=header,
        )
        try:
            return await self._llm.list_models(config)
        except LlmError as exc:
            raise BadRequestError(str(exc)) from exc

    @staticmethod
    def _additional_models(models: list[str], model: str) -> list[str]:
        return [item for item in dict.fromkeys(models) if item != model]

    async def check_connection(
        self, uow: UnitOfWork, provider_id: uuid.UUID
    ) -> ProviderTestResponse:
        row = await self._get_row(uow, provider_id, include_inactive=True)
        try:
            api_key = self._decrypt(row)
        except CryptoNotConfigured as exc:
            return ProviderTestResponse(ok=False, detail=str(exc))
        ok, detail = await self._llm.ping(row.llm_config(api_key))
        return ProviderTestResponse(ok=ok, detail=detail)

    def _response(self, row: LlmProvider) -> ProviderResponse:
        return provider_response(row, api_key_masked=self._masked_key(row))

    def _masked_key(self, row: LlmProvider) -> str | None:
        if not row.has_api_key:
            return None
        try:
            api_key = self._decrypt(row)
        except CryptoNotConfigured:
            return "****"
        return mask_secret(api_key) if api_key is not None else None

    def _decrypt(self, row: LlmProvider) -> str | None:
        return self._cipher.decrypt(row.api_key_encrypted) if row.api_key_encrypted else None

    def _encrypt(self, api_key: str) -> str:
        try:
            return self._cipher.encrypt(api_key)
        except CryptoNotConfigured as exc:
            raise BadRequestError(str(exc)) from exc

    @staticmethod
    async def _get_row(
        uow: UnitOfWork, provider_id: uuid.UUID, *, include_inactive: bool = False
    ) -> LlmProvider:
        row = await uow.providers.get(provider_id)
        if row is None or (not include_inactive and not row.is_active):
            raise NotFoundError("provider not found")
        return row
