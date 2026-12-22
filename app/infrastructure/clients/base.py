"""Shared HTTP plumbing for DevGate service clients."""

import asyncio
import logging
from typing import Any, ClassVar

import httpx

from app.domain.errors import UpstreamError, UpstreamNotFoundError

logger = logging.getLogger(__name__)


class BaseHttpClient:
    """GETs are retried once on network errors and 5xx; errors become ``UpstreamError``."""

    service_name: ClassVar[str]

    def __init__(self, base_url: str, *, timeout_s: float) -> None:
        self._base_url = base_url.rstrip("/")
        self._name = self.service_name
        self._timeout = timeout_s

    async def _request(
        self,
        method: str,
        path: str,
        auth_header: str,
        *,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
        allow_404: bool = False,
    ) -> Any:
        headers = {"Authorization": auth_header} if auth_header else {}
        last_error: Exception | None = None

        for attempt in range(2):
            try:
                async with httpx.AsyncClient(
                    base_url=self._base_url, timeout=self._timeout
                ) as client:
                    response = await client.request(
                        method, path, headers=headers, params=params, json=json
                    )
            except httpx.HTTPError as exc:
                last_error = exc
                if method == "GET" and attempt == 0:
                    await asyncio.sleep(0.25)
                    continue
                raise UpstreamError(self._name, 0, str(exc)) from exc

            if response.status_code == 404 and allow_404:
                return None

            if response.status_code >= 500 and method == "GET" and attempt == 0:
                last_error = UpstreamError(self._name, response.status_code, response.text[:300])
                await asyncio.sleep(0.25)
                continue

            if response.status_code >= 400:
                detail = _error_detail(response)
                if response.status_code == 404:
                    raise UpstreamNotFoundError(self._name, detail)
                raise UpstreamError(self._name, response.status_code, detail)

            if response.status_code == 204 or not response.content:
                return None

            try:
                return response.json()
            except ValueError as exc:
                raise UpstreamError(self._name, response.status_code, "invalid JSON") from exc

        raise UpstreamError(self._name, 0, str(last_error) if last_error else "request failed")


def _error_detail(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return response.text[:300]

    if isinstance(payload, dict):
        for key in ("detail", "message", "error"):
            value = payload.get(key)
            if isinstance(value, str):
                return value[:300]
    return response.text[:300]
