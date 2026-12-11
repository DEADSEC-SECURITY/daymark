from datetime import date, timedelta
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update

from .db import MANUAL_ENTRY_PREFIX, MANUAL_SOURCE, Account, BalanceSnapshot, BankItem, Category, ReimbursementTransaction, Transaction, now
from .fx import primary_conversion
from .ledger import account_json, classify, find_category, profile_rules, provider_categories, transaction_json
from .security import lock_owned_profile


MAX_ENTRY_AMOUNT = 9_999_999_999
MAX_ACCOUNT_BALANCE = 999_999_999_999


class ManualAccountInput(BaseModel):
    request_id: UUID
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["other", "checking", "savings", "investment", "crypto", "credit", "loan"]
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    opening_date: date
    opening_balance: int = Field(strict=True, ge=-MAX_ENTRY_AMOUNT, le=MAX_ENTRY_AMOUNT)


class ManualEntryInput(BaseModel):
    request_id: UUID
    kind: Literal["deposit", "withdrawal", "expense", "income"]
    date: date
    amount: int = Field(strict=True, gt=0, le=MAX_ENTRY_AMOUNT)
    description: str = Field(min_length=1, max_length=120)
    category_id: str | None = Field(default=None, max_length=36)
    note: str = Field(default="", max_length=2000)


class ManualAmountInput(BaseModel):
    amount: int = Field(strict=True, gt=0, le=MAX_ENTRY_AMOUNT)


def manual_history(profile_id, account_id):
    return (
        BalanceSnapshot.profile_id == profile_id,
        BalanceSnapshot.account_id == account_id,
        BalanceSnapshot.source == MANUAL_SOURCE,
    )


def opening_dates(db, profile_id, account_ids):
    return dict(db.execute(select(BalanceSnapshot.account_id, func.min(BalanceSnapshot.date)).where(
        BalanceSnapshot.profile_id == profile_id, BalanceSnapshot.account_id.in_(account_ids),
        BalanceSnapshot.source == MANUAL_SOURCE,
    ).group_by(BalanceSnapshot.account_id)).all())


def valid_date(day):
    # Calendar dates are local to the browser. Allow today in the easternmost time zone.
    return 1900 <= day.year and day <= (now() + timedelta(hours=14)).date()


def apply_balance_change(db, account, day, amount):
    history = manual_history(account.profile_id, account.id)
    previous = db.scalar(select(BalanceSnapshot).where(
        *history, BalanceSnapshot.date <= day,
    ).order_by(BalanceSnapshot.date.desc()).limit(1))
    if not previous:
        raise HTTPException(422, "Choose a date on or after the account's opening date.")
    highest, lowest = db.execute(select(func.max(BalanceSnapshot.balance), func.min(BalanceSnapshot.balance)).where(
        *history, BalanceSnapshot.date > day,
    )).one()
    if any(abs(value + amount) > MAX_ACCOUNT_BALANCE for value in (previous.balance, highest, lowest)
           if value is not None):
        raise HTTPException(422, "This entry would exceed the supported balance.")

    db.execute(update(BalanceSnapshot).where(*history, BalanceSnapshot.date >= day)
               .values(balance=BalanceSnapshot.balance + amount)
               .execution_options(synchronize_session=False))
    if previous.date != day:
        closing = db.get(BalanceSnapshot, (account.profile_id, account.id, day))
        if closing is None:
            db.add(BalanceSnapshot(profile_id=account.profile_id, account_id=account.id, date=day,
                                   balance=previous.balance + amount, currency=account.currency, source=MANUAL_SOURCE))
        else:
            closing.balance, closing.currency, closing.source = previous.balance + amount, account.currency, MANUAL_SOURCE
    account.balance += amount


def assign_category(db, entry, body):
    expected = "transfer" if entry.transfer else body.kind
    choices = select(Category.id).where(Category.profile_id == entry.profile_id, Category.kind == expected,
                                        Category.archived_at.is_(None), Category.group.is_(False))
    if body.category_id:
        category = find_category(db, entry.profile_id, body.category_id, assignable=True)
        if category.kind != expected:
            raise HTTPException(422, "Choose a category that matches the transaction type.")
        entry.category_id, entry.category_source = category.id, "manual"
    elif entry.transfer:
        entry.category_id = db.scalar(choices.where(Category.automatic_key == "Transfer").order_by(Category.id))
        entry.category_source = "manual" if entry.category_id else "unassigned"
        entry.review_status = "reviewed"
    else:
        matching = set(db.scalars(choices))
        eligible = {key: value for key, value in provider_categories(db, entry.profile_id).items() if value in matching}
        classify(entry, [rule for rule in profile_rules(db, entry.profile_id) if rule.category_id in matching], eligible)


def get_manual_account(db, profile_id, account_id):
    account = db.scalar(select(Account).join(BankItem, Account.item_id == BankItem.id).where(
        Account.profile_id == profile_id, Account.id == account_id, BankItem.environment == MANUAL_SOURCE, Account.kind != "car",
    ))
    if not account:
        raise HTTPException(404, "Manual account not found.")
    return account


def manual_item(db, profile_id):
    item = db.scalar(select(BankItem).where(BankItem.profile_id == profile_id, BankItem.environment == MANUAL_SOURCE))
    if item is None:
        # Reuse existing ledger ownership constraints without creating a Plaid connection.
        item = BankItem(profile_id=profile_id, environment=MANUAL_SOURCE, provider_id=profile_id,
                        institution="Manual", token_ciphertext="", status=MANUAL_SOURCE)
        db.add(item)
        db.flush()
    return item


