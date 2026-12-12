"""LLM adapters: one HTTP adapter per provider kind behind ``LlmGateway``."""

from app.infrastructure.llm.anthropic import AnthropicAdapter
from app.infrastructure.llm.base import HttpLlmAdapter, LlmHttpOptions
from app.infrastructure.llm.gateway import LlmGateway
from app.infrastructure.llm.ollama import OllamaAdapter
from app.infrastructure.llm.openai import OpenAiCompatibleAdapter

__all__ = [
    "AnthropicAdapter",
    "HttpLlmAdapter",
    "LlmGateway",
    "LlmHttpOptions",
    "OllamaAdapter",
    "OpenAiCompatibleAdapter",
]
