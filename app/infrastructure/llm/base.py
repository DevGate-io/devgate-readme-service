"""Shared HTTP plumbing for LLM provider adapters."""

import asyncio
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, ClassVar

import httpx

from app.domain.errors import LlmError
from app.domain.value_objects import LlmConfig


@dataclass(frozen=True, slots=True)
class LlmHttpOptions:
    timeout_s: float = 120
    temperature: float = 0.2
    max_output_tokens: int = 4096

    @property
    def ping_timeout_s(self) -> float:
        return min(self.timeout_s, 15)


class HttpLlmAdapter(ABC):
    """One provider kind. Subclasses build the request and parse the response;
    retries (one extra attempt on network errors, 429 and 5xx) live here."""

    kind: ClassVar[str]

    def __init__(self, options: LlmHttpOptions) -> None:
        self._options = options

    @abstractmethod
    async def chat(self, config: LlmConfig, system: str, user: str) -> str: ...

    @abstractmethod
    async def ping(self, config: LlmConfig) -> tuple[bool, str | None]: ...

    @staticmethod
    def _messages(system: str, user: str) -> list[dict[str, str]]:
        return [{"role": "system", "content": system}, {"role": "user", "content": user}]

    async def _get_ok(
        self, url: str, headers: dict[str, str] | None = None
    ) -> tuple[bool, str | None]:
        try:
            async with httpx.AsyncClient(timeout=self._options.ping_timeout_s) as client:
                response = await client.get(url, headers=headers or {})
        except httpx.HTTPError as exc:
            return False, str(exc)
        if response.status_code >= 400:
            return False, f"HTTP {response.status_code}: {response.text[:200]}"
        return True, None

    async def _post_json(
        self, url: str, body: dict[str, Any], *, api_key: str | None
    ) -> dict[str, Any]:
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        last_error: Exception | None = None
        for attempt in range(2):
            try:
                async with httpx.AsyncClient(timeout=self._options.timeout_s) as client:
                    response = await client.post(url, json=body, headers=headers)
            except httpx.TimeoutException as exc:
                last_error = exc
                if attempt == 0:
                    continue
                raise LlmError(f"{self.kind} request timed out", retryable=True) from exc
            except httpx.HTTPError as exc:
                last_error = exc
                if attempt == 0:
                    continue
                raise LlmError(f"{self.kind} request failed: {exc}", retryable=True) from exc

            if response.status_code in (401, 403):
                raise LlmError(
                    f"{self.kind} rejected the credentials (HTTP {response.status_code})"
                )
            if response.status_code == 429 or response.status_code >= 500:
                if attempt == 0:
                    last_error = LlmError(f"{self.kind} returned HTTP {response.status_code}")
                    delay = self._retry_after(response)
                    if delay:
                        await asyncio.sleep(min(delay, 10))
                    continue
                raise LlmError(f"{self.kind} returned HTTP {response.status_code}", retryable=True)
            if response.status_code >= 400:
                raise LlmError(
                    f"{self.kind} returned HTTP {response.status_code}: {response.text[:300]}"
                )

            try:
                data = response.json()
            except ValueError as exc:
                raise LlmError(f"{self.kind} returned invalid JSON") from exc
            if not isinstance(data, dict):
                raise LlmError(f"{self.kind} returned an unexpected payload")
            return data

        raise LlmError(f"{self.kind} request failed: {last_error}", retryable=True)

    @staticmethod
    def _retry_after(response: httpx.Response) -> float:
        value = response.headers.get("retry-after")
        if not value:
            return 0.0
        try:
            return max(0.0, float(value))
        except ValueError:
            return 0.0
