"""Queue account email with the sign-in transaction."""
from alembic import op
import sqlalchemy as sa

revision = "d34f7ce89210"
down_revision = "f237ab9f7aca"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("needs_welcome_email", sa.Boolean, nullable=False, server_default=sa.false()))
    op.create_table(
        "account_emails",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("recipient", sa.String(320), nullable=False),
        sa.Column("welcome", sa.Boolean, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_account_emails_next_attempt_at", "account_emails", ["next_attempt_at"])


def downgrade():
    op.drop_index("ix_account_emails_next_attempt_at", table_name="account_emails")
    op.drop_table("account_emails")
    op.drop_column("users", "needs_welcome_email")
