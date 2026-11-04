"""split readme generations into one-to-one part tables

Revision ID: 20261028_generation_parts
Revises: 20261024_review
Create Date: 2026-10-28
"""

# ruff: noqa: E501

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

from alembic import op

revision: str = "20261028_generation_parts"
down_revision: str | None = "20261024_review"
branch_labels = None
depends_on = None

_CHILD_TABLES = (
    "readme_generation_documents",
    "readme_generation_commits",
    "readme_generation_reviews",
    "readme_generation_llms",
    "readme_generation_templates",
    "readme_generation_executions",
)


def _generation_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["generation_id"],
        ["readme_generations.id"],
        name=f"fk_{table}_generation_id",
        ondelete="CASCADE",
    )


def upgrade() -> None:
    op.create_table(
        "readme_generation_executions",
        sa.Column("generation_id", UUID(as_uuid=True), primary_key=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("trigger", sa.String(16), nullable=False),
        sa.Column("trigger_ref", sa.String(128), nullable=True),
        sa.Column("source_sha", sa.String(64), nullable=True),
        sa.Column("task_published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.Text, nullable=True),
        sa.Column("skip_reason", sa.String(64), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer, nullable=True),
        _generation_fk("readme_generation_executions"),
    )
    op.create_index(
        "ix_readme_generation_executions_source_sha",
        "readme_generation_executions",
        ["source_sha"],
    )

    op.create_table(
        "readme_generation_documents",
        sa.Column("generation_id", UUID(as_uuid=True), primary_key=True),
        sa.Column("content", sa.Text, nullable=True),
        sa.Column("content_sha256", sa.String(64), nullable=True),
        sa.Column("original_content", sa.Text, nullable=True),
        sa.Column("base_content", sa.Text, nullable=True),
        sa.Column("base_content_sha", sa.String(64), nullable=True),
        sa.Column("previous_content_sha256", sa.String(64), nullable=True),
        sa.Column("diff", sa.Text, nullable=True),
        _generation_fk("readme_generation_documents"),
    )

    op.create_table(
        "readme_generation_templates",
        sa.Column("generation_id", UUID(as_uuid=True), primary_key=True),
        sa.Column("template_id", UUID(as_uuid=True), nullable=True),
        sa.Column("name", sa.String(128), nullable=True),
        sa.Column("sha256", sa.String(64), nullable=True),
        _generation_fk("readme_generation_templates"),
    )

    op.create_table(
        "readme_generation_llms",
        sa.Column("generation_id", UUID(as_uuid=True), primary_key=True),
        sa.Column("provider_id", UUID(as_uuid=True), nullable=True),
        sa.Column("kind", sa.String(32), nullable=True),
        sa.Column("model", sa.String(128), nullable=True),
        sa.Column("prompt_hash", sa.String(64), nullable=True),
        _generation_fk("readme_generation_llms"),
    )

    op.create_table(
        "readme_generation_reviews",
        sa.Column("generation_id", UUID(as_uuid=True), primary_key=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("reviewed_by", sa.String(255), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("comment", sa.String(1000), nullable=True),
        sa.Column("edited_by", sa.String(255), nullable=True),
        sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True),
        _generation_fk("readme_generation_reviews"),
    )
    op.create_index(
        "ix_readme_generation_reviews_status",
        "readme_generation_reviews",
        ["status"],
    )

    op.create_table(
        "readme_generation_commits",
        sa.Column("generation_id", UUID(as_uuid=True), primary_key=True),
        sa.Column("requested", sa.Boolean, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("sha", sa.String(64), nullable=True),
        sa.Column("url", sa.String(512), nullable=True),
        sa.Column("message", sa.String(512), nullable=True),
        _generation_fk("readme_generation_commits"),
    )
    op.create_index(
        "ix_readme_generation_commits_status",
        "readme_generation_commits",
        ["status"],
    )

    op.execute(
        """
        INSERT INTO readme_generation_executions (
            generation_id, status, trigger, trigger_ref, source_sha, task_published_at,
            error, skip_reason, started_at, finished_at, duration_ms
        )
        SELECT
            id, status, trigger, trigger_ref, source_sha, task_published_at,
            error, skip_reason, started_at, finished_at, duration_ms
        FROM readme_generations
        """
    )
    op.execute(
        """
        INSERT INTO readme_generation_documents (
            generation_id, content, content_sha256, original_content, base_content,
            base_content_sha, previous_content_sha256, diff
        )
        SELECT
            id, content, content_sha256, original_content, base_content,
            base_content_sha, previous_content_sha256, diff
        FROM readme_generations
        WHERE content IS NOT NULL
           OR content_sha256 IS NOT NULL
           OR original_content IS NOT NULL
           OR base_content IS NOT NULL
           OR base_content_sha IS NOT NULL
           OR previous_content_sha256 IS NOT NULL
           OR diff IS NOT NULL
        """
    )
    op.execute(
        """
        INSERT INTO readme_generation_templates (generation_id, template_id, name, sha256)
        SELECT id, template_id, template_name, template_sha256
        FROM readme_generations
        WHERE template_id IS NOT NULL
           OR template_name IS NOT NULL
           OR template_sha256 IS NOT NULL
        """
    )
    op.execute(
        """
        INSERT INTO readme_generation_llms (generation_id, provider_id, kind, model, prompt_hash)
        SELECT id, provider_id, provider_kind, model, prompt_hash
        FROM readme_generations
        WHERE provider_id IS NOT NULL
           OR provider_kind IS NOT NULL
           OR model IS NOT NULL
           OR prompt_hash IS NOT NULL
        """
    )
    op.execute(
        """
        INSERT INTO readme_generation_reviews (
            generation_id, status, reviewed_by, reviewed_at, comment, edited_by, edited_at
        )
        SELECT id, review_status, reviewed_by, reviewed_at, review_comment, edited_by, edited_at
        FROM readme_generations
        """
    )
    op.execute(
        """
        INSERT INTO readme_generation_commits (
            generation_id, requested, status, sha, url, message
        )
        SELECT id, commit_requested, commit_status, commit_sha, commit_url, commit_message
        FROM readme_generations
        """
    )

    op.drop_index("ix_readme_generations_review", table_name="readme_generations")
    op.drop_index("ix_readme_generations_source", table_name="readme_generations")
    op.drop_index("ix_readme_generations_source_sha", table_name="readme_generations")

    for column in (
        "status",
        "trigger",
        "trigger_ref",
        "commit_requested",
        "source_sha",
        "task_published_at",
        "template_id",
        "template_name",
        "template_sha256",
        "provider_id",
        "provider_kind",
        "model",
        "prompt_hash",
        "content",
        "content_sha256",
        "original_content",
        "base_content",
        "base_content_sha",
        "previous_content_sha256",
        "diff",
        "review_status",
        "reviewed_by",
        "reviewed_at",
        "review_comment",
        "edited_by",
        "edited_at",
        "commit_status",
        "commit_sha",
        "commit_url",
        "commit_message",
        "error",
        "skip_reason",
        "started_at",
        "finished_at",
        "duration_ms",
    ):
        op.drop_column("readme_generations", column)


def downgrade() -> None:
    op.add_column(
        "readme_generations",
        sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
    )
    op.add_column(
        "readme_generations",
        sa.Column("trigger", sa.String(16), nullable=False, server_default="manual"),
    )
    op.add_column("readme_generations", sa.Column("trigger_ref", sa.String(128), nullable=True))
    op.add_column(
        "readme_generations",
        sa.Column("commit_requested", sa.Boolean, nullable=False, server_default=sa.false()),
    )
    op.add_column("readme_generations", sa.Column("source_sha", sa.String(64), nullable=True))
    op.add_column(
        "readme_generations",
        sa.Column("task_published_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "readme_generations",
        sa.Column("template_id", UUID(as_uuid=True), nullable=True),
    )
    op.add_column("readme_generations", sa.Column("template_name", sa.String(128), nullable=True))
    op.add_column("readme_generations", sa.Column("template_sha256", sa.String(64), nullable=True))
    op.add_column(
        "readme_generations",
        sa.Column("provider_id", UUID(as_uuid=True), nullable=True),
    )
    op.add_column("readme_generations", sa.Column("provider_kind", sa.String(32), nullable=True))
    op.add_column("readme_generations", sa.Column("model", sa.String(128), nullable=True))
    op.add_column("readme_generations", sa.Column("prompt_hash", sa.String(64), nullable=True))
    op.add_column("readme_generations", sa.Column("content", sa.Text, nullable=True))
    op.add_column("readme_generations", sa.Column("content_sha256", sa.String(64), nullable=True))
    op.add_column("readme_generations", sa.Column("original_content", sa.Text, nullable=True))
    op.add_column("readme_generations", sa.Column("base_content", sa.Text, nullable=True))
    op.add_column(
        "readme_generations", sa.Column("base_content_sha", sa.String(64), nullable=True)
    )
    op.add_column(
        "readme_generations",
        sa.Column("previous_content_sha256", sa.String(64), nullable=True),
    )
    op.add_column("readme_generations", sa.Column("diff", sa.Text, nullable=True))
    op.add_column(
        "readme_generations",
        sa.Column(
            "review_status",
            sa.String(16),
            nullable=False,
            server_default="none",
        ),
    )
    op.add_column("readme_generations", sa.Column("reviewed_by", sa.String(255), nullable=True))
    op.add_column(
        "readme_generations",
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "readme_generations",
        sa.Column("review_comment", sa.String(1000), nullable=True),
    )
    op.add_column("readme_generations", sa.Column("edited_by", sa.String(255), nullable=True))
    op.add_column(
        "readme_generations",
        sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "readme_generations",
        sa.Column("commit_status", sa.String(16), nullable=False, server_default="none"),
    )
    op.add_column("readme_generations", sa.Column("commit_sha", sa.String(64), nullable=True))
    op.add_column("readme_generations", sa.Column("commit_url", sa.String(512), nullable=True))
    op.add_column("readme_generations", sa.Column("commit_message", sa.String(512), nullable=True))
    op.add_column("readme_generations", sa.Column("error", sa.Text, nullable=True))
    op.add_column("readme_generations", sa.Column("skip_reason", sa.String(64), nullable=True))
    op.add_column(
        "readme_generations",
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "readme_generations",
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("readme_generations", sa.Column("duration_ms", sa.Integer, nullable=True))

    op.execute(
        """
        UPDATE readme_generations AS g
        SET
            status = e.status,
            trigger = e.trigger,
            trigger_ref = e.trigger_ref,
            source_sha = e.source_sha,
            task_published_at = e.task_published_at,
            error = e.error,
            skip_reason = e.skip_reason,
            started_at = e.started_at,
            finished_at = e.finished_at,
            duration_ms = e.duration_ms
        FROM readme_generation_executions AS e
        WHERE e.generation_id = g.id
        """
    )
    op.execute(
        """
        UPDATE readme_generations AS g
        SET
            content = d.content,
            content_sha256 = d.content_sha256,
            original_content = d.original_content,
            base_content = d.base_content,
            base_content_sha = d.base_content_sha,
            previous_content_sha256 = d.previous_content_sha256,
            diff = d.diff
        FROM readme_generation_documents AS d
        WHERE d.generation_id = g.id
        """
    )
    op.execute(
        """
        UPDATE readme_generations AS g
        SET
            template_id = t.template_id,
            template_name = t.name,
            template_sha256 = t.sha256
        FROM readme_generation_templates AS t
        WHERE t.generation_id = g.id
        """
    )
    op.execute(
        """
        UPDATE readme_generations AS g
        SET
            provider_id = l.provider_id,
            provider_kind = l.kind,
            model = l.model,
            prompt_hash = l.prompt_hash
        FROM readme_generation_llms AS l
        WHERE l.generation_id = g.id
        """
    )
    op.execute(
        """
        UPDATE readme_generations AS g
        SET
            review_status = r.status,
            reviewed_by = r.reviewed_by,
            reviewed_at = r.reviewed_at,
            review_comment = r.comment,
            edited_by = r.edited_by,
            edited_at = r.edited_at
        FROM readme_generation_reviews AS r
        WHERE r.generation_id = g.id
        """
    )
    op.execute(
        """
        UPDATE readme_generations AS g
        SET
            commit_requested = c.requested,
            commit_status = c.status,
            commit_sha = c.sha,
            commit_url = c.url,
            commit_message = c.message
        FROM readme_generation_commits AS c
        WHERE c.generation_id = g.id
        """
    )

    for table in _CHILD_TABLES:
        op.drop_table(table)

    op.create_index("ix_readme_generations_source_sha", "readme_generations", ["source_sha"])
    op.create_index(
        "ix_readme_generations_source",
        "readme_generations",
        ["service_id", "branch", "source_sha"],
    )
    op.create_index(
        "ix_readme_generations_review",
        "readme_generations",
        ["service_id", "review_status"],
    )
