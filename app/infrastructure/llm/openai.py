"""OpenAI-compatible Chat Completions API; ``/v1`` is appended when missing."""

from app.domain.errors import LlmError
from app.domain.value_objects import LlmConfig
from app.infrastructure.llm.base import HttpLlmAdapter


class OpenAiCompatibleAdapter(HttpLlmAdapter):
    kind = "openai"

    async def chat(self, config: LlmConfig, system: str, user: str) -> str:
        data = await self._post_json(
            self._chat_url(config, self._url(config, "chat/completions")),
            {
                "model": config.model,
                "messages": self._messages(system, user),
                "temperature": self._options.temperature,
                "max_tokens": self._options.max_output_tokens,
                "stream": False,
            },
            config,
        )
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise LlmError("OpenAI-compatible API returned no choices")
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str) or not content.strip():
            raise LlmError("OpenAI-compatible API returned an empty response")
        return content

    async def list_models(self, config: LlmConfig) -> list[str]:
        return await self._list_model_ids(
            self._url(config, "models"), config, collection="data", field="id"
        )

    async def ping(self, config: LlmConfig) -> tuple[bool, str | None]:
        return await self._get_ok(self._url(config, "models"), config)
