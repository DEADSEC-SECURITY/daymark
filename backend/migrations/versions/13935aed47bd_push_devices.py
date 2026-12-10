"""Store encrypted browser push destinations and delivery state."""
import sqlalchemy as sa
from alembic import op

revision = "13935aed47bd"
down_revision = "a9f84cd65d71"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "push_devices",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("profile_id", sa.String(36), sa.ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("ciphertext", sa.Text(), nullable=False),
        sa.Column("last_digest_on", sa.Date(), nullable=True),
        sa.Column("sent_alerts", sa.JSON(), nullable=False),
    )
    op.create_index("ix_push_devices_profile_id", "push_devices", ["profile_id"])


def downgrade():
    op.drop_table("push_devices")
