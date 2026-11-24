"""HTTP gateways to other DevGate services (retry on GET, upstream error mapping)."""

import asyncio
import logging
import uuid
from typing import Any, ClassVar
from urllib.parse import quote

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


class CatalogClient(BaseHttpClient):
    """Implements ``CatalogGateway``."""

    service_name = "catalog-service"

    async def get_service(self, service_id: uuid.UUID, auth_header: str) -> dict[str, Any]:
        data = await self._request("GET", f"/services/{service_id}", auth_header)
        if not isinstance(data, dict):
            raise UpstreamError(self._name, 502, "unexpected service payload")
        return data

    async def get_project(self, project_id: uuid.UUID, auth_header: str) -> dict[str, Any]:
        data = await self._request("GET", f"/projects/{project_id}", auth_header)
        if not isinstance(data, dict):
            raise UpstreamError(self._name, 502, "unexpected project payload")
        return data

    async def get_team(self, team_id: uuid.UUID, auth_header: str) -> dict[str, Any]:
        data = await self._request("GET", f"/teams/{team_id}", auth_header, allow_404=True)
        return data if isinstance(data, dict) else {}


class IntegrationClient(BaseHttpClient):
    """Implements ``RepositoryGateway`` (read + commit-back)."""

    service_name = "integration-service"

    async def list_branches(
        self, integration_id: uuid.UUID, project: str, auth_header: str
    ) -> list[dict[str, Any]]:
        data = await self._request(
            "GET",
            f"/integrations/{integration_id}/repository/branches",
            auth_header,
            params={"project": project},
        )
        return data if isinstance(data, list) else []

    async def get_tree(
        self, integration_id: uuid.UUID, project: str, ref: str, auth_header: str
    ) -> dict[str, Any]:
        data = await self._request(
            "GET",
            f"/integrations/{integration_id}/repository/tree",
            auth_header,
            params={"project": project, "ref": ref},
        )
        if not isinstance(data, dict):
            raise UpstreamError(self._name, 502, "unexpected tree payload")
        return data

    async def get_file(
        self,
        integration_id: uuid.UUID,
        project: str,
        path: str,
        ref: str,
        auth_header: str,
        *,
        allow_not_found: bool = False,
    ) -> dict[str, Any] | None:
        data = await self._request(
            "GET",
            f"/integrations/{integration_id}/repository/contents",
            auth_header,
            params={"project": project, "path": path, "ref": ref},
            allow_404=allow_not_found,
        )
        if data is None:
            return None
        if not isinstance(data, dict):
            raise UpstreamError(self._name, 502, "unexpected file payload")
        return data

    async def list_commits(
        self,
        integration_id: uuid.UUID,
        project: str,
        ref: str,
        auth_header: str,
        *,
        per_page: int = 20,
    ) -> list[dict[str, Any]]:
        data = await self._request(
            "GET",
            f"/integrations/{integration_id}/repository/commits",
            auth_header,
            params={"project": project, "ref": ref, "perPage": per_page},
        )
        return data if isinstance(data, list) else []

    async def commit_file(
        self,
        integration_id: uuid.UUID,
        auth_header: str,
        *,
        project: str,
        branch: str,
        path: str,
        content: str,
        expected_content_sha: str | None,
        message: str,
        author_name: str,
        author_email: str,
    ) -> dict[str, Any]:
        data = await self._request(
            "POST",
            f"/integrations/{integration_id}/repository/commit",
            auth_header,
            json={
                "project": project,
                "branch": branch,
                "path": path,
                "content": content,
                "expectedContentSha": expected_content_sha,
                "checkContentSha": True,
                "message": message,
                "authorName": author_name,
                "authorEmail": author_email,
            },
        )
        if not isinstance(data, dict):
            raise UpstreamError(self._name, 502, "unexpected commit payload")
        return data


class UserClient(BaseHttpClient):
    """Implements ``TeamDirectory``."""

    service_name = "user-service"

    async def get_team(self, team_id: uuid.UUID, auth_header: str) -> dict[str, Any]:
        data = await self._request("GET", f"/teams/{team_id}", auth_header, allow_404=True)
        return data if isinstance(data, dict) else {}


def encode_repo_path(path: str) -> str:
    return "/".join(quote(part, safe="") for part in path.split("/"))
