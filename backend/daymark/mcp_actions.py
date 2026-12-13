"""The profile API operations that Daymark intentionally exposes to MCP."""

import base64
import binascii
import re
from dataclasses import dataclass
from functools import cached_property
from urllib.parse import quote, unquote

import httpx
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import BlobResourceContents, EmbeddedResource, ImageContent, Tool, ToolAnnotations

from .monarch_import import ImportRequest
from .receipt_storage import MAX_OBJECT_BYTES
from .transaction_details import MAX_UPLOAD

PREFIX = "/api/profiles/{profile_id}"
TOOL_SCOPE_KEY = "daymark.mcp_action"
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

READ_ROUTES = (
    ("list_vehicles", "GET", "/vehicles", "Read this profile's cars, saved values, valuation dates, and linked loan equity."),
    ("get_vehicle", "GET", "/vehicles/{account_id}", "Read one car by account ID, including its saved value and date. Use get_balance_history for prior values."),
    ("search_transactions", "GET", "/transactions", "Search the ledger using account ID, category, text, dates, currency or flow. Omit filters for all accounts. Return rows and nextAfter; pass that cursor as after."),
    ("get_refund_status", "GET", "/transactions/{transaction_id}/refund", "Read tracked refund amounts, linked credits, and possible matches. For a linked credit, return its original purchase."),
    ("find_refund_credits", "GET", "/transactions/{transaction_id}/refund/credits", "Search existing posted credits to manually link them to a tracked purchase. Search by amount, merchant, statement text, or account name."),
    ("get_balance_history", "GET", "/accounts/{account_id}/balance-history", "Read an account's historical balances. Use nextBefore as before for the next page."),
    ("get_card_rewards", "GET", "/accounts/{account_id}/rewards", "Read the reward terms, rates and recorded rewards balance for a credit card."),
    ("list_card_rewards", "GET", "/card-rewards", "List credit card rewards across this profile."),
    ("get_budget", "GET", "/monthly-report", "Read the budget for a YYYY-MM month and currency, including income targets, expense limits, flexible budget, rollover and savings contributions."),
    ("get_overview", "GET", "/overview-insights", "Read the profile's dashboard insights and financial trends."),
    ("list_goals", "GET", "/goals", "List savings goals and progress."),
    ("get_goal", "GET", "/goals/{goal_id}", "Read goal details, linked accounts, balance history and projected completion."),
    ("get_portfolio", "GET", "/investments", "Read investment performance across the profile or one brokerage account."),
    ("get_account_investments", "GET", "/accounts/{account_id}/investments", "Read one brokerage account's holdings and trade activity."),
    ("list_manual_holdings", "GET", "/accounts/{account_id}/manual-holdings", "Read holdings, cash, and values for a manual investment account."),
    ("search_market_assets", "GET", "/accounts/{account_id}/manual-holdings/search", "Look up U.S.-listed stocks and ETFs in a USD or EUR manual investment account."),
    ("get_company_profile", "GET", "/investments/company", "Fetch company information for a security held or traded by this profile, when a market data provider is configured."),
    ("list_recurring", "GET", "/recurring", "Read recurring transactions, schedules and detections."),
    ("query_report", "POST", "/reports/query", "Generate a cash flow, income or spending report using the same filters as Daymark Reports."),
    ("list_saved_reports", "GET", "/saved-reports", "List saved report configurations."),
    ("list_debts", "GET", "/debts", "Read tracked debts, principal, interest, payments and document metadata."),
    ("list_shared_debts", "GET", "/debts/shared", "Read debts shared with the owner of this profile."),
    ("list_debt_people", "GET", "/people", "List this profile's debt contacts."),
    ("get_debt_payoff", "GET", "/debt-payoff", "Read credit card and loan payoff balances, APR and planned payments."),
)

