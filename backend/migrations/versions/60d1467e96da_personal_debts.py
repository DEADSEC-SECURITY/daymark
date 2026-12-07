"""Track personal debts and their repayment history."""

from alembic import op
import sqlalchemy as sa

revision = "60d1467e96da"
down_revision = "9066563034d4"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "personal_debts",
        sa.Column("profile_id", sa.String(36), sa.ForeignKey("profiles.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("counterparty", sa.String(100), nullable=False),
        sa.Column("direction", sa.String(8), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("principal", sa.BigInteger(), nullable=False),
        sa.Column("opened_on", sa.Date(), nullable=False),
        sa.Column("due_on", sa.Date(), nullable=True),
        sa.Column("note", sa.Text(), nullable=False),
        sa.CheckConstraint("direction IN ('lent', 'borrowed')", name="ck_personal_debts_direction"),
        sa.CheckConstraint("principal > 0", name="ck_personal_debts_principal"),
    )
    op.create_table(
        "debt_repayments",
        sa.Column("profile_id", sa.String(36), primary_key=True),
        sa.Column("debt_id", sa.String(36), primary_key=True),
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("paid_on", sa.Date(), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["profile_id", "debt_id"], ["personal_debts.profile_id", "personal_debts.id"], ondelete="CASCADE"),
        sa.CheckConstraint("amount > 0", name="ck_debt_repayments_amount"),
    )


def downgrade():
    op.drop_table("debt_repayments")
    op.drop_table("personal_debts")
