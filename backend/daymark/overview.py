from collections import defaultdict
from datetime import timedelta

from sqlalchemy import func, select

from .db import Account, BalanceSnapshot, Transaction, now
from .ledger import transaction_json
from .recurring import list_series, upcoming
from .review import needs_review_condition
from .security import require_profile


def history(db, profile_id, today):
    accounts = {row.id: (row.currency, row.kind) for row in db.scalars(select(Account).where(
        Account.profile_id == profile_id, Account.balance.is_not(None)))}
    required = defaultdict(set)
    for account_id, (currency, _) in accounts.items():
        required[currency].add(account_id)
    rows = db.scalars(select(BalanceSnapshot).where(
        BalanceSnapshot.profile_id == profile_id, BalanceSnapshot.date.between(today - timedelta(days=730), today),
    ).order_by(BalanceSnapshot.date, BalanceSnapshot.account_id))
    days = defaultdict(list)
    for row in rows:
        if row.account_id in accounts and accounts[row.account_id][0] == row.currency:
            days[row.date].append(row)
    series = defaultdict(list)
    seen = defaultdict(dict)
    for day, daily in sorted(days.items()):
        changed = set()
        for row in daily:
            _, kind = accounts[row.account_id]
            seen[row.currency][row.account_id] = -abs(row.balance) if kind in {"credit", "loan"} else row.balance
            changed.add(row.currency)
        for currency in sorted(changed):
            balances = seen[currency]
            if balances.keys() == required[currency]:
                series[currency].append({"date": day, "balance": sum(balances.values())})
    return series


def mount_overview_routes(app, Database, ReadUser):
    @app.get("/api/profiles/{profile_id}/overview-insights")
    def insights(profile_id: str, db: Database, user: ReadUser):
        profile = require_profile(db, user, profile_id)
        today = now().date()
        result = {"history": history(db, profile_id, today),
                  "events": upcoming(list_series(db, profile_id), today, today + timedelta(days=30))[:5],
                  "review": None}
        if profile.owner_id == user.id:
            conditions = (Transaction.profile_id == profile_id, needs_review_condition())
            count = db.scalar(select(func.count()).select_from(Transaction).where(*conditions))
            rows = db.scalars(select(Transaction).where(*conditions)
                              .order_by(Transaction.date.desc(), Transaction.id).limit(4))
            result["review"] = {"count": count, "rows": [transaction_json(row, include_import_details=True) for row in rows]}
        return result
