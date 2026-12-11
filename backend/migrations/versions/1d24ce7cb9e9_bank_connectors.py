"""Keep bank connection consent and credentials scoped to their owner."""
from alembic import op
import sqlalchemy as sa

revision = "1d24ce7cb9e9"
down_revision = "c5e19b7d3a40"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("link_sessions", sa.Column("provider", sa.String(12), server_default="plaid", nullable=False))
    op.add_column("bank_items", sa.Column("country", sa.String(2), nullable=True))
    op.add_column("bank_items", sa.Column("consent_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table("enable_banking_settings",
                    sa.Column("profile_id", sa.String(36), sa.ForeignKey("profiles.id", ondelete="CASCADE"), primary_key=True),
                    sa.Column("application_id", sa.String(36), nullable=False),
                    sa.Column("key_ciphertext", sa.Text(), nullable=False))


def downgrade():
    op.drop_table("enable_banking_settings")
    op.drop_column("bank_items", "consent_expires_at")
    op.drop_column("bank_items", "country")
    op.drop_column("link_sessions", "provider")
