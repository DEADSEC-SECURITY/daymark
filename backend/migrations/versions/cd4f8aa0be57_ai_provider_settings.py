"""Add AI provider configuration, per-profile task settings and category suggestions."""

from alembic import op
import sqlalchemy as sa

revision = "cd4f8aa0be57"
down_revision = "248ae21159b5"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "ai_providers",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("base_url", sa.String(500), nullable=False),
        sa.Column("models", sa.JSON(), nullable=False),
        sa.Column("key_ciphertext", sa.Text()),
    )
    op.create_table(
        "ai_task_settings",
        sa.Column("profile_id", sa.String(36), sa.ForeignKey("profiles.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("task", sa.String(40), primary_key=True),
        sa.Column("provider_id", sa.String(36)),
        sa.Column("model", sa.String(160)),
        sa.Column("consent", sa.String(64)),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("error", sa.String(200)),
    )
    op.create_table(
        "ai_category_assessments",
        sa.Column("transaction_id", sa.String(36), sa.ForeignKey("transactions.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("policy", sa.String(64), nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("category_id", sa.String(36)),
    )


def downgrade():
    op.drop_table("ai_category_assessments")
    op.drop_table("ai_task_settings")
    op.drop_table("ai_providers")
