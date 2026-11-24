"""LLM response cache keyed by the prompt hash."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models import LlmCache
from app.domain.value_objects import LlmConfig


class SqlAlchemyLlmCacheRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, prompt_hash: str) -> str | None:
        result = await self._session.execute(
            select(LlmCache.response).where(LlmCache.prompt_hash == prompt_hash)
        )
        return result.scalar_one_or_none()

    async def put(self, prompt_hash: str, config: LlmConfig, response: str) -> None:
        await self._session.merge(
            LlmCache(
                prompt_hash=prompt_hash,
                provider_kind=config.kind,
                model=config.model,
                response=response,
            )
        )
