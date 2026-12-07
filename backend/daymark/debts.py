from datetime import date, timedelta
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from .db import DebtRepayment, PersonalDebt, now
from .security import lock_owned_profile, require_profile

MAX_DEBT_AMOUNT = 9_999_999_999


class DebtInput(BaseModel):
    counterparty: str = Field(min_length=1, max_length=100)
    direction: Literal["lent", "borrowed"]
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    principal: int = Field(strict=True, gt=0, le=MAX_DEBT_AMOUNT)
    opened_on: date
    due_on: date | None = None
    note: str = Field(default="", max_length=2000)


class RepaymentInput(BaseModel):
    paid_on: date
    amount: int = Field(strict=True, gt=0, le=MAX_DEBT_AMOUNT)
    note: str = Field(default="", max_length=1000)


def valid_recorded_date(day):
    return 1900 <= day.year and day <= (now() + timedelta(hours=14)).date()


def balance(debt, excluding=None):
    return debt.principal - sum(row.amount for row in debt.repayments if row.id != excluding)


def debt_json(debt):
    return {
        "id": debt.id, "counterparty": debt.counterparty, "direction": debt.direction, "currency": debt.currency,
        "principal": debt.principal, "outstanding": balance(debt), "openedOn": debt.opened_on,
        "dueOn": debt.due_on, "note": debt.note,
        "repayments": [{"id": row.id, "paidOn": row.paid_on, "amount": row.amount, "note": row.note}
                       for row in debt.repayments],
    }


def mount_debt_routes(app, Database, ReadUser, WriteUser):
    prefix = "/api/profiles/{profile_id}/debts"

    @app.get(prefix)
    def list_debts(profile_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        return [debt_json(debt) for debt in db.scalars(select(PersonalDebt).where(
            PersonalDebt.profile_id == profile_id,
        ).order_by(PersonalDebt.opened_on.desc(), PersonalDebt.id))]

    @app.put(prefix + "/{debt_id}", status_code=204)
    def save_debt(profile_id: str, debt_id: UUID, body: DebtInput, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        name = body.counterparty.strip()
        if not name or not valid_recorded_date(body.opened_on):
            raise HTTPException(422, "Enter a name and a valid loan date.")
        if body.due_on and not body.opened_on <= body.due_on <= date(2200, 12, 31):
            raise HTTPException(422, "Choose a due date on or after the loan date.")
        fields = (profile_id, str(debt_id))
        debt = db.get(PersonalDebt, fields)
        if debt is None:
            debt = PersonalDebt(profile_id=fields[0], id=fields[1])
            db.add(debt)
        elif debt.repayments:
            if debt.direction != body.direction or debt.currency != body.currency:
                raise HTTPException(409, "Keep the loan direction and currency while it has repayments.")
            if body.principal < debt.principal - balance(debt):
                raise HTTPException(409, "The original amount cannot be smaller than the total repaid.")
            if any(row.paid_on < body.opened_on for row in debt.repayments):
                raise HTTPException(422, "Choose a loan date on or before its first repayment.")
        debt.counterparty, debt.direction, debt.currency = name, body.direction, body.currency
        debt.principal, debt.opened_on, debt.due_on, debt.note = body.principal, body.opened_on, body.due_on, body.note.strip()
        db.commit()

    @app.delete(prefix + "/{debt_id}", status_code=204)
    def remove_debt(profile_id: str, debt_id: UUID, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        debt = db.get(PersonalDebt, (profile_id, str(debt_id)))
        if debt:
            db.delete(debt)
            db.commit()

    @app.put(prefix + "/{debt_id}/repayments/{repayment_id}", status_code=204)
    def save_repayment(profile_id: str, debt_id: UUID, repayment_id: UUID, body: RepaymentInput,
                       db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        key = str(repayment_id)
        debt = db.get(PersonalDebt, (profile_id, str(debt_id)))
        if not debt:
            raise HTTPException(404, "Debt not found.")
        if not valid_recorded_date(body.paid_on) or body.paid_on < debt.opened_on:
            raise HTTPException(422, "Choose a repayment date between the loan date and today.")
        if body.amount > balance(debt, excluding=key):
            raise HTTPException(409, "This repayment exceeds the outstanding balance.")
        repayment = next((row for row in debt.repayments if row.id == key), None)
        if repayment is None:
            repayment = DebtRepayment(id=key)
            debt.repayments.append(repayment)
        repayment.paid_on, repayment.amount, repayment.note = body.paid_on, body.amount, body.note.strip()
        db.commit()

    @app.delete(prefix + "/{debt_id}/repayments/{repayment_id}", status_code=204)
    def remove_repayment(profile_id: str, debt_id: UUID, repayment_id: UUID, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        repayment = db.get(DebtRepayment, (profile_id, str(debt_id), str(repayment_id)))
        if repayment:
            db.delete(repayment)
            db.commit()
