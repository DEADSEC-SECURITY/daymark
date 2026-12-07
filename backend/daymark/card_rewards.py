from collections import defaultdict
from datetime import timedelta, timezone
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select

from .db import Account, CardRewards, Category, now
from .ledger import is_credit_card
from .reporting_ledger import cash_flow_query, effective_ledger
from .security import require_profile


class CategoryRate(BaseModel):
    categoryId: str = Field(min_length=1, max_length=36)
    rate: int = Field(ge=0, le=10000, strict=True)


class RewardsInput(BaseModel):
    unit: Literal["cash", "points"]
    baseRate: int = Field(ge=0, le=10000, strict=True)
    pointValue: int | None = Field(default=None, ge=1, le=10000, strict=True)
    balance: int | None = Field(default=None, ge=0, le=100_000_000_000, strict=True)
    categoryRates: list[CategoryRate] = Field(default_factory=list, max_length=50)
    terms: str = Field(default="", max_length=400)
    recommend: bool = True

    @model_validator(mode="after")
    def validate_rates(self):
        if self.unit == "cash" and self.pointValue is not None:
            raise ValueError("Cash back does not use a point value")
        if len({rule.categoryId for rule in self.categoryRates}) != len(self.categoryRates):
            raise ValueError("Use one rate per category")
        return self


def rewards_json(row, active_categories):
    stamp = row.balance_updated_at
    if stamp:
        stamp = stamp.astimezone(timezone.utc) if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)
    return {"accountId": row.account_id, "unit": row.unit, "baseRate": row.base_rate, "pointValue": row.point_value,
            "balance": row.balance, "balanceUpdatedAt": stamp, "terms": row.terms, "recommend": row.recommend,
            "categoryRates": [rule for rule in row.category_rates if rule["categoryId"] in active_categories]}


def active_expenses(db, profile_id):
    return set(db.scalars(select(Category.id).where(Category.profile_id == profile_id, Category.kind == "expense",
                                                   Category.archived_at.is_(None))))


def top_spending_categories(db, profile_id):
    today = now().date()
    ledger = effective_ledger(profile_id, today - timedelta(days=89), today)
    query = cash_flow_query(ledger, ledger.c.currency, Category.id).where(
        Category.kind == "expense", Category.archived_at.is_(None), Category.group.is_(False))
    rows = sorted(((currency, category, spent) for currency, category, _, spent in db.execute(query) if spent > 0),
                  key=lambda row: (row[0], -row[2], row[1]))
    groups = defaultdict(list)
    for currency, category, _ in rows:
        if len(groups[currency]) < 10:
            groups[currency].append(category)
    return dict(groups)


def mount_card_rewards(app, Database, ReadUser, WriteUser):
    def require_card(db, profile_id, account_id):
        account = db.scalar(select(Account).where(Account.id == account_id, Account.profile_id == profile_id))
        if account is None:
            raise HTTPException(404, "Account not found")
        if not is_credit_card(account):
            raise HTTPException(422, "Choose a credit card account")

    @app.get("/api/profiles/{profile_id}/card-rewards")
    def card_rewards(profile_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        categories = active_expenses(db, profile_id)
        rows = db.execute(select(CardRewards, Account).join(Account, (Account.id == CardRewards.account_id) &
                          (Account.profile_id == CardRewards.profile_id)).where(CardRewards.profile_id == profile_id))
        return {"cards": [rewards_json(row, categories) for row, account in rows if is_credit_card(account)],
                "topCategories": top_spending_categories(db, profile_id)}

    @app.get("/api/profiles/{profile_id}/accounts/{account_id}/rewards")
    def account_rewards(profile_id: str, account_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        require_card(db, profile_id, account_id)
        row = db.get(CardRewards, (profile_id, account_id))
        return rewards_json(row, active_expenses(db, profile_id)) if row is not None else None

    @app.put("/api/profiles/{profile_id}/accounts/{account_id}/rewards")
    def update_rewards(profile_id: str, account_id: str, body: RewardsInput, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        require_card(db, profile_id, account_id)
        categories = active_expenses(db, profile_id)
        if any(rule.categoryId not in categories for rule in body.categoryRates):
            raise HTTPException(422, "Choose an active expense category from this profile")
        row = db.get(CardRewards, (profile_id, account_id))
        if row is None:
            row = CardRewards(profile_id=profile_id, account_id=account_id)
            db.add(row)
        if body.balance is None:
            row.balance_updated_at = None
        elif row.balance != body.balance or row.unit != body.unit:
            row.balance_updated_at = now()
        row.balance, row.unit, row.base_rate = body.balance, body.unit, body.baseRate
        row.point_value, row.terms, row.recommend = body.pointValue, body.terms.strip(), body.recommend
        row.category_rates = [rule.model_dump() for rule in body.categoryRates]
        db.commit()
        return rewards_json(row, categories)
