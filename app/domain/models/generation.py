"""README generation aggregate.

The generation row keeps only identity, provenance and source context. Run state,
generated document, template/LLM snapshots, review and commit live in dedicated
one-to-one tables keyed by ``generation_id``.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.domain.models.base import Base, created_at, optional_json, uuid_pk


class GenerationExecution(Base):
    """Run lifecycle: status, trigger, source revision, errors and timings."""

    __tablename__ = "readme_generation_executions"

    generation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "readme_generations.id",
            name="fk_readme_generation_executions_generation_id",
            ondelete="CASCADE",
        ),
        primary_key=True,
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    trigger: Mapped[str] = mapped_column(String(16), nullable=False, default="manual")
    trigger_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source_sha: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    task_published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    skip_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)

    generation: Mapped["ReadmeGeneration"] = relationship(back_populates="execution")


class GenerationDocument(Base):
    """Generated README text, its hashes and the diff against the repository."""

    __tablename__ = "readme_generation_documents"

    generation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "readme_generations.id",
            name="fk_readme_generation_documents_generation_id",
            ondelete="CASCADE",
        ),
        primary_key=True,
    )
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    original_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    base_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    base_content_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    previous_content_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    diff: Mapped[str | None] = mapped_column(Text, nullable=True)

    generation: Mapped["ReadmeGeneration"] = relationship(back_populates="document")


class GenerationTemplateSnapshot(Base):
    """Template used for generation, captured at run time."""

    __tablename__ = "readme_generation_templates"

    generation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "readme_generations.id",
            name="fk_readme_generation_templates_generation_id",
            ondelete="CASCADE",
        ),
        primary_key=True,
    )
    template_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)

    generation: Mapped["ReadmeGeneration"] = relationship(back_populates="template")


class GenerationLlmSnapshot(Base):
    """Provider/model pair and prompt fingerprint used for generation."""

    __tablename__ = "readme_generation_llms"

    generation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "readme_generations.id",
            name="fk_readme_generation_llms_generation_id",
            ondelete="CASCADE",
        ),
        primary_key=True,
    )
    provider_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    kind: Mapped[str | None] = mapped_column(String(32), nullable=True)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    prompt_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)

    generation: Mapped["ReadmeGeneration"] = relationship(back_populates="llm")


class GenerationReview(Base):
    """Human review decision and manual edits."""

    __tablename__ = "readme_generation_reviews"

    generation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "readme_generations.id",
            name="fk_readme_generation_reviews_generation_id",
            ondelete="CASCADE",
        ),
        primary_key=True,
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="none", index=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    comment: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    edited_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    generation: Mapped["ReadmeGeneration"] = relationship(back_populates="review")


class GenerationCommit(Base):
    """Commit-back state."""

    __tablename__ = "readme_generation_commits"

    generation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "readme_generations.id",
            name="fk_readme_generation_commits_generation_id",
            ondelete="CASCADE",
        ),
        primary_key=True,
    )
    requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="none", index=True)
    sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    message: Mapped[str | None] = mapped_column(String(512), nullable=True)

    generation: Mapped["ReadmeGeneration"] = relationship(back_populates="commit")


class ReadmeGeneration(Base):
    __tablename__ = "readme_generations"

    id: Mapped[uuid.UUID] = uuid_pk()
    service_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    branch: Mapped[str] = mapped_column(String(255), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    sources: Mapped[dict[str, Any] | None] = optional_json()
    created_by: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = created_at()

    execution: Mapped[GenerationExecution] = relationship(
        back_populates="generation",
        cascade="all, delete-orphan",
        single_parent=True,
        uselist=False,
        lazy="joined",
    )
    document: Mapped[GenerationDocument | None] = relationship(
        back_populates="generation",
        cascade="all, delete-orphan",
        single_parent=True,
        uselist=False,
        lazy="joined",
    )
    template: Mapped[GenerationTemplateSnapshot | None] = relationship(
        back_populates="generation",
        cascade="all, delete-orphan",
        single_parent=True,
        uselist=False,
        lazy="joined",
    )
    llm: Mapped[GenerationLlmSnapshot | None] = relationship(
        back_populates="generation",
        cascade="all, delete-orphan",
        single_parent=True,
        uselist=False,
        lazy="joined",
    )
    review: Mapped[GenerationReview] = relationship(
        back_populates="generation",
        cascade="all, delete-orphan",
        single_parent=True,
        uselist=False,
        lazy="joined",
    )
    commit: Mapped[GenerationCommit] = relationship(
        back_populates="generation",
        cascade="all, delete-orphan",
        single_parent=True,
        uselist=False,
        lazy="joined",
    )

    __table_args__ = (
        UniqueConstraint("service_id", "branch", "version", name="uq_readme_generation_version"),
        Index("ix_readme_generations_service_created", "service_id", "created_at"),
    )
