"""Reconcile expected refunds without changing the underlying ledger entries."""

import re
from collections import Counter
from datetime import timedelta
from typing import Literal

from fastapi import HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import raiseload

from .db import Account, Category, ReimbursementTransaction, RefundExpectation, RefundMatch, Transaction
from .ledger import normalize
from .security import lock_owned_profile, require_profile

SEARCH_DAYS = 180
BADGE_SCAN = 50
STOP_WORDS = set("refund refunded refunds reversed reversal return returned credit adjustment pos debit card purchase "
                 "from online visa mastercard payment pending com net www corp inc ltd llc the of original "
                 "transaction unknown merchant store bank deposit payroll payment thank you cr auth adjustment".split())
REFUND_WORDS = {"refund", "refunds", "refunded", "return", "returned", "reversal", "reversed"}
NON_REFUND_PHRASES = ("payment thank you", "thank you payment", "card payment", "mobile deposit", "payroll")
NON_REFUND_CATEGORIES = {"INCOME_WAGES", "INCOME_UNEMPLOYMENT", "TRANSFER_IN", "LOAN_PAYMENTS_CREDIT_CARD_PAYMENT"}


class RefundInput(BaseModel):
    expected: int = Field(strict=True, gt=0)


class RefundDecision(BaseModel):
    action: Literal["link", "dismiss"]


def transaction(db, profile_id, transaction_id):
    row = db.scalar(select(Transaction).options(raiseload(Transaction.splits)).where(
        Transaction.profile_id == profile_id, Transaction.id == transaction_id,
    ))
    if row is None:
        raise HTTPException(404, "Transaction not found")
    return row


def purchase_eligible(db, row, *, allow_pending=False):
    category = db.get(Category, row.category_id) if row.category_id else None
    return (row.amount < 0 and (allow_pending or not row.pending)
            and not row.transfer and not (category and category.kind == "transfer"))


def can_link_credit(db, expense, credit):
    memo = normalize(credit.description[:500]) + " " + normalize(credit.merchant)
    category = db.get(Category, credit.category_id) if credit.category_id else None
    return (credit.profile_id == expense.profile_id and credit.currency == expense.currency
            and credit.amount > 0 and not credit.pending and not credit.transfer
            and not (category and category.kind == "transfer")
            and credit.plaid_detail not in NON_REFUND_CATEGORIES
            and credit.plaid_primary not in NON_REFUND_CATEGORIES
            and not any(label in memo for label in NON_REFUND_PHRASES))


def usable_credit(db, expense, credit):
    return (credit.account_id == expense.account_id and credit.date >= expense.date
            and can_link_credit(db, expense, credit))


def valid_match(db, expense, link, credit):
    if link.state == "confirmed":
        return can_link_credit(db, expense, credit)
    return usable_credit(db, expense, credit)


def brand_words(text):
    return [word for word in normalize(text[:500]).split() if word not in STOP_WORDS and any(ch.isalpha() for ch in word)]


def evidence(expense, credit, hint, remaining):
    names = {"".join(brand_words(value)) for value in
             (hint, expense.merchant_override, expense.merchant, expense.description) if value}
    names = {name for name in names if len(name) >= 4}
    merchant = credit.merchant_override or credit.merchant
    merchant_tokens = brand_words(merchant)
    statement_tokens = brand_words(credit.description)
    candidate_brands = {"".join(tokens[start:end]) for tokens in (merchant_tokens, statement_tokens)
                        for start in range(len(tokens)) for end in range(start + 1, min(start + 5, len(tokens) + 1))}
    if names & candidate_brands:
        return "exact" if credit.amount == remaining else "merchant"
    if credit.amount == remaining:
        return "amount"
    if REFUND_WORDS.intersection(normalize(credit.description[:500] + " " + merchant).split()):
        return "statement"
    return None


