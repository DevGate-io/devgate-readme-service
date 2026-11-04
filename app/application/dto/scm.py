"""Inbound SCM push message contract (scm.events / scm.push)."""

import uuid

from pydantic import Field

from app.application.dto.common import ApiModel


class PushActor(ApiModel):
    name: str | None = None
    email: str | None = None
    login: str | None = None


class PushCommit(ApiModel):
    id: str
    message: str = ""
    timestamp: str | None = None
    author: PushActor | None = None
    added: list[str] = Field(default_factory=list)
    modified: list[str] = Field(default_factory=list)
    removed: list[str] = Field(default_factory=list)


class PushRepository(ApiModel):
    full_name: str
    html_url: str | None = None
    default_branch: str | None = None
    private: bool = False


class ScmPushMessage(ApiModel):
    event_id: str
    delivery_id: str
    provider: str
    integration_id: uuid.UUID
    repository: PushRepository
    ref: str
    branch: str
    before: str
    after: str
    forced: bool = False
    deleted: bool = False
    pusher: PushActor | None = None
    sender: PushActor | None = None
    commits: list[PushCommit] = Field(default_factory=list)
    head_commit: PushCommit | None = None
    truncated: bool = False
    received_at: str | None = None
