from sqlalchemy import and_, func, or_, select

from .db import MANUAL_SOURCE, TELLER_SOURCE, Account, BankItem, Category, Transaction
from .ledger import account_json, transaction_json
from .reporting_ledger import effective_ledger, income_part


def item_json(item):
    retired = item.environment == TELLER_SOURCE and item.status != "disconnected"
    return {"institution": item.institution, "environment": item.environment, "status": "retired" if retired else item.status,
            "lastImportAt": item.last_import_at, "sourceUpdatedAt": item.source_updated_at,
            "errorCode": None if retired else item.error_code, "country": item.country, "consentExpiresAt": item.consent_expires_at}


def account_query(profile_id):
    return (select(Account, BankItem)
            .join(BankItem, and_(Account.item_id == BankItem.id, BankItem.profile_id == profile_id))
            .where(Account.profile_id == profile_id))


def accounts(db, profile_id):
    return [account_json(account, item) for account, item in db.execute(
        account_query(profile_id).order_by(Account.name, Account.id))]


def get_account(db, profile_id, account_id):
    row = db.execute(account_query(profile_id).where(Account.id == account_id)).one_or_none()
    return account_json(*row) if row else None


def search_accounts(db, profile_id, query, credit_cards_only, limit):
    accounts = account_query(profile_id)
    if query.strip():
        accounts = accounts.where(or_(*(column.icontains(query.strip(), autoescape=True) for column in (
            Account.name, Account.nickname, Account.mask, BankItem.institution,
        ))))
    if credit_cards_only:
        accounts = accounts.where(Account.kind == "credit",
                                  Account.provider_subtype.is_(None) | (Account.provider_subtype == "credit card"))
    return [account_json(account, item) for account, item in
            db.execute(accounts.order_by(Account.name, Account.id).limit(limit))]


def transactions(db, profile_id, start, end, limit, offset, account=None):
    conditions = [Transaction.profile_id == profile_id]
    if start:
        conditions.append(Transaction.date >= start)
    if end:
        conditions.append(Transaction.date <= end)
    if account:
        conditions.append(Transaction.account_id == account)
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
                      .where(~income_part(ledger),
                             (Category.kind != "transfer") | (Category.id.is_(None) & ledger.c.transfer.is_(False)))
                      .group_by(ledger.c.currency, Category.name).order_by(ledger.c.currency, Category.name))
    return [{"currency": currency, "category": category or "Uncategorized", "spending": int(amount)}
            for currency, category, amount in rows]


def sync_status(db, profile_id):
    return [item_json(item) for item in db.scalars(
        select(BankItem).where(
            BankItem.profile_id == profile_id, BankItem.environment != MANUAL_SOURCE,
        ).order_by(BankItem.institution))]
