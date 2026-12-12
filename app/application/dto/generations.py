"""Generation and review request/response DTOs."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import Field, field_validator

from app.application.dto.common import ApiModel
from app.application.dto.providers import ModelId
from app.domain.enums import (
    CommitStatus,
    GenerationEventLevel,
    GenerationStatus,
    ReviewStatus,
)
from app.domain.values import validate_branch


class GenerationRequest(ApiModel):
    branch: str | None = None
    template_id: uuid.UUID | None = None
    provider_id: uuid.UUID | None = None
    model: ModelId | None = None
    commit: bool = False
    force: bool = False

    @field_validator("branch")
    @classmethod
    def _branch(cls, value: str | None) -> str | None:
        return validate_branch(value) if value else value


class ReviewContentUpdate(ApiModel):
    content: str = Field(min_length=1, max_length=50_000)
    comment: str | None = Field(default=None, max_length=1000)

    @field_validator("content")
    @classmethod
    def _content(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("content is empty")
        return value


class ReviewDecision(ApiModel):
    comment: str | None = Field(default=None, max_length=1000)


class GenerationAccepted(ApiModel):
    generation_id: uuid.UUID
    status: GenerationStatus
    version: int


class GenerationSummary(ApiModel):
    id: uuid.UUID
    version: int
    trigger: str
    status: GenerationStatus
    review_status: ReviewStatus
    commit_status: CommitStatus
    commit_sha: str | None = None
    commit_url: str | None = None
    created_at: datetime


class GenerationResponse(ApiModel):
    created_by: str
    id: uuid.UUID
    service_id: uuid.UUID
    branch: str
    version: int
    status: GenerationStatus
    trigger: str
    provider: dict[str, Any] | None = None
    content: str | None = None
    original_content: str | None = None
    diff: str | None = None
    review_status: ReviewStatus
    reviewed_by: str | None = None
    reviewed_at: datetime | None = None
    review_comment: str | None = None
    edited_by: str | None = None
    edited_at: datetime | None = None
    commit_status: CommitStatus
    commit_sha: str | None = None
    commit_url: str | None = None
    source_sha: str | None = None
    skip_reason: str | None = None
    error: str | None = None
    sources: dict[str, Any] | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class GenerationEventResponse(ApiModel):
    id: uuid.UUID
    created_at: datetime
    level: GenerationEventLevel
    code: str
    stage: str | None = None
    message: str | None = None
    details: dict[str, Any] | None = None


class CurrentReadmeResponse(ApiModel):
    service_id: uuid.UUID
    generation_id: uuid.UUID
    version: int
    content: str
    commit_status: CommitStatus
    commit_sha: str | None = None
    commit_url: str | None = None
    updated_at: datetime