def recorded_entry(db, account, transaction_id):
    return db.scalar(select(Transaction).where(
        Transaction.profile_id == account.profile_id, Transaction.account_id == account.id,
        Transaction.item_id == account.item_id, Transaction.id == transaction_id,
        Transaction.provider_id.startswith(MANUAL_ENTRY_PREFIX, autoescape=True),
    ))


def mount_manual_accounts(app, Database, WriteUser):
    prefix = "/api/profiles/{profile_id}/accounts"

    @app.post(prefix + "/manual", status_code=201)
    def create_manual_account(profile_id: str, body: ManualAccountInput, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        name = body.name.strip()
        if not name or not valid_date(body.opening_date):
            raise HTTPException(422, "Enter an account name and a valid opening date.")
        item = manual_item(db, profile_id)
        request_id = str(body.request_id)
        account = db.scalar(select(Account).where(Account.item_id == item.id, Account.provider_id == request_id))
        if account:
            if account.kind == "car":
                raise HTTPException(409, "This request already created a car.")
            return account_json(account, item)
        account = Account(profile_id=profile_id, item_id=item.id, provider_id=request_id, name=name,
                          kind="investment" if body.kind == "crypto" else body.kind,
                          provider_subtype="non-custodial wallet" if body.kind == "crypto" else None,
                          balance=body.opening_balance, currency=body.currency)
        db.add(account)
        db.flush()
        db.add(BalanceSnapshot(profile_id=profile_id, account_id=account.id, date=body.opening_date,
                               balance=account.balance, currency=account.currency, source=MANUAL_SOURCE))
        db.commit()
        return account_json(account, item)

    @app.post(prefix + "/{account_id}/manual-entries", status_code=201)
    def create_manual_entry(profile_id: str, account_id: str, body: ManualEntryInput, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        account = get_manual_account(db, profile_id, account_id)
        provider_id = MANUAL_ENTRY_PREFIX + str(body.request_id)
        entry = db.scalar(select(Transaction).where(Transaction.item_id == account.item_id,
                                                    Transaction.provider_id == provider_id))
        if entry:
            if entry.account_id != account.id:
                raise HTTPException(409, "This request was already recorded for another account.")
            return {"transaction": transaction_json(entry, include_import_details=True)}

        description = body.description.strip()
        if not description or not valid_date(body.date):
            raise HTTPException(422, "Enter a description and a valid transaction date.")
        amount = body.amount if body.kind in {"deposit", "income"} else -body.amount
        entry = Transaction(
            profile_id=profile_id, account_id=account.id, item_id=account.item_id, provider_id=provider_id,
            date=body.date, merchant=description, description=description, amount=amount, currency=account.currency,
            pending=False, transfer=body.kind in {"deposit", "withdrawal"}, note=body.note.strip() or None,
        )
        assign_category(db, entry, body)
        apply_balance_change(db, account, body.date, -amount if account.kind in {"credit", "loan"} else amount)
        db.add(entry)
        if entry.amount > 0 and not entry.transfer:
            from .refunds import reconcile_refunds
            reconcile_refunds(db, profile_id, {account.id})
        db.commit()
        return {"transaction": transaction_json(entry, include_import_details=True)}

    @app.patch(prefix + "/{account_id}/manual-entries/{transaction_id}")
    def edit_manual_amount(profile_id: str, account_id: str, transaction_id: str,
                           body: ManualAmountInput, db: Database, user: WriteUser):
        from .refunds import ledger_refunds, reconcile_refunds, validate_amount_change
        from .reimbursements import validate_reimbursed_purchase_amount

        lock_owned_profile(db, user, profile_id)
        account = get_manual_account(db, profile_id, account_id)
        entry = recorded_entry(db, account, transaction_id)
        if entry is None:
            raise HTTPException(404, "Manually recorded transaction not found.")

        amount = -body.amount if entry.amount < 0 else body.amount
        delta = amount - entry.amount
        if delta:
            validate_reimbursed_purchase_amount(db, entry, amount)
            accounts = validate_amount_change(db, entry, amount)
            apply_balance_change(db, account, entry.date, -delta if account.kind in {"credit", "loan"} else delta)
            entry.amount = amount
            if entry.splits and sum(part.amount for part in entry.splits) != amount:
                entry.review_status = "needs_review"
            if not entry.transfer:
                reconcile_refunds(db, profile_id, accounts)
            db.commit()

        result = transaction_json(entry, include_import_details=True, conversion=primary_conversion(user, now().date()))
        result["refund"] = ledger_refunds(db, profile_id, [entry]).get(entry.id)
        return {"transaction": result}

    @app.delete(prefix + "/{account_id}/manual-entries/{transaction_id}", status_code=204)
    def remove_manual_entry(profile_id: str, account_id: str, transaction_id: str, db: Database, user: WriteUser):
        from .db import RefundMatch

        lock_owned_profile(db, user, profile_id)
        account = get_manual_account(db, profile_id, account_id)
        entry = recorded_entry(db, account, transaction_id)
        if entry is None:
            raise HTTPException(404, "Manually recorded transaction not found.")
        if (db.get(ReimbursementTransaction, (profile_id, transaction_id))
                or db.scalar(select(RefundMatch.credit_id).where(
                    RefundMatch.profile_id == profile_id, RefundMatch.state != "dismissed",
                    (RefundMatch.credit_id == transaction_id) | (RefundMatch.expense_id == transaction_id)))):
            raise HTTPException(409, "Unlink this transaction from its refund or reimbursement before deleting it.")
        amount = entry.amount if account.kind in {"credit", "loan"} else -entry.amount
        apply_balance_change(db, account, entry.date, amount)
        db.delete(entry)
        db.commit()
