"""Save the user's primary currency display preferences."""

from alembic import op
import sqlalchemy as sa

revision = "4e32a6b1c782"
down_revision = "84559bd96f81"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("primary_currency", sa.String(3), nullable=False, server_default="EUR"))
    op.add_column("users", sa.Column("show_primary_currency", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    op.drop_column("users", "show_primary_currency")
    op.drop_column("users", "primary_currency")