def matches(db, expense):
    return list(db.execute(select(RefundMatch, Transaction).join(Transaction, and_(
        Transaction.profile_id == RefundMatch.profile_id, Transaction.id == RefundMatch.credit_id,
    )).options(raiseload(Transaction.splits)).where(
        RefundMatch.profile_id == expense.profile_id, RefundMatch.expense_id == expense.id,
        RefundMatch.state != "dismissed",
    ).order_by(Transaction.date, Transaction.id)))


def validate_amount_change(db, entry, amount):
    """Keep a manual amount change consistent with existing refund tracking and links."""
    accounts = {entry.account_id}
    if amount < 0:
        tracking = db.get(RefundExpectation, (entry.profile_id, entry.id))
        if tracking:
            linked = sum(credit.amount for link, credit in matches(db, entry) if valid_match(db, entry, link, credit))
            if max(tracking.expected, linked) > -amount:
                raise HTTPException(422, "Adjust the expected refund or unlink refunds before reducing this purchase.")
    elif not entry.transfer:
        expense = db.scalar(select(Transaction).join(RefundMatch, and_(
            Transaction.profile_id == RefundMatch.profile_id, Transaction.id == RefundMatch.expense_id,
        )).options(raiseload(Transaction.splits)).where(
            RefundMatch.profile_id == entry.profile_id, RefundMatch.credit_id == entry.id,
            RefundMatch.state != "dismissed",
        ))
        if expense is not None:
            linked = sum(credit.amount for link, credit in matches(db, expense)
                         if credit.id != entry.id and valid_match(db, expense, link, credit))
            if linked + amount > -expense.amount:
                raise HTTPException(422, "This amount would make linked refunds exceed the original purchase.")
            accounts.add(expense.account_id)
    return accounts


def refund_credits(expense):
    return (select(Transaction).options(raiseload(Transaction.splits))
            .outerjoin(Category, and_(Category.profile_id == Transaction.profile_id, Category.id == Transaction.category_id))
            .where(Transaction.profile_id == expense.profile_id, Transaction.currency == expense.currency,
                   Transaction.amount > 0, Transaction.transfer.is_(False),
                   or_(Category.id.is_(None), Category.kind != "transfer"),
                   or_(Transaction.plaid_primary.is_(None), Transaction.plaid_primary.not_in(NON_REFUND_CATEGORIES)),
                   or_(Transaction.plaid_detail.is_(None), Transaction.plaid_detail.not_in(NON_REFUND_CATEGORIES)),
                   *(~field.icontains(phrase, autoescape=True)
                     for field in (Transaction.description, Transaction.merchant) for phrase in NON_REFUND_PHRASES)))


def posted_credits(expense):
    return refund_credits(expense).where(Transaction.pending.is_(False))


def credit_query(expense):
    return posted_credits(expense).where(Transaction.account_id == expense.account_id, Transaction.date >= expense.date)


def reimbursed_transactions(profile_id):
    return select(ReimbursementTransaction.transaction_id).where(ReimbursementTransaction.profile_id == profile_id)


def suggestions(db, expense, tracking, returned):
    remaining = tracking.expected - returned
    if not tracking.active or remaining <= 0 or not purchase_eligible(db, expense):
        return []
    blocked = select(RefundMatch.credit_id).where(
        RefundMatch.profile_id == expense.profile_id,
        or_(RefundMatch.state != "dismissed", RefundMatch.expense_id == expense.id),
    )
    credits = db.scalars(credit_query(expense).where(
        Transaction.amount <= -expense.amount - returned,
        Transaction.id.not_in(blocked),
        Transaction.id.not_in(reimbursed_transactions(expense.profile_id)),
    ).order_by(Transaction.date.desc(), Transaction.id))
    return [(credit, confidence) for credit in credits if usable_credit(db, expense, credit)
            and (confidence := evidence(expense, credit, tracking.merchant_hint, remaining))]


