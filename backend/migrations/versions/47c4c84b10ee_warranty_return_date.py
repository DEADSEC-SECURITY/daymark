"""Track the last day a purchase can be returned."""
import sqlalchemy as sa
from alembic import op

revision = "47c4c84b10ee"
down_revision = "62d8431cae51"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("warranties", sa.Column("return_by", sa.Date(), nullable=True))


def downgrade():
    op.drop_column("warranties", "return_by")
