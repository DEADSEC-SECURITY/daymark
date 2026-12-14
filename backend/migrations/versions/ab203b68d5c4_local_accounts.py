"""Invite-only local accounts, independent of OIDC identities."""
from alembic import op
import sqlalchemy as sa

revision = "ab203b68d5c4"
down_revision = "cd4f8aa0be57"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "local_accounts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("email", sa.String(254), nullable=False, unique=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("admin", sa.Boolean, nullable=False),
        sa.Column("must_change", sa.Boolean, nullable=False),
        sa.Column("email_verified", sa.Boolean, nullable=False),
        sa.Column("password_hash", sa.String(255)),
        sa.Column("link_digest", sa.String(64), unique=True),
        sa.Column("link_expires_at", sa.DateTime(timezone=True)),
    )


def downgrade():
    op.drop_table("local_accounts")
