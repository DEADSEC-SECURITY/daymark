"""Track refund expectations and matched ledger credits by profile."""

from alembic import op
import sqlalchemy as sa

revision = "688a9a7b12e0"
down_revision = "128e5e514db3"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "refund_expectations",
        sa.Column("profile_id", sa.String(36), primary_key=True),
        sa.Column("expense_id", sa.String(36), primary_key=True),
        sa.Column("expected", sa.BigInteger(), nullable=False),
        sa.Column("merchant_hint", sa.String(120), nullable=False, server_default=""),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.ForeignKeyConstraint(["profile_id", "expense_id"], ["transactions.profile_id", "transactions.id"], ondelete="CASCADE"),
        sa.CheckConstraint("expected > 0", name="ck_refund_expectations_positive"),
    )
    op.create_table(
        "refund_matches",
        sa.Column("profile_id", sa.String(36), primary_key=True),
        sa.Column("expense_id", sa.String(36), primary_key=True),
        sa.Column("credit_id", sa.String(36), primary_key=True),
        sa.Column("state", sa.String(12), nullable=False),
        sa.ForeignKeyConstraint(["profile_id", "expense_id"], ["refund_expectations.profile_id", "refund_expectations.expense_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["profile_id", "credit_id"], ["transactions.profile_id", "transactions.id"], ondelete="CASCADE"),
        sa.CheckConstraint("state IN ('automatic', 'confirmed', 'dismissed')", name="ck_refund_matches_state"),
    )
    op.create_index("uq_refund_matches_linked_credit", "refund_matches", ["profile_id", "credit_id"], unique=True,
                    postgresql_where=sa.text("state <> 'dismissed'"), sqlite_where=sa.text("state <> 'dismissed'"))


def downgrade():
    op.drop_table("refund_matches")
    op.drop_table("refund_expectations")
