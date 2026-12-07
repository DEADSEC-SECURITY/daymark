from sqlalchemy import and_, func, select

from .db import MANUAL_SOURCE, Account, BankItem, Category, Transaction
from .ledger import account_json, transaction_json
from .reporting_ledger import effective_ledger


def item_json(item):
    return {"institution": item.institution, "environment": item.environment, "status": item.status,
            "lastImportAt": item.last_import_at, "sourceUpdatedAt": item.source_updated_at,
            "errorCode": item.error_code}


def accounts(db, profile_id):
    return [account_json(account, item) for account, item in db.execute(
        select(Account, BankItem).join(BankItem, Account.item_id == BankItem.id)
        .where(Account.profile_id == profile_id).order_by(Account.name, Account.id))]


def transactions(db, profile_id, start, end, limit, offset):
    conditions = [Transaction.profile_id == profile_id]
    if start:
        conditions.append(Transaction.date >= start)
    if end:
        conditions.append(Transaction.date <= end)
    rows = db.scalars(select(Transaction).where(*conditions).order_by(Transaction.date.desc(), Transaction.id)
                      .limit(limit).offset(offset))
    return [transaction_json(row) for row in rows]


def validate_spending_range(start, end):
    if end < start or (end - start).days > 366:
        raise ValueError("Choose a date range of no more than one year")


def spending(db, profile_id, start, end):
    ledger = effective_ledger(profile_id, start, end)
    rows = db.execute(select(ledger.c.currency, Category.name, -func.sum(ledger.c.amount))
                      .outerjoin(Category, and_(Category.id == ledger.c.category_id,
                                               Category.profile_id == ledger.c.profile_id))
                      .where(ledger.c.amount < 0,
                             (Category.kind != "transfer") | (Category.id.is_(None) & ledger.c.transfer.is_(False)))
                      .group_by(ledger.c.currency, Category.name).order_by(ledger.c.currency, Category.name))
    return [{"currency": currency, "category": category or "Uncategorized", "spending": int(amount)}
            for currency, category, amount in rows]


def sync_status(db, profile_id):
    return [item_json(item) for item in db.scalars(
        select(BankItem).where(
            BankItem.profile_id == profile_id, BankItem.environment != MANUAL_SOURCE,
        ).order_by(BankItem.institution))]
