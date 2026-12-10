"""Add vehicle metadata and daily integration usage counters."""
import sqlalchemy as sa
from alembic import op

revision = "f237ab9f7aca"
down_revision = "a4c8e2f61b37"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "vehicles",
        sa.Column("profile_id", sa.String(36), primary_key=True),
        sa.Column("account_id", sa.String(36), primary_key=True),
        sa.Column("country", sa.String(2), nullable=False),
        sa.Column("year", sa.Integer, nullable=False),
        sa.Column("make", sa.String(60), nullable=False),
        sa.Column("model", sa.String(80), nullable=False),
        sa.Column("trim", sa.String(80), nullable=False),
        sa.Column("odometer", sa.Integer),
        sa.Column("odometer_unit", sa.String(2), nullable=False),
        sa.Column("condition", sa.String(12), nullable=False),
        sa.Column("fuel", sa.String(12)),
        sa.Column("loan_id", sa.String(36), sa.ForeignKey("accounts.id", ondelete="SET NULL")),
        sa.Column("sold_on", sa.Date),
        sa.ForeignKeyConstraint(["profile_id", "account_id"], ["accounts.profile_id", "accounts.id"], ondelete="CASCADE"),
    )
    op.create_table(
        "integration_usage",
        sa.Column("source", sa.String(12), primary_key=True),
        sa.Column("credential_id", sa.String(36), primary_key=True),
        sa.Column("day", sa.Date, primary_key=True),
        sa.Column("calls", sa.BigInteger, nullable=False),
        sa.Column("last_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_integration_usage_day", "integration_usage", ["day"])


def downgrade():
    op.drop_index("ix_integration_usage_day", table_name="integration_usage")
    op.drop_table("integration_usage")
    op.execute("UPDATE accounts SET kind = 'other' WHERE kind = 'car'")
    op.drop_table("vehicles")
