"""Track private receipt objects while preserving existing inline images."""
from alembic import op
import sqlalchemy as sa


revision = "33571f6b6f46"
down_revision = "2cd6509a71eb"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "receipt_objects",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_receipt_objects_created_at", "receipt_objects", ["created_at"])
    with op.batch_alter_table("transaction_photos") as batch:
        batch.add_column(sa.Column("object_key", sa.String(64)))
        batch.alter_column("image", existing_type=sa.LargeBinary(), nullable=True)
        batch.create_foreign_key("fk_transaction_photos_object", "receipt_objects", ["object_key"], ["key"])
        batch.create_unique_constraint("uq_transaction_photos_object", ["object_key"])
        batch.create_check_constraint("ck_transaction_photos_one_source", "(image IS NULL) <> (object_key IS NULL)")


def downgrade():
    if op.get_bind().execute(sa.text("SELECT key FROM receipt_objects LIMIT 1")).first():
        raise RuntimeError("Drain or recover RustFS receipt objects before downgrading the schema")
    with op.batch_alter_table("transaction_photos") as batch:
        batch.drop_constraint("ck_transaction_photos_one_source", type_="check")
        batch.drop_constraint("uq_transaction_photos_object", type_="unique")
        batch.drop_constraint("fk_transaction_photos_object", type_="foreignkey")
        batch.drop_column("object_key")
        batch.alter_column("image", existing_type=sa.LargeBinary(), nullable=False)
    op.drop_index("ix_receipt_objects_created_at", table_name="receipt_objects")
    op.drop_table("receipt_objects")
