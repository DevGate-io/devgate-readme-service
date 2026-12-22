"""User service HTTP gateway."""

import uuid
from typing import Any

from app.infrastructure.clients.base import BaseHttpClient


class UserClient(BaseHttpClient):
    """Implements ``TeamDirectory``."""

    service_name = "user-service"

    async def get_team(self, team_id: uuid.UUID, auth_header: str) -> dict[str, Any]:
        data = await self._request("GET", f"/teams/{team_id}", auth_header, allow_404=True)
        return data if isinstance(data, dict) else {}
