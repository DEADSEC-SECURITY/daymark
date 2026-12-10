"""Keep bank-reported payoff terms separate from user overrides."""
import sqlalchemy as sa
from alembic import op

revision = "55a71eb4cd21"
down_revision = "1ac5dfae46d3"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("accounts", sa.Column("provider_apr_bps", sa.Integer(), nullable=True))
    op.add_column("accounts", sa.Column("provider_minimum", sa.BigInteger(), nullable=True))


def downgrade():
    op.drop_column("accounts", "provider_minimum")
    op.drop_column("accounts", "provider_apr_bps")
