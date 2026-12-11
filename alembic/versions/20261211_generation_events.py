"""add readme generation event journal

Revision ID: 20261211_generation_events
Revises: 20261028_generation_parts
Create Date: 2026-12-11
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

from alembic import op

revision: str = "20261211_generation_events"
down_revision: str | None = "20261028_generation_parts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "readme_generation_events",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("generation_id", UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("level", sa.String(16), nullable=False, server_default="info"),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("stage", sa.String(32), nullable=True),
        sa.Column("message", sa.Text, nullable=True),
        sa.Column("details", JSONB, nullable=True),
        sa.ForeignKeyConstraint(
            ["generation_id"],
            ["readme_generations.id"],
            name="fk_readme_generation_events_generation_id",
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "ix_readme_generation_events_generation_created",
        "readme_generation_events",
        ["generation_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_readme_generation_events_generation_created",
        table_name="readme_generation_events",
    )
    op.drop_table("readme_generation_events")
