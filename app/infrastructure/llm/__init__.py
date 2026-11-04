"""LLM adapters: chat completion clients, prompt builders and response cache."""

from app.domain.errors import LlmError
from app.domain.value_objects.llm import LlmConfig
from app.infrastructure.llm.cache import get_cached, put_cached
from app.infrastructure.llm.client import chat, test_provider
from app.infrastructure.llm.prompts import (
    PROMPT_VERSION,
    SYSTEM_PROMPT,
    build_repair_prompt,
    build_user_prompt,
    prompt_hash,
)

__all__ = [
    "PROMPT_VERSION",
    "SYSTEM_PROMPT",
    "LlmConfig",
    "LlmError",
    "build_repair_prompt",
    "build_user_prompt",
    "chat",
    "get_cached",
    "prompt_hash",
    "put_cached",
    "test_provider",
]
