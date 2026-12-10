"""Owner-only portable ledger export."""
import csv
from decimal import Decimal
from io import StringIO

from fastapi.responses import StreamingResponse
from sqlalchemy import and_, select

from .db import Account, Category, Transaction
from .reporting_ledger import effective_category
from .security import require_profile


def spreadsheet_text(value):
    text = str(value or "")
    if text.startswith(("\t", "\r", "\n")) or text.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def csv_rows(factory, profile_id):
    buffer = StringIO(newline="")
    writer = csv.writer(buffer)

    def line(fields):
        writer.writerow(fields)
        value = buffer.getvalue()
        buffer.seek(0)
        buffer.truncate()
        return value

    yield line(("Date", "Merchant", "Category", "Account", "Original Statement", "Notes", "Amount",
                "Currency", "Tags", "Pending", "Transaction ID"))
    category_id = effective_category()
    with factory() as db:
        query = (select(Transaction.date, Transaction.merchant, Transaction.merchant_override,
                        Transaction.description, Transaction.note, Transaction.amount, Transaction.currency,
                        Transaction.tags, Transaction.pending, Transaction.id, Account.name, Account.nickname,
                        Category.name.label("category"))
                 .join(Account, and_(Account.profile_id == Transaction.profile_id, Account.id == Transaction.account_id))
                 .outerjoin(Category, and_(Category.profile_id == Transaction.profile_id, Category.id == category_id))
                 .where(Transaction.profile_id == profile_id)
                 .order_by(Transaction.date, Transaction.id).execution_options(yield_per=1000))
        for row in db.execute(query):
            yield line((row.date.isoformat(), spreadsheet_text(row.merchant_override or row.merchant),
                        spreadsheet_text(row.category), spreadsheet_text(row.nickname or row.name),
                        spreadsheet_text(row.description), spreadsheet_text(row.note),
                        format(Decimal(row.amount) / 100, ".2f"), spreadsheet_text(row.currency),
                        spreadsheet_text(",".join(row.tags or [])), "Yes" if row.pending else "No", row.id))


def mount_exports(app, Database, ReadUser, factory):
    @app.get("/api/profiles/{profile_id}/export/transactions.csv")
    def export_transactions(profile_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        # Resolve authorization first and let the streaming query own its session.
        return StreamingResponse(csv_rows(factory, profile_id), media_type="text/csv",
                                 headers={"Content-Disposition": 'attachment; filename="daymark-transactions.csv"',
                                          "X-Content-Type-Options": "nosniff"})
