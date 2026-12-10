"""Allow owners to share an individual reimbursement with its recipient."""
import sqlalchemy as sa
from alembic import op

revision = "1ac5dfae46d3"
down_revision = "8a021b7d7f45"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "reimbursement_shares",
        sa.Column("profile_id", sa.String(36), primary_key=True),
        sa.Column("reimbursement_id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.ForeignKeyConstraint(["profile_id", "reimbursement_id"], ["reimbursements.profile_id", "reimbursements.id"],
                                ondelete="CASCADE"),
    )
    op.create_index("ix_reimbursement_shares_user_id", "reimbursement_shares", ["user_id"])


def downgrade():
    op.drop_table("reimbursement_shares")
