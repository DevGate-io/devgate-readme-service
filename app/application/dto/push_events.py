"""Push-event debug DTOs."""

import uuid
from datetime import datetime

from pydantic import Field

from app.application.dto.common import ApiModel


class PushEventTargetResponse(ApiModel):
    service_id: uuid.UUID
    settings_id: uuid.UUID
    status: str
    reason: str | None = None
    generation_id: uuid.UUID | None = None


class PushEventResponse(ApiModel):
    id: uuid.UUID
    delivery_id: str | None = None
    integration_id: uuid.UUID
    repo_full_name: str
    ref: str
    branch: str
    before_sha: str | None = None
    after_sha: str
    pusher: str | None = None
    sender: str | None = None
    created_at: datetime
    targets: list[PushEventTargetResponse] = Field(default_factory=list)
