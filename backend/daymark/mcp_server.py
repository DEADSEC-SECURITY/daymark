from datetime import date
from urllib.parse import urlsplit

from mcp.server.fastmcp import Context, FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from sqlalchemy import and_, func, select

from .db import Account, BankItem, Category, Transaction
from .ledger import account_json, transaction_json
from .reporting_ledger import effective_ledger

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)


def item_json(item):
    return {"institution": item.institution, "environment": item.environment, "status": item.status,
            "lastImportAt": item.last_import_at, "sourceUpdatedAt": item.source_updated_at,
            "errorCode": item.error_code}


def create_mcp(factory, origin):
    server = FastMCP("Daymark", instructions="Read financial data for the profile assigned to this credential.",
                     stateless_http=True, json_response=True, streamable_http_path="/mcp",
                     transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=True,
                         allowed_hosts=[urlsplit(origin).netloc, "localhost:*", "127.0.0.1:*"], allowed_origins=[origin]))

    def profile(ctx):
        return ctx.request_context.request.state.daymark_profile

    @server.tool(annotations=READ_ONLY)
    def list_accounts(ctx: Context) -> list[dict]:
        """List account balances by currency. Amounts are in hundredths of the displayed currency."""
        with factory() as db:
            return [account_json(account, item) for account, item in db.execute(
                select(Account, BankItem).join(BankItem, Account.item_id == BankItem.id)
                .where(Account.profile_id == profile(ctx)).order_by(Account.name, Account.id))]

    @server.tool(annotations=READ_ONLY)
    def list_transactions(ctx: Context, start: date | None = None, end: date | None = None,
                          limit: int = 50, offset: int = 0) -> list[dict]:
        """Read recent transactions. Date bounds are inclusive. Negative amounts are outflows."""
        condition = [Transaction.profile_id == profile(ctx)]
        if start:
            condition.append(Transaction.date >= start)
        if end:
            condition.append(Transaction.date <= end)
        with factory() as db:
            rows = db.scalars(select(Transaction).where(*condition)
                              .order_by(Transaction.date.desc(), Transaction.id)
                              .limit(max(1, min(limit, 100))).offset(max(0, min(offset, 10000))))
            return [transaction_json(row) for row in rows]

    @server.tool(annotations=READ_ONLY)
    def spending_summary(ctx: Context, start: date, end: date) -> list[dict]:
        """Group posted spending outflows by category and currency for an inclusive date range."""
        if end < start or (end - start).days > 366:
            raise ValueError("Choose a date range of no more than one year")
        with factory() as db:
            ledger = effective_ledger(profile(ctx), start, end)
            rows = db.execute(select(ledger.c.currency, Category.name, -func.sum(ledger.c.amount))
                              .outerjoin(Category, and_(Category.id == ledger.c.category_id,
                                                       Category.profile_id == ledger.c.profile_id))
                              .where(ledger.c.amount < 0,
                                     (Category.kind != "transfer") | (Category.id.is_(None) & ledger.c.transfer.is_(False)))
                              .group_by(ledger.c.currency, Category.name)
                              .order_by(ledger.c.currency, Category.name))
            return [{"currency": currency, "category": category or "Uncategorized", "spending": int(amount)}
                    for currency, category, amount in rows]

    @server.tool(annotations=READ_ONLY)
    def sync_status(ctx: Context) -> list[dict]:
        """Show the last successful import and upstream update for each connected institution."""
        with factory() as db:
            return [item_json(item) for item in db.scalars(
                select(BankItem).where(BankItem.profile_id == profile(ctx)).order_by(BankItem.institution))]

    return server
