"""Store short-lived administrator access and encrypted instance credentials."""

from alembic import op
import sqlalchemy as sa

revision = "84559bd96f81"
down_revision = "688a9a7b12e0"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("browser_sessions", sa.Column("admin_until", sa.DateTime(timezone=True)))
    op.create_table(
        "instance_secrets",
        sa.Column("name", sa.String(64), primary_key=True),
        sa.Column("ciphertext", sa.Text(), nullable=False),
    )


def downgrade():
    op.drop_table("instance_secrets")
    op.drop_column("browser_sessions", "admin_until")