def reconcile_refunds(db, profile_id, account_ids):
    """Run under the profile write lock after importing ledger changes."""
    if not account_ids:
        return
    db.flush()
    scope = (RefundExpectation.profile_id == profile_id, Transaction.account_id.in_(account_ids))
    expectations = db.execute(select(RefundExpectation, Transaction).join(Transaction, and_(
        Transaction.profile_id == RefundExpectation.profile_id, Transaction.id == RefundExpectation.expense_id,
    )).options(raiseload(Transaction.splits)).where(*scope)).all()
    unique = []
    competing = Counter()
    for tracking, expense in expectations:
        linked = matches(db, expense)
        if not purchase_eligible(db, expense):
            for link, _ in linked:
                db.delete(link)
            continue
        valid = []
        for link, credit in linked:
            if valid_match(db, expense, link, credit):
                valid.append(credit)
            else:
                db.delete(link)
        db.flush()
        options = suggestions(db, expense, tracking, sum(credit.amount for credit in valid))
        competing.update(credit.id for credit, confidence in options if confidence != "statement")
        exact = [credit for credit, confidence in options
                 if confidence == "exact" and credit.date <= expense.date + timedelta(days=SEARCH_DAYS)]
        if len(exact) == 1:
            unique.append((expense.id, exact[0].id))
    for expense_id, credit_id in unique:
        if competing[credit_id] == 1:
            db.add(RefundMatch(profile_id=profile_id, expense_id=expense_id, credit_id=credit_id, state="automatic"))


def summary(row):
    return {"id": row.id, "merchant": row.merchant_override or row.merchant, "date": row.date,
            "amount": row.amount, "currency": row.currency}


def compact_merchant(column):
    for separator in " -._":
        column = func.replace(column, separator, "")
    return column


def available_credits(db, expense, query, offset, limit):
    returned = sum(credit.amount for link, credit in matches(db, expense) if valid_match(db, expense, link, credit))
    linked = select(RefundMatch.credit_id).where(
        RefundMatch.profile_id == expense.profile_id, RefundMatch.state != "dismissed",
    )
    credits = refund_credits(expense).add_columns(Account).join(Account, and_(
        Account.profile_id == Transaction.profile_id, Account.id == Transaction.account_id,
    )).where(Transaction.id.not_in(linked), Transaction.id.not_in(reimbursed_transactions(expense.profile_id)),
             Transaction.amount <= -expense.amount - returned)
    term = query.strip()
    similar = False
    if term:
        merchants = (Transaction.merchant, Transaction.merchant_override, Transaction.description)
        filters = [column.icontains(term, autoescape=True) for column in (*merchants, Account.name, Account.nickname)]
        amount = re.fullmatch(r"\+?\$?([0-9,]{1,18})(?:\.([0-9]{1,2}))?", term)
        if amount and (whole := amount[1].replace(",", "")):
            cents = int(whole) * 100 + int((amount[2] or "").ljust(2, "0"))
            if cents <= -expense.amount - returned:
                filters.append(Transaction.amount == cents)
        compact = re.sub(r"[ ._-]+", "", term)
        if compact.isalpha() and len(compact) >= 3:
            filters.extend(compact_merchant(column).icontains(compact, autoescape=True) for column in merchants)
        exact = credits.where(or_(*filters))
        if compact.isalpha() and len(compact) >= 4 and not db.scalar(select(exact.exists())):
            prefix = compact[:3]
            credits = credits.where(or_(*(column.istartswith(prefix, autoescape=True) for column in merchants)))
            similar = True
        else:
            credits = exact
    rows = db.execute(credits.order_by(Transaction.date.desc(), Transaction.id).offset(offset).limit(limit + 1)).all()
    return {"rows": [{**summary(credit), "accountName": account.nickname or account.name,
                      "description": credit.description[:160], "pending": credit.pending} for credit, account in rows[:limit]],
            "similar": similar,
            "nextOffset": offset + limit if len(rows) > limit else None}


