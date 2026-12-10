"""Add physical asset records and daily valuations."""

from alembic import op
import sqlalchemy as sa

revision = "a58db2c1f916"
down_revision = "9c3c2c0ff07b"
branch_labels = None
depends_on = None


def upgrade():
    for name in ("physical_asset_records", "physical_asset_valuations"):
        columns = [
            sa.Column("profile_id", sa.String(36), primary_key=True),
            sa.Column("account_id", sa.String(36), primary_key=True),
            sa.Column("holding_id", sa.String(36), primary_key=True),
        ]
        if name == "physical_asset_valuations":
            columns.append(sa.Column("date", sa.Date(), primary_key=True))
        op.create_table(
            name, *columns, sa.Column("data", sa.JSON(), nullable=False),
            sa.ForeignKeyConstraint(["profile_id", "account_id"], ["accounts.profile_id", "accounts.id"],
                                    ondelete="CASCADE"),
        )
    op.create_table(
        "physical_asset_files",
        sa.Column("profile_id", sa.String(36), primary_key=True),
        sa.Column("account_id", sa.String(36), primary_key=True),
        sa.Column("holding_id", sa.String(36), primary_key=True),
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("content_type", sa.String(24), nullable=False),
        sa.Column("object_key", sa.String(64), sa.ForeignKey("receipt_objects.key"), nullable=False, unique=True),
        sa.ForeignKeyConstraint(["profile_id", "account_id", "holding_id"],
                                ["physical_asset_records.profile_id", "physical_asset_records.account_id",
                                 "physical_asset_records.holding_id"], ondelete="CASCADE"),
    )


def downgrade():
    op.drop_table("physical_asset_files")
    op.drop_table("physical_asset_valuations")
    op.drop_table("physical_asset_records")
