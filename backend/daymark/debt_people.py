from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, select, update

from .db import DebtPerson, DebtShare, PersonalDebt, User
from .security import lock_owned_profile, require_profile


class PersonInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: str | None = Field(default=None, max_length=320)


def person_name(name):
    normalized = " ".join(name.casefold().split())
    if not normalized or len(normalized) > 200:
        raise HTTPException(422, "Enter a person's name.")
    return normalized


def name_match(db, profile_id, name):
    return db.scalar(select(DebtPerson).where(DebtPerson.profile_id == profile_id,
                                              DebtPerson.normalized == person_name(name)))


def person_json(person, user):
    return {"id": person.id, "name": person.name, "linked": user is not None, "email": user.email if user else None}


def mount_debt_people(app, Database, ReadUser, WriteUser):
    prefix = "/api/profiles/{profile_id}/people"

    @app.get(prefix)
    def people(profile_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        return [person_json(person, linked) for person, linked in db.execute(
            select(DebtPerson, User).outerjoin(User, DebtPerson.user_id == User.id)
            .where(DebtPerson.profile_id == profile_id).order_by(DebtPerson.normalized, DebtPerson.id))]

    @app.put(prefix + "/{person_id}", status_code=204)
    def save_person(profile_id: str, person_id: UUID, body: PersonInput, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        key = str(person_id)
        normalized = person_name(body.name)
        duplicate = name_match(db, profile_id, body.name)
        if duplicate and duplicate.id != key:
            raise HTTPException(409, "There is already a person with that name. Choose the existing entry or use a distinguishing name.")
        person = db.get(DebtPerson, (profile_id, key))
        if person is None:
            person = DebtPerson(profile_id=profile_id, id=key)
        email = (body.email or "").strip().lower()
        if "email" in body.model_fields_set:
            linked = None
            if email:
                matches = list(db.scalars(select(User).where(
                    User.issuer == user.issuer, User.email == email, User.id != user.id,
                ).limit(2)))
                if len(matches) != 1:
                    raise HTTPException(404, "No other Daymark account has that verified email.")
                linked = matches[0].id
                if db.scalar(select(DebtPerson.id).where(DebtPerson.profile_id == profile_id, DebtPerson.id != key,
                                                         DebtPerson.user_id == linked)):
                    raise HTTPException(409, "That Daymark account is already linked to a person.")
            if person.user_id and person.user_id != linked:
                from .db import Reimbursement, ReimbursementShare
                debts = select(PersonalDebt.id).where(PersonalDebt.profile_id == profile_id, PersonalDebt.person_id == key)
                db.execute(delete(DebtShare).where(DebtShare.profile_id == profile_id, DebtShare.debt_id.in_(debts)))
                reimbursements = select(Reimbursement.id).where(Reimbursement.profile_id == profile_id,
                                                                 Reimbursement.person_id == key)
                db.execute(delete(ReimbursementShare).where(ReimbursementShare.profile_id == profile_id,
                                                            ReimbursementShare.reimbursement_id.in_(reimbursements)))
            person.user_id = linked
        person.name, person.normalized = body.name.strip(), normalized
        db.add(person)
        db.execute(update(PersonalDebt).where(PersonalDebt.profile_id == profile_id, PersonalDebt.person_id == key)
                   .values(counterparty=person.name))
        db.commit()
