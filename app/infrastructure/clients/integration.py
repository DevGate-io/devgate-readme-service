"""Integration service HTTP gateway."""

import uuid
from typing import Any
from urllib.parse import quote

from app.domain.errors import UpstreamError
from app.infrastructure.clients.base import BaseHttpClient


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


def encode_repo_path(path: str) -> str:
    return "/".join(quote(part, safe="") for part in path.split("/"))
