from datetime import date, timedelta
from typing import Annotated, Any
from urllib.parse import urlsplit

from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from . import integration_reads as reads
from .db import Category, Rule, Transaction, Warranty, now
from .integration_usage import record_usage
from .ledger import category_json, rule_json, transaction_json
from .mcp_actions import ProfileActions, READ_ONLY
from .reimbursements import list_reimbursements


class DaymarkMCP(FastMCP):
    def __init__(self, actions, factory, **kwargs):
        self.actions = actions
        self.factory = factory
        super().__init__("Daymark", **kwargs)

    def access(self):
        return self.get_context().request_context.request.state.daymark_mcp_access

    async def list_tools(self):
        tools = await super().list_tools()
        access = self.access()
        return tools + [tool for name, tool in self.actions.tools.items()
                        if access.can_write or not self.actions.actions[name].write_access]

    async def call_tool(self, name, arguments):
        access = self.access()
        if access.credential_id:
            await run_in_threadpool(self.track_call, access.credential_id)
        if name in self.actions.actions:
            return await self.actions.run(name, arguments, access)
        return await super().call_tool(name, arguments)

    def track_call(self, credential_id):
        with self.factory() as db:
            record_usage(db, "mcp", credential_id)


def create_mcp(app, factory, origin, public_origin=None):
    origins = [origin, public_origin] if public_origin else [origin]
    server = DaymarkMCP(ProfileActions(app, origin), factory,
                        instructions="Work with the profile assigned to this credential. Monetary amounts use integer minor units. Use search tools to get Daymark IDs before calling a tool that requires them.",
                        stateless_http=True, json_response=True, streamable_http_path="/mcp",
                        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=True,
                            allowed_hosts=[*(urlsplit(value).netloc for value in origins), "localhost:*", "127.0.0.1:*"],
                            allowed_origins=origins))

    def profile(ctx):
        return ctx.request_context.request.state.daymark_mcp_access.profile_id

    @server.tool(annotations=READ_ONLY)
    def list_accounts(ctx: Context) -> list[dict]:
        """List account balances by currency. Amounts are in hundredths of the displayed currency."""
        with factory() as db:
            return reads.accounts(db, profile(ctx))

    @server.tool(annotations=READ_ONLY)
    def list_transactions(ctx: Context, start: date | None = None, end: date | None = None,
                          limit: int = 50, offset: int = 0,
                          account_id: Annotated[str | None, Field(max_length=36)] = None) -> list[dict]:
        """Read recent transactions across all accounts or for one Daymark account ID. Date bounds are inclusive. Use search_transactions for cursor pagination and more filters."""
        if start and end and end < start:
            raise ToolError("Choose an end date on or after the start date.")
        with factory() as db:
            return reads.transactions(db, profile(ctx), start, end,
                                      max(1, min(limit, 100)), max(0, min(offset, 10000)), account_id)

    @server.tool(annotations=READ_ONLY)
    def search_accounts(ctx: Context, query: Annotated[str, Field(max_length=120)] = "",
                        credit_cards_only: bool = False, limit: Annotated[int, Field(ge=1, le=100)] = 25) -> list[dict]:
        """Find checking, savings, investment or credit accounts by name, nickname, institution or last four digits. Returns Daymark account IDs."""
        with factory() as db:
            return reads.search_accounts(db, profile(ctx), query, credit_cards_only, limit)

    @server.tool(annotations=READ_ONLY)
    def get_account(ctx: Context, account_id: Annotated[str, Field(min_length=1, max_length=36)]) -> dict[str, Any]:
        """Get one account or card by Daymark account ID, including balance, type, institution and masked digits."""
        with factory() as db:
            result = reads.get_account(db, profile(ctx), account_id)
            if result is None:
                raise ToolError("Account not found.")
            return result

    @server.tool(annotations=READ_ONLY)
    def get_transaction(ctx: Context, transaction_id: Annotated[str, Field(min_length=1, max_length=36)]) -> dict[str, Any]:
        """Look up one ledger transaction by Daymark transaction ID."""
        with factory() as db:
            row = db.scalar(select(Transaction).where(Transaction.profile_id == profile(ctx),
                                                       Transaction.id == transaction_id))
            if row is None:
                raise ToolError("Transaction not found.")
            return transaction_json(row)

    @server.tool(annotations=READ_ONLY)
    def list_categories(ctx: Context) -> list[dict]:
        """List category and subcategory IDs, names, parents and kinds for transaction and budget tools."""
        with factory() as db:
            rows = db.scalars(select(Category).where(Category.profile_id == profile(ctx),
                                                     Category.archived_at.is_(None)).order_by(Category.position, Category.id))
            return [category_json(row) for row in rows]

    @server.tool(annotations=READ_ONLY)
    def list_category_rules(ctx: Context) -> list[dict]:
        """List the profile's category rules and their settings."""
        with factory() as db:
            rows = db.scalars(select(Rule).where(Rule.profile_id == profile(ctx)).order_by(Rule.priority, Rule.id))
            return [rule_json(row) for row in rows]

    @server.tool(annotations=READ_ONLY)
    def spending_summary(ctx: Context, start: date, end: date) -> list[dict]:
        """Group posted spending outflows by category and currency for an inclusive date range."""
        reads.validate_spending_range(start, end)
        with factory() as db:
            return reads.spending(db, profile(ctx), start, end)

    @server.tool(annotations=READ_ONLY)
    def reimbursements(ctx: Context, open_only: bool = True,
                       limit: Annotated[int, Field(ge=1, le=100)] = 30) -> list[dict]:
        """Show who owes this profile money and the expected, received and remaining amounts by currency."""
        with factory() as db:
            rows = list_reimbursements(db, profile(ctx))
            return [{key: row[key] for key in ("id", "person", "currency", "expected", "received", "remaining")}
                    for row in rows if not open_only or row["remaining"] > 0][:limit]

    @server.tool(annotations=READ_ONLY)
    def warranties(ctx: Context, search: Annotated[str, Field(max_length=120)] = "",
                   expiring_within_days: Annotated[int | None, Field(ge=0, le=366)] = None,
                   limit: Annotated[int, Field(ge=1, le=100)] = 30) -> list[dict]:
        """Find products by name and check their warranty coverage or upcoming expiry."""
        today = now().date()
        query = select(Warranty).where(Warranty.profile_id == profile(ctx))
        if search.strip():
            query = query.where(Warranty.name.icontains(search.strip(), autoescape=True))
        if expiring_within_days is not None:
            query = query.where(Warranty.expires_on.between(today, today + timedelta(days=expiring_within_days)))
        with factory() as db:
            rows = db.scalars(query.order_by(Warranty.expires_on.asc().nulls_last(), Warranty.name, Warranty.id).limit(limit))
            return [{"id": row.id, "name": row.name, "retailer": row.retailer,
                     "purchasedOn": row.purchased_on, "expiresOn": row.expires_on, "returnBy": row.return_by,
                     "covered": row.purchased_on <= today and (row.expires_on is None or row.expires_on >= today)} for row in rows]

    @server.tool(annotations=READ_ONLY)
    def sync_status(ctx: Context) -> list[dict]:
        """Show the last successful import and upstream update for each connected institution."""
        with factory() as db:
            return reads.sync_status(db, profile(ctx))

    return server
