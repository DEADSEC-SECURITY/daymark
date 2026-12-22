"""Match corrected Enable Banking bookings across complete, overlapping fetches."""

from collections import Counter, defaultdict
from datetime import date, timedelta
import re

from sqlalchemy import select, union_all
from sqlalchemy.orm import lazyload, load_only

from .db import TaxRule, Transaction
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


# Portuguese card feeds can shift an entire group of booked amounts to a later
# date without supplying a purchase date. Never infer a shift from price alone.
FX_RATE = re.compile(r"\bTC\s+\d+[.,]\d{4,}\b", re.I)
CARD_CHARGES = {"CUSTO DE SERVICO INTERNACIONAL", "IMPOSTO DO SELO"}


def interchangeable_charges(db, rows):
    """Only choose among identical same-day fees when no local data distinguishes them."""
    ids = [r.id for r in rows]
    columns = Transaction.__table__.c
    # Compare persisted data except the local and provider IDs. Fetch these
    # fields only for tied fees, without lazy-loading each field on each row.
    details = db.execute(select(*(c for c in columns if c.name not in {"id", "provider_id"}))
                         .where(Transaction.id.in_(ids))).all()
    if any(row != details[0] for row in details[1:]):
        return False
    first = details[0]
    if first.note or first.tags or first.review_status or first.merchant_override or first.category_source == "manual":
        return False
    # Linked records (including splits and reimbursements) make the IDs meaningful.
    links = [select(fk.parent).where(fk.parent.in_(ids))
             for table in Transaction.metadata.tables.values()
             for fk in table.foreign_keys if fk.target_fullname == "transactions.id"]
    links.append(select(TaxRule.subject_id).where(TaxRule.subject == "transaction", TaxRule.subject_id.in_(ids)))
    return db.scalar(union_all(*links).limit(1)) is None


def undated_card_matches(db, missing, unmatched, proposals):
    """Use exact statement text and corroboration within a single card's fetch."""
    claims = Counter(row for _, matches in proposals for row in matches)
    purchases = defaultdict(list)
    charges = []
    for key, group, booked, entry in unmatched:
        name = entry["name"].strip().upper()
        _, _, amount = group
        if amount > 0 and name == "PAGAMENTO CARTAO DE CREDITO":
            kind = "payment"
        elif amount < 0 and CARD_PREFIX.match(name):
            kind = "purchase"
        elif amount < 0 and name in CARD_CHARGES:
            kind = "charge"
        else:
            continue
        matches = [row for days in range(1, 8)
                   for row in missing.get((*group, booked - timedelta(days=days)), ())
                   if row.merchant == entry["name"][:250] and row.description == entry["original_description"]]
        if not matches:
            continue
        if kind == "payment":
            yield key, matches
        elif kind == "purchase":
            claims.update(matches)
            if len(matches) == 1:
                row, = matches
                purchases[row.account_id, row.currency, row.date, booked].append((key, row))
        else:
            charges.append((key, booked, matches))

    # A competing reference must not serve as evidence for moving fees.
    refs = Counter(key for key, *_ in unmatched)
    fx_shifts = set()
    for shift, group in purchases.items():
        # A matching FX rate distinguishes the same converted purchase. For
        # ordinary purchases, require distinct purchases moving together.
        group = [(key, row) for key, row in group if claims[row] == refs[key] == 1]
        batch = len({(row.description, row.amount) for _, row in group}) > 1
        for key, row in group:
            if FX_RATE.search(row.description):
                fx_shifts.add(shift)
            elif not batch:
                continue
            yield key, [row]

    for key, booked, matches in charges:
        # Repeated stamp duties are common. Only move a single occurrence
        # alongside the corresponding FX purchase, never the entire group.
        linked = [r for r in matches if (r.account_id, r.currency, r.date, booked) in fx_shifts]
        if len(linked) > 1 and interchangeable_charges(db, linked):
            linked = [min(linked, key=lambda r: r.id)]
        if linked:
            yield key, linked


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

    proposals = []
    unmatched = []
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
        if not matches and not entry.get("transaction_date") and account.kind == "credit" and account.country == "PT":
            unmatched.append((key, group, booked, entry))
        else:
            proposals.append((key, matches))

    candidates = defaultdict(list)
    by_key = defaultdict(list)
    corrections = list(undated_card_matches(db, missing, unmatched, proposals))
    proposals.extend(corrections)
    for key, matches in proposals:
        for row in matches:
            candidates[row].append(key)
        by_key[key].extend(matches)

    for row, keys in candidates.items():
        if len(keys) == 1 and len(by_key[keys[0]]) == 1:
            row.provider_id = keys[0]
    db.flush()
