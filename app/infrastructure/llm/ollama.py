"""Ollama native API (``/api/chat``); a base URL with ``/v1`` is accepted too."""

from app.domain.errors import LlmError
from app.domain.value_objects import LlmConfig
from app.infrastructure.llm.base import HttpLlmAdapter


class OllamaAdapter(HttpLlmAdapter):
    kind = "ollama"

    async def chat(self, config: LlmConfig, system: str, user: str) -> str:
        data = await self._post_json(
            f"{self._base(config)}/api/chat",
            {
                "model": config.model,
                "messages": self._messages(system, user),
                "stream": False,
                "options": {
                    "temperature": self._options.temperature,
                    "num_predict": self._options.max_output_tokens,
                },
            },
            api_key=None,
        )
        message = data.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str) or not content.strip():
            raise LlmError("Ollama returned an empty response")
        return content

    async def ping(self, config: LlmConfig) -> tuple[bool, str | None]:
        return await self._get_ok(f"{self._base(config)}/api/tags")

    @staticmethod
    def _base(config: LlmConfig) -> str:
        base = config.base_url.rstrip("/")
        return base[:-3] if base.endswith("/v1") else base
