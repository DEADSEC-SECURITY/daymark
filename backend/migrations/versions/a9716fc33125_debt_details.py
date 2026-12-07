"""Add people, sharing, contracts, and interest to personal debts."""

from uuid import uuid4

from alembic import op
import sqlalchemy as sa

revision = "a9716fc33125"
down_revision = "60d1467e96da"
branch_labels = None
depends_on = None


def upgrade():
    people = op.create_table(
        "debt_people",
        sa.Column("profile_id", sa.String(36), sa.ForeignKey("profiles.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("normalized", sa.String(200), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.UniqueConstraint("profile_id", "normalized"), sa.UniqueConstraint("profile_id", "user_id"),
    )
    with op.batch_alter_table("personal_debts") as batch:
        batch.add_column(sa.Column("person_id", sa.String(36)))
        batch.add_column(sa.Column("interest_bps", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("grace_through", sa.Date()))
        batch.create_foreign_key("fk_personal_debts_person", "debt_people", ["profile_id", "person_id"], ["profile_id", "id"])
    debts = sa.table("personal_debts", sa.column("id"), sa.column("profile_id"), sa.column("counterparty"),
                     sa.column("person_id"))
    connection = op.get_bind()
    contacts = {}
    for debt in connection.execute(sa.select(debts).order_by(debts.c.profile_id, debts.c.id)).all():
        normalized = " ".join(debt.counterparty.casefold().split())
        lookup = (debt.profile_id, normalized)
        if not normalized or len(normalized) > 200:
            continue
        if lookup not in contacts:
            contacts[lookup] = str(uuid4())
            connection.execute(people.insert().values(
                profile_id=debt.profile_id, id=contacts[lookup], name=debt.counterparty, normalized=normalized,
            ))
        connection.execute(debts.update().where(
            debts.c.profile_id == debt.profile_id, debts.c.id == debt.id,
        ).values(person_id=contacts[lookup]))
    op.create_table(
        "debt_shares",
        sa.Column("profile_id", sa.String(36), primary_key=True),
        sa.Column("debt_id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("seen_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(["profile_id", "debt_id"], ["personal_debts.profile_id", "personal_debts.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_debt_shares_user_id", "debt_shares", ["user_id"])
    op.create_table(
        "debt_documents",
        sa.Column("profile_id", sa.String(36), primary_key=True),
        sa.Column("debt_id", sa.String(36), primary_key=True),
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("object_key", sa.String(64), sa.ForeignKey("receipt_objects.key"), nullable=False, unique=True),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("content_type", sa.String(24), nullable=False),
        sa.ForeignKeyConstraint(["profile_id", "debt_id"], ["personal_debts.profile_id", "personal_debts.id"], ondelete="CASCADE"),
    )


def downgrade():
    op.drop_table("debt_documents")
    op.drop_table("debt_shares")
    with op.batch_alter_table("personal_debts") as batch:
        batch.drop_constraint("fk_personal_debts_person", type_="foreignkey")
        batch.drop_column("grace_through")
        batch.drop_column("interest_bps")
        batch.drop_column("person_id")
    op.drop_table("debt_people")
