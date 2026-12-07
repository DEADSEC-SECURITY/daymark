"""Allow savings goals to follow whole account balances."""

from alembic import op
import sqlalchemy as sa

revision = "ff1b48190727"
down_revision = "c46e21a9f703"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("savings_goals", sa.Column("linked_accounts", sa.JSON(), nullable=False, server_default="[]"))


def downgrade():
    op.drop_column("savings_goals", "linked_accounts")
