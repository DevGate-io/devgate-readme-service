"""LLM provider adapters (Ollama and OpenAI-compatible HTTP APIs)."""

import asyncio
from typing import Any

import httpx

from app.config import get_settings
from app.domain.errors import LlmError
from app.domain.value_objects.llm import LlmConfig


async def chat(config: LlmConfig, system: str, user: str) -> str:
    if config.kind == "ollama":
        return await _chat_ollama(config, system, user)
    if config.kind == "openai":
        return await _chat_openai(config, system, user)
    raise LlmError(f"Unsupported LLM provider kind: {config.kind}")


async def _chat_ollama(config: LlmConfig, system: str, user: str) -> str:
    settings = get_settings()
    base = config.base_url.rstrip("/")
    if base.endswith("/v1"):
        base = base[:-3]
    url = f"{base}/api/chat"
    body = {
        "model": config.model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "stream": False,
        "options": {
            "temperature": settings.llm_temperature,
            "num_predict": settings.llm_max_output_tokens,
        },
    }

    data = await _post_json(url, body, api_key=None, provider="ollama")
    message = data.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str) or not content.strip():
        raise LlmError("Ollama returned an empty response")
    return content


async def _chat_openai(config: LlmConfig, system: str, user: str) -> str:
    settings = get_settings()
    base = config.base_url.rstrip("/")
    url = f"{base}/chat/completions" if base.endswith("/v1") else f"{base}/v1/chat/completions"
    body = {
        "model": config.model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": settings.llm_temperature,
        "max_tokens": settings.llm_max_output_tokens,
        "stream": False,
    }

    data = await _post_json(url, body, api_key=config.api_key, provider="openai")
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise LlmError("OpenAI-compatible API returned no choices")
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str) or not content.strip():
        raise LlmError("OpenAI-compatible API returned an empty response")
    return content


async def _post_json(
    url: str, body: dict[str, Any], *, api_key: str | None, provider: str
) -> dict[str, Any]:
    settings = get_settings()
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    last_error: Exception | None = None
    for attempt in range(2):
        try:
            async with httpx.AsyncClient(timeout=settings.llm_timeout_s) as client:
                response = await client.post(url, json=body, headers=headers)
        except httpx.TimeoutException as exc:
            last_error = exc
            if attempt == 0:
                continue
            raise LlmError(f"{provider} request timed out", retryable=True) from exc
        except httpx.HTTPError as exc:
            last_error = exc
            if attempt == 0:
                continue
            raise LlmError(f"{provider} request failed: {exc}", retryable=True) from exc

        if response.status_code in (401, 403):
            raise LlmError(f"{provider} rejected the credentials (HTTP {response.status_code})")
        if response.status_code == 429 or response.status_code >= 500:
            if attempt == 0:
                last_error = LlmError(f"{provider} returned HTTP {response.status_code}")
                delay = _retry_after(response)
                if delay:
                    await asyncio.sleep(min(delay, 10))
                continue
            raise LlmError(f"{provider} returned HTTP {response.status_code}", retryable=True)

        if response.status_code >= 400:
            raise LlmError(
                f"{provider} returned HTTP {response.status_code}: {response.text[:300]}"
            )

        try:
            data = response.json()
        except ValueError as exc:
            raise LlmError(f"{provider} returned invalid JSON") from exc
        if not isinstance(data, dict):
            raise LlmError(f"{provider} returned an unexpected payload")
        return data

    raise LlmError(f"{provider} request failed: {last_error}", retryable=True)


def _retry_after(response: httpx.Response) -> float:
    value = response.headers.get("retry-after")
    if not value:
        return 0.0
    try:
        return max(0.0, float(value))
    except ValueError:
        return 0.0


async def test_provider(config: LlmConfig) -> tuple[bool, str | None]:
    settings = get_settings()
    base = config.base_url.rstrip("/")

    try:
        if config.kind == "ollama":
            if base.endswith("/v1"):
                base = base[:-3]
            async with httpx.AsyncClient(timeout=min(settings.llm_timeout_s, 15)) as client:
                response = await client.get(f"{base}/api/tags")
            if response.status_code >= 400:
                return False, f"HTTP {response.status_code}: {response.text[:200]}"
            return True, None

        url = f"{base}/models" if base.endswith("/v1") else f"{base}/v1/models"
        headers = {"Authorization": f"Bearer {config.api_key}"} if config.api_key else {}
        async with httpx.AsyncClient(timeout=min(settings.llm_timeout_s, 15)) as client:
            response = await client.get(url, headers=headers)
        if response.status_code >= 400:
            return False, f"HTTP {response.status_code}: {response.text[:200]}"
        return True, None
    except httpx.HTTPError as exc:
        return False, str(exc)
