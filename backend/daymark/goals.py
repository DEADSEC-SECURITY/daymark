from datetime import date

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from .db import Account, Goal
from .recurring import CURRENCY_PATTERN
from .security import require_profile


class GoalInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    currency: str = Field(pattern=CURRENCY_PATTERN)
    target: int = Field(gt=0, le=100_000_000_00)
    deadline: date | None = None
    allocations: dict[str, int] = Field(default_factory=dict, max_length=60)


def goal_rows(db, profile_id):
    return list(db.scalars(select(Goal).where(Goal.profile_id == profile_id).order_by(Goal.deadline.nulls_last(), Goal.name)))


def goal_json(row):
    return {"id": row.id, "name": row.name, "currency": row.currency, "target": row.target, "deadline": row.deadline,
            "allocations": row.allocations, "saved": sum(row.allocations.values())}


def mount_goals_routes(app, Database, ReadUser, WriteUser):
    prefix = "/api/profiles/{profile_id}/goals"

    @app.get(prefix)
    def goals(profile_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id)
        return [goal_json(row) for row in goal_rows(db, profile_id)]

    def save(profile_id, body, db, goal_id=None):
        if not body.name.strip():
            raise HTTPException(422, "Enter a name for the goal")
        rows = goal_rows(db, profile_id)
        row = next((entry for entry in rows if entry.id == goal_id), None) if goal_id else Goal(profile_id=profile_id)
        if not row:
            raise HTTPException(404, "Goal not found")
        allocations = {}
        for key, amount in body.allocations.items():
            if amount < 0:
                raise HTTPException(422, "Allocations cannot be negative")
            if amount == 0:
                continue
            account = db.get(Account, key)
            if (not account or account.profile_id != profile_id or account.currency != body.currency
                    or account.kind in {"credit", "loan"}):
                raise HTTPException(422, "Choose a funding account in the goal currency")
            reserved = sum(entry.allocations.get(key, 0) for entry in rows if entry.id != row.id)
            previous = (row.allocations or {}).get(key, 0)
            if amount > previous and amount + reserved > (account.balance or 0):
                raise HTTPException(409, "This allocation exceeds the account balance available for goals")
            allocations[key] = amount
        row.name, row.currency, row.target, row.deadline = body.name.strip(), body.currency, body.target, body.deadline
        row.allocations = allocations
        db.add(row)
        db.commit()
        return goal_json(row)

    @app.post(prefix, status_code=201)
    def create(profile_id: str, body: GoalInput, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        return save(profile_id, body, db)

    @app.put(prefix + "/{goal_id}")
    def update(profile_id: str, goal_id: str, body: GoalInput, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        return save(profile_id, body, db, goal_id)

    @app.delete(prefix + "/{goal_id}", status_code=204)
    def delete(profile_id: str, goal_id: str, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        row = db.get(Goal, goal_id)
        if row and row.profile_id == profile_id:
            db.delete(row)
            db.commit()
