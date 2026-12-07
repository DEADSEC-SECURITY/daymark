"""Store user-selected category icons."""
from alembic import op
import sqlalchemy as sa

revision = "f54cbd118f14"
down_revision = "e21c18dace90"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("categories", sa.Column("icon", sa.String(40), nullable=True))


def downgrade():
    with op.batch_alter_table("categories") as batch:
        batch.drop_column("icon")
