from sqlalchemy import JSON, and_, case, cast, func, literal, select

from .db import Category, RefundMatch, Transaction, TransactionSplit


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


def refund_offsets(profile_id, end):
    """Count earlier valid credits even outside the date range or report filters."""
    purchase = Transaction.__table__.alias("original")
    returned = func.sum(Transaction.amount).over(
        partition_by=RefundMatch.expense_id, order_by=(Transaction.date, Transaction.id), rows=(None, 0))
    return (select(RefundMatch.credit_id, RefundMatch.expense_id, purchase.c.date.label("purchase_date"),
                   purchase.c.category_id, (returned - Transaction.amount).label("prior"))
            .select_from(RefundMatch)
            .join(Transaction, and_(Transaction.id == RefundMatch.credit_id,
                                    Transaction.profile_id == RefundMatch.profile_id))
            .join(purchase, and_(purchase.c.id == RefundMatch.expense_id,
                                 purchase.c.profile_id == RefundMatch.profile_id))
            .where(RefundMatch.profile_id == profile_id, RefundMatch.state != "dismissed",
                   Transaction.date <= end, Transaction.refund_category_id.is_not(None))
            .subquery("refund_offsets"))


def effective_ledger(profile_id, start, end, currency=None):
    """Apply credits to the original purchase, including its valid category splits."""
    matches = [Transaction.profile_id == profile_id, Transaction.date.between(start, end),
               Transaction.pending.is_(False)]
    if currency:
        matches.append(Transaction.currency == currency)
    credits = refund_offsets(profile_id, end)
    credit = credits.c
    refund = credit.credit_id.is_not(None)
    # Lay the split parts out in saved order. A refund covers [prior, prior + amount)
    # on that same scale, so multiple credits restore each category exactly once.
    split = TransactionSplit
    through = func.sum(func.abs(split.amount)).over(
        partition_by=split.transaction_id, order_by=split.position, rows=(None, 0))
    splits = (select(split.transaction_id, split.category_id, split.amount,
                     (through - func.abs(split.amount)).label("begin"), through.label("end"),
                     func.max(split.position).over(partition_by=split.transaction_id).label("last"), split.position)
              .where(split.profile_id == profile_id, split.transaction_id.in_(valid_split_ids(profile_id)))
              .subquery("parts"))
    parts = splits.c
    finish = credit.prior + Transaction.amount
    lower = case((parts.begin > credit.prior, parts.begin), else_=credit.prior)
    # Keep any excess from a later bank correction on the last part.
    last = parts.position == parts.last
    upper = case((last | (parts.end >= finish), finish), else_=parts.end)
    category = case((refund, credit.category_id), else_=Transaction.category_id)
    amount = case((parts.transaction_id.is_(None), Transaction.amount),
                  (refund, upper - lower), else_=parts.amount)
    offset = case((refund, lower), else_=func.coalesce(parts.begin, 0))
    return (select(Transaction.id.label("transaction_id"), Transaction.profile_id, Transaction.account_id,
                   Transaction.date, func.coalesce(Transaction.merchant_override, Transaction.merchant).label("merchant"),
                   Transaction.currency, Transaction.transfer, Transaction.tags, refund.label("refund"),
                   credit.purchase_date, credit.prior, offset.label("basis_offset"),
                   func.coalesce(parts.category_id, category).label("category_id"), amount.label("amount"))
            .select_from(Transaction)
            .outerjoin(credits, credit.credit_id == Transaction.id)
            .outerjoin(splits, and_(parts.transaction_id == func.coalesce(credit.expense_id, Transaction.id),
                                   ~refund | ((parts.begin < finish) & (last | (parts.end > credit.prior)))))
            .where(*matches).subquery("effective_ledger"))


def income_part(ledger):
    return func.coalesce(Category.kind == "income", (ledger.c.amount > 0) & ~ledger.c.refund)


def cash_flow_rows(ledger, *columns):
    return (select(*columns).select_from(ledger)
            .outerjoin(Category, and_(Category.profile_id == ledger.c.profile_id, Category.id == ledger.c.category_id))
            .where((Category.kind != "transfer") | (Category.id.is_(None) & ledger.c.transfer.is_(False))))


def cash_flow_query(ledger, *group_by):
    is_income = income_part(ledger)
    income = func.sum(case((is_income, ledger.c.amount), else_=0))
    spending = func.sum(case((is_income, 0), else_=-ledger.c.amount))
    return cash_flow_rows(ledger, *group_by, income, spending).group_by(*group_by)


def totals(income, spending):
    income, spending = int(income or 0), int(spending or 0)
    return {"income": income, "spending": spending, "net": income - spending}
