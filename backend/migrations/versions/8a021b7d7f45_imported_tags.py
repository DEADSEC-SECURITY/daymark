"""Make tags on earlier Monarch imports available in the ledger."""
import sqlalchemy as sa
from alembic import op

revision = "8a021b7d7f45"
down_revision = "21d2cf3bb890"
branch_labels = None
depends_on = None


def upgrade():
    rows = sa.table("transactions", sa.column("id", sa.String), sa.column("tags", sa.JSON),
                    sa.column("monarch_details", sa.JSON))
    connection = op.get_bind()
    json_type = sa.func.json_typeof if connection.dialect.name == "postgresql" else sa.func.json_type
    matches = sa.or_(rows.c.tags.is_(None), json_type(rows.c.tags) == "null")
    cursor = None
    while True:
        query = sa.select(rows.c.id, rows.c.monarch_details).where(matches, rows.c.monarch_details.is_not(None))
        if cursor is not None:
            query = query.where(rows.c.id > cursor)
        batch = connection.execute(query.order_by(rows.c.id).limit(500)).all()
        if not batch:
            break
        updates = []
        for key, details in batch:
            raw = details.get("tags") if isinstance(details, dict) else None
            if not isinstance(raw, str) or not raw.strip():
                continue
            labels = {}
            for part in raw.split(","):
                part = part.strip()
                if 1 <= len(part) <= 32:
                    labels.setdefault(part.casefold(), part)
            if labels:
                updates.append({"row_id": key, "new_tags": list(labels.values())[:12]})
        if updates:
            connection.execute(rows.update().where(rows.c.id == sa.bindparam("row_id"))
                               .values(tags=sa.bindparam("new_tags")), updates)
        cursor = batch[-1].id


def downgrade():
    # Ledger tags may have been edited separately after this one-way data migration.
    pass
