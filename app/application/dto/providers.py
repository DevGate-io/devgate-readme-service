"""LLM provider request/response DTOs."""

import uuid
from datetime import datetime

from pydantic import Field

from app.application.dto.common import ApiModel
from app.domain.enums import ProviderKind


class ProviderCreate(ApiModel):
    name: str = Field(min_length=1, max_length=128)
    kind: ProviderKind
    base_url: str = Field(min_length=1, max_length=512)
    model: str = Field(min_length=1, max_length=128)
    api_key: str | None = Field(default=None, max_length=512)
    is_default: bool = False


class ProviderUpdate(ApiModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    kind: ProviderKind | None = None
    base_url: str | None = Field(default=None, min_length=1, max_length=512)
    model: str | None = Field(default=None, min_length=1, max_length=128)
    api_key: str | None = Field(default=None, max_length=512)
    clear_api_key: bool = False
    is_default: bool | None = None
    is_active: bool | None = None


class ProviderSummary(ApiModel):
    id: uuid.UUID
    name: str
    kind: ProviderKind
    model: str
    is_default: bool
    has_api_key: bool


class ProviderResponse(ProviderSummary):
    base_url: str
    api_key_masked: str | None = None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class ProviderTestResponse(ApiModel):
    ok: bool
    detail: str | None = None
