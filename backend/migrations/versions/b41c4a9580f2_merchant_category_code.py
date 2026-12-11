"""Keep merchant category codes when an account provider supplies them."""

from alembic import op
import sqlalchemy as sa

revision = "b41c4a9580f2"
down_revision = "1d24ce7cb9e9"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("transactions", sa.Column("merchant_category_code", sa.String(4), nullable=True))


def downgrade():
    op.drop_column("transactions", "merchant_category_code")