PRIVATE_READ_ROUTES = (
    ("list_physical_assets", "GET", "/physical-assets", "Read the owner's physical asset inventory and valuations."),
    ("get_physical_asset", "GET", "/physical-assets/{account_id}/{holding_id}", "Read a physical asset's value history, lots, sales, and linked evidence."),
    ("find_physical_asset_links", "GET", "/physical-assets/links", "Find purchase transactions and warranties to link to a physical asset."),
    ("get_transaction_review", "GET", "/review", "Read the private transaction review inbox."),
    ("preview_category_rule", "GET", "/rules/{rule_id}/preview", "Preview the transactions a category rule would change."),
    ("get_transaction_details", "GET", "/transactions/{transaction_id}/details", "Read the private note and receipt IDs for a transaction."),
    ("get_receipt_photo", "GET", "/transactions/{transaction_id}/photos/{photo_id}", "Open a transaction receipt image."),
    ("get_debt_document", "GET", "/debts/{debt_id}/documents/{document_id}", "Download an attached debt document."),
    ("compare_debt_payoff", "POST", "/debt-payoff/simulation", "Compare payoff strategies for the given additional payments. This is a simulation."),
    ("preview_monarch_import", "POST", "/imports/monarch/preview", "Preview a Monarch CSV import and return its duplicate review and preview token."),
)

