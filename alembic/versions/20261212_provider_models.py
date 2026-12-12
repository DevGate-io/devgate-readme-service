"""Store provider model lists and explicit generation choices."""

import sqlalchemy as sa

from alembic import op

revision = "20261212_provider_models"
down_revision = "20261211_generation_events"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "llm_providers",
        sa.Column("models", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
    )
    op.add_column("readme_settings", sa.Column("model", sa.String(128), nullable=True))
    op.add_column(
        "readme_generations", sa.Column("requested_model", sa.String(128), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("readme_generations", "requested_model")
    op.drop_column("readme_settings", "model")
    op.drop_column("llm_providers", "models")
