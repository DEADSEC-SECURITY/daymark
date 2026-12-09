"""Track purchases made on someone's behalf and their reimbursement payments."""

from alembic import op
import sqlalchemy as sa

revision = "c8d1e9a73b42"
down_revision = "4e32a6b1c782"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "reimbursements",
        sa.Column("profile_id", sa.String(36), sa.ForeignKey("profiles.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("person_id", sa.String(36), nullable=False),
        sa.Column("currency", sa.String(12), nullable=False),
        sa.Column("expected", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["profile_id", "person_id"], ["debt_people.profile_id", "debt_people.id"],
                                name="fk_reimbursements_person", ondelete="CASCADE"),
        sa.CheckConstraint("expected > 0", name="ck_reimbursements_expected"),
    )
    op.create_table(
        "reimbursement_transactions",
        sa.Column("profile_id", sa.String(36), primary_key=True),
        sa.Column("transaction_id", sa.String(36), primary_key=True),
        sa.Column("reimbursement_id", sa.String(36), nullable=False),
        sa.Column("role", sa.String(8), nullable=False),
        sa.ForeignKeyConstraint(["profile_id", "transaction_id"], ["transactions.profile_id", "transactions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["profile_id", "reimbursement_id"], ["reimbursements.profile_id", "reimbursements.id"], ondelete="CASCADE"),
        sa.CheckConstraint("role IN ('purchase', 'payment')", name="ck_reimbursement_transactions_role"),
    )
    op.create_index("ix_reimbursement_transactions_group", "reimbursement_transactions", ["profile_id", "reimbursement_id"])


def downgrade():
    op.drop_table("reimbursement_transactions")
    op.drop_table("reimbursements")
