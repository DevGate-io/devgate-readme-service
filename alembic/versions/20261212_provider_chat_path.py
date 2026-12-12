"""Store the optional generation endpoint path relative to the provider base URL."""

import sqlalchemy as sa

from alembic import op

revision = "20261212_provider_chat_path"
down_revision = "20261212_provider_auth_header"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "llm_providers",
        sa.Column("chat_path", sa.String(512), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("llm_providers", "chat_path")
