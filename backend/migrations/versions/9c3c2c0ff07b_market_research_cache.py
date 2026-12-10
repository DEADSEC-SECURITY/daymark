"""Persist shared public market research and search results."""

from alembic import op
import sqlalchemy as sa

revision = "9c3c2c0ff07b"
down_revision = "d34f7ce89210"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "market_research_cache",
        sa.Column("key", sa.String(100), primary_key=True),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column("refreshed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade():
    op.drop_table("market_research_cache")