def tracked_state(db, expense, tracking):
    linked = [(link, credit) for link, credit in matches(db, expense) if valid_match(db, expense, link, credit)]
    returned = sum(credit.amount for _, credit in linked)
    candidates = suggestions(db, expense, tracking, returned)
    order = {"exact": 0, "merchant": 1, "amount": 2, "statement": 3}
    candidates.sort(key=lambda item: (order[item[1]], -item[0].date.toordinal(), item[0].id))
    return linked, returned, candidates[:8]


def refund_state(db, row):
    if row.amount > 0:
        result = db.execute(select(Transaction, RefundMatch).options(raiseload(Transaction.splits)).join(RefundMatch, and_(
            RefundMatch.profile_id == Transaction.profile_id, RefundMatch.expense_id == Transaction.id,
        )).where(RefundMatch.profile_id == row.profile_id, RefundMatch.credit_id == row.id,
                 RefundMatch.state != "dismissed")).one_or_none()
        if result is None:
            return {"original": None}
        original, link = result
        return {"original": summary(original) if valid_match(db, original, link, row) and purchase_eligible(db, original) else None}
    tracking = db.get(RefundExpectation, (row.profile_id, row.id))
    eligible = purchase_eligible(db, row, allow_pending=True)
    if not tracking or not eligible:
        return {"eligible": eligible, "tracking": None}
    linked, returned, candidates = tracked_state(db, row, tracking)
    return {"eligible": True, "tracking": {"expected": tracking.expected, "active": tracking.active,
            "returned": returned, "remaining": max(0, tracking.expected - returned),
            "credits": [{**summary(credit), "linkedBy": link.state} for link, credit in linked],
            "candidates": [{**summary(credit), "reason": confidence} for credit, confidence in candidates]}}


def ledger_refunds(db, profile_id, rows):
    """Summarize refund tracking for one page of ledger rows, keyed by transaction ID."""
    page = {row.id for row in rows}
    credits = {row.id: row for row in rows if row.amount > 0 and not row.pending and not row.transfer}
    badges = {}
    purchase = and_(Transaction.profile_id == RefundMatch.profile_id, Transaction.id == RefundMatch.expense_id)
    for link, original in db.execute(select(RefundMatch, Transaction).join(Transaction, purchase)
                                     .options(raiseload(Transaction.splits)).where(
            RefundMatch.profile_id == profile_id, RefundMatch.credit_id.in_(list(credits)),
            RefundMatch.state != "dismissed")) if credits else ():
        if valid_match(db, original, link, credits[link.credit_id]) and purchase_eligible(db, original):
            badges[link.credit_id] = {"status": "linked"}
    tracked = select(RefundExpectation, Transaction).join(Transaction, and_(
        Transaction.profile_id == RefundExpectation.profile_id, Transaction.id == RefundExpectation.expense_id,
    )).options(raiseload(Transaction.splits)).where(RefundExpectation.profile_id == profile_id)
    found = list(db.execute(tracked.where(RefundExpectation.expense_id.in_(list(page)))))
    unlinked = [row for row in credits.values() if row.id not in badges]
    if unlinked:
        found += db.execute(tracked.where(
            RefundExpectation.active, RefundExpectation.expense_id.not_in(list(page)),
            Transaction.account_id.in_({row.account_id for row in unlinked}),
            Transaction.date <= max(row.date for row in unlinked),
        ).order_by(Transaction.date.desc(), Transaction.id).limit(BADGE_SCAN))
    for tracking, expense in found:
        if not purchase_eligible(db, expense, allow_pending=True):
            continue
        _, returned, candidates = tracked_state(db, expense, tracking)
        if expense.id in page:
            remaining = max(0, tracking.expected - returned)
            badges[expense.id] = {"status": "due" if remaining and tracking.active else "paused" if remaining else "refunded",
                                  "remaining": remaining, "matches": len(candidates)}
        for credit, _ in candidates:
            if credit.id in credits:
                badges.setdefault(credit.id, {"status": "possible"})
    return badges


