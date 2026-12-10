"""Grant read access to individual accounts."""
import sqlalchemy as sa
from alembic import op

revision = "6ec318d83ce2"
down_revision = "55a71eb4cd21"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "account_shares",
        sa.Column("profile_id", sa.String(36), primary_key=True),
        sa.Column("account_id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.ForeignKeyConstraint(["profile_id", "account_id"], ["accounts.profile_id", "accounts.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_account_shares_user_id", "account_shares", ["user_id"])


def downgrade():
    op.drop_table("account_shares")
