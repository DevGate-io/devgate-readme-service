"""Configured LLM providers (API keys are stored encrypted)."""

import uuid
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.models.base import Base, created_at, updated_at, uuid_pk
from app.domain.value_objects.llm import LlmConfig

_UPDATABLE_FIELDS = (
    "name",
    "kind",
    "base_url",
    "model",
    "models",
    "api_key_header",
    "chat_path",
    "is_default",
    "is_active",
)


class LlmProvider(Base):
    __tablename__ = "llm_providers"

    id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    base_url: Mapped[str] = mapped_column(String(512), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    models: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    chat_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    api_key_header: Mapped[str | None] = mapped_column(String(128), nullable=True)
    api_key_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = updated_at()

    __table_args__ = (
        Index(
            "ux_llm_providers_default",
            "is_default",
            unique=True,
            postgresql_where=text("is_default"),
            sqlite_where=text("is_default"),
        ),
    )

    @property
    def available_models(self) -> list[str]:
        return list(dict.fromkeys([self.model, *(self.models or [])]))

    @property
    def has_api_key(self) -> bool:
        return bool(self.api_key_encrypted)

    def update(self, values: Mapping[str, Any]) -> None:
        for key in _UPDATABLE_FIELDS:
            if key in values:
                setattr(self, key, values[key])
        if values.get("base_url"):
            self.base_url = str(values["base_url"]).rstrip("/")

    def replace_api_key(self, encrypted: str | None) -> None:
        self.api_key_encrypted = encrypted

    def deactivate(self) -> None:
        self.is_active = False
        self.is_default = False

    def llm_config(self, api_key: str | None, model: str | None = None) -> LlmConfig:
        return LlmConfig(
            kind=self.kind,
            base_url=self.base_url,
            model=model or self.model,
            api_key=api_key,
            api_key_header=self.api_key_header,
            chat_path=self.chat_path,
            provider_id=str(self.id),
            provider_name=self.name,
        )
