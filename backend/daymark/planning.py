from calendar import monthrange
from datetime import date
from typing import Annotated

from fastapi import HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import and_, extract, func, select
from sqlalchemy.orm import aliased

from .budget_settings import budget_settings
from .db import BudgetLimit, Category, Goal, SavingsContribution, Transaction
from .ledger import find_category
from .reporting_ledger import cash_flow_query, effective_ledger, totals
from .security import require_profile


MONTH_PATTERN = r"^[0-9]{4}-(?:0[1-9]|1[0-2])$"
CURRENCY_PATTERN = r"^(?:[A-Za-z0-9]{1,12}|unknown)$"
ReportMonth = Annotated[str, Query(pattern=MONTH_PATTERN)]
ReportCurrency = Annotated[str, Query(pattern=CURRENCY_PATTERN)]
MAX_BUDGET_AMOUNT = 100_000_000_00


class BudgetPeriod(BaseModel):
    month: str = Field(pattern=MONTH_PATTERN)
    currency: str = Field(pattern=CURRENCY_PATTERN)


class BudgetInput(BudgetPeriod):
    expected_amount: int | None = None
    amount: int = Field(ge=-MAX_BUDGET_AMOUNT, le=MAX_BUDGET_AMOUNT)


class ContributionInput(BudgetPeriod):
    planned: int | None = Field(ge=0, le=MAX_BUDGET_AMOUNT)
    contributed: int = Field(ge=0, le=MAX_BUDGET_AMOUNT)
    repeats: bool = False


def month_start(value):
    try:
        return date.fromisoformat(value + "-01")
    except ValueError:
        raise HTTPException(422, "Choose a valid month") from None


def month_offset(day, offset):
    year, month = divmod(day.year * 12 + day.month - 1 + offset, 12)
    return date(year, month + 1, 1)


def savings_contributions(db, profile_id, month, currency):
    latest = (select(SavingsContribution.goal_id, func.max(SavingsContribution.month).label("month"))
              .join(Goal, Goal.id == SavingsContribution.goal_id)
              .where(Goal.profile_id == profile_id, Goal.currency == currency, SavingsContribution.currency == currency,
                     SavingsContribution.month <= month, SavingsContribution.repeats.is_(True))
              .group_by(SavingsContribution.goal_id).subquery())
    recurring = aliased(SavingsContribution)
    matches = and_(SavingsContribution.goal_id == Goal.id, SavingsContribution.month == month,
                   SavingsContribution.currency == currency)
    goals = db.execute(
        select(Goal, SavingsContribution, recurring.planned)
        .outerjoin(SavingsContribution, matches)
        .outerjoin(latest, latest.c.goal_id == Goal.id)
        .outerjoin(recurring, and_(recurring.goal_id == latest.c.goal_id, recurring.month == latest.c.month,
                                   recurring.currency == currency))
        .where(Goal.profile_id == profile_id, (Goal.currency == currency) | SavingsContribution.goal_id.is_not(None))
        .order_by(Goal.name, Goal.id))
    rows = []
    for goal, entry, scheduled in goals:
        override = entry.planned if entry else None
        rows.append({"goalId": goal.id, "name": goal.name,
                     "planned": override if override is not None else (scheduled or 0),
                     "override": override, "scheduled": scheduled,
                     "contributed": entry.contributed if entry else 0, "repeats": bool(entry and entry.repeats)})
    return rows


