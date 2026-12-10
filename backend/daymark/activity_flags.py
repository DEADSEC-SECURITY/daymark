from collections import defaultdict, deque
from datetime import timedelta
from statistics import median

from sqlalchemy import func, select

from .db import Transaction
from .ledger import normalize


def unusual_activity(db, profile_id, today):
    recent = today - timedelta(days=30)
    rows = db.execute(select(
        Transaction.id, Transaction.account_id, Transaction.date, Transaction.currency, Transaction.amount,
        func.coalesce(Transaction.merchant_override, Transaction.merchant).label("merchant"),
    ).where(
        Transaction.profile_id == profile_id, Transaction.pending.is_(False), Transaction.transfer.is_(False),
        Transaction.amount < 0, Transaction.date.between(today - timedelta(days=180), today),
    ).order_by(Transaction.date, Transaction.id))
    by_merchant = defaultdict(lambda: deque(maxlen=30))
    last_exact = {}
    currencies_seen = set()
    flags = []
    for row in rows:
        merchant = normalize(row.merchant)
        if not merchant or merchant == "unknown merchant":
            continue
        key = (row.currency, merchant)
        exact_key = (row.account_id, *key, row.amount)
        amounts = by_merchant[key]
        last = last_exact.get(exact_key)
        if row.date >= recent:
            reasons = []
            if last and (row.date - last.date).days <= 2:
                reasons.append("Possible duplicate")
            if len(amounts) >= 3 and abs(row.amount) >= 3 * median(amounts):
                reasons.append("Larger than usual")
            if not amounts and row.currency in currencies_seen:
                reasons.append("New merchant in the last 180 days")
            if reasons:
                flags.append({"id": row.id, "date": row.date, "merchant": row.merchant, "currency": row.currency,
                              "amount": row.amount, "reasons": reasons,
                              "duplicateOf": last.id if "Possible duplicate" in reasons else None})
        amounts.append(abs(row.amount))
        last_exact[exact_key] = row
        currencies_seen.add(row.currency)
    return sorted(flags, key=lambda row: (-len(row["reasons"]), -row["date"].toordinal(), row["id"]))[:25]
