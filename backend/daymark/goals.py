from collections import Counter
from datetime import date

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from .db import Account, BankItem, Goal, now
from .goal_progress import goal_progress
from .recurring import CURRENCY_PATTERN
from .security import lock_owned_profile, require_profile


class GoalInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    currency: str = Field(pattern=CURRENCY_PATTERN)
    target: int = Field(gt=0, le=100_000_000_00)
    deadline: date | None = None
    allocations: dict[str, int] = Field(default_factory=dict, max_length=60)
    linked_accounts: list[str] = Field(default_factory=list, max_length=60)


def goal_rows(db, profile_id):
    return list(db.scalars(select(Goal).where(Goal.profile_id == profile_id).order_by(Goal.deadline.nulls_last(), Goal.name)))


def funding_accounts(db, profile_id):
    return {account.id: (account, institution) for account, institution in db.execute(
        select(Account, BankItem.institution).join(BankItem, Account.item_id == BankItem.id)
        .where(Account.profile_id == profile_id, Account.kind.notin_(("credit", "loan", "car")))
    )}


def reserved_amounts(rows, excluding=None):
    reserved = Counter()
    for goal in rows:
        if goal.id != excluding:
            reserved.update(goal.allocations)
    return reserved


def goal_json(row, accounts, reserved):
    funding = []
    funding_gap = False
    for key, mode in [(key, "balance") for key in row.linked_accounts] + [(key, "allocation") for key in row.allocations]:
        account, institution = accounts.get(key, (None, None))
        balance = account.balance if account is not None and account.currency == row.currency else None
        amount = max(0, balance or 0) if mode == "balance" else row.allocations[key]
        funding_gap |= balance is None or (mode == "allocation" and balance < reserved[key])
        funding.append({"id": key, "name": (account.nickname or account.name) if account else "Unavailable account",
                        "institution": institution, "mode": mode, "amount": amount, "balance": balance})
    return {"id": row.id, "name": row.name, "currency": row.currency, "target": row.target, "deadline": row.deadline,
            "allocations": row.allocations, "linkedAccounts": row.linked_accounts, "funding": funding,
            "fundingGap": funding_gap, "saved": sum(entry["amount"] for entry in funding)}


def mount_goals_routes(app, Database, ReadUser, WriteUser):
    prefix = "/api/profiles/{profile_id}/goals"

    @app.get(prefix)
    def goals(profile_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id)
        rows = goal_rows(db, profile_id)
        accounts = funding_accounts(db, profile_id)
        reserved = reserved_amounts(rows)
        return [goal_json(row, accounts, reserved) for row in rows]

    @app.get(prefix + "/{goal_id}")
    def detail(profile_id: str, goal_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id)
        rows = goal_rows(db, profile_id)
        row = next((entry for entry in rows if entry.id == goal_id), None)
        if row is None:
            raise HTTPException(404, "Goal not found")
        accounts = funding_accounts(db, profile_id)
        result = goal_json(row, accounts, reserved_amounts(rows))
        return {**result, **goal_progress(db, row, result["saved"], accounts, now().date(), result["fundingGap"])}

    def save(profile_id, body, db, goal_id=None):
        if not body.name.strip():
            raise HTTPException(422, "Enter a name for the goal")
        rows = goal_rows(db, profile_id)
        row = next((entry for entry in rows if entry.id == goal_id), None) if goal_id else Goal(profile_id=profile_id)
        if not row:
            raise HTTPException(404, "Goal not found")
        previous_links = set(row.linked_accounts or ())
        links = list(dict.fromkeys(body.linked_accounts)) if "linked_accounts" in body.model_fields_set else list(row.linked_accounts or ())
        if len(set(links) | body.allocations.keys()) > 60:
            raise HTTPException(422, "Choose up to 60 funding accounts")
        accounts = funding_accounts(db, profile_id)
        reserved = reserved_amounts(rows, row.id)
        other_links = {key for goal in rows if goal.id != row.id for key in goal.linked_accounts}

        def valid_account(key):
            account = accounts.get(key)
            return account and account[0].currency == body.currency

        same_currency = row.currency == body.currency
        for key in links:
            if not valid_account(key) and not (same_currency and key in previous_links):
                raise HTTPException(422, "Choose a funding account in the goal currency")
            if key in other_links or reserved[key]:
                raise HTTPException(409, "This account already funds another goal")
        allocations = {}
        for key, amount in body.allocations.items():
            if amount < 0:
                raise HTTPException(422, "Allocations cannot be negative")
            if amount == 0:
                continue
            previous = (row.allocations or {}).get(key, 0)
            if not valid_account(key) and not (same_currency and amount == previous):
                raise HTTPException(422, "Choose a funding account in the goal currency")
            if key in links or key in other_links:
                raise HTTPException(409, "Choose either a full account balance or a fixed amount for this account")
            balance = accounts[key][0].balance if key in accounts else None
            if amount > previous and amount + reserved[key] > (balance or 0):
                raise HTTPException(409, "This allocation exceeds the account balance available for goals")
            allocations[key] = amount
        row.name, row.currency, row.target, row.deadline = body.name.strip(), body.currency, body.target, body.deadline
        row.allocations, row.linked_accounts = allocations, links
        db.add(row)
        db.commit()
        reserved.update(allocations)
        return goal_json(row, accounts, reserved)

    @app.post(prefix, status_code=201)
    def create(profile_id: str, body: GoalInput, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id, allow_editor=True)
        return save(profile_id, body, db)

    @app.put(prefix + "/{goal_id}")
    def update(profile_id: str, goal_id: str, body: GoalInput, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id, allow_editor=True)
        return save(profile_id, body, db, goal_id)

    @app.delete(prefix + "/{goal_id}", status_code=204)
    def delete(profile_id: str, goal_id: str, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id, allow_editor=True)
        row = db.get(Goal, goal_id)
        if row and row.profile_id == profile_id:
            db.delete(row)
            db.commit()
