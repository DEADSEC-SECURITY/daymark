"""Keep a bank's standardized transaction code for categorization."""

from alembic import op
import sqlalchemy as sa


revision = "248ae21159b5"
down_revision = "b41c4a9580f2"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("transactions", sa.Column("bank_transaction_code", sa.String(length=9), nullable=True))


def downgrade():
    op.drop_column("transactions", "bank_transaction_code")
