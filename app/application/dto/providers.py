"""LLM provider request/response DTOs."""

import uuid
from datetime import datetime
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import AfterValidator, Field, StringConstraints, field_validator

from app.application.dto.common import ApiModel
from app.domain.enums import ProviderKind

ModelId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]


_RESERVED_HEADERS = frozenset(
    {
        "anthropic-version",
        "connection",
        "content-encoding",
        "content-length",
        "content-type",
        "host",
        "keep-alive",
        "proxy-authorization",
        "proxy-connection",
        "te",
        "trailer",
        "transfer-encoding",
        "upgrade",
    }
)


def _check_header_name(value: str) -> str:
    if value.lower() in _RESERVED_HEADERS:
        raise ValueError("This header is reserved by HTTP")
    return value


ApiKeyHeader = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=128,
        pattern=r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$",
    ),
    AfterValidator(_check_header_name),
]


def _check_chat_path(value: str) -> str:
    if any(segment in (".", "..") for segment in value.split("/")):
        raise ValueError("chatPath cannot contain dot segments")
    return value


ChatPath = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        max_length=512,
        pattern=r"^/[A-Za-z0-9._~!$&'()+,;=:@-]+(/[A-Za-z0-9._~!$&'()+,;=:@-]+)*/?$",
    ),
    AfterValidator(_check_chat_path),
]


class ProviderDiscovery(ApiModel):
    provider_id: uuid.UUID | None = None
    kind: ProviderKind
    base_url: str = Field(min_length=1, max_length=512)
    api_key: str | None = Field(default=None, max_length=512)
    api_key_header: ApiKeyHeader | None = None
    clear_api_key: bool = False

    @field_validator("base_url")
    @classmethod
    def _base_url(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        parsed = urlsplit(value)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("baseUrl must be an HTTP(S) URL without credentials or query")
        return value


class ProviderCreate(ApiModel):
    name: str = Field(min_length=1, max_length=128)
    kind: ProviderKind
    base_url: str = Field(min_length=1, max_length=512)
    model: ModelId
    models: list[ModelId] = Field(default_factory=list, max_length=250)
    api_key: str | None = Field(default=None, max_length=512)
    api_key_header: ApiKeyHeader | None = None
    chat_path: ChatPath | None = None
    is_default: bool = False


class ProviderUpdate(ApiModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    kind: ProviderKind | None = None
    base_url: str | None = Field(default=None, min_length=1, max_length=512)
    model: ModelId | None = None
    models: list[ModelId] = Field(default_factory=list, max_length=250)
    api_key: str | None = Field(default=None, max_length=512)
    api_key_header: ApiKeyHeader | None = None
    chat_path: ChatPath | None = None
    clear_api_key: bool = False
    is_default: bool | None = None
    is_active: bool | None = None


class ProviderSummary(ApiModel):
    id: uuid.UUID
    name: str
    kind: ProviderKind
    model: str
    models: list[str]
    is_default: bool
    has_api_key: bool


class ProviderResponse(ProviderSummary):
    api_key_header: str | None = None
    chat_path: str | None = None
    base_url: str
    api_key_masked: str | None = None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class ProviderTestResponse(ApiModel):
    ok: bool
    detail: str | None = None
