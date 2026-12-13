from collections import defaultdict
from datetime import date, timedelta
from uuid import UUID

from fastapi import HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import raiseload

from .db import (Account, BankItem, DebtPerson, Profile, Reimbursement, ReimbursementDismissal,
                 ReimbursementShare, ReimbursementTransaction, RefundExpectation, RefundMatch, Transaction)
from .debt_people import name_match, person_name
from .ledger import normalize
from .refunds import purchase_eligible, summary
from .security import lock_owned_profile, require_profile


EARLY_PAYMENT_WINDOW = timedelta(days=7)
BADGE_SCAN = 12


class ReimbursementInput(BaseModel):
    purchases: list[UUID] = Field(min_length=1, max_length=50)
    person_id: UUID | None = None
    person_name: str = Field(default="", max_length=100)
    expected: int | None = Field(default=None, strict=True, gt=0, le=999_999_999_999)


class ReimbursementUpdate(BaseModel):
    person_id: UUID | None = None
    person_name: str = Field(default="", max_length=100)
    expected: int | None = Field(default=None, strict=True, gt=0, le=999_999_999_999)


class ShareInput(BaseModel):
    enabled: bool


def amount_tolerance(target):
    return min(1000, max(25, target // 20))


def ledger_reimbursements(db, profile_id, rows):
    """Summarize reimbursement tracking for one page of ledger rows, keyed by transaction ID."""
    if not rows:
        return {}
    links = {transaction_id: (group, role) for transaction_id, group, role in db.execute(
        select(ReimbursementTransaction.transaction_id, ReimbursementTransaction.reimbursement_id,
               ReimbursementTransaction.role).where(
            ReimbursementTransaction.profile_id == profile_id,
            ReimbursementTransaction.transaction_id.in_([row.id for row in rows]),
        ))}
    credits = [row for row in rows if row.amount > 0 and not row.pending and row.id not in links]
    with_person = select(Reimbursement, DebtPerson).join(DebtPerson, and_(
        Reimbursement.profile_id == DebtPerson.profile_id, Reimbursement.person_id == DebtPerson.id,
    )).where(Reimbursement.profile_id == profile_id)
    groups = {group.id: (group, person) for group, person in db.execute(
        with_person.where(Reimbursement.id.in_({group for group, _ in links.values()})))} if links else {}
    if credits:
        # Open reimbursements away from this page can still be waiting on a payment that is on it.
        for group, person in db.execute(with_person.where(Reimbursement.id.not_in(list(groups)))
                                        .order_by(Reimbursement.created_at.desc(), Reimbursement.id).limit(50)):
            groups[group.id] = (group, person)
    recorded = recorded_rows(db, profile_id, list(groups))
    details = {key: reimbursement_json(group, person, recorded.get(key, [])) for key, (group, person) in groups.items()}
    badges = {}
    for transaction_id, (key, role) in links.items():
        if role == "payment":
            badges[transaction_id] = {"id": key, "role": role, "status": "linked"}
        else:
            remaining = details[key]["remaining"]
            badges[transaction_id] = {"id": key, "role": role, "status": "due" if remaining else "reimbursed",
                                      "remaining": remaining}
    scanned = 0
    for key, data in details.items():
        if scanned == BADGE_SCAN or not credits:
            break
        target = data["remaining"]
        if not target or not data["purchases"]:
            continue
        group = groups[key][0]
        earliest = max(min(row["date"] for row in data["purchases"]), date.min + EARLY_PAYMENT_WINDOW) - EARLY_PAYMENT_WINDOW
        if not any(row.currency == group.currency and row.date >= earliest
                   and abs(row.amount - target) <= amount_tolerance(target) for row in credits):
            continue
        scanned += 1
        for candidate in candidate_credits(db, group, data, ""):
            if not candidate["pending"] and any(row.id == candidate["id"] for row in credits):
                badges.setdefault(candidate["id"], {"id": key, "role": "possible", "status": "possible"})
    return badges


def recorded_rows(db, profile_id, group_ids):
    if not group_ids:
        return {}
    result = defaultdict(list)
    tx_link = and_(Transaction.profile_id == ReimbursementTransaction.profile_id,
                   Transaction.id == ReimbursementTransaction.transaction_id)
    for link, row in db.execute(select(ReimbursementTransaction, Transaction).join(Transaction, tx_link)
            .options(raiseload(Transaction.splits)).where(
                ReimbursementTransaction.profile_id == profile_id,
                ReimbursementTransaction.reimbursement_id.in_(group_ids),
            ).order_by(Transaction.date, Transaction.id)):
        result[link.reimbursement_id].append((link.role, row))
    return result


def reconcile_pending_purchases(db, profile_id, changed, cancelled):
    """Adjust once per group, even when several authorizations change in one sync."""
    before = {}
    groups = set()
    refunds = {tracker.expense_id: tracker for tracker in db.scalars(select(RefundExpectation).where(
        RefundExpectation.profile_id == profile_id, RefundExpectation.expense_id.in_(changed.keys())))}
    links = {link.transaction_id: link for link in db.scalars(select(ReimbursementTransaction).where(
        ReimbursementTransaction.profile_id == profile_id, ReimbursementTransaction.role == "purchase",
        ReimbursementTransaction.transaction_id.in_(changed.keys())))}
    for key in refunds.keys() | links.keys():
        cost, row = changed[key]
        refund, link = refunds.get(key), links.get(key)
        if row.id != key:
            # Both records were imported before the bank identified the pending predecessor.
            if db.get(RefundExpectation, (profile_id, row.id)) or db.get(ReimbursementTransaction, (profile_id, row.id)):
                continue
            if refund:
                refund.expense_id = row.id
            if link:
                link.transaction_id = row.id
        if refund and row.id not in cancelled and row.amount < 0:
            refund.expected = -row.amount if refund.expected == cost else min(refund.expected, -row.amount)
        if link:
            before[row.id] = cost
            groups.add(link.reimbursement_id)
    if not groups:
        return
    db.flush()
    for group_id, rows in recorded_rows(db, profile_id, groups).items():
        group = db.get(Reimbursement, (profile_id, group_id))
        purchases = [row for role, row in rows if role == "purchase"]
        old_total = sum(before.get(row.id, -row.amount) for row in purchases)
        total = sum(-row.amount for row in purchases if row.id not in cancelled)
        if total > 0:
            group.expected = total if group.expected == old_total else min(group.expected, total)
        elif not any(role == "payment" for role, _ in rows):
            # An expired authorization with no remaining purchases must not keep generating reminders.
            db.delete(group)


def reimbursement_json(group, person, rows):
    purchases = [{**summary(row), "pending": row.pending} for role, row in rows if role == "purchase"]
    payments = [{**summary(row), "pending": row.pending} for role, row in rows if role == "payment"]
    received = sum(row["amount"] for row in payments if not row["pending"] and row["amount"] > 0
                   and row["currency"] == group.currency)
    return {"id": group.id, "person": person.name, "personId": person.id, "currency": group.currency,
            "expected": group.expected, "received": received, "remaining": max(0, group.expected - received),
            "purchases": purchases, "payments": payments}


def get_group(db, profile_id, group_id):
    group = db.get(Reimbursement, (profile_id, str(group_id)))
    if group is None:
        raise HTTPException(404, "Reimbursement not found.")
    return group


def group_data(db, group):
    person = db.get(DebtPerson, (group.profile_id, group.person_id))
    rows = recorded_rows(db, group.profile_id, [group.id]).get(group.id, [])
    share = db.get(ReimbursementShare, (group.profile_id, group.id))
    return {**reimbursement_json(group, person, rows), "canShare": bool(person.user_id),
            "shared": bool(share and share.user_id == person.user_id)}


def validate_reimbursed_purchase_amount(db, entry, amount):
    link = db.get(ReimbursementTransaction, (entry.profile_id, entry.id))
    if link is None or link.role != "purchase":
        return
    group = get_group(db, entry.profile_id, link.reimbursement_id)
    rows = recorded_rows(db, entry.profile_id, [group.id]).get(group.id, [])
    total = -amount + sum(-row.amount for role, row in rows if role == "purchase" and row.id != entry.id)
    if total < group.expected:
        raise HTTPException(422, "Adjust the reimbursement before reducing the purchase total below the amount expected.")


def resolve_person(db, profile_id, person_id, name):
    if person_id:
        person = db.get(DebtPerson, (profile_id, str(person_id)))
        if person is None:
            raise HTTPException(404, "Person not found.")
        return person
    if not name.strip():
        raise HTTPException(422, "Choose a person or enter their name.")
    person = name_match(db, profile_id, name)
    if person is None:
        person = DebtPerson(profile_id=profile_id, name=name.strip(), normalized=person_name(name))
        db.add(person)
        db.flush()
    return person


def candidate_credits(db, group, data, query):
    if not data["purchases"] or not data["remaining"]:
        return []
    source = Transaction
    blocked = select(ReimbursementTransaction.transaction_id).where(ReimbursementTransaction.profile_id == group.profile_id)
    refunded = select(RefundMatch.credit_id).where(RefundMatch.profile_id == group.profile_id, RefundMatch.state != "dismissed")
    credits = (select(source, Account, BankItem.institution)
               .join(Account, and_(source.profile_id == Account.profile_id, source.account_id == Account.id))
               .join(BankItem, and_(source.profile_id == BankItem.profile_id, source.item_id == BankItem.id)))
    credits = credits.options(raiseload(source.splits)).where(
        source.profile_id == group.profile_id, source.currency == group.currency, source.amount > 0,
        source.id.not_in(blocked), source.id.not_in(refunded),
    )
    target = data["remaining"]
    if query:
        number = query.lstrip("+$").replace(",", "")
        whole, dot, fraction = number.partition(".")
        if whole.isascii() and whole.isdigit() and len(whole) <= 10 and (
                not dot or (fraction.isascii() and fraction.isdigit() and len(fraction) <= 2)):
            credits = credits.where(source.amount == int(whole) * 100 + int(fraction.ljust(2, "0")))
        else:
            fields = (source.merchant, source.merchant_override, source.description,
                      Account.name, Account.nickname, BankItem.institution)
            credits = credits.where(or_(*(field.icontains(query, autoescape=True) for field in fields)))
        credits = credits.order_by(source.date.desc(), source.pending, source.id)
    else:
        first_purchase = min(row["date"] for row in data["purchases"])
        earliest = max(first_purchase, date.min + EARLY_PAYMENT_WINDOW) - EARLY_PAYMENT_WINDOW
        tolerance = amount_tolerance(target)
        # A dismissed payment stops being suggested, yet a search still finds it.
        dismissed = select(ReimbursementDismissal.transaction_id).where(
            ReimbursementDismissal.profile_id == group.profile_id, ReimbursementDismissal.reimbursement_id == group.id)
        credits = credits.where(
            source.date >= earliest, source.amount.between(target - tolerance, target + tolerance),
            source.id.not_in(dismissed),
        ).order_by(source.pending, func.abs(source.amount - target), source.date.desc(), source.id)
    rows = db.execute(credits.limit(30)).all()
    if not query:
        name = normalize(data["person"])
        rows.sort(key=lambda pair: not (name and name in normalize(pair[0].merchant + " " + pair[0].description)))
    return [{**summary(row), "accountName": account.nickname or account.name, "institution": institution,
             "description": row.description[:160], "pending": row.pending}
            for row, account, institution in rows[:30 if query else 8]]


def list_reimbursements(db, profile_id):
    groups = db.execute(select(Reimbursement, DebtPerson).join(DebtPerson, and_(
        Reimbursement.profile_id == DebtPerson.profile_id, Reimbursement.person_id == DebtPerson.id,
    )).where(Reimbursement.profile_id == profile_id).order_by(Reimbursement.created_at.desc(), Reimbursement.id)).all()
    rows = recorded_rows(db, profile_id, [group.id for group, _ in groups])
    return [reimbursement_json(group, person, rows.get(group.id, [])) for group, person in groups]


def mount_reimbursements(app, Database, ReadUser, WriteUser):
    prefix = "/api/profiles/{profile_id}/reimbursements"

    @app.get(prefix)
    def list_groups(profile_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        return list_reimbursements(db, profile_id)

    @app.get(prefix + "/shared")
    def shared_reimbursements(profile_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        shares = db.execute(select(Reimbursement, DebtPerson, Profile.name)
            .join(ReimbursementShare, and_(ReimbursementShare.profile_id == Reimbursement.profile_id,
                                           ReimbursementShare.reimbursement_id == Reimbursement.id))
            .join(DebtPerson, and_(DebtPerson.profile_id == Reimbursement.profile_id,
                                   DebtPerson.id == Reimbursement.person_id))
            .join(Profile, Profile.id == Reimbursement.profile_id)
            .where(ReimbursementShare.user_id == user.id, DebtPerson.user_id == user.id)
            .order_by(Reimbursement.created_at.desc(), Reimbursement.id))
        result = []
        for group, person, owner in shares:
            rows = recorded_rows(db, group.profile_id, [group.id]).get(group.id, [])
            data = reimbursement_json(group, person, rows)
            result.append({key: data[key] for key in ("currency", "expected", "received", "remaining")}
                          | {"id": f"{group.profile_id}/{group.id}", "owner": owner, "createdOn": group.created_at.date()})
        return result

    @app.put(prefix + "/{group_id}/share", status_code=204)
    def change_share(profile_id: str, group_id: UUID, body: ShareInput, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        group = get_group(db, profile_id, group_id)
        recipient = db.get(DebtPerson, (profile_id, group.person_id))
        share = db.get(ReimbursementShare, (profile_id, group.id))
        if body.enabled:
            if not recipient.user_id:
                raise HTTPException(422, "Link this person to a Daymark account before sharing.")
            if share is None:
                share = ReimbursementShare(profile_id=profile_id, reimbursement_id=group.id)
                db.add(share)
            share.user_id = recipient.user_id
        elif share:
            db.delete(share)
        db.commit()

    @app.put(prefix + "/{group_id}", status_code=201)
    def create(profile_id: str, group_id: UUID, body: ReimbursementInput, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        group = db.get(Reimbursement, (profile_id, str(group_id)))
        if group is not None:
            return group_data(db, group)
        ids = {str(key) for key in body.purchases}
        purchases = db.scalars(select(Transaction).options(raiseload(Transaction.splits)).where(
            Transaction.profile_id == profile_id, Transaction.id.in_(ids),
        )).all()
        if len(purchases) != len(ids) or any(not purchase_eligible(db, row, allow_pending=True) for row in purchases):
            raise HTTPException(422, "Choose purchases from this profile that are not transfers.")
        if len({row.currency for row in purchases}) != 1:
            raise HTTPException(422, "Choose purchases in the same currency.")
        if db.scalar(select(ReimbursementTransaction.transaction_id).where(
                ReimbursementTransaction.profile_id == profile_id, ReimbursementTransaction.transaction_id.in_(ids)).limit(1)):
            raise HTTPException(409, "A selected purchase is already on a reimbursement.")
        if db.scalar(select(RefundExpectation.expense_id).where(
                RefundExpectation.profile_id == profile_id, RefundExpectation.expense_id.in_(ids)).limit(1)):
            raise HTTPException(409, "A selected purchase is already tracked as a refund.")
        total = -sum(row.amount for row in purchases)
        expected = body.expected or total
        if expected > total:
            raise HTTPException(422, "Enter an expected amount up to the purchase total.")
        person = resolve_person(db, profile_id, body.person_id, body.person_name)
        group = Reimbursement(profile_id=profile_id, id=str(group_id), person_id=person.id,
                              currency=purchases[0].currency, expected=expected)
        db.add(group)
        db.flush()
        db.add_all(ReimbursementTransaction(profile_id=profile_id, reimbursement_id=group.id,
                                           transaction_id=key, role="purchase") for key in ids)
        db.commit()
        return group_data(db, group)

    @app.get(prefix + "/{group_id}")
    def read(profile_id: str, group_id: UUID, db: Database, user: ReadUser, query: str = Query("", max_length=120)):
        require_profile(db, user, profile_id, owner=True)
        group = get_group(db, profile_id, group_id)
        data = group_data(db, group)
        return {**data, "candidates": candidate_credits(db, group, data, query.strip())}

    @app.patch(prefix + "/{group_id}")
    def update(profile_id: str, group_id: UUID, body: ReimbursementUpdate, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        group = get_group(db, profile_id, group_id)
        if body.person_id or body.person_name.strip():
            person = resolve_person(db, profile_id, body.person_id, body.person_name)
            if person.id != group.person_id:
                share = db.get(ReimbursementShare, (profile_id, group.id))
                if share:
                    db.delete(share)
                group.person_id = person.id
        if body.expected is not None:
            rows = recorded_rows(db, profile_id, [group.id]).get(group.id, [])
            total = -sum(row.amount for role, row in rows if role == "purchase")
            if rows and body.expected > total:
                raise HTTPException(422, "Enter an expected amount up to the purchase total.")
            group.expected = body.expected
        db.commit()
        return group_data(db, group)

    @app.put(prefix + "/{group_id}/dismissals/{transaction_id}", status_code=204)
    def dismiss_payment(profile_id: str, group_id: UUID, transaction_id: UUID, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        group = get_group(db, profile_id, group_id)
        key = (profile_id, group.id, str(transaction_id))
        if db.get(ReimbursementDismissal, key) is not None:
            return
        if db.scalar(select(Transaction.id).where(Transaction.profile_id == profile_id, Transaction.id == key[2],
                                                  Transaction.amount > 0)) is None:
            raise HTTPException(404, "Payment not found.")
        db.add(ReimbursementDismissal(profile_id=profile_id, reimbursement_id=group.id, transaction_id=key[2]))
        db.commit()

    @app.put(prefix + "/{group_id}/payments/{transaction_id}", status_code=204)
    def link_payment(profile_id: str, group_id: UUID, transaction_id: UUID, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        group = get_group(db, profile_id, group_id)
        key = str(transaction_id)
        linked = db.get(ReimbursementTransaction, (profile_id, key))
        if linked is not None:
            if linked.role == "payment" and linked.reimbursement_id == group.id:
                return
            raise HTTPException(409, "This transaction already belongs to a reimbursement.")
        data = group_data(db, group)
        credit = db.scalar(select(Transaction).options(raiseload(Transaction.splits)).where(
            Transaction.profile_id == profile_id, Transaction.id == key, Transaction.amount > 0,
            Transaction.currency == group.currency, Transaction.pending.is_(False),
        ))
        if credit is None or not data["remaining"] or not data["purchases"]:
            raise HTTPException(422, "Choose a posted incoming payment in the reimbursement currency.")
        if db.scalar(select(RefundMatch.credit_id).where(RefundMatch.profile_id == profile_id,
                                                        RefundMatch.credit_id == key, RefundMatch.state != "dismissed")):
            raise HTTPException(409, "This payment is already linked to a refund.")
        dismissal = db.get(ReimbursementDismissal, (profile_id, group.id, key))
        if dismissal is not None:
            db.delete(dismissal)
        db.add(ReimbursementTransaction(profile_id=profile_id, reimbursement_id=group.id,
                                        transaction_id=key, role="payment"))
        db.commit()

    @app.delete(prefix + "/{group_id}/payments/{transaction_id}", status_code=204)
    def unlink_payment(profile_id: str, group_id: UUID, transaction_id: UUID, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        group = get_group(db, profile_id, group_id)
        link = db.get(ReimbursementTransaction, (profile_id, str(transaction_id)))
        if link and link.reimbursement_id == group.id and link.role == "payment":
            db.delete(link)
            db.commit()

    @app.delete(prefix + "/{group_id}", status_code=204)
    def stop(profile_id: str, group_id: UUID, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        db.delete(get_group(db, profile_id, group_id))
        db.commit()
