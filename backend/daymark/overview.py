from collections import defaultdict
from datetime import timedelta

from sqlalchemy import and_, func, or_, select

from .db import MANUAL_SOURCE, Account, BalanceSnapshot, BankItem, Transaction, now
from .ledger import transaction_json
from .recurring import list_series, upcoming
from .review import needs_review_condition
from .security import require_profile


def history(db, profile_id, today):
    accounts = {account.id: (account.currency, account.kind, environment) for account, environment in db.execute(
        select(Account, BankItem.environment).join(BankItem, Account.item_id == BankItem.id)
        .where(Account.profile_id == profile_id, Account.balance.is_not(None)))}
    required = defaultdict(set)
    for account_id, (currency, _, environment) in accounts.items():
        if environment != MANUAL_SOURCE:
            required[currency].add(account_id)
    start = today - timedelta(days=730)
    carried = select(BalanceSnapshot.account_id, func.max(BalanceSnapshot.date).label("date")).where(
        BalanceSnapshot.profile_id == profile_id, BalanceSnapshot.date < start, BalanceSnapshot.source == MANUAL_SOURCE,
    ).group_by(BalanceSnapshot.account_id).subquery()
    rows = db.scalars(select(BalanceSnapshot).outerjoin(carried, and_(
        carried.c.account_id == BalanceSnapshot.account_id, carried.c.date == BalanceSnapshot.date,
    )).where(
        BalanceSnapshot.profile_id == profile_id,
        or_(BalanceSnapshot.date.between(start, today), carried.c.account_id.is_not(None)),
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
            _, kind, _ = accounts[row.account_id]
            seen[row.currency][row.account_id] = -abs(row.balance) if kind in {"credit", "loan"} else row.balance
            changed.add(row.currency)
        for currency in sorted(changed):
            balances = seen[currency]
            if day >= start and required[currency] <= balances.keys():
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
