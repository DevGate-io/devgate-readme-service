"""LLM response cache backed by the llm_cache table."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models import LlmCache
from app.domain.value_objects.llm import LlmConfig


async def get_cached(session: AsyncSession, key: str) -> str | None:
    result = await session.execute(select(LlmCache.response).where(LlmCache.prompt_hash == key))
    return result.scalar_one_or_none()


async def put_cached(session: AsyncSession, key: str, config: LlmConfig, response: str) -> None:
    row = LlmCache(
        prompt_hash=key,
        provider_kind=config.kind,
        model=config.model,
        response=response,
    )
    await session.merge(row)
