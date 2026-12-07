from calendar import monthrange
from datetime import date

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import extract, select

from .db import BudgetLimit, Category, PlanningSetting
from .ledger import find_category
from .recurring import CURRENCY_PATTERN
from .reporting_ledger import cash_flow_query, effective_ledger
from .security import require_profile


class RolloverInput(BaseModel):
    currency: str = Field(pattern=CURRENCY_PATTERN)
    start: date
    enabled: bool = True
    target: int = Field(default=0, ge=0, le=100_000_000_00)
    interval: int = Field(default=12, ge=1, le=36)


class FlexInput(BaseModel):
    currency: str = Field(pattern=CURRENCY_PATTERN)
    month: date
    amount: int = Field(ge=0, le=100_000_000_00)
    categories: list[str] = Field(max_length=100)


def reserve(config):
    return (config["target"] + config["interval"] - 1) // config["interval"]


def month_index(value):
    return value.year * 12 + value.month


def budget_settings(db, profile_id, currency, month, categories, budgets):
    valid_categories = set(db.scalars(select(Category.id).where(
        Category.profile_id == profile_id, Category.kind == "expense", Category.group.is_(False), Category.archived_at.is_(None),
    )))
    entries = list(db.scalars(select(PlanningSetting).where(
        PlanningSetting.profile_id == profile_id, PlanningSetting.currency == currency)))
    active = {entry.category_id: entry.configuration for entry in entries if entry.category_id in valid_categories}
    current = {entry["categoryId"]: entry["spending"] for entry in categories}
    flex_key = "flex:" + month.isoformat()[:7]
    flex = next((row.configuration for row in entries if row.category_id == flex_key), None)
    if flex:
        included = set(flex["categories"]) & valid_categories
        allocated = sum(row["amount"] for row in budgets if row["categoryId"] in included)
        flex = {"amount": flex["amount"], "categories": sorted(included),
                "spent": sum(current.get(key, 0) for key in included),
                "allocated": allocated, "unallocated": flex["amount"] - allocated} if included else None
    ranges = {key: date.fromisoformat(config["start"]) for key, config in active.items()
              if date.fromisoformat(config["start"]) <= month}
    carry = {key: {"enabled": True, **config, "carried": 0,
                   "reserve": reserve(config) if key in ranges else 0} for key, config in active.items()}
    if not ranges:
        return carry, flex
    first = min(ranges.values())
    last = month.replace(day=monthrange(month.year, month.month)[1])
    ledger = effective_ledger(profile_id, first, last, currency)
    year = extract("year", ledger.c.date)
    number = extract("month", ledger.c.date)
    spent = {(category_id, int(y) * 12 + int(m)): int(amount)
             for category_id, y, m, _, amount in db.execute(
                 cash_flow_query(ledger, ledger.c.category_id, year, number)
                 .where(ledger.c.category_id.in_(ranges)))}
    monthly = {(key, month_index(day)): amount for key, day, amount in db.execute(
        select(BudgetLimit.category_id, BudgetLimit.month, BudgetLimit.amount).where(
            BudgetLimit.profile_id == profile_id, BudgetLimit.currency == currency,
            BudgetLimit.month.between(first, month), BudgetLimit.category_id.in_(ranges),
        ))}
    for key, start in ranges.items():
        default = reserve(active[key])
        carry[key]["carried"] = sum(monthly.get((key, index), default) - spent.get((key, index), 0)
                                   for index in range(month_index(start), month_index(month)))
    return carry, flex


def mount_budget_settings(app, Database, WriteUser):
    prefix = "/api/profiles/{profile_id}/budget-settings"

    @app.put(prefix + "/flex", status_code=204)
    def save_flex(profile_id: str, body: FlexInput, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        categories = sorted(set(body.categories))
        if body.amount and not categories:
            raise HTTPException(422, "Choose at least one flexible expense category")
        for key in categories:
            if find_category(db, profile_id, key, assignable=True).kind != "expense":
                raise HTTPException(422, "Flexible spending uses expense categories")
        key = "flex:" + body.month.isoformat()[:7]
        existing = db.get(PlanningSetting, (profile_id, body.currency, key))
        if body.amount:
            if existing is None:
                existing = PlanningSetting(profile_id=profile_id, currency=body.currency, category_id=key)
                db.add(existing)
            existing.configuration = {"amount": body.amount, "categories": categories}
        elif existing:
            db.delete(existing)
        db.commit()

    @app.put(prefix + "/{category_id}/rollover", status_code=204)
    def save_rollover(profile_id: str, category_id: str, body: RolloverInput, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        if find_category(db, profile_id, category_id, assignable=True).kind != "expense":
            raise HTTPException(422, "Rollovers use expense categories")
        if not 1900 <= body.start.year <= 2200:
            raise HTTPException(422, "Choose a valid starting month")
        existing = db.get(PlanningSetting, (profile_id, body.currency, category_id))
        if body.enabled:
            if existing is None:
                existing = PlanningSetting(profile_id=profile_id, currency=body.currency, category_id=category_id)
                db.add(existing)
            existing.configuration = {"start": body.start.replace(day=1).isoformat(),
                                      "target": body.target, "interval": body.interval}
        elif existing:
            db.delete(existing)
        db.commit()
