"""Record a warranty's model number and where a claim on it stands."""

from alembic import op
import sqlalchemy as sa

revision = "a4c8e2f61b37"
down_revision = "e7b4c2d9a1f6"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("warranties", sa.Column("model_number", sa.String(80), nullable=False, server_default=""))
    op.add_column("warranties", sa.Column("claim_status", sa.String(24), nullable=False, server_default="none"))
    op.add_column("warranties", sa.Column("claim_updated_at", sa.DateTime(timezone=True)))
    with op.batch_alter_table("warranties") as batch:
        batch.create_check_constraint(
            "ck_warranties_claim_status",
            "claim_status IN ('none', 'filed', 'awaiting_return', 'awaiting_refund', 'awaiting_replacement', "
            "'rejected', 'refunded', 'replaced')")


def downgrade():
    with op.batch_alter_table("warranties") as batch:
        batch.drop_constraint("ck_warranties_claim_status", type_="check")
    op.drop_column("warranties", "claim_updated_at")
    op.drop_column("warranties", "claim_status")
    op.drop_column("warranties", "model_number")
