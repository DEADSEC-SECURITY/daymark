from sqlalchemy import extract, func, select

from .db import BalanceSnapshot, SavingsContribution, Transaction
from .planning import month_offset


HISTORY_MONTHS = 6
MAX_FORECAST_MONTHS = 600


def recorded_activity(db, goal, first, current):
    criteria = (SavingsContribution.goal_id == goal.id, SavingsContribution.currency == goal.currency,
                SavingsContribution.month <= current, SavingsContribution.contributed > 0)
    observed = db.scalar(select(func.min(SavingsContribution.month)).where(*criteria))
    if not observed:
        return None
    actual = dict(db.execute(select(SavingsContribution.month, SavingsContribution.contributed)
                             .where(*criteria, SavingsContribution.month >= first)).all())
    return observed, actual


def account_activity(db, goal, first, today, accounts):
    keys = goal.linked_accounts
    if not keys or any(key not in accounts or accounts[key][0].currency != goal.currency for key in keys):
        return None
    posted = (Transaction.profile_id == goal.profile_id, Transaction.account_id.in_(keys),
              Transaction.currency == goal.currency, Transaction.pending.is_(False), Transaction.date <= today)
    first_transactions = dict(db.execute(select(Transaction.account_id, func.min(Transaction.date)).where(*posted)
                                         .group_by(Transaction.account_id)).all())
    first_balances = dict(db.execute(select(BalanceSnapshot.account_id, func.min(BalanceSnapshot.date)).where(
        BalanceSnapshot.profile_id == goal.profile_id, BalanceSnapshot.account_id.in_(keys),
        BalanceSnapshot.currency == goal.currency, BalanceSnapshot.date <= today,
    ).group_by(BalanceSnapshot.account_id)).all())
    starts = [min(day for day in (first_transactions.get(key), first_balances.get(key)) if day)
              for key in keys if key in first_transactions or key in first_balances]
    if len(starts) != len(keys):
        return None
    coverage = max(starts)
    observed = month_offset(coverage, int(coverage.day != 1))
    begin = max(first, observed)
    year, month = extract("year", Transaction.date), extract("month", Transaction.date)
    activity = {(int(y), int(m)): int(amount) for y, m, amount in db.execute(
        select(year, month, func.sum(Transaction.amount)).where(*posted, Transaction.date >= begin)
        .group_by(year, month)
    )}
    return observed, activity


def project_goal(remaining, today, monthly, funding_gap=False):
    count = len(monthly)
    total = sum(monthly)
    rate = round(total / count) if count else None
    if funding_gap:
        status, months, expected = "funding-gap", None, None
    elif remaining <= 0:
        status, months, expected = "funded", 0, None
    elif count < 2:
        status, months, expected = "insufficient", None, None
    elif total <= 0:
        status, months, expected = "flat", None, None
    else:
        months = (remaining * count + total - 1) // total
        status = "estimated" if months <= MAX_FORECAST_MONTHS else "far"
        expected = month_offset(today, months) if status == "estimated" else None
    return {"status": status, "monthlyRate": rate, "monthsObserved": count, "monthsRemaining": months,
            "expectedOn": expected}


def goal_progress(db, goal, saved, accounts, today, funding_gap=False):
    current = month_offset(today, 0)
    first = month_offset(current, -HISTORY_MONTHS)
    months = [month_offset(first, step) for step in range(HISTORY_MONTHS + 1)]
    source = None
    observed, actual = None, {}
    if recorded := recorded_activity(db, goal, first, current):
        source = "recorded"
        observed, actual = recorded
    elif linked := account_activity(db, goal, first, today, accounts):
        source = "accounts"
        observed, values = linked
        actual = {month: values.get((month.year, month.month), 0) for month in months}
    history = [{"month": month, "amount": actual.get(month, 0) if observed and month >= observed else None,
                "complete": month < current} for month in months]
    complete = [row["amount"] for row in history if row["complete"] and row["amount"] is not None]
    return {"asOf": today, "source": source, "history": history,
            "forecast": project_goal(goal.target - saved, today, complete, funding_gap)}
