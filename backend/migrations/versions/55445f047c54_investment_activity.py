"""Store IBKR statement positions and trade executions separately from the cash ledger."""

from alembic import op
import sqlalchemy as sa

revision = "55445f047c54"
down_revision = "ff1b48190727"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "investment_snapshots",
        sa.Column("profile_id", sa.String(36), primary_key=True),
        sa.Column("account_id", sa.String(36), primary_key=True),
        sa.Column("holdings_date", sa.Date()),
        sa.Column("holdings", sa.JSON()),
        sa.Column("trades_through", sa.Date()),
        sa.Column("report_issue", sa.String(32)),
        sa.ForeignKeyConstraint(["profile_id", "account_id"], ["accounts.profile_id", "accounts.id"], ondelete="CASCADE"),
    )
    op.create_table(
        "investment_trades",
        sa.Column("profile_id", sa.String(36), primary_key=True),
        sa.Column("account_id", sa.String(36), primary_key=True),
        sa.Column("provider_id", sa.String(128), primary_key=True),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["profile_id", "account_id"], ["accounts.profile_id", "accounts.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_investment_trades_account_date", "investment_trades", ["profile_id", "account_id", "date", "provider_id"])


def downgrade():
    op.drop_table("investment_trades")
    op.drop_table("investment_snapshots")
