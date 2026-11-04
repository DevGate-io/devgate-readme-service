import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.models.base import Base, created_at, uuid_pk


class PushEvent(Base):
    __tablename__ = "push_events"

    id: Mapped[uuid.UUID] = uuid_pk()
    delivery_id: Mapped[str | None] = mapped_column(String(128), nullable=True, unique=True)
    integration_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    repo_full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    ref: Mapped[str] = mapped_column(String(255), nullable=False)
    branch: Mapped[str] = mapped_column(String(255), nullable=False)
    before_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    after_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    pusher: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sender: Mapped[str | None] = mapped_column(String(255), nullable=True)
    commits: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False, default=list
    )
    created_at: Mapped[datetime] = created_at()

    __table_args__ = (
        UniqueConstraint(
            "integration_id",
            "repo_full_name",
            "ref",
            "after_sha",
            name="uq_push_event_after",
        ),
        Index("ix_push_events_repo_after", "repo_full_name", "after_sha"),
    )


class PushEventTarget(Base):
    __tablename__ = "push_event_targets"

    id: Mapped[uuid.UUID] = uuid_pk()
    push_event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("push_events.id", ondelete="CASCADE"), nullable=False
    )
    service_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    settings_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    generation_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = created_at()

    __table_args__ = (
        UniqueConstraint("push_event_id", "service_id", name="uq_push_event_target"),
        Index("ix_push_event_targets_service", "service_id", "created_at"),
        Index("ix_push_event_targets_generation_id", "generation_id"),
    )
