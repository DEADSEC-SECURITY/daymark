"""Track reconnect sessions and Monarch transaction and balance history."""
from alembic import op
import sqlalchemy as sa


revision = "b1a923fd0764"
down_revision = "b98090821f2f"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("link_sessions") as batch:
        batch.add_column(sa.Column("reconnect_item_id", sa.String(36), nullable=True))
        batch.create_foreign_key("fk_link_sessions_reconnect_item", "bank_items", ["reconnect_item_id"], ["id"], ondelete="CASCADE")
    op.add_column("transactions", sa.Column("monarch_details", sa.JSON(), nullable=True))
    op.create_table(
        "balance_snapshots",
        sa.Column("profile_id", sa.String(36), primary_key=True),
        sa.Column("account_id", sa.String(36), primary_key=True),
        sa.Column("date", sa.Date(), primary_key=True),
        sa.Column("balance", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(12), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.ForeignKeyConstraint(["profile_id", "account_id"], ["accounts.profile_id", "accounts.id"], ondelete="CASCADE"),
    )


def downgrade():
    op.drop_table("balance_snapshots")
    op.drop_column("transactions", "monarch_details")
    with op.batch_alter_table("link_sessions") as batch:
        batch.drop_constraint("fk_link_sessions_reconnect_item", type_="foreignkey")
        batch.drop_column("reconnect_item_id")
