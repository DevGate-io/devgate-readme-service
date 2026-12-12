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

    @abstractmethod
    async def list_models(self, config: LlmConfig) -> list[str]: ...

    @staticmethod
    def _chat_url(config: LlmConfig, default_url: str) -> str:
        if config.chat_path is None:
            return default_url
        try:
            base = httpx.URL(config.base_url)
        except httpx.InvalidURL as exc:
            raise LlmError("Invalid LLM base URL") from exc
        if (
            base.scheme not in ("http", "https")
            or not base.host
            or base.userinfo
            or base.query
            or base.fragment
        ):
            raise LlmError(
                "A custom chat path requires an HTTP(S) base URL without credentials or query"
            )
        path = base.raw_path.rstrip(b"/") + config.chat_path.encode("ascii")
        return str(base.copy_with(raw_path=path))

    @staticmethod
    def _url(config: LlmConfig, endpoint: str) -> str:
        base = config.base_url.rstrip("/")
        return f"{base}/{endpoint}" if base.endswith("/v1") else f"{base}/v1/{endpoint}"

    @staticmethod
    def _auth_headers(config: LlmConfig) -> dict[str, str]:
        if not config.api_key:
            return {}
        if config.api_key_header:
            return {config.api_key_header: config.api_key}
        if config.kind == "openai":
            return {"Authorization": f"Bearer {config.api_key}"}
        return {}

    @staticmethod
    def _redact(value: str, config: LlmConfig) -> str:
        return value.replace(config.api_key, "[redacted]") if config.api_key else value

    async def _list_model_ids(
        self, url: str, config: LlmConfig, *, collection: str, field: str
    ) -> list[str]:
        try:
            async with httpx.AsyncClient(timeout=self._options.ping_timeout_s) as client:
                response = await client.get(url, headers=self._auth_headers(config))
                response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise LlmError(f"Model catalog returned HTTP {exc.response.status_code}") from exc
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            raise LlmError("Could not reach the model catalog") from exc
        try:
            data = response.json()
        except ValueError as exc:
            raise LlmError("Model catalog returned invalid JSON") from exc
        entries = data.get(collection) if isinstance(data, dict) else None
        if not isinstance(entries, list):
            raise LlmError("Model catalog returned an unexpected response")
        ids: set[str] = set()
        for entry in entries:
            value = entry.get(field) if isinstance(entry, dict) else None
            if isinstance(value, str) and 0 < len(value.strip()) <= 128:
                ids.add(value.strip())
        return sorted(ids)

    @staticmethod
    def _messages(system: str, user: str) -> list[dict[str, str]]:
        return [{"role": "system", "content": system}, {"role": "user", "content": user}]

    async def _get_ok(self, url: str, config: LlmConfig) -> tuple[bool, str | None]:
        try:
            async with httpx.AsyncClient(timeout=self._options.ping_timeout_s) as client:
                response = await client.get(url, headers=self._auth_headers(config))
        except httpx.HTTPError as exc:
            return False, self._redact(str(exc), config)
        if response.status_code >= 400:
            detail = self._redact(response.text, config)[:200]
            return False, f"HTTP {response.status_code}: {detail}"
        return True, None

    async def _post_json(
        self, url: str, body: dict[str, Any], config: LlmConfig
    ) -> dict[str, Any]:
        headers = {"Content-Type": "application/json", **self._auth_headers(config)}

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
                detail = self._redact(str(exc), config)
                raise LlmError(f"{self.kind} request failed: {detail}", retryable=True) from None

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
                detail = self._redact(response.text, config)[:300]
                raise LlmError(f"{self.kind} returned HTTP {response.status_code}: {detail}")

            try:
                data = response.json()
            except ValueError as exc:
                raise LlmError(f"{self.kind} returned invalid JSON") from exc
            if not isinstance(data, dict):
                raise LlmError(f"{self.kind} returned an unexpected payload")
            return data

        detail = self._redact(str(last_error), config)
        raise LlmError(f"{self.kind} request failed: {detail}", retryable=True)

    @staticmethod
    def _retry_after(response: httpx.Response) -> float:
        value = response.headers.get("retry-after")
        if not value:
            return 0.0
        try:
            return max(0.0, float(value))
        except ValueError:
            return 0.0
