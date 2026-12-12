"""Per-service README settings: repository target, triggers and commit policy."""

import uuid
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.errors import ConflictError, GenerationError
from app.domain.models.base import Base, created_at, updated_at, uuid_pk
from app.domain.models.generation import ReadmeGeneration

type RepositoryTarget = tuple[uuid.UUID | None, str | None, str, str]


def _utcnow() -> datetime:
    return datetime.now(UTC)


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
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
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

    @classmethod
    def create(cls, service_id: uuid.UUID, *, actor: str) -> "ReadmeSettings":
        return cls(service_id=service_id, created_by=actor, updated_by=actor)

    # ---- read model ----------------------------------------------------------------

    @property
    def has_repository_target(self) -> bool:
        return bool(self.integration_id and self.repo_full_name)

    @property
    def repository_target(self) -> RepositoryTarget:
        return (self.integration_id, self.repo_full_name, self.branch, self.output_path)

    @property
    def push_commit_requested(self) -> bool:
        """Legacy auto-commit flag for push-triggered generations."""
        return self.auto_commit and not self.review_required

    @property
    def has_cooldown(self) -> bool:
        return self.cooldown_seconds > 0

    def fingerprint(self) -> tuple[Any, ...]:
        """Settings that, when changed mid-run, make a generation result stale."""
        return (
            self.enabled,
            self.integration_id,
            self.repo_full_name,
            self.branch,
            self.output_path,
            self.review_required,
            self.auto_commit,
            self.commit_mode,
            self.commit_marker,
        )

    # ---- policies ------------------------------------------------------------------

    def is_stale_for(self, generation: ReadmeGeneration) -> bool:
        """A push generation is stale once a newer push has been observed."""
        return bool(
            generation.is_push_triggered
            and generation.execution.source_sha
            and self.latest_seen_sha
            and self.latest_seen_sha != generation.execution.source_sha
        )

    def should_auto_commit(self, generation: ReadmeGeneration) -> bool:
        """Legacy (review_required=false) auto-commit decision."""
        return not self.review_required and (
            generation.commit.requested or (generation.is_push_triggered and self.auto_commit)
        )

    def cooldown_active(
        self, last_generated_at: datetime | None, now: datetime | None = None
    ) -> bool:
        if not self.has_cooldown or last_generated_at is None:
            return False
        if last_generated_at.tzinfo is None:
            last_generated_at = last_generated_at.replace(tzinfo=UTC)
        return (now or _utcnow()) - last_generated_at < timedelta(seconds=self.cooldown_seconds)

    def unprocessed_push_after(self, generation: ReadmeGeneration) -> str | None:
        """SHA of a push that arrived while ``generation`` ran and still needs a follow-up."""
        if not self.enabled or self.branch != generation.branch:
            return None
        if self.trigger_mode == "manual":
            return None
        if not self.latest_seen_sha or self.latest_seen_sha == generation.execution.source_sha:
            return None
        return self.latest_seen_sha

    def ensure_can_commit(self, generation: ReadmeGeneration) -> None:
        if not self.has_repository_target:
            raise GenerationError("repository_not_configured")
        if self.commit_mode != "direct":
            raise GenerationError("commit_mode_not_supported")
        if self.branch != generation.branch:
            raise GenerationError("branch_changed")
        if self.review_required and not generation.is_approved:
            raise GenerationError("review_required")

    def commit_message_for(self, generation: ReadmeGeneration) -> str:
        subject = f"docs(readme): update README {self.commit_marker} [gen:{generation.id}]"
        if self.skip_ci:
            subject += " [skip ci]"
        kind, model = generation.llm_kind, generation.llm_model
        provider = f"{kind}/{model}" if kind and model else "unknown"
        message = f"{subject}\n\nGenerated by DevGate readme-service.\nProvider: {provider}"
        return message[:512]

    # ---- state changes -------------------------------------------------------------

    def reconfigure(self, values: Mapping[str, Any], *, actor: str) -> None:
        """Apply an upsert; moving the repository target resets commit/push markers."""
        if values.get("enabled") and (
            not values.get("integration_id") or not values.get("repo_full_name")
        ):
            raise ConflictError("enabled settings require a repository target")

        previous_target = self.repository_target
        for key, value in values.items():
            setattr(self, key, value)
        self.updated_by = actor

        if previous_target != self.repository_target:
            self.last_commit_sha = None
            self.latest_seen_sha = None

    def observe_push(self, sha: str) -> None:
        self.latest_seen_sha = sha

    def record_draft(self, generation_id: uuid.UUID, now: datetime | None = None) -> None:
        self.last_generation_id = generation_id
        self.last_generated_at = now or _utcnow()

    def record_commit(
        self, commit_sha: str | None, generation_id: uuid.UUID, now: datetime | None = None
    ) -> None:
        if commit_sha:
            self.last_commit_sha = commit_sha
        self.record_draft(generation_id, now)
