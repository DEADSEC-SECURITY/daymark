"""Match corrected Enable Banking bookings across complete, overlapping fetches."""

from collections import defaultdict
from datetime import date
import re

from sqlalchemy import select
from sqlalchemy.orm import lazyload, load_only

from .db import Transaction
from .ledger import money_minor


CARD_PREFIX = re.compile(r"^compra\s+(\d{4})\s+", re.I)


def purchase_name(value):
    # Portuguese card statements can acquire a card prefix and a different
    # location or order suffix at settlement. Ignore the card and WWW prefixes.
    value = CARD_PREFIX.sub("", value.casefold())
    return re.sub(r"^www[.\s]+", "", value)


def same_purchase(old, entry):
    if old.merchant == entry["name"][:250] and old.description == entry["original_description"]:
        return old.merchant != "Bank transaction"
    if old.merchant != old.description or entry["name"] != entry["original_description"]:
        return False
    before, after = CARD_PREFIX.match(old.merchant), CARD_PREFIX.match(entry["name"])
    if not after or (before and before[1] != after[1]):
        return False
    first, second = purchase_name(old.merchant), purchase_name(entry["name"])
    if before:
        # Two card descriptors should agree beyond the first word, up to
        # the location suffix that can be truncated when the bank appends CONT.
        return len(first) >= 10 and first[:10] == second[:10]
    if not old.merchant.casefold().startswith(("www ", "www.")):
        return False
    # Require a specific merchant stem, never just the shared COMPRA/card prefix.
    stem = re.match(r"[^\W\d_]{5,}\b", first)
    return bool(stem and re.match(re.escape(stem[0]) + r"\b", second)
                and stem[0] not in {"compra", "payment", "pagamento", "transfer", "transferencia"})


def reconcile_bookings(db, item, accounts, entries, since):
    """Rekey only unambiguous replacements. Leave missing and ambiguous rows intact."""
    incoming = {entry["transaction_id"] for entry in entries}
    known = set()
    missing = defaultdict(list)
    existing = select(Transaction).where(Transaction.item_id == item.id).options(
        lazyload(Transaction.splits),
        load_only(Transaction.provider_id, Transaction.account_id, Transaction.currency, Transaction.amount,
                  Transaction.date, Transaction.pending, Transaction.transfer, Transaction.merchant, Transaction.description),
    )
    for row in db.scalars(existing):
        if row.provider_id in incoming:
            known.add(row.provider_id)
        elif row.date >= since and not row.pending and not row.transfer:
            missing[row.account_id, row.currency, row.amount, row.date].append(row)

    candidates = defaultdict(list)
    by_key = defaultdict(list)
    for entry in entries:
        key = entry["transaction_id"]
        if key in known:
            continue
        account = accounts[entry["account_id"]]
        booked = date.fromisoformat(entry["date"])
        amount = -money_minor(entry["amount"])
        group = account.id, entry["iso_currency_code"], amount
        # A changed reference alone can occur on a replay of the same booking.
        matches = [row for row in missing.get((*group, booked), ())
                   if row.merchant == entry["name"][:250] and row.description == entry["original_description"]]
        if entry.get("transaction_date") and amount < 0:
            purchased = date.fromisoformat(entry["transaction_date"])
            if 0 < (booked - purchased).days <= 14:
                matches.extend(row for row in missing.get((*group, purchased), ()) if same_purchase(row, entry))
        for row in matches:
            candidates[row].append(key)
        by_key[key].extend(matches)

    for row, keys in candidates.items():
        if len(keys) == 1 and len(by_key[keys[0]]) == 1:
            row.provider_id = keys[0]
    db.flush()