WRITE_ROUTES = (
    ("record_physical_asset_activity", "PUT", "/physical-assets/{account_id}/{holding_id}/movements/{movement_id}", "Record a purchase, assign opening units to an existing purchase, or record a sale using FIFO. Supply a UUID for the movement and an amount in the holding currency. No bank transaction is created."),
    ("save_physical_asset_appraisal", "PUT", "/physical-assets/{account_id}/{holding_id}/appraisal", "Record a dated per-unit appraisal in the holding currency and choose whether net worth uses it."),
    ("link_physical_asset_records", "PUT", "/physical-assets/{account_id}/{holding_id}/links", "Link or unlink an owner's purchase transaction and warranty."),
    ("set_vehicle_value", "PUT", "/vehicles/{account_id}/value", "Record an owner-provided car value in account currency minor units for a specific date. This does not create a transaction."),
    ("rename_account", "PATCH", "/accounts/{account_id}", "Set or clear the account nickname."),
    ("create_manual_account", "POST", "/accounts/manual", "Create a manually tracked account."),
    ("add_manual_transaction", "POST", "/accounts/{account_id}/manual-entries", "Record activity on a manual account. This records an entry in Daymark."),
    ("save_manual_holding", "PUT", "/accounts/{account_id}/manual-holdings/{holding_id}", "Record or update a position in a manual investment account or crypto wallet. Use a new UUID for a new position. For a typed asset, supply asset_type and matching asset.kind along with the asset details and valuation."),
    ("delete_manual_holding", "DELETE", "/accounts/{account_id}/manual-holdings/{holding_id}", "Remove a manual position from the current portfolio. Prior account valuations remain in its history."),
    ("refresh_manual_market_quotes", "POST", "/accounts/{account_id}/manual-holdings/refresh", "Update recorded stock quotes, coin metal values, and automatic crypto prices."),
    ("update_card_rewards", "PUT", "/accounts/{account_id}/rewards", "Replace the stored card rewards terms and rates."),
    ("sync_accounts", "POST", "/sync", "Request a refresh from the profile's linked financial data providers."),
    ("categorize_transaction", "PATCH", "/transactions/{transaction_id}", "Set or clear the category for a transaction, optionally remembering the correction."),
    ("update_transaction_review", "PATCH", "/review", "Update merchant names, tags or review status for the selected transactions."),
    ("set_transaction_splits", "PUT", "/transactions/{transaction_id}/splits", "Replace or clear a transaction's category splits."),
    ("set_transaction_note", "PUT", "/transactions/{transaction_id}/note", "Save or clear a transaction's private note."),
    ("track_refund", "PUT", "/transactions/{transaction_id}/refund", "Track a pending or posted purchase. Set expected in integer minor units. Full refunds follow the final purchase amount. Matching starts when the purchase posts."),
    ("stop_refund_tracking", "DELETE", "/transactions/{transaction_id}/refund", "Pause refund matching for a purchase. Keep any credits already linked."),
    ("decide_refund_match", "PUT", "/transactions/{transaction_id}/refund/matches/{credit_id}", "Confirm or dismiss a possible refund, or unlink a credit by dismissing its match."),
    ("attach_receipt_photo", "POST", "/transactions/{transaction_id}/photos", "Attach a JPEG, PNG or WebP receipt using base64 file data."),
    ("delete_receipt_photo", "DELETE", "/transactions/{transaction_id}/photos/{photo_id}", "Delete an attached receipt."),
    ("set_budget", "PUT", "/budgets/{category_id}", "Create or update a monthly expense budget or income target. Use YYYY-MM and integer minor units, such as 45000 for 450 USD. Zero removes the entry; negative expense adjustments are supported."),
    ("set_flexible_budget", "PUT", "/budget-settings/flex", "Set a flexible budget amount and the categories included in it."),
    ("set_budget_rollover", "PUT", "/budget-settings/{category_id}/rollover", "Configure rollover for a budget category."),
    ("set_savings_contribution", "PUT", "/budget-contributions/{goal_id}", "Record a monthly savings target or contribution for a goal."),
    ("create_category", "POST", "/categories", "Create a category or subcategory."),
    ("update_category", "PATCH", "/categories/{category_id}", "Edit a category's label or icon."),
    ("move_category", "POST", "/categories/{category_id}/move", "Reorder a category or move it to another parent."),
    ("delete_category", "DELETE", "/categories/{category_id}", "Delete or archive a category. Supply a replacement category where required."),
    ("create_category_rule", "POST", "/rules", "Create a transaction categorization rule."),
    ("update_category_rule", "PUT", "/rules/{rule_id}", "Replace a category rule or change whether it is enabled."),
    ("delete_category_rule", "DELETE", "/rules/{rule_id}", "Delete a category rule."),
    ("apply_category_rules", "POST", "/rules/apply", "Apply enabled category rules to eligible existing transactions."),
    ("apply_category_rule", "POST", "/rules/{rule_id}/apply", "Apply a specific category rule to its selected matches."),
    ("create_goal", "POST", "/goals", "Create a savings goal with optional funding accounts."),
    ("update_goal", "PUT", "/goals/{goal_id}", "Update a savings goal and linked accounts."),
    ("delete_goal", "DELETE", "/goals/{goal_id}", "Delete a savings goal."),
    ("save_debt_person", "PUT", "/people/{person_id}", "Create or update a debt contact. Use a UUID for a new contact."),
    ("save_debt", "PUT", "/debts/{debt_id}", "Create or update a personal debt. Use a UUID for a new debt."),
    ("delete_debt", "DELETE", "/debts/{debt_id}", "Delete a personal debt and its associated records."),
    ("save_debt_repayment", "PUT", "/debts/{debt_id}/repayments/{repayment_id}", "Record or update a repayment using a UUID."),
    ("delete_debt_repayment", "DELETE", "/debts/{debt_id}/repayments/{repayment_id}", "Remove a recorded repayment."),
    ("attach_debt_document", "PUT", "/debts/{debt_id}/documents/{document_id}", "Attach a PDF, JPEG or PNG with a document UUID, filename and base64 file data."),
    ("delete_debt_document", "DELETE", "/debts/{debt_id}/documents/{document_id}", "Delete a debt attachment."),
    ("mark_shared_debt_seen", "PUT", "/debts/shared/{owner_id}/{debt_id}/seen", "Mark a shared debt notice as seen."),
    ("set_debt_payoff_terms", "PUT", "/debt-payoff/{source}/{item_id}", "Set the APR and payments used by the debt payoff planner."),
    ("create_recurring", "POST", "/recurring", "Create a recurring transaction schedule."),
    ("update_recurring", "PUT", "/recurring/{series_id}", "Update a recurring schedule."),
    ("delete_recurring", "DELETE", "/recurring/{series_id}", "Delete a recurring schedule."),
    ("review_recurring_detection", "POST", "/recurring/detect", "Accept or dismiss a detected recurring transaction."),
    ("create_saved_report", "POST", "/saved-reports", "Save a report and its layout."),
    ("update_saved_report", "PUT", "/saved-reports/{report_id}", "Update a saved report."),
    ("delete_saved_report", "DELETE", "/saved-reports/{report_id}", "Delete a saved report."),
    ("commit_monarch_import", "POST", "/imports/monarch/commit", "Import the reviewed Monarch CSV using its preview token and the approved duplicate selections."),
)

