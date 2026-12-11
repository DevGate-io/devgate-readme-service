"""Append-only diagnostic events of one README generation."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.enums import GenerationEventLevel
from app.domain.models.base import Base, created_at, optional_json, uuid_pk


class GenerationEvent(Base):
    __tablename__ = "readme_generation_events"

    id: Mapped[uuid.UUID] = uuid_pk()
    generation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("readme_generations.id", ondelete="CASCADE"),
        nullable=False,
    )
    created_at: Mapped[datetime] = created_at()
    level: Mapped[str] = mapped_column(String(16), nullable=False, default="info")
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    stage: Mapped[str | None] = mapped_column(String(32), nullable=True)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    details: Mapped[dict[str, Any] | None] = optional_json()

    __table_args__ = (
        Index(
            "ix_readme_generation_events_generation_created",
            "generation_id",
            "created_at",
        ),
    )

    @classmethod
    def record(
        cls,
        *,
        generation_id: uuid.UUID,
        code: str,
        level: GenerationEventLevel = "info",
        stage: str | None = None,
        message: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> "GenerationEvent":
        return cls(
            generation_id=generation_id,
            code=code,
            level=level,
            stage=stage,
            message=message,
            details=details,
        )
