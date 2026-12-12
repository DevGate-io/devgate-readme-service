"""LLM completion port; adapters exist per provider kind (Ollama, OpenAI-compatible)."""

from typing import Protocol

from app.domain.value_objects import LlmConfig


class LlmClient(Protocol):
    async def chat(self, config: LlmConfig, system: str, user: str) -> str:
        """Return the completion text or raise ``LlmError``."""
        ...

    async def list_models(self, config: LlmConfig) -> list[str]: ...

    async def ping(self, config: LlmConfig) -> tuple[bool, str | None]:
        """Check connectivity/credentials; never raises."""
        ...