IMPORT_TOOLS = {"preview_monarch_import", "commit_monarch_import"}
UPLOAD_LIMITS = {"attach_receipt_photo": MAX_UPLOAD, "attach_debt_document": MAX_OBJECT_BYTES}
BINARY_TOOLS = {"get_receipt_photo", "get_debt_document"}


@dataclass(frozen=True)
class McpAccess:
    profile_id: str
    can_write: bool
    credential_id: str | None = None


@dataclass(frozen=True)
class ProfileAction:
    name: str
    method: str
    path: str
    description: str
    write_access: bool
    mutates: bool

    @property
    def api_path(self):
        return PREFIX + self.path

    @property
    def annotations(self):
        external = self.name in {"sync_accounts", "get_company_profile", "search_market_assets",
                                 "save_manual_holding", "refresh_manual_market_quotes"}
        if not self.mutates and not external:
            return READ_ONLY
        return ToolAnnotations(
            readOnlyHint=not self.mutates,
            destructiveHint=self.mutates and (
                self.method in {"PUT", "DELETE", "PATCH"} or self.name.startswith("apply_category_")
                or self.name == "move_category"
            ),
            idempotentHint=self.method in {"GET", "DELETE"} or self.name.startswith("set_"),
            openWorldHint=external,
        )


@dataclass(frozen=True)
class DelegatedAction:
    access: McpAccess
    action: ProfileAction


def tool_catalog():
    return {
        action.name: action
        for routes, write_access, mutates in (
            (READ_ROUTES, False, False), (PRIVATE_READ_ROUTES, True, False), (WRITE_ROUTES, True, True)
        )
        for action in (ProfileAction(*route, write_access, mutates) for route in routes)
    }