def mount_refunds(app, Database, ReadUser, WriteUser):
    path = "/api/profiles/{profile_id}/transactions/{transaction_id}/refund"

    @app.get(path)
    def read(profile_id: str, transaction_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        return refund_state(db, transaction(db, profile_id, transaction_id))

    @app.put(path)
    def track(profile_id: str, transaction_id: str, body: RefundInput, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        row = transaction(db, profile_id, transaction_id)
        if not purchase_eligible(db, row, allow_pending=True) or body.expected > -row.amount:
            raise HTTPException(422, "Enter a refund amount up to the purchase total.")
        if db.get(ReimbursementTransaction, (profile_id, transaction_id)):
            raise HTTPException(409, "This purchase is already tracked as a reimbursement.")
        tracking = db.get(RefundExpectation, (profile_id, transaction_id))
        if tracking is None:
            tracking = RefundExpectation(profile_id=profile_id, expense_id=transaction_id)
            db.add(tracking)
        tracking.expected, tracking.active = body.expected, True
        reconcile_refunds(db, profile_id, {row.account_id})
        db.commit()
        return refund_state(db, row)

    @app.delete(path, status_code=204)
    def stop(profile_id: str, transaction_id: str, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        tracking = db.get(RefundExpectation, (profile_id, transaction_id))
        if tracking:
            tracking.active = False
        db.commit()

    @app.get(path + "/credits")
    def find_credits(profile_id: str, transaction_id: str, db: Database, user: ReadUser,
                     query: str = Query("", max_length=120), offset: int = Query(0, ge=0),
                     limit: int = Query(30, ge=1, le=100)):
        require_profile(db, user, profile_id, owner=True)
        expense = transaction(db, profile_id, transaction_id)
        tracking = db.get(RefundExpectation, (profile_id, transaction_id))
        if tracking is None or not purchase_eligible(db, expense):
            raise HTTPException(404, "Tracked purchase not found.")
        return available_credits(db, expense, query, offset, limit)

    @app.put(path + "/matches/{credit_id}")
    def decide(profile_id: str, transaction_id: str, credit_id: str, body: RefundDecision, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        expense = transaction(db, profile_id, transaction_id)
        tracking = db.get(RefundExpectation, (profile_id, transaction_id))
        if tracking is None or not purchase_eligible(db, expense):
            raise HTTPException(404, "Tracked purchase not found.")
        link = db.get(RefundMatch, (profile_id, transaction_id, credit_id))
        if body.action == "link" and (link is None or link.state == "dismissed"):
            if db.get(ReimbursementTransaction, (profile_id, credit_id)):
                raise HTTPException(409, "This credit is already linked to a reimbursement.")
            credit = db.scalar(posted_credits(expense).where(Transaction.id == credit_id))
            if credit is None or not can_link_credit(db, expense, credit):
                raise HTTPException(422, "Choose a posted refund credit in the same currency.")
            existing = db.scalar(select(RefundMatch.expense_id).where(
                RefundMatch.profile_id == profile_id, RefundMatch.credit_id == credit_id, RefundMatch.state != "dismissed",
            ))
            if existing is not None:
                raise HTTPException(409, "This credit is already linked to another purchase.")
            returned = sum(row.amount for match, row in matches(db, expense) if valid_match(db, expense, match, row))
            if credit.amount + returned > -expense.amount:
                raise HTTPException(422, "The linked refunds would exceed the original purchase.")
        if link is None:
            transaction(db, profile_id, credit_id)
            link = RefundMatch(profile_id=profile_id, expense_id=transaction_id, credit_id=credit_id)
            db.add(link)
        if body.action == "dismiss":
            link.state = "dismissed"
        elif link.state != "automatic":
            link.state = "confirmed"
        db.commit()
        return refund_state(db, expense)
