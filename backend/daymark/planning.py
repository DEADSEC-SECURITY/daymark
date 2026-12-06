from calendar import monthrange
from datetime import date
from typing import Annotated

from fastapi import HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import and_, extract, select

from .budget_settings import budget_settings
from .db import BudgetLimit, Category, Transaction
from .ledger import find_category
from .reporting_ledger import cash_flow_query, effective_ledger, totals
from .security import require_profile


MONTH_PATTERN = r"^[0-9]{4}-(?:0[1-9]|1[0-2])$"
CURRENCY_PATTERN = r"^(?:[A-Za-z0-9]{1,12}|unknown)$"
ReportMonth = Annotated[str, Query(pattern=MONTH_PATTERN)]
ReportCurrency = Annotated[str, Query(pattern=CURRENCY_PATTERN)]


class BudgetInput(BaseModel):
    month: str = Field(pattern=MONTH_PATTERN)
    currency: str = Field(pattern=CURRENCY_PATTERN)
    amount: int = Field(ge=0, le=100_000_000_00)


def month_start(value):
    try:
        return date.fromisoformat(value + "-01")
    except ValueError:
        raise HTTPException(422, "Choose a valid month") from None


def month_offset(day, offset):
    year, month = divmod(day.year * 12 + day.month - 1 + offset, 12)
    return date(year, month + 1, 1)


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
        budgets = [{"categoryId": key, "name": name, "amount": amount, "archived": archived is not None}
                   for key, name, amount, archived in db.execute(
                       select(BudgetLimit.category_id, Category.name, BudgetLimit.amount, Category.archived_at)
                       .join(Category, and_(Category.profile_id == BudgetLimit.profile_id, Category.id == BudgetLimit.category_id))
                       .where(BudgetLimit.profile_id == profile_id, BudgetLimit.month == first, BudgetLimit.currency == currency))]
        currencies = list(db.scalars(select(Transaction.currency).where(
            Transaction.profile_id == profile_id).distinct().order_by(Transaction.currency)))
        rollovers, flex = budget_settings(db, profile_id, currency, first, categories)
        return {"trend": trend, "categories": categories, "accounts": accounts, "budgets": budgets,
                "currencies": currencies, "rollovers": rollovers, "flex": flex}

    @app.put(prefix + "/budgets/{category_id}", status_code=204)
    def save_budget(profile_id: str, category_id: str, body: BudgetInput, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        first = month_start(body.month)
        fields = (profile_id, category_id, first, body.currency)
        previous = db.get(BudgetLimit, fields)
        if body.amount:
            if find_category(db, profile_id, category_id, assignable=True).kind != "expense":
                raise HTTPException(422, "Choose an expense category")
            if previous:
                previous.amount = body.amount
            else:
                db.add(BudgetLimit(profile_id=profile_id, category_id=category_id, month=first,
                                   currency=body.currency, amount=body.amount))
        elif previous:
            db.delete(previous)
        db.commit()
