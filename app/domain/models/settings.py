import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.models.base import Base, created_at, updated_at, uuid_pk


class ReadmeSettings(Base):
    __tablename__ = "readme_settings"

    id: Mapped[uuid.UUID] = uuid_pk()
    service_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, unique=True)
    integration_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    repo_full_name: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    branch: Mapped[str] = mapped_column(String(255), nullable=False, default="main")
    output_path: Mapped[str] = mapped_column(String(512), nullable=False, default="README.md")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    review_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    auto_commit: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    commit_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="direct")
    commit_marker: Mapped[str] = mapped_column(
        String(128), nullable=False, default="[devgate-readme]"
    )
    skip_ci: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    trigger_mode: Mapped[str] = mapped_column(String(24), nullable=False, default="every_push")
    cooldown_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=120)
    template_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("readme_templates.id", ondelete="SET NULL"), nullable=True
    )
    provider_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("llm_providers.id", ondelete="SET NULL"), nullable=True
    )
    last_commit_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    latest_seen_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_generation_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    last_generated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by: Mapped[str] = mapped_column(String(255), nullable=False)
    updated_by: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = updated_at()

    __table_args__ = (
        Index("ix_readme_settings_repo_enabled", "integration_id", "repo_full_name", "enabled"),
    )
