"""Store the optional header used to send a provider API key."""

import sqlalchemy as sa

from alembic import op

revision = "20261212_provider_auth_header"
down_revision = "20261212_provider_models"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "llm_providers",
        sa.Column("api_key_header", sa.String(128), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("llm_providers", "api_key_header")
