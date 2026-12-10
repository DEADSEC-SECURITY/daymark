"""Add a household editor role while keeping existing viewers read-only."""
import sqlalchemy as sa
from alembic import op

revision = "a9f84cd65d71"
down_revision = "6ec318d83ce2"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("profile_viewers", sa.Column("can_edit", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    op.drop_column("profile_viewers", "can_edit")
