from datetime import date
from urllib.parse import urlsplit

from mcp.server.fastmcp import Context, FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from . import integration_reads as reads

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)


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
            return reads.accounts(db, profile(ctx))

    @server.tool(annotations=READ_ONLY)
    def list_transactions(ctx: Context, start: date | None = None, end: date | None = None,
                          limit: int = 50, offset: int = 0) -> list[dict]:
        """Read recent transactions. Date bounds are inclusive. Negative amounts are outflows."""
        with factory() as db:
            return reads.transactions(db, profile(ctx), start, end,
                                      max(1, min(limit, 100)), max(0, min(offset, 10000)))

    @server.tool(annotations=READ_ONLY)
    def spending_summary(ctx: Context, start: date, end: date) -> list[dict]:
        """Group posted spending outflows by category and currency for an inclusive date range."""
        reads.validate_spending_range(start, end)
        with factory() as db:
            return reads.spending(db, profile(ctx), start, end)

    @server.tool(annotations=READ_ONLY)
    def sync_status(ctx: Context) -> list[dict]:
        """Show the last successful import and upstream update for each connected institution."""
        with factory() as db:
            return reads.sync_status(db, profile(ctx))

    return server
