"""Store payoff assumptions with liability accounts and personal debts."""

from alembic import op
import sqlalchemy as sa

revision = "c46e21a9f703"
down_revision = "a9716fc33125"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("accounts", sa.Column("payoff_apr_bps", sa.Integer()))
    for table in ("accounts", "personal_debts"):
        op.add_column(table, sa.Column("payoff_minimum", sa.BigInteger()))
        op.add_column(table, sa.Column("payoff_planned", sa.BigInteger()))
        op.add_column(table, sa.Column("payoff_excluded", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    for table in ("personal_debts", "accounts"):
        with op.batch_alter_table(table) as batch:
            batch.drop_column("payoff_excluded")
            batch.drop_column("payoff_planned")
            batch.drop_column("payoff_minimum")
            if table == "accounts":
                batch.drop_column("payoff_apr_bps")
