"""Record issuer account subtypes and owner-entered card rewards."""
from alembic import op
import sqlalchemy as sa


revision = "b7a962ae6ec0"
down_revision = "d14e8b06ade2"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("accounts", sa.Column("provider_subtype", sa.String(48)))
    op.create_table(
        "card_rewards",
        sa.Column("profile_id", sa.String(36), primary_key=True),
        sa.Column("account_id", sa.String(36), primary_key=True),
        sa.Column("unit", sa.String(12), nullable=False),
        sa.Column("base_rate", sa.Integer(), nullable=False),
        sa.Column("point_value", sa.Integer()),
        sa.Column("balance", sa.BigInteger()),
        sa.Column("balance_updated_at", sa.DateTime(timezone=True)),
        sa.Column("category_rates", sa.JSON(), nullable=False),
        sa.Column("terms", sa.String(400), nullable=False),
        sa.Column("recommend", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["profile_id", "account_id"], ["accounts.profile_id", "accounts.id"], ondelete="CASCADE"),
    )


def downgrade():
    op.drop_table("card_rewards")
    op.drop_column("accounts", "provider_subtype")
