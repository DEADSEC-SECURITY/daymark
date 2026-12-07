"""Store monthly savings contribution plans and recorded amounts."""
from alembic import op
import sqlalchemy as sa

revision = "9066563034d4"
down_revision = "f54cbd118f14"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "savings_contributions",
        sa.Column("goal_id", sa.String(36), sa.ForeignKey("savings_goals.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("month", sa.Date(), primary_key=True),
        sa.Column("currency", sa.String(12), primary_key=True),
        sa.Column("planned", sa.BigInteger(), nullable=True),
        sa.Column("contributed", sa.BigInteger(), nullable=False),
        sa.Column("repeats", sa.Boolean(), nullable=False),
    )


def downgrade():
    op.drop_table("savings_contributions")
