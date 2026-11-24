"""Catalog facts about the service, its project and owning team."""

import uuid
from dataclasses import dataclass
from typing import Any

from app.application.ports import CatalogGateway, TeamDirectory
from app.domain.errors import ContextError, UpstreamError


@dataclass(frozen=True, slots=True)
class CatalogSnapshot:
    service: dict[str, Any]
    project: dict[str, Any]
    team: dict[str, Any]


class CatalogContextLoader:
    """The service record is mandatory; project and team are best-effort enrichments."""

    def __init__(self, catalog: CatalogGateway, teams: TeamDirectory) -> None:
        self._catalog = catalog
        self._teams = teams

    async def load(self, service_id: uuid.UUID, auth_header: str) -> CatalogSnapshot:
        try:
            service = await self._catalog.get_service(service_id, auth_header)
        except UpstreamError as exc:
            raise ContextError(f"catalog service is unavailable: {exc.detail}") from exc

        project: dict[str, Any] = {}
        project_id = self._uuid_or_none(service.get("projectId"))
        if project_id:
            try:
                project = await self._catalog.get_project(project_id, auth_header)
            except UpstreamError:
                project = {}

        team: dict[str, Any] = {}
        team_id = self._uuid_or_none(service.get("ownerTeamId")) or self._uuid_or_none(
            project.get("teamId")
        )
        if team_id:
            try:
                team = await self._teams.get_team(team_id, auth_header)
            except UpstreamError:
                team = {}

        return CatalogSnapshot(service=service, project=project, team=team)

    @staticmethod
    def _uuid_or_none(value: Any) -> uuid.UUID | None:
        if not value:
            return None
        try:
            return uuid.UUID(str(value))
        except (ValueError, TypeError):
            return None
