"""Ports to other DevGate services (catalog, users, SCM integration)."""

import uuid
from typing import Any, Protocol


class CatalogGateway(Protocol):
    async def get_service(self, service_id: uuid.UUID, auth_header: str) -> dict[str, Any]: ...

    async def get_project(self, project_id: uuid.UUID, auth_header: str) -> dict[str, Any]: ...


class TeamDirectory(Protocol):
    async def get_team(self, team_id: uuid.UUID, auth_header: str) -> dict[str, Any]: ...


class RepositoryFileReader(Protocol):
    async def get_file(
        self,
        integration_id: uuid.UUID,
        project: str,
        path: str,
        ref: str,
        auth_header: str,
        *,
        allow_not_found: bool = False,
    ) -> dict[str, Any] | None: ...


class RepositoryReader(RepositoryFileReader, Protocol):
    """Read access used to collect generation context."""

    async def get_tree(
        self, integration_id: uuid.UUID, project: str, ref: str, auth_header: str
    ) -> dict[str, Any]: ...

    async def list_commits(
        self,
        integration_id: uuid.UUID,
        project: str,
        ref: str,
        auth_header: str,
        *,
        per_page: int = 20,
    ) -> list[dict[str, Any]]: ...


class RepositoryWriter(RepositoryFileReader, Protocol):
    """Optimistic commit-back: read the current blob, then commit against its SHA."""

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
    ) -> dict[str, Any]: ...


class RepositoryGateway(RepositoryReader, RepositoryWriter, Protocol):
    """Full integration-service surface (what the HTTP adapter implements)."""
