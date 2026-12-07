from sqlalchemy import and_, case, func, select, union_all

from .db import Category, Transaction, TransactionSplit


def valid_split_ids(profile_id):
    """A bank correction can change the parent amount after a split was saved."""
    return (select(TransactionSplit.transaction_id)
            .join(Transaction, and_(Transaction.id == TransactionSplit.transaction_id,
                                    Transaction.profile_id == TransactionSplit.profile_id))
            .where(TransactionSplit.profile_id == profile_id)
            .group_by(TransactionSplit.transaction_id, Transaction.amount)
            .having(func.sum(TransactionSplit.amount) == Transaction.amount))


def effective_ledger(profile_id, start, end, currency=None):
    """Expand valid splits once, keeping the original transaction as the drilldown target."""
    matches = [Transaction.profile_id == profile_id, Transaction.date.between(start, end),
               Transaction.pending.is_(False)]
    if currency:
        matches.append(Transaction.currency == currency)
    dimensions = (Transaction.id.label("transaction_id"), Transaction.profile_id, Transaction.account_id,
                  Transaction.date, func.coalesce(Transaction.merchant_override, Transaction.merchant).label("merchant"),
                  Transaction.currency, Transaction.transfer)
    split_ids = valid_split_ids(profile_id)
    unsplit = select(*dimensions, Transaction.category_id, Transaction.amount).where(
        *matches, Transaction.id.not_in(split_ids))
    split = (select(*dimensions, TransactionSplit.category_id, TransactionSplit.amount)
             .join(TransactionSplit, and_(TransactionSplit.transaction_id == Transaction.id,
                                          TransactionSplit.profile_id == Transaction.profile_id))
             .where(*matches, Transaction.id.in_(split_ids)))
    return union_all(unsplit, split).subquery("effective_ledger")


def income_part(ledger):
    return func.coalesce(Category.kind == "income", ledger.c.amount > 0)


def cash_flow_query(ledger, *group_by):
    is_income = income_part(ledger)
    income = func.sum(case((is_income, ledger.c.amount), else_=0))
    spending = func.sum(case((is_income, 0), else_=-ledger.c.amount))
    return (select(*group_by, income, spending)
            .select_from(ledger)
            .outerjoin(Category, and_(Category.profile_id == ledger.c.profile_id, Category.id == ledger.c.category_id))
            .where((Category.kind != "transfer") | (Category.id.is_(None) & ledger.c.transfer.is_(False)))
            .group_by(*group_by))


def totals(income, spending):
    income, spending = int(income or 0), int(spending or 0)
    return {"income": income, "spending": spending, "net": income - spending}
