from sqlalchemy import JSON, and_, case, cast, func, literal, select, union_all

from .db import Category, Transaction, TransactionSplit


def valid_split_ids(profile_id):
    """A bank correction can change the parent amount after a split was saved."""
    return (select(TransactionSplit.transaction_id)
            .join(Transaction, and_(Transaction.id == TransactionSplit.transaction_id,
                                    Transaction.profile_id == TransactionSplit.profile_id))
            .where(TransactionSplit.profile_id == profile_id)
            .group_by(TransactionSplit.transaction_id, Transaction.amount)
            .having(func.sum(TransactionSplit.amount) == Transaction.amount))


def effective_category():
    return case((Transaction.refund_category_id.is_not(None), func.nullif(Transaction.refund_category_id, "")),
                else_=Transaction.category_id)


def first_report_tag(tags):
    return func.lower(tags[0].as_string())


def report_tag_filter(db, tags, value):
    if db.get_bind().dialect.name == "postgresql":
        array = case((func.json_typeof(tags) == "array", tags), else_=cast(literal("[]"), JSON))
        values = func.json_array_elements_text(array).table_valued("value")
    else:
        values = func.json_each(tags).table_valued("value")
    return select(literal(1)).select_from(values).where(func.lower(values.c.value) == func.lower(value.strip())).exists()


def effective_ledger(profile_id, start, end, currency=None):
    """Expand valid splits and group refunds under their linked purchase's category."""
    matches = [Transaction.profile_id == profile_id, Transaction.date.between(start, end),
               Transaction.pending.is_(False)]
    if currency:
        matches.append(Transaction.currency == currency)
    refund = Transaction.refund_category_id.is_not(None)
    dimensions = (Transaction.id.label("transaction_id"), Transaction.profile_id, Transaction.account_id,
                  Transaction.date, func.coalesce(Transaction.merchant_override, Transaction.merchant).label("merchant"),
                  Transaction.currency, Transaction.transfer, Transaction.tags, refund.label("refund"))
    split_ids = valid_split_ids(profile_id)
    unsplit = select(*dimensions, effective_category().label("category_id"), Transaction.amount).where(
        *matches, refund | Transaction.id.not_in(split_ids))
    split = (select(*dimensions, TransactionSplit.category_id, TransactionSplit.amount)
             .join(TransactionSplit, and_(TransactionSplit.transaction_id == Transaction.id,
                                          TransactionSplit.profile_id == Transaction.profile_id))
             .where(*matches, ~refund, Transaction.id.in_(split_ids)))
    return union_all(unsplit, split).subquery("effective_ledger")


def income_part(ledger):
    return func.coalesce(Category.kind == "income", (ledger.c.amount > 0) & ~ledger.c.refund)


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