def mount_planning_routes(app, Database, ReadUser, WriteUser):
    prefix = "/api/profiles/{profile_id}"

    @app.get(prefix + "/monthly-report")
    def monthly_report(profile_id: str, month: ReportMonth, currency: ReportCurrency, db: Database, user: ReadUser):
        require_profile(db, user, profile_id)
        first = month_start(month)
        last = first.replace(day=monthrange(first.year, first.month)[1])
        start = month_offset(first, -min(5, (first.year - 1) * 12 + first.month - 1))
        ledger = effective_ledger(profile_id, start, last, currency)
        month_ledger = effective_ledger(profile_id, first, last, currency)
        year_column, month_column = extract("year", ledger.c.date), extract("month", ledger.c.date)
        months = {(int(year), int(number)): totals(income, spending)
                  for year, number, income, spending in db.execute(
                      cash_flow_query(ledger, year_column, month_column))}
        trend = []
        for offset in range(0, (first.year - start.year) * 12 + first.month - start.month + 1):
            day = month_offset(start, offset)
            trend.append({"month": day.isoformat()[:7], **months.get((day.year, day.month), totals(0, 0))})
        categories = [{"categoryId": key, **totals(income, spending)} for key, income, spending in db.execute(
            cash_flow_query(month_ledger, month_ledger.c.category_id))]
        accounts = [{"accountId": key, **totals(income, spending)} for key, income, spending in db.execute(
            cash_flow_query(month_ledger, month_ledger.c.account_id))]
        budgets = [{"categoryId": key, "name": name, "kind": kind, "amount": amount, "archived": archived is not None}
                   for key, name, kind, amount, archived in db.execute(
                       select(BudgetLimit.category_id, Category.name, Category.kind, BudgetLimit.amount, Category.archived_at)
                       .join(Category, and_(Category.profile_id == BudgetLimit.profile_id, Category.id == BudgetLimit.category_id))
                       .where(BudgetLimit.profile_id == profile_id, BudgetLimit.month == first, BudgetLimit.currency == currency))]
        currencies = list(db.scalars(select(Transaction.currency).where(
            Transaction.profile_id == profile_id).distinct().order_by(Transaction.currency)))
        rollovers, flex = budget_settings(db, profile_id, currency, first, categories, budgets)
        return {"trend": trend, "categories": categories, "accounts": accounts, "budgets": budgets,
                "currencies": currencies, "rollovers": rollovers, "flex": flex,
                "contributions": savings_contributions(db, profile_id, first, currency)}

    @app.put(prefix + "/budgets/{category_id}", status_code=204)
    def save_budget(profile_id: str, category_id: str, body: BudgetInput, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, editor=True, lock=True)
        first = month_start(body.month)
        fields = (profile_id, category_id, first, body.currency)
        previous = db.get(BudgetLimit, fields)
        if "expected_amount" in body.model_fields_set and body.expected_amount != (previous.amount if previous else None):
            raise HTTPException(409, "This budget changed. Check the current limit and request a new draft.")
        if body.amount:
            kind = find_category(db, profile_id, category_id, assignable=True).kind
            if kind not in {"expense", "income"}:
                raise HTTPException(422, "Choose an income or expense category")
            if kind == "income" and body.amount < 0:
                raise HTTPException(422, "An income target must be nonnegative")
            if previous:
                previous.amount = body.amount
            else:
                db.add(BudgetLimit(profile_id=profile_id, category_id=category_id, month=first,
                                   currency=body.currency, amount=body.amount))
        elif previous:
            db.delete(previous)
        db.commit()

    @app.put(prefix + "/budget-contributions/{goal_id}", status_code=204)
    def save_contribution(profile_id: str, goal_id: str, body: ContributionInput, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, editor=True, lock=True)
        if body.repeats and body.planned is None:
            raise HTTPException(422, "Enter an amount to repeat or enter zero to stop a repeating target")
        goal = db.get(Goal, goal_id)
        if not goal or goal.profile_id != profile_id:
            raise HTTPException(404, "Goal not found")
        month = month_start(body.month)
        entry = db.get(SavingsContribution, (goal_id, month, body.currency))
        if not entry and goal.currency != body.currency:
            raise HTTPException(422, "Use the savings goal's currency")
        if body.planned is not None or body.contributed:
            if not entry:
                entry = SavingsContribution(goal_id=goal_id, month=month, currency=body.currency)
                db.add(entry)
            entry.planned, entry.contributed, entry.repeats = body.planned, body.contributed, body.repeats
        elif entry:
            db.delete(entry)
        db.commit()
