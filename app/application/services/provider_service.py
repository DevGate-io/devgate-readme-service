"""LLM provider use cases."""

import uuid

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.dto.providers import (
    ProviderCreate,
    ProviderResponse,
    ProviderTestResponse,
    ProviderUpdate,
)
from app.application.mappers import provider_response
from app.domain.errors import (
    BadRequestError,
    CryptoNotConfigured,
    DuplicateEntityError,
    NotFoundError,
)
from app.domain.models import LlmProvider
from app.infrastructure.llm import LlmConfig, test_provider
from app.infrastructure.security.crypto import decrypt_secret, encrypt_secret


class ProviderService:
    async def list_providers(
        self, session: AsyncSession, *, include_inactive: bool = False
    ) -> list[ProviderResponse]:
        stmt = select(LlmProvider)
        if not include_inactive:
            stmt = stmt.where(LlmProvider.is_active.is_(True))
        rows = (
            await session.scalars(stmt.order_by(LlmProvider.is_default.desc(), LlmProvider.name))
        ).all()
        return [provider_response(row) for row in rows]

    async def get_provider(
        self, session: AsyncSession, provider_id: uuid.UUID
    ) -> ProviderResponse:
        row = await self._get_row(session, provider_id)
        return provider_response(row)

    async def create_provider(
        self, session: AsyncSession, body: ProviderCreate
    ) -> ProviderResponse:
        exists = await session.scalar(select(LlmProvider.id).where(LlmProvider.name == body.name))
        if exists is not None:
            raise DuplicateEntityError("provider name already exists")

        encrypted = None
        if body.api_key:
            try:
                encrypted = encrypt_secret(body.api_key)
            except CryptoNotConfigured as exc:
                raise BadRequestError(str(exc)) from exc

        if body.is_default:
            await session.execute(update(LlmProvider).values(is_default=False))

        row = LlmProvider(
            name=body.name,
            kind=body.kind,
            base_url=body.base_url.rstrip("/"),
            model=body.model,
            api_key_encrypted=encrypted,
            is_default=body.is_default,
            is_active=True,
        )
        session.add(row)
        await session.commit()
        await session.refresh(row)
        return provider_response(row)

    async def update_provider(
        self, session: AsyncSession, provider_id: uuid.UUID, body: ProviderUpdate
    ) -> ProviderResponse:
        row = await self._get_row(session, provider_id, include_inactive=True)
        values = body.model_dump(exclude_unset=True)

        if "name" in values and values["name"] != row.name:
            exists = await session.scalar(
                select(LlmProvider.id).where(
                    LlmProvider.name == values["name"], LlmProvider.id != row.id
                )
            )
            if exists is not None:
                raise DuplicateEntityError("provider name already exists")

        if body.clear_api_key:
            row.api_key_encrypted = None

        if "api_key" in values and values["api_key"]:
            try:
                row.api_key_encrypted = encrypt_secret(values["api_key"])
            except CryptoNotConfigured as exc:
                raise BadRequestError(str(exc)) from exc

        if values.get("is_default") is True and not row.is_default:
            await session.execute(update(LlmProvider).values(is_default=False))

        for key in ("name", "kind", "base_url", "model", "is_default", "is_active"):
            if key in values:
                setattr(row, key, values[key])
        if "base_url" in values and values["base_url"]:
            row.base_url = values["base_url"].rstrip("/")

        await session.commit()
        await session.refresh(row)
        return provider_response(row)

    async def delete_provider(self, session: AsyncSession, provider_id: uuid.UUID) -> None:
        row = await self._get_row(session, provider_id, include_inactive=True)
        row.is_active = False
        row.is_default = False
        await session.commit()

    async def check_connection(
        self, session: AsyncSession, provider_id: uuid.UUID
    ) -> ProviderTestResponse:
        row = await self._get_row(session, provider_id, include_inactive=True)
        api_key = None
        if row.api_key_encrypted:
            try:
                api_key = decrypt_secret(row.api_key_encrypted)
            except (CryptoNotConfigured, ValueError) as exc:
                return ProviderTestResponse(ok=False, detail=str(exc))
        ok, detail = await test_provider(
            LlmConfig(
                kind=row.kind,
                base_url=row.base_url,
                model=row.model,
                api_key=api_key,
                provider_id=str(row.id),
                provider_name=row.name,
            )
        )
        return ProviderTestResponse(ok=ok, detail=detail)

    async def _get_row(
        self, session: AsyncSession, provider_id: uuid.UUID, *, include_inactive: bool = False
    ) -> LlmProvider:
        row = await session.get(LlmProvider, provider_id)
        if row is None or (not include_inactive and not row.is_active):
            raise NotFoundError("provider not found")
        return row
