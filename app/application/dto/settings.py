"""README settings DTOs."""

import uuid
from datetime import datetime

from pydantic import Field, field_validator, model_validator

from app.application.dto.common import ApiModel
from app.application.dto.generations import GenerationSummary
from app.application.dto.providers import ModelId, ProviderSummary
from app.application.dto.templates import TemplateSummary
from app.domain.enums import CommitMode, TriggerMode
from app.domain.values import (
    validate_branch,
    validate_commit_marker,
    validate_output_path,
    validate_repo_full_name,
)


class SettingsUpsert(ApiModel):
    integration_id: uuid.UUID | None = None
    repo_full_name: str | None = None
    branch: str = "main"
    output_path: str = "README.md"
    enabled: bool = False
    review_required: bool = True
    auto_commit: bool = True
    commit_mode: CommitMode = "direct"
    commit_marker: str = "[devgate-readme]"
    skip_ci: bool = True
    trigger_mode: TriggerMode = "every_push"
    cooldown_seconds: int = Field(default=120, ge=0, le=86_400)
    template_id: uuid.UUID | None = None
    provider_id: uuid.UUID | None = None
    model: ModelId | None = None

    @field_validator("repo_full_name")
    @classmethod
    def _repo(cls, value: str | None) -> str | None:
        return validate_repo_full_name(value) if value else value

    @field_validator("branch")
    @classmethod
    def _branch(cls, value: str) -> str:
        return validate_branch(value)

    @field_validator("output_path")
    @classmethod
    def _path(cls, value: str) -> str:
        return validate_output_path(value)

    @field_validator("commit_marker")
    @classmethod
    def _marker(cls, value: str) -> str:
        return validate_commit_marker(value)

    @model_validator(mode="after")
    def _enabled_requires_target(self) -> "SettingsUpsert":
        if self.enabled and (not self.integration_id or not self.repo_full_name):
            raise ValueError("enabled settings require integrationId and repoFullName")
        return self


class SettingsResponse(ApiModel):
    service_id: uuid.UUID
    configured: bool
    enabled: bool
    integration_id: uuid.UUID | None = None
    repo_full_name: str | None = None
    branch: str
    output_path: str
    review_required: bool
    auto_commit: bool
    commit_mode: CommitMode
    commit_marker: str
    skip_ci: bool
    trigger_mode: TriggerMode
    cooldown_seconds: int
    template: TemplateSummary | None = None
    model: ModelId | None = None
    provider: ProviderSummary | None = None
    last_generation: GenerationSummary | None = None
    last_generated_at: datetime | None = None
