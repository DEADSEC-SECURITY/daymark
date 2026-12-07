"""Add profile credentials for the read-only REST API."""
from alembic import op
import sqlalchemy as sa


revision = "d14e8b06ade2"
down_revision = "33571f6b6f46"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "api_credentials",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("profile_id", sa.String(36), sa.ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("digest", sa.String(64), unique=True, nullable=False),
        sa.Column("label", sa.String(80), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_api_credentials_profile_id", "api_credentials", ["profile_id"])


def downgrade():
    op.drop_table("api_credentials")
