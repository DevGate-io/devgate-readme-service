import pytest

from app.domain.errors import LlmError
from app.domain.value_objects import LlmConfig
from app.infrastructure.llm import LlmGateway, LlmHttpOptions, OllamaAdapter


@pytest.mark.asyncio
async def test_gateway_rejects_unknown_provider_kind() -> None:
    gateway = LlmGateway([OllamaAdapter(LlmHttpOptions())])
    config = LlmConfig(kind="anthropic", base_url="http://x", model="m")

    with pytest.raises(LlmError, match="Unsupported LLM provider kind"):
        await gateway.chat(config, "system", "user")
    assert await gateway.ping(config) == (False, "Unsupported LLM provider kind: anthropic")
