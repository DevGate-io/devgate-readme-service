"""add human review workflow

Revision ID: 20261024_review
Revises: 20261023
Create Date: 2026-10-24
"""

# ruff: noqa: E501

import sqlalchemy as sa

from alembic import op

revision: str = "20261024_review"
down_revision: str | None = "20261023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "readme_settings",
        sa.Column(
            "review_required",
            sa.Boolean,
            nullable=False,
            server_default=sa.true(),
        ),
    )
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
    op.add_column("readme_generations", sa.Column("original_content", sa.Text, nullable=True))
    op.add_column("readme_generations", sa.Column("base_content", sa.Text, nullable=True))
    op.create_index(
        "ix_readme_generations_review",
        "readme_generations",
        ["service_id", "review_status"],
    )


def downgrade() -> None:
    op.drop_index("ix_readme_generations_review", table_name="readme_generations")
    op.drop_column("readme_generations", "base_content")
    op.drop_column("readme_generations", "original_content")
    op.drop_column("readme_generations", "edited_at")
    op.drop_column("readme_generations", "edited_by")
    op.drop_column("readme_generations", "review_comment")
    op.drop_column("readme_generations", "reviewed_at")
    op.drop_column("readme_generations", "reviewed_by")
    op.drop_column("readme_generations", "review_status")
    op.drop_column("readme_settings", "review_required")
