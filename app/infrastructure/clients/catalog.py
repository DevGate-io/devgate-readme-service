"""Catalog service HTTP gateway."""

import uuid
from typing import Any

from app.domain.errors import UpstreamError
from app.infrastructure.clients.base import BaseHttpClient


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
