"""Anthropic Messages API for Claude and compatible proxies."""

from app.domain.errors import LlmError
from app.domain.value_objects import LlmConfig
from app.infrastructure.llm.base import HttpLlmAdapter


class AnthropicAdapter(HttpLlmAdapter):
    kind = "anthropic"

    async def chat(self, config: LlmConfig, system: str, user: str) -> str:
        data = await self._post_json(
            self._chat_url(config, self._url(config, "messages")),
            {
                "model": config.model,
                "max_tokens": self._options.max_output_tokens,
                "system": system,
                "messages": [{"role": "user", "content": user}],
                "stream": False,
            },
            config,
        )
        content = data.get("content")
        blocks = content if isinstance(content, list) else []
        text = "\n".join(
            block["text"]
            for block in blocks
            if isinstance(block, dict)
            and block.get("type") == "text"
            and isinstance(block.get("text"), str)
        )
        if not text.strip():
            raise LlmError("Anthropic returned no text content")
        return text

    async def list_models(self, config: LlmConfig) -> list[str]:
        return await self._list_model_ids(
            self._url(config, "models"), config, collection="data", field="id"
        )

    async def ping(self, config: LlmConfig) -> tuple[bool, str | None]:
        return await self._get_ok(self._url(config, "models"), config)

    @staticmethod
    def _auth_headers(config: LlmConfig) -> dict[str, str]:
        headers = {"anthropic-version": "2023-06-01"}
        if config.api_key:
            headers[config.api_key_header or "x-api-key"] = config.api_key
        return headers
