"""Track product warranties with an optional purchase link, a photo and documents."""

from alembic import op
import sqlalchemy as sa

revision = "d3f7a1c9e5b2"
down_revision = "c8d1e9a73b42"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "warranties",
        sa.Column("profile_id", sa.String(36), sa.ForeignKey("profiles.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("serial_number", sa.String(80), nullable=False),
        sa.Column("retailer", sa.String(120), nullable=False),
        sa.Column("purchased_on", sa.Date(), nullable=False),
        sa.Column("price", sa.BigInteger()),
        sa.Column("currency", sa.String(3)),
        sa.Column("term_length", sa.Integer()),
        sa.Column("term_unit", sa.String(5)),
        sa.Column("expires_on", sa.Date()),
        sa.Column("transaction_id", sa.String(36),
                  sa.ForeignKey("transactions.id", name="fk_warranties_transaction", ondelete="SET NULL")),
        sa.CheckConstraint("(term_length IS NULL) = (term_unit IS NULL)", name="ck_warranties_term"),
        sa.CheckConstraint("term_unit IN ('day', 'month', 'year')", name="ck_warranties_term_unit"),
        sa.CheckConstraint("(price IS NULL) = (currency IS NULL)", name="ck_warranties_price"),
    )
    op.create_index("ix_warranties_transaction_id", "warranties", ["transaction_id"])
    op.create_table(
        "warranty_files",
        sa.Column("profile_id", sa.String(36), primary_key=True),
        sa.Column("warranty_id", sa.String(36), primary_key=True),
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("object_key", sa.String(64), sa.ForeignKey("receipt_objects.key"), nullable=False, unique=True),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("content_type", sa.String(24), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.ForeignKeyConstraint(["profile_id", "warranty_id"], ["warranties.profile_id", "warranties.id"], ondelete="CASCADE"),
        sa.CheckConstraint("kind IN ('photo', 'document')", name="ck_warranty_files_kind"),
    )


def downgrade():
    op.drop_table("warranty_files")
    op.drop_index("ix_warranties_transaction_id", table_name="warranties")
    op.drop_table("warranties")
