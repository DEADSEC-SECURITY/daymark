"""Add recurring schedules, review metadata, planning settings, goals, and saved reports."""

from alembic import op
import sqlalchemy as sa


revision = "2cd6509a71eb"
down_revision = "198fc3a96a13"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("categorization_rules", sa.Column("filters", sa.JSON()))
    op.add_column("transactions", sa.Column("merchant_override", sa.String(120)))
    op.add_column("transactions", sa.Column("review_status", sa.String(16)))
    op.add_column("transactions", sa.Column("tags", sa.JSON()))
    op.create_table(
        "transaction_splits",
        sa.Column("profile_id", sa.String(36), primary_key=True),
        sa.Column("transaction_id", sa.String(36), primary_key=True),
        sa.Column("position", sa.Integer(), primary_key=True),
        sa.Column("category_id", sa.String(36), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(["profile_id", "transaction_id"], ["transactions.profile_id", "transactions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["profile_id", "category_id"], ["categories.profile_id", "categories.id"]),
    )
    op.create_table(
        "recurring_series",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("profile_id", sa.String(36), sa.ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("detection_key", sa.String(64)),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("currency", sa.String(12), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("cadence", sa.String(16), nullable=False),
        sa.Column("anchor", sa.Date(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.UniqueConstraint("profile_id", "detection_key"),
    )
    op.create_index("ix_recurring_series_profile_id", "recurring_series", ["profile_id"])
    op.create_table(
        "planning_settings",
        sa.Column("profile_id", sa.String(36), sa.ForeignKey("profiles.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("currency", sa.String(12), primary_key=True),
        sa.Column("category_id", sa.String(36), primary_key=True),
        sa.Column("configuration", sa.JSON(), nullable=False),
    )
    op.create_table(
        "savings_goals",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("profile_id", sa.String(36), sa.ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("currency", sa.String(12), nullable=False),
        sa.Column("target", sa.BigInteger(), nullable=False),
        sa.Column("deadline", sa.Date()),
        sa.Column("allocations", sa.JSON(), nullable=False),
    )
    op.create_index("ix_savings_goals_profile_id", "savings_goals", ["profile_id"])
    op.create_table(
        "saved_reports",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("profile_id", sa.String(36), sa.ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("configuration", sa.JSON(), nullable=False),
    )
    op.create_index("ix_saved_reports_profile_id", "saved_reports", ["profile_id"])


def downgrade():
    for table in ("saved_reports", "savings_goals", "planning_settings", "recurring_series", "transaction_splits"):
        op.drop_table(table)
    for column in ("tags", "review_status", "merchant_override"):
        op.drop_column("transactions", column)
    op.drop_column("categorization_rules", "filters")
