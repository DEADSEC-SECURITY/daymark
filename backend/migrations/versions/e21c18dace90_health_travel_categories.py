"""Add health and travel reward categories to existing profiles."""
import re
import unicodedata
from uuid import uuid4

from alembic import op
import sqlalchemy as sa


revision = "e21c18dace90"
down_revision = "b7a962ae6ec0"
branch_labels = None
depends_on = None

# Keep this catalog and these Plaid codes fixed for installations upgrading across releases.
GROUPS = (
    ("Health & Wellness", ("Health", "Healthcare", "Health Care", "Medical"), "MEDICAL", ("MEDICAL_VETERINARY_SERVICES",), (
        ("Medical Visits", ("Doctor Visits", "Doctors", "Office Visits"),
         ("MEDICAL_PRIMARY_CARE", "MEDICAL_DENTAL_CARE", "MEDICAL_EYE_CARE")),
        ("Pharmacy", ("Pharmacies", "Drugstores", "Pharmacy & Drugstores"), ("MEDICAL_PHARMACIES_AND_SUPPLEMENTS",)),
        ("Other Medical", ("Medical", "Other Healthcare"), ()),
    )),
    ("Travel", ("Travel & Vacation",), "TRAVEL", (), (
        ("Flights", ("Airfare", "Airlines"), ("TRAVEL_FLIGHTS",)),
        ("Hotels", ("Lodging",), ("TRAVEL_LODGING",)),
        ("Car Rentals", ("Rental Cars",), ("TRAVEL_RENTAL_CARS",)),
        ("Other Travel", ("Travel", "Travel & Vacation"), ()),
    )),
)

profiles = sa.table("profiles", sa.column("id"))
categories = sa.table("categories", *(sa.column(name) for name in (
    "id", "profile_id", "parent_id", "name", "automatic_key", "kind", "group", "tone", "position", "archived_at")))
transactions = sa.table("transactions", *(sa.column(name) for name in (
    "id", "profile_id", "provider_id", "category_id", "category_source", "category_reason", "plaid_primary", "plaid_detail")))
splits = sa.table("transaction_splits", sa.column("profile_id"), sa.column("transaction_id"))


def normalize(name):
    decomposed = unicodedata.normalize("NFKD", name).casefold()
    letters = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(re.findall(r"[^\W_]+", letters))


def existing(rows, name, aliases, *, group, parent_id):
    key = normalize(name)
    names = {key, *(normalize(alias) for alias in aliases)}
    candidates = [row for row in rows if row["group"] == group and
                  (row["automatic_key"] == name or normalize(row["name"]) in names)]
    return min(candidates, default=None, key=lambda row: (
        row["archived_at"] is not None, row["automatic_key"] != name, row["parent_id"] != parent_id,
        normalize(row["name"]) != key, row["position"], row["id"],
    ))


def insert_category(connection, rows, profile_id, name, parent_id, *, group):
    next_position = max((row["position"] for row in rows if row["parent_id"] == parent_id), default=-1) + 1
    row = dict(id=str(uuid4()), profile_id=profile_id, parent_id=parent_id, name=name,
               automatic_key=None if group else name, kind="expense", group=group,
               tone="stone", position=next_position, archived_at=None)
    connection.execute(sa.insert(categories).values(**row))
    rows.append(row)
    return row


def ensure_categories(connection, profile_id, rows):
    for group_name, aliases, _, _, children in GROUPS:
        group = existing(rows, group_name, aliases, group=True, parent_id=None)
        if group is None:
            group = insert_category(connection, rows, profile_id, group_name, None, group=True)
        if group["archived_at"] is not None:
            continue
        for name, aliases, _ in children:
            leaf = existing(rows, name, aliases, group=False, parent_id=group["id"])
            if leaf is None:
                insert_category(connection, rows, profile_id, name, group["id"], group=False)
            elif leaf["archived_at"] is None and leaf["automatic_key"] is None:
                connection.execute(sa.update(categories).where(categories.c.id == leaf["id"]).values(automatic_key=name))
                leaf["automatic_key"] = name


def reclassify_provider_rows(connection, profile_id, rows):
    active = {}
    for row in rows:
        key = row["automatic_key"]
        if key and not row["group"] and row["archived_at"] is None:
            active[key] = row["id"] if key not in active else None
    previous = transactions.c.category_id.is_(None)
    if miscellaneous := active.get("Miscellaneous"):
        previous |= transactions.c.category_id == miscellaneous
    unsplit = ~sa.select(splits.c.transaction_id).where(splits.c.profile_id == transactions.c.profile_id,
                                                        splits.c.transaction_id == transactions.c.id).exists()
    for _, _, primary, ignored, children in GROUPS:
        assigned_details = [code for _, _, codes in children for code in codes] + list(ignored)
        for name, _, codes in children:
            if destination := active.get(name):
                match = (transactions.c.plaid_detail.in_(codes) if codes else
                         (transactions.c.plaid_primary == primary) & (transactions.c.plaid_detail.is_(None) |
                                                                      transactions.c.plaid_detail.not_in(assigned_details)))
                connection.execute(sa.update(transactions).where(
                    transactions.c.profile_id == profile_id, transactions.c.category_source.in_(("provider", "unassigned")),
                    transactions.c.provider_id.not_like("monarch:%"), previous, unsplit, match,
                ).values(category_id=destination, category_source="provider", category_reason=None))


def upgrade():
    connection = op.get_bind()
    for profile_id in connection.scalars(sa.select(profiles.c.id)).all():
        rows = [dict(row) for row in connection.execute(sa.select(categories).where(
            categories.c.profile_id == profile_id, categories.c.kind == "expense")).mappings()]
        ensure_categories(connection, profile_id, rows)
        reclassify_provider_rows(connection, profile_id, rows)


def downgrade():
    # Keep category IDs and user references when rolling back the application.
    pass