def tool_schema(api, action):
    operation = api["paths"][action.api_path][action.method.lower()]
    properties, required = {}, []
    for parameter in operation.get("parameters", []):
        name = parameter["name"]
        if parameter["in"] in {"path", "query"} and name != "profile_id":
            properties[name] = parameter["schema"]
            if parameter.get("required"):
                required.append(name)
    if action.name in IMPORT_TOOLS:
        properties["body"] = ImportRequest.model_json_schema()
        if action.name == "commit_monarch_import":
            properties["body"]["required"].append("preview_token")
        required.append("body")
    elif body := operation.get("requestBody"):
        properties["body"] = body["content"]["application/json"]["schema"]
        if body.get("required"):
            required.append("body")
    if max_bytes := UPLOAD_LIMITS.get(action.name):
        properties["file_base64"] = {"type": "string", "minLength": 4, "maxLength": ((max_bytes + 2) // 3) * 4}
        required.append("file_base64")
        if action.name == "attach_debt_document":
            properties["filename"] = {"type": "string", "minLength": 1, "maxLength": 150}
            required.append("filename")

    definitions = {}

    def convert(schema):
        if isinstance(schema, list):
            return [convert(value) for value in schema]
        if not isinstance(schema, dict):
            return schema
        output = {}
        for key, value in schema.items():
            if key == "$ref" and value.startswith("#/components/schemas/"):
                name = value.rsplit("/", 1)[-1]
                if name not in definitions:
                    definitions[name] = {}
                    definitions[name] = convert(api["components"]["schemas"][name])
                output[key] = "#/$defs/" + name
            else:
                output[key] = convert(value)
        return output

    schema = {"type": "object", "properties": convert(properties), "additionalProperties": False}
    if required:
        schema["required"] = required
    if definitions:
        schema["$defs"] = definitions
    return schema


class ProfileActions:
    def __init__(self, app, origin):
        self.app = app
        self.origin = origin
        self.actions = tool_catalog()

    @cached_property
    def tools(self):
        api = self.app.openapi()
        return {
            name: Tool(name=name, description=action.description, inputSchema=tool_schema(api, action),
                       annotations=action.annotations)
            for name, action in self.actions.items()
        }

    async def run(self, name, arguments, access):
        action = self.actions[name]
        if action.write_access and not access.can_write:
            raise ToolError("This tool requires a Daymark MCP token with read and write access.")
        schema = self.tools[name].inputSchema
        if unknown := arguments.keys() - schema["properties"].keys():
            raise ToolError("Unknown tool arguments: " + ", ".join(sorted(unknown)))
        if missing := set(schema.get("required", [])) - arguments.keys():
            raise ToolError("Missing tool arguments: " + ", ".join(sorted(missing)))
        path = action.api_path
        path_args = {"profile_id": access.profile_id}
        for field in re.findall(r"\{(\w+)\}", path):
            if field == "profile_id":
                continue
            value = arguments[field]
            if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", value):
                raise ToolError(f"Invalid {field}")
            path_args[field] = value
        query = {key: value for key, value in arguments.items()
                 if key not in path_args and key not in {"body", "file_base64", "filename"} and value is not None}
        if any(not isinstance(value, (str, bool, int, float)) for value in query.values()):
            raise ToolError("Filter values must be strings, numbers or booleans.")
        request_data = {"json": arguments["body"]} if "body" in arguments else {}
        if name in UPLOAD_LIMITS:
            encoded = arguments["file_base64"]
            limit = UPLOAD_LIMITS[name]
            if not isinstance(encoded, str) or len(encoded) > ((limit + 2) // 3) * 4:
                raise ToolError("The file is too large or is not valid base64.")
            try:
                payload = base64.b64decode(encoded, validate=True)
            except (ValueError, binascii.Error):
                raise ToolError("The file is not valid base64.") from None
            headers = {"Content-Type": "application/octet-stream"}
            if name == "attach_debt_document":
                filename = arguments["filename"]
                if not isinstance(filename, str) or not 1 <= len(filename) <= 150:
                    raise ToolError("Choose a filename between 1 and 150 characters.")
                headers["X-Daymark-Filename"] = quote(filename, safe="")
            request_data = {"content": payload, "headers": headers}

        async def delegate(scope, receive, send):
            # This identity is only set on an in-process request to an allowlisted route.
            scope[TOOL_SCOPE_KEY] = DelegatedAction(access, action)
            await self.app(scope, receive, send)

        transport = httpx.ASGITransport(app=delegate, raise_app_exceptions=False)
        url = httpx.URL(self.origin + path.format(**path_args), params=query)
        request = httpx.Request(action.method, url, **request_data)
        # Call the in-process transport directly to keep ledger search terms out of HTTPX request logs.
        async with transport:
            result = await transport.handle_async_request(request)
            try:
                await result.aread()
            finally:
                await result.aclose()
        if result.is_error or result.is_redirect:
            if result.status_code >= 500:
                raise ToolError("Daymark could not complete this tool call.")
            detail = result.json().get("detail") if result.headers.get("content-type", "").startswith("application/json") else None
            if isinstance(detail, list):
                detail = "; ".join(f"{'.'.join(map(str, issue['loc']))}: {issue['msg']}" for issue in detail)
            raise ToolError(detail or f"Daymark rejected the request ({result.status_code}).")
        if result.status_code == 204:
            return {"ok": True}
        if name in BINARY_TOOLS:
            mime = result.headers["content-type"]
            data = base64.b64encode(result.content).decode("ascii")
            if mime.startswith("image/"):
                return [ImageContent(type="image", mimeType=mime, data=data)]
            disposition = result.headers.get("content-disposition", "")
            filename = unquote(disposition.split("filename*=UTF-8''", 1)[-1]) if "filename*=" in disposition else "document"
            uri = "daymark://" + access.profile_id + action.path.format(**path_args)
            return [EmbeddedResource(type="resource", resource=BlobResourceContents(uri=uri, mimeType=mime, blob=data,
                                                                                      title=filename))]
        payload = result.json()
        return payload if isinstance(payload, dict) else {"result": payload}
