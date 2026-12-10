"""Add tax places with their estimate answers and inclusion rules, an account's country, and a category's income type."""
import sqlalchemy as sa
from alembic import op

revision = "c5e19b7d3a40"
down_revision = "a58db2c1f916"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("accounts", sa.Column("country", sa.String(2)))
    op.add_column("categories", sa.Column("tax_type", sa.String(12)))
    op.create_table(
        "tax_places",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("profile_id", sa.String(36), sa.ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("country", sa.String(2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("scope", sa.String(12), nullable=False),
        sa.Column("year_start", sa.String(5), nullable=False, server_default="01-01"),
        sa.Column("estimate_answers", sa.JSON),
        sa.UniqueConstraint("profile_id", "country"),
        sa.CheckConstraint("scope IN ('worldwide', 'source')", name="ck_tax_places_scope"),
    )
    op.create_table(
        "tax_rules",
        sa.Column("place_id", sa.String(36), sa.ForeignKey("tax_places.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("subject", sa.String(12), primary_key=True),
        sa.Column("subject_id", sa.String(36), primary_key=True),
        sa.Column("included", sa.Boolean, nullable=False),
        sa.CheckConstraint("subject IN ('account', 'category', 'transaction')", name="ck_tax_rules_subject"),
    )


def downgrade():
    op.drop_table("tax_rules")
    op.drop_table("tax_places")
    op.drop_column("categories", "tax_type")
    op.drop_column("accounts", "country")
