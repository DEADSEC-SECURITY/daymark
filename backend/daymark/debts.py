from datetime import date, timedelta
from types import SimpleNamespace
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from .db import DebtDocument, DebtPerson, DebtRepayment, DebtShare, PersonalDebt, Profile, now
from .debt_interest import debt_totals
from .debt_people import name_match, person_name
from .security import lock_owned_profile, require_profile

MAX_DEBT_AMOUNT = 9_999_999_999


class DebtInput(BaseModel):
    counterparty: str = Field(min_length=1, max_length=100)
    person_id: UUID | None = None
    direction: Literal["lent", "borrowed"]
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    principal: int = Field(strict=True, gt=0, le=MAX_DEBT_AMOUNT)
    opened_on: date
    due_on: date | None = None
    interest_bps: int = Field(default=0, strict=True, ge=0, le=100_000)
    grace_through: date | None = None
    share: bool | None = None
    note: str = Field(default="", max_length=2000)


class RepaymentInput(BaseModel):
    paid_on: date
    amount: int = Field(strict=True, gt=0, le=MAX_DEBT_AMOUNT)
    note: str = Field(default="", max_length=1000)


def valid_recorded_date(day):
    return 1900 <= day.year and day <= (now() + timedelta(hours=14)).date()


def calculate(debt, repayments=None):
    try:
        return debt_totals(debt, now().date(), repayments)
    except ValueError as error:
        raise HTTPException(409, str(error)) from None


def debt_json(debt):
    return {"id": debt.id, "counterparty": debt.counterparty, "direction": debt.direction, "currency": debt.currency,
            "principal": debt.principal, "openedOn": debt.opened_on, "dueOn": debt.due_on,
            "interestBps": debt.interest_bps, "graceThrough": debt.grace_through, **calculate(debt)}


def mount_debt_routes(app, Database, ReadUser, WriteUser):
    prefix = "/api/profiles/{profile_id}/debts"

    @app.get(prefix)
    def list_debts(profile_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        shares = set(db.scalars(select(DebtShare.debt_id).where(DebtShare.profile_id == profile_id)))
        documents = {}
        for row in db.scalars(select(DebtDocument).where(DebtDocument.profile_id == profile_id).order_by(DebtDocument.name)):
            documents.setdefault(row.debt_id, []).append({"id": row.id, "name": row.name})
        return [{**debt_json(debt), "note": debt.note, "personId": debt.person_id, "shared": debt.id in shares,
                 "documents": documents.get(debt.id, [])} for debt in db.scalars(select(PersonalDebt).where(
            PersonalDebt.profile_id == profile_id,
        ).order_by(PersonalDebt.opened_on.desc(), PersonalDebt.id))]

    @app.get(prefix + "/shared")
    def list_shared(profile_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        rows = db.execute(select(DebtShare, PersonalDebt, Profile.name).join(
            PersonalDebt, (PersonalDebt.profile_id == DebtShare.profile_id) & (PersonalDebt.id == DebtShare.debt_id),
        ).join(Profile, Profile.id == DebtShare.profile_id).where(
            DebtShare.user_id == user.id,
        ).order_by(PersonalDebt.opened_on.desc(), PersonalDebt.id))
        result = []
        for share, debt, owner in rows:
            data = debt_json(debt)
            for repayment in data["repayments"]:
                repayment.pop("note")
            result.append({**data, "counterparty": owner, "direction": "borrowed" if debt.direction == "lent" else "lent",
                           "ownerProfileId": share.profile_id, "unread": share.seen_at is None})
        return result

    @app.put(prefix + "/shared/{owner_id}/{debt_id}/seen", status_code=204)
    def mark_seen(profile_id: str, owner_id: UUID, debt_id: UUID, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True)
        share = db.get(DebtShare, (str(owner_id), str(debt_id)))
        if not share or share.user_id != user.id:
            raise HTTPException(404, "Shared debt not found.")
        share.seen_at = now()
        db.commit()

    @app.put(prefix + "/{debt_id}", status_code=204)
    def save_debt(profile_id: str, debt_id: UUID, body: DebtInput, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        key = str(debt_id)
        fields = (profile_id, key)
        debt = db.get(PersonalDebt, fields)
        grace_through = debt.grace_through if debt and "grace_through" not in body.model_fields_set else body.grace_through
        interest_bps = debt.interest_bps if debt and "interest_bps" not in body.model_fields_set else body.interest_bps
        if not valid_recorded_date(body.opened_on):
            raise HTTPException(422, "Choose a valid loan date.")
        for day in (body.due_on, grace_through):
            if day and not body.opened_on <= day <= date(2200, 12, 31):
                raise HTTPException(422, "Choose due and grace dates on or after the loan date.")
        if body.person_id:
            person = db.get(DebtPerson, (profile_id, str(body.person_id)))
            if person is None:
                raise HTTPException(404, "Person not found.")
        else:
            person = name_match(db, profile_id, body.counterparty)
            if person is None:
                person = DebtPerson(profile_id=profile_id, name=body.counterparty.strip(), normalized=person_name(body.counterparty))
                db.add(person)
                db.flush()
        previous_person_id = debt.person_id if debt else None
        if debt is None:
            debt = PersonalDebt(profile_id=profile_id, id=key)
            db.add(debt)
        elif debt.repayments:
            if debt.direction != body.direction or debt.currency != body.currency:
                raise HTTPException(409, "Keep the loan direction and currency while it has repayments.")
            if any(row.paid_on < body.opened_on for row in debt.repayments):
                raise HTTPException(422, "Choose a loan date on or before its first repayment.")
        debt.counterparty, debt.direction, debt.currency = person.name, body.direction, body.currency
        debt.principal, debt.opened_on, debt.due_on, debt.note = body.principal, body.opened_on, body.due_on, body.note.strip()
        debt.person_id, debt.interest_bps, debt.grace_through = person.id, interest_bps, grace_through
        calculate(debt)
        share = db.get(DebtShare, fields)
        if body.share:
            if not person.user_id:
                raise HTTPException(422, "Link this person to a Daymark account before sharing.")
            if share is None:
                share = DebtShare(profile_id=profile_id, debt_id=key, user_id=person.user_id)
                db.add(share)
            share.user_id, share.seen_at = person.user_id, None
        elif share and (body.share is False or previous_person_id != person.id):
            db.delete(share)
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
        fields = (profile_id, str(debt_id))
        debt = db.get(PersonalDebt, fields)
        if not debt:
            raise HTTPException(404, "Debt not found.")
        if not valid_recorded_date(body.paid_on) or body.paid_on < debt.opened_on:
            raise HTTPException(422, "Choose a repayment date between the loan date and today.")
        proposed = [row for row in debt.repayments if row.id != key]
        proposed.append(SimpleNamespace(id=key, **body.model_dump()))
        calculate(debt, proposed)
        repayment = next((row for row in debt.repayments if row.id == key), None)
        if repayment is None:
            repayment = DebtRepayment(id=key)
            debt.repayments.append(repayment)
        repayment.paid_on, repayment.amount, repayment.note = body.paid_on, body.amount, body.note.strip()
        share = db.get(DebtShare, fields)
        if share:
            share.seen_at = None
        db.commit()

    @app.delete(prefix + "/{debt_id}/repayments/{repayment_id}", status_code=204)
    def remove_repayment(profile_id: str, debt_id: UUID, repayment_id: UUID, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        fields = (profile_id, str(debt_id))
        repayment = db.get(DebtRepayment, (*fields, str(repayment_id)))
        if repayment:
            share = db.get(DebtShare, fields)
            if share:
                share.seen_at = None
            db.delete(repayment)
            db.commit()
