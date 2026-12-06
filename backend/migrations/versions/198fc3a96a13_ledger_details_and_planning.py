"""Add account nicknames, transaction details, Plaid categories, and budgets."""
from alembic import op
import sqlalchemy as sa


revision = "198fc3a96a13"
down_revision = "b1a923fd0764"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("accounts", sa.Column("nickname", sa.String(120)))
    op.add_column("bank_items", sa.Column("categories_backfilled", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("categories", sa.Column("automatic_key", sa.String(48)))
    op.execute("""
        UPDATE categories SET automatic_key = name
        WHERE NOT "group" AND archived_at IS NULL AND name IN (
            'Paychecks', 'Interest', 'Dividends & Capital Gains', 'Other Income',
            'Groceries', 'Restaurants & Bars', 'Coffee Shops', 'Gas & Electric',
            'Internet & Cable', 'Phone', 'Public Transit', 'Gas', 'Auto Maintenance',
            'Rent', 'Mortgage', 'Home Improvement', 'General Shopping', 'Clothing',
            'Electronics', 'Miscellaneous', 'Transfer', 'Credit Card Payment', 'Balance Adjustments'
        )
    """)
    with op.batch_alter_table("transactions") as batch:
        batch.add_column(sa.Column("plaid_primary", sa.String(80)))
        batch.add_column(sa.Column("plaid_detail", sa.String(120)))
        batch.add_column(sa.Column("note", sa.Text()))
        batch.create_unique_constraint("uq_transactions_profile_id_id", ["profile_id", "id"])
    op.create_table(
        "transaction_photos",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("profile_id", sa.String(36), nullable=False),
        sa.Column("transaction_id", sa.String(36), nullable=False),
        sa.Column("image", sa.LargeBinary(), nullable=False),
        sa.ForeignKeyConstraint(["profile_id", "transaction_id"], ["transactions.profile_id", "transactions.id"],
                                name="fk_transaction_photos_transaction", ondelete="CASCADE"),
    )
    op.create_index("ix_transaction_photos_transaction", "transaction_photos", ["profile_id", "transaction_id"])
    op.create_table(
        "budget_limits",
        sa.Column("profile_id", sa.String(36), primary_key=True),
        sa.Column("category_id", sa.String(36), primary_key=True),
        sa.Column("month", sa.Date(), primary_key=True),
        sa.Column("currency", sa.String(12), primary_key=True),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(["profile_id", "category_id"], ["categories.profile_id", "categories.id"],
                                name="fk_budget_limits_category", ondelete="CASCADE"),
    )


def downgrade():
    op.drop_table("budget_limits")
    op.drop_table("transaction_photos")
    with op.batch_alter_table("transactions") as batch:
        batch.drop_constraint("uq_transactions_profile_id_id", type_="unique")
        batch.drop_column("note")
        batch.drop_column("plaid_detail")
        batch.drop_column("plaid_primary")
    op.drop_column("categories", "automatic_key")
    op.drop_column("bank_items", "categories_backfilled")
    op.drop_column("accounts", "nickname")
