"""Keep existing MCP credentials read-only and allow new write credentials."""

from alembic import op
import sqlalchemy as sa

revision = "128e5e514db3"
down_revision = "55445f047c54"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("mcp_credentials", sa.Column("can_write", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    op.drop_column("mcp_credentials", "can_write")
