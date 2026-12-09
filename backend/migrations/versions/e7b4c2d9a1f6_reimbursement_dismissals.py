"""Remember incoming payments dismissed as a reimbursement's repayment."""

from alembic import op
import sqlalchemy as sa

revision = "e7b4c2d9a1f6"
down_revision = "d3f7a1c9e5b2"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "reimbursement_dismissals",
        sa.Column("profile_id", sa.String(36), primary_key=True),
        sa.Column("reimbursement_id", sa.String(36), primary_key=True),
        sa.Column("transaction_id", sa.String(36), primary_key=True),
        sa.ForeignKeyConstraint(["profile_id", "reimbursement_id"], ["reimbursements.profile_id", "reimbursements.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["profile_id", "transaction_id"], ["transactions.profile_id", "transactions.id"], ondelete="CASCADE"),
    )


def downgrade():
    op.drop_table("reimbursement_dismissals")
