"""README generation aggregate.

The generation row keeps only identity, provenance and source context. Run state,
generated document, template/LLM snapshots, review and commit live in dedicated
one-to-one tables keyed by ``generation_id``.

``ReadmeGeneration`` is the aggregate root: every state transition of the run,
review and commit goes through its methods, so use cases never assign status
strings to child rows directly.
"""

import uuid
from datetime import UTC, datetime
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

from app.domain.content import content_sha256, make_diff
from app.domain.errors import ConflictError, GenerationError
from app.domain.models.base import Base, created_at, optional_json, uuid_pk

_TERMINAL_STATUSES = frozenset({"succeeded", "skipped", "failed", "cancelled"})


def _utcnow() -> datetime:
    return datetime.now(UTC)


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
    requested_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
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

    # ---- factory -------------------------------------------------------------------

    @classmethod
    def queue(
        cls,
        *,
        service_id: uuid.UUID,
        branch: str,
        version: int,
        trigger: str,
        trigger_ref: str | None,
        source_sha: str | None,
        created_by: str,
        commit_requested: bool,
        template_id: uuid.UUID | None = None,
        provider_id: uuid.UUID | None = None,
        requested_model: str | None = None,
    ) -> "ReadmeGeneration":
        return cls(
            service_id=service_id,
            branch=branch,
            version=version,
            execution=GenerationExecution(
                status="queued",
                trigger=trigger,
                trigger_ref=trigger_ref,
                source_sha=source_sha,
            ),
            commit=GenerationCommit(requested=commit_requested),
            review=GenerationReview(),
            template=(
                GenerationTemplateSnapshot(template_id=template_id) if template_id else None
            ),
            llm=GenerationLlmSnapshot(provider_id=provider_id) if provider_id else None,
            created_by=created_by,
            requested_model=requested_model,
        )

    # ---- read model ----------------------------------------------------------------

    @property
    def lock_key(self) -> str:
        return f"{self.service_id}:{self.branch}"

    @property
    def is_queued(self) -> bool:
        return self.execution.status == "queued"

    @property
    def is_active(self) -> bool:
        return self.execution.status in ("queued", "running")

    @property
    def is_finished(self) -> bool:
        return self.execution.status in _TERMINAL_STATUSES

    @property
    def is_retryable(self) -> bool:
        return self.execution.status in ("failed", "skipped")

    @property
    def is_task_published(self) -> bool:
        return self.execution.task_published_at is not None

    @property
    def is_push_triggered(self) -> bool:
        return self.execution.trigger == "push"

    @property
    def is_pending_review(self) -> bool:
        return self.review.status == "pending"

    @property
    def is_approved(self) -> bool:
        return self.review.status == "approved"

    @property
    def has_content(self) -> bool:
        return self.document is not None and bool(self.document.content)

    @property
    def requested_template_id(self) -> uuid.UUID | None:
        return self.template.template_id if self.template is not None else None

    @property
    def requested_provider_id(self) -> uuid.UUID | None:
        return self.llm.provider_id if self.llm is not None else None

    @property
    def llm_kind(self) -> str | None:
        return self.llm.kind if self.llm is not None else None

    @property
    def llm_model(self) -> str | None:
        return self.llm.model if self.llm is not None else None

    # ---- run lifecycle -------------------------------------------------------------

    def cancel(self) -> None:
        if not self.is_active:
            raise ConflictError("generation is already finished")
        self.finish()
        self.execution.status = "cancelled"
        self.commit.status = "skipped"

    def start(self, now: datetime | None = None) -> None:
        self.execution.status = "running"
        self.execution.started_at = now or _utcnow()

    def finish(self, now: datetime | None = None) -> None:
        current = now or _utcnow()
        self.execution.finished_at = current
        started = self.execution.started_at
        if started is None:
            return
        if started.tzinfo is None:
            started = started.replace(tzinfo=UTC)
        self.execution.duration_ms = max(0, int((current - started).total_seconds() * 1000))

    def mark_task_published(self, now: datetime | None = None) -> None:
        self.execution.task_published_at = now or _utcnow()

    def fail(self, reason: str | None, error: str, *, now: datetime | None = None) -> None:
        self.finish(now)
        self.execution.status = "failed"
        self.execution.skip_reason = reason
        self.execution.error = error
        if self.commit.status == "pending":
            self.commit.status = "failed"

    def skip(self, reason: str, *, now: datetime | None = None) -> None:
        self.finish(now)
        self.execution.status = "skipped"
        self.commit.status = "skipped"
        self.execution.skip_reason = reason
        if reason == "superseded":
            self.review.status = "superseded"

    def snapshot_template(
        self, *, template_id: uuid.UUID | None, name: str, content_sha256: str
    ) -> None:
        if self.template is None:
            self.template = GenerationTemplateSnapshot()
        self.template.template_id = template_id
        self.template.name = name
        self.template.sha256 = content_sha256

    def snapshot_llm(self, *, provider_id: uuid.UUID | None, kind: str, model: str) -> None:
        """Record the resolved provider; an already computed prompt hash is kept."""
        if self.llm is None:
            self.llm = GenerationLlmSnapshot()
        self.llm.provider_id = provider_id
        self.llm.kind = kind
        self.llm.model = model

    def record_prompt_hash(self, prompt_hash: str) -> None:
        if self.llm is None:
            self.llm = GenerationLlmSnapshot()
        self.llm.prompt_hash = prompt_hash

    def attach_document(
        self,
        *,
        content: str,
        output_path: str,
        base_content: str | None,
        base_content_sha: str | None,
        previous_content_sha256: str | None,
    ) -> None:
        if self.document is None:
            self.document = GenerationDocument()
        self.document.content = content
        self.document.content_sha256 = content_sha256(content)
        self.document.original_content = content
        self.document.base_content = base_content
        self.document.base_content_sha = base_content_sha
        self.document.previous_content_sha256 = previous_content_sha256
        self.document.diff = make_diff(output_path, base_content, content)

    def complete_draft(self, *, review_required: bool, now: datetime | None = None) -> None:
        """Finish without committing: the draft waits for review (or for a manual commit)."""
        self.execution.status = "succeeded"
        self.commit.status = "none"
        self.review.status = "pending" if review_required else "none"
        self.finish(now)

    # ---- review --------------------------------------------------------------------

    def review_conflict(self) -> str | None:
        """Return a conflict code when the generation cannot be reviewed."""
        if self.review.status == "superseded":
            return "generation_superseded"
        state = self._commit_state_conflict()
        if state is not None:
            return state
        if not self.has_content:
            return "generation_has_no_content"
        return None

    def ensure_editable(self) -> None:
        if self.review.status == "superseded":
            raise ConflictError("generation_superseded")
        state = self._commit_state_conflict()
        if state is not None:
            raise ConflictError(state)

    def edit_content(
        self,
        content: str,
        *,
        output_path: str,
        actor: str,
        review_required: bool,
        comment: str | None,
        now: datetime | None = None,
    ) -> None:
        """Replace the draft with reviewer text; a previous decision no longer applies."""
        if self.document is None:
            self.document = GenerationDocument()
        self.document.content = content
        self.document.content_sha256 = content_sha256(content)
        self.document.diff = make_diff(output_path, self.document.base_content, content)

        self.review.edited_by = actor
        self.review.edited_at = now or _utcnow()
        if self.review.status in ("approved", "rejected") or (
            self.review.status == "none" and review_required
        ):
            self.review.status = "pending"
            self.review.reviewed_by = None
            self.review.reviewed_at = None
        if comment is not None:
            self.review.comment = comment

    def approve(self, actor: str, comment: str | None, *, now: datetime | None = None) -> None:
        self._decide("approved", actor, comment, now)

    def reject(self, actor: str, comment: str | None, *, now: datetime | None = None) -> None:
        self._decide("rejected", actor, comment, now)

    def _decide(self, status: str, actor: str, comment: str | None, now: datetime | None) -> None:
        conflict = self.review_conflict()
        if conflict is not None:
            raise ConflictError(conflict)
        self.review.status = status
        self.review.reviewed_by = actor
        self.review.reviewed_at = now or _utcnow()
        self.review.comment = comment

    # ---- commit --------------------------------------------------------------------

    def ensure_ready_for_commit(self) -> None:
        if self.review.status == "superseded":
            raise GenerationError("generation_superseded")
        if not self.has_content:
            raise GenerationError("generation_has_no_content")
        state = self._commit_state_conflict()
        if state is not None:
            raise GenerationError(state)

    def begin_commit(self, message: str) -> None:
        self.commit.status = "pending"
        self.commit.message = message

    def mark_committed(
        self, *, sha: str | None, url: str | None, now: datetime | None = None
    ) -> None:
        self.execution.status = "succeeded"
        self.commit.status = "committed"
        self.commit.sha = sha
        self.commit.url = url
        self.execution.skip_reason = None
        self.execution.error = None
        self.finish(now)

    def mark_commit_failed(self, reason: str, error: str, *, now: datetime | None = None) -> None:
        self.execution.status = "failed"
        self.commit.status = "failed"
        self.execution.skip_reason = reason
        self.execution.error = error
        self.finish(now)

    def _commit_state_conflict(self) -> str | None:
        """Shared readiness rule: only a finished draft (or a failed commit) may move on."""
        if self.execution.status == "failed":
            if self.commit.status != "failed":
                return "generation_not_ready"
        elif self.execution.status != "succeeded":
            return "generation_not_ready"
        if self.commit.status == "committed":
            return "already_committed"
        if self.commit.status == "pending":
            return "commit_in_progress"
        return None
