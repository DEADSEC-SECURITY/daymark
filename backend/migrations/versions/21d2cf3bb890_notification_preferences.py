"""Store profile owners' notification choices and delivery state."""
import sqlalchemy as sa
from alembic import op

revision = "21d2cf3bb890"
down_revision = "47c4c84b10ee"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "notification_preferences",
        sa.Column("profile_id", sa.String(36), sa.ForeignKey("profiles.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("digest_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("alerts_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("last_digest_on", sa.Date(), nullable=True),
        sa.Column("sent_alerts", sa.JSON(), nullable=False),
    )


def downgrade():
    op.drop_table("notification_preferences")
