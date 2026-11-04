"""Template request/response DTOs."""

import uuid
from datetime import datetime

from pydantic import Field, field_validator

from app.application.dto.common import ApiModel


class TemplateCreate(ApiModel):
    name: str = Field(min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=512)
    content: str = Field(min_length=1, max_length=50_000)
    required_sections: list[str] = Field(default_factory=list)
    language: str = Field(default="ru", max_length=8)
    is_default: bool = False

    @field_validator("content")
    @classmethod
    def _content(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("template content is empty")
        return value


class TemplateUpdate(ApiModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=512)
    content: str | None = Field(default=None, min_length=1, max_length=50_000)
    required_sections: list[str] | None = None
    language: str | None = Field(default=None, max_length=8)
    is_default: bool | None = None
    is_active: bool | None = None


class TemplateSummary(ApiModel):
    id: uuid.UUID
    name: str
    is_default: bool
    language: str


class TemplateValidateRequest(ApiModel):
    content: str = Field(min_length=1, max_length=50_000)


class TemplateResponse(TemplateSummary):
    description: str | None = None
    content: str
    required_sections: list[str]
    is_active: bool
    created_at: datetime
    updated_at: datetime
