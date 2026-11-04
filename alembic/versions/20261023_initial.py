"""create readme service tables

Revision ID: 20261023
Revises:
Create Date: 2026-10-23
"""

# ruff: noqa: E501

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

from alembic import op

revision: str = "20261023"
down_revision: str | None = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "readme_templates",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("description", sa.String(512), nullable=True),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column(
            "required_sections", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column("language", sa.String(8), nullable=False, server_default="ru"),
        sa.Column("is_default", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("created_by", sa.String(255), nullable=True),
        sa.Column("updated_by", sa.String(255), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("name", name="uq_readme_templates_name"),
    )
    op.create_index("ix_readme_templates_is_default", "readme_templates", ["is_default"])
    op.create_index("ix_readme_templates_is_active", "readme_templates", ["is_active"])
    op.create_index(
        "ux_readme_templates_default",
        "readme_templates",
        ["is_default"],
        unique=True,
        postgresql_where=sa.text("is_default"),
    )

    op.create_table(
        "llm_providers",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("base_url", sa.String(512), nullable=False),
        sa.Column("model", sa.String(128), nullable=False),
        sa.Column("api_key_encrypted", sa.Text, nullable=True),
        sa.Column("is_default", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("name", name="uq_llm_providers_name"),
    )
    op.create_index("ix_llm_providers_is_default", "llm_providers", ["is_default"])
    op.create_index("ix_llm_providers_is_active", "llm_providers", ["is_active"])
    op.create_index(
        "ux_llm_providers_default",
        "llm_providers",
        ["is_default"],
        unique=True,
        postgresql_where=sa.text("is_default"),
    )

    op.create_table(
        "readme_settings",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("service_id", UUID(as_uuid=True), nullable=False),
        sa.Column("integration_id", UUID(as_uuid=True), nullable=True),
        sa.Column("repo_full_name", sa.String(255), nullable=True),
        sa.Column("branch", sa.String(255), nullable=False, server_default="main"),
        sa.Column("output_path", sa.String(512), nullable=False, server_default="README.md"),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("auto_commit", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("commit_mode", sa.String(16), nullable=False, server_default="direct"),
        sa.Column(
            "commit_marker",
            sa.String(128),
            nullable=False,
            server_default="[devgate-readme]",
        ),
        sa.Column("skip_ci", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("trigger_mode", sa.String(24), nullable=False, server_default="every_push"),
        sa.Column("cooldown_seconds", sa.Integer, nullable=False, server_default="120"),
        sa.Column("template_id", UUID(as_uuid=True), nullable=True),
        sa.Column("provider_id", UUID(as_uuid=True), nullable=True),
        sa.Column("last_commit_sha", sa.String(64), nullable=True),
        sa.Column("latest_seen_sha", sa.String(64), nullable=True),
        sa.Column("last_generation_id", UUID(as_uuid=True), nullable=True),
        sa.Column("last_generated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(255), nullable=False),
        sa.Column("updated_by", sa.String(255), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.ForeignKeyConstraint(
            ["template_id"],
            ["readme_templates.id"],
            name="fk_readme_settings_template_id_readme_templates",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["provider_id"],
            ["llm_providers.id"],
            name="fk_readme_settings_provider_id_llm_providers",
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint("service_id", name="uq_readme_settings_service_id"),
    )
    op.create_index(
        "ix_readme_settings_repo_enabled",
        "readme_settings",
        ["integration_id", "repo_full_name", "enabled"],
    )
    op.create_index(
        "ix_readme_settings_repo_full_name",
        "readme_settings",
        ["repo_full_name"],
    )

    op.create_table(
        "readme_generations",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("service_id", UUID(as_uuid=True), nullable=False),
        sa.Column("branch", sa.String(255), nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
        sa.Column("trigger", sa.String(16), nullable=False, server_default="manual"),
        sa.Column("trigger_ref", sa.String(128), nullable=True),
        sa.Column("commit_requested", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("source_sha", sa.String(64), nullable=True),
        sa.Column("task_published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("template_id", UUID(as_uuid=True), nullable=True),
        sa.Column("template_name", sa.String(128), nullable=True),
        sa.Column("template_sha256", sa.String(64), nullable=True),
        sa.Column("provider_id", UUID(as_uuid=True), nullable=True),
        sa.Column("provider_kind", sa.String(32), nullable=True),
        sa.Column("model", sa.String(128), nullable=True),
        sa.Column("prompt_hash", sa.String(64), nullable=True),
        sa.Column("content", sa.Text, nullable=True),
        sa.Column("content_sha256", sa.String(64), nullable=True),
        sa.Column("base_content_sha", sa.String(64), nullable=True),
        sa.Column("previous_content_sha256", sa.String(64), nullable=True),
        sa.Column("diff", sa.Text, nullable=True),
        sa.Column("commit_status", sa.String(16), nullable=False, server_default="none"),
        sa.Column("commit_sha", sa.String(64), nullable=True),
        sa.Column("commit_url", sa.String(512), nullable=True),
        sa.Column("commit_message", sa.String(512), nullable=True),
        sa.Column("error", sa.Text, nullable=True),
        sa.Column("skip_reason", sa.String(64), nullable=True),
        sa.Column("sources", JSONB, nullable=True),
        sa.Column("created_by", sa.String(255), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer, nullable=True),
        sa.UniqueConstraint(
            "service_id", "branch", "version", name="uq_readme_generation_version"
        ),
    )
    op.create_index("ix_readme_generations_service_id", "readme_generations", ["service_id"])
    op.create_index("ix_readme_generations_source_sha", "readme_generations", ["source_sha"])
    op.create_index(
        "ix_readme_generations_service_created",
        "readme_generations",
        ["service_id", "created_at"],
    )
    op.create_index(
        "ix_readme_generations_source",
        "readme_generations",
        ["service_id", "branch", "source_sha"],
    )

    op.create_table(
        "push_events",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("delivery_id", sa.String(128), nullable=True),
        sa.Column("integration_id", UUID(as_uuid=True), nullable=False),
        sa.Column("repo_full_name", sa.String(255), nullable=False),
        sa.Column("ref", sa.String(255), nullable=False),
        sa.Column("branch", sa.String(255), nullable=False),
        sa.Column("before_sha", sa.String(64), nullable=True),
        sa.Column("after_sha", sa.String(64), nullable=False),
        sa.Column("pusher", sa.String(255), nullable=True),
        sa.Column("sender", sa.String(255), nullable=True),
        sa.Column("commits", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("delivery_id", name="uq_push_events_delivery_id"),
        sa.UniqueConstraint(
            "integration_id",
            "repo_full_name",
            "ref",
            "after_sha",
            name="uq_push_event_after",
        ),
    )
    op.create_index("ix_push_events_repo_after", "push_events", ["repo_full_name", "after_sha"])

    op.create_table(
        "push_event_targets",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("push_event_id", UUID(as_uuid=True), nullable=False),
        sa.Column("service_id", UUID(as_uuid=True), nullable=False),
        sa.Column("settings_id", UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
        sa.Column("reason", sa.String(255), nullable=True),
        sa.Column("generation_id", UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.ForeignKeyConstraint(
            ["push_event_id"],
            ["push_events.id"],
            name="fk_push_event_targets_push_event_id_push_events",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("push_event_id", "service_id", name="uq_push_event_target"),
    )
    op.create_index(
        "ix_push_event_targets_service", "push_event_targets", ["service_id", "created_at"]
    )
    op.create_index("ix_push_event_targets_generation_id", "push_event_targets", ["generation_id"])

    op.create_table(
        "llm_cache",
        sa.Column("prompt_hash", sa.String(64), primary_key=True),
        sa.Column("provider_kind", sa.String(32), nullable=False),
        sa.Column("model", sa.String(128), nullable=False),
        sa.Column("response", sa.Text, nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )


def downgrade() -> None:
    op.drop_table("llm_cache")
    op.drop_index("ix_push_event_targets_generation_id", table_name="push_event_targets")
    op.drop_index("ix_push_event_targets_service", table_name="push_event_targets")
    op.drop_table("push_event_targets")
    op.drop_index("ix_push_events_repo_after", table_name="push_events")
    op.drop_table("push_events")
    op.drop_index("ix_readme_generations_source", table_name="readme_generations")
    op.drop_index("ix_readme_generations_service_created", table_name="readme_generations")
    op.drop_index("ix_readme_generations_source_sha", table_name="readme_generations")
    op.drop_index("ix_readme_generations_service_id", table_name="readme_generations")
    op.drop_table("readme_generations")
    op.drop_index("ix_readme_settings_repo_full_name", table_name="readme_settings")
    op.drop_index("ix_readme_settings_repo_enabled", table_name="readme_settings")
    op.drop_table("readme_settings")
    op.drop_index("ix_llm_providers_is_active", table_name="llm_providers")
    op.drop_index("ix_llm_providers_is_default", table_name="llm_providers")
    op.drop_index("ux_llm_providers_default", table_name="llm_providers")
    op.drop_table("llm_providers")
    op.drop_index("ix_readme_templates_is_active", table_name="readme_templates")
    op.drop_index("ix_readme_templates_is_default", table_name="readme_templates")
    op.drop_index("ux_readme_templates_default", table_name="readme_templates")
    op.drop_table("readme_templates")
