"""Archive accounts without deleting historical data."""
import sqlalchemy as sa
from alembic import op

revision = "62d8431cae51"
down_revision = "e7b4c2d9a1f6"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("accounts", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    op.drop_column("accounts", "archived_at")
