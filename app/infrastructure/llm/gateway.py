"""``LlmClient`` implementation that routes a request to the adapter of its kind."""

from collections.abc import Iterable

from app.domain.errors import LlmError
from app.domain.value_objects import LlmConfig
from app.infrastructure.llm.base import HttpLlmAdapter


class LlmGateway:
    def __init__(self, adapters: Iterable[HttpLlmAdapter]) -> None:
        self._adapters = {adapter.kind: adapter for adapter in adapters}

    async def chat(self, config: LlmConfig, system: str, user: str) -> str:
        adapter = self._adapters.get(config.kind)
        if adapter is None:
            raise LlmError(f"Unsupported LLM provider kind: {config.kind}")
        return await adapter.chat(config, system, user)

    async def list_models(self, config: LlmConfig) -> list[str]:
        adapter = self._adapters.get(config.kind)
        if adapter is None:
            raise LlmError(f"Unsupported LLM provider kind: {config.kind}")
        return await adapter.list_models(config)

    async def ping(self, config: LlmConfig) -> tuple[bool, str | None]:
        adapter = self._adapters.get(config.kind)
        if adapter is None:
            return False, f"Unsupported LLM provider kind: {config.kind}"
        return await adapter.ping(config)
