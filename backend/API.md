# Daymark API contract

The browser and FastAPI share one origin. Local accounts use email and password. Optional Authentik SSO uses confidential OIDC authorization code with PKCE. The browser gets an opaque HTTP-only session cookie. Authenticated mutations require the CSRF header returned by the session endpoint. Profile IDs in URLs never grant access.

| Route | Purpose |
| --- | --- |
| GET /api/health | Check database connectivity |
| GET /api/auth/options | Enabled sign-in methods (`local`, `sso`) and optional SSO recovery URL |
| POST /api/auth/local | Same-origin JSON with email and password. If `changeRequired`, resubmit with a different `newPassword` to start the session. |
| POST /api/auth/accept | Same-origin JSON with invitation token and password. Consumes the token and starts a session. |
| POST /api/auth/forgot | Request a reset for a verified local email. The response does not identify registered addresses. |
| POST /api/auth/reset | Consume a 30-minute reset token and set a password |
| POST /api/auth/password | Authenticated password change with current `password` and `newPassword` |
| POST /api/auth/verify-email | Signed-in local users request a verification code with `{}` and confirm with `code` |
| POST /api/admin/users/{id}/temporary-password | Replace a regular local user’s password and revoke existing browser sessions |
| GET / POST /api/admin/users | List local users or create one with name and email. Include `password` for a temporary password, otherwise Daymark sends an invite. |
| POST /api/admin/users/{id}/resend | Replace a pending invitation |
| DELETE /api/admin/users/{id}/invitation | Cancel a pending invitation |
| GET /api/auth/login and /api/auth/callback | Start and finish Authentik sign-in |
| GET /api/session | Get the signed-in identity, owned and shared profiles, and CSRF token |
| POST /api/logout | Revoke the session |
| GET /api/profiles/{profile}/snapshot | Read accounts, categories, rules and up to 500 recent transactions |
| GET /api/profiles/{profile}/transactions | Read paginated ledger history with optional query, account, category, month, currency, and posted cash-flow filters. For the owner, rows involved in refund tracking carry a `refund` summary, and rows on a reimbursement carry a `reimbursement` summary with a `role` of `purchase`, `payment`, or `possible`. |
| GET /api/profiles/{profile}/accounts/{account}/balance-history | Read dated account balances with an optional `before` cursor |
| GET or PUT /api/profiles/{profile}/accounts/{account}/rewards | Read or save the owner's card reward rates, issuer terms, and optional manual rewards balance |
| GET /api/profiles/{profile}/card-rewards | Read the owner's configured cards and up to ten recent spending categories per currency |
| PATCH /api/profiles/{profile}/accounts/{account} | Set a Daymark account nickname or restore the bank name with `{"nickname": null}` |
| POST /api/profiles/{profile}/links | Start owner-only Plaid Hosted Link |
| POST /api/profiles/{profile}/links/{link}/complete | Check an owner-bound Hosted Link and queue its first import |
| POST /api/profiles/{profile}/imports/monarch/preview | Validate CSV rows and check overlap without writing ledger data |
| POST /api/profiles/{profile}/imports/monarch/commit | Import rows from a verified preview into the owner's profile |
| POST /api/profiles/{profile}/sync | Queue an owner-requested sync |
| POST /api/profiles/{profile}/viewers | Give an existing verified user profile access. Optional `can_edit` enables household editing. |
| PUT /api/profiles/{profile}/viewers/{viewer} | Change a viewer’s household editor role using `can_edit` |
| DELETE /api/profiles/{profile}/viewers/{viewer} | Revoke view access |
| PATCH /api/profiles/{profile}/transactions/{transaction} | Set or clear a category and optionally remember the merchant |
| GET /api/profiles/{profile}/transactions/{transaction}/details | List the owner's note and photo IDs |
| PUT /api/profiles/{profile}/transactions/{transaction}/note | Set or clear the owner's note |
| POST /api/profiles/{profile}/transactions/{transaction}/photos | Attach a JPEG, PNG, or WebP image for private RustFS storage. Returns `503` if receipt storage is unavailable. |
| GET or DELETE /api/profiles/{profile}/transactions/{transaction}/photos/{photo} | Read or remove an owner's receipt photo |
| GET /api/profiles/{profile}/monthly-report | Read posted cash flow, six-month totals, category and account reports, and budget targets by `month` and `currency` |
| PUT /api/profiles/{profile}/budgets/{category} | Set a monthly category limit in minor units or remove it with `amount: 0` |
| GET /api/profiles/{profile}/overview-insights | Read recorded net-worth history, upcoming events, and the owner’s review summary |
| GET or PATCH /api/profiles/{profile}/review | Read the owner’s review inbox or change metadata for up to 100 transactions |
| PUT /api/profiles/{profile}/transactions/{transaction}/splits | Replace splits or send an empty parts array to clear them |
| GET or POST /api/profiles/{profile}/recurring | List upcoming schedules and owner suggestions, or create a schedule |
| PUT or DELETE /api/profiles/{profile}/recurring/{series} | Edit, pause, or remove a confirmed schedule |
| POST /api/profiles/{profile}/recurring/detect | Confirm or dismiss a detected pattern |
| PUT /api/profiles/{profile}/budget-settings/{category}/rollover | Set a rollover start month and optionally a periodic expense target in minor units |
| PUT /api/profiles/{profile}/budget-settings/flex | Group expense categories under one monthly spending limit |
| GET or POST /api/profiles/{profile}/goals | List or create savings goals |
| PUT or DELETE /api/profiles/{profile}/goals/{goal} | Edit or remove a savings goal and its tracked account allocations |
| GET /api/profiles/{profile}/reimbursements | List the owner's reimbursements with their purchases, linked payments, and amount still owed |
| PUT, GET, PATCH, or DELETE /api/profiles/{profile}/reimbursements/{reimbursement} | Start one for up to 50 purchases, read it with suggested incoming payments (or search them with `query`), change the person or expected amount, or stop tracking |
| PUT or DELETE /api/profiles/{profile}/reimbursements/{reimbursement}/payments/{transaction} | Link or unlink a posted incoming payment |
| PUT /api/profiles/{profile}/reimbursements/{reimbursement}/dismissals/{transaction} | Stop suggesting an incoming payment for this reimbursement. A search still finds it, and linking it clears the dismissal. |
| GET /api/profiles/{profile}/warranties | List the owner's product warranties with their linked purchase, product photo, and documents |
| PUT or DELETE /api/profiles/{profile}/warranties/{warranty} | Save or remove a warranty under a client-chosen UUID |
| PUT /api/profiles/{profile}/warranties/{warranty}/claim | Set where a claim on the warranty stands |
| PUT, GET, or DELETE /api/profiles/{profile}/warranties/{warranty}/files/{file} | Attach, read, or remove a product photo or document. Returns `503` if receipt storage is unavailable. |
| POST /api/profiles/{profile}/reports/query | Run a filtered posted-transaction report and compare the preceding period |
| GET or POST /api/profiles/{profile}/saved-reports | List or create named report filters |
| PUT or DELETE /api/profiles/{profile}/saved-reports/{report} | Update or remove a named report |
| POST /api/profiles/{profile}/api-keys | Issue a profile-scoped API key, returned once |
| GET /api/profiles/{profile}/api-keys | List the owner's active API keys without their secrets |
| DELETE /api/profiles/{profile}/api-keys/{key} | Revoke an API key |
| POST /api/profiles/{profile}/mcp-tokens | Issue a scoped credential, returned once |
| GET /api/profiles/{profile}/mcp-tokens | List the owner's credentials without their secrets |
| DELETE /api/profiles/{profile}/mcp-tokens/{token} | Revoke a credential |
| GET or POST /api/profiles/{profile}/ai/assistant | Read assistant availability and policy, or submit a question with that policy. Owner only. |
| GET or POST /api/admin/ai/providers | List or add a model provider as a site administrator |
| PUT or DELETE /api/admin/ai/providers/{id} | Update or remove a saved provider |
| POST /api/admin/ai/providers/{id}/refresh or /test | Refresh the model catalog or test a selected model with fictional data |
| GET /api/admin/ai/features | Read global AI feature configuration |
| PUT /api/admin/ai/default-model | Set the default model for the instance |
| PUT /api/admin/ai/features/{task} | Configure `assistant` or `transaction-categorization` globally |
| POST /mcp | Discover or call profile-scoped MCP tools over Streamable HTTP using a Daymark bearer token |

Anonymous requests receive HTTP 401. A nonexistent or inaccessible profile receives HTTP 404. Viewers get HTTP 403 from owner operations on a profile they can view. External provider failures return a safe error. Auth responses and financial data use no-store.

## Read-only API

In **Settings → API**, create an API key and copy the API base URL. Send `Authorization: Bearer <API key>` with each request. The key determines the profile. API keys are accepted under `/api/v1` and MCP bearer tokens are accepted at `/mcp`. Browser routes use the signed-in session.

| GET route | Result |
| --- | --- |
| `/api/v1` | Relative paths to the available read endpoints |
| `/api/v1/accounts` | Accounts and last recorded balances |
| `/api/v1/transactions` | Ledger entries with optional inclusive `start`, `end`, `limit` (1–100), and `offset` |
| `/api/v1/spending` | Posted outflows by currency and category. Requires inclusive `start` and `end`. |
| `/api/v1/sync-status` | Last successful import and upstream update per institution |

Use `YYYY-MM-DD` dates. Amounts are in minor currency units. Read endpoints do not return attached photos or private notes.

### Converted refund amounts

For `POST /api/profiles/{profile}/reports/query` with `convert_currency: true`, linked credits reverse spending in the purchase category at the purchase rate. Each entry stays on its own posting date. Totals, groups and monthly points may include a signed `fx` in display-currency minor units. Use `net = income - spending + (fx ?? 0)`. Rows with `hasRefund` can have zero spending after a full return.

The current period’s `refundFx` array lists nonzero exchange differences by credit. Each entry includes `id`, `merchant`, `purchaseDate`, `date`, `basis` (purchase rate), `credit` (refund rate) and `fx` (credit minus basis). Category filters limit these amounts to the matching parts of a split. `missingRateDays` counts unavailable basis dates. `missingRefundRates` counts credits with known basis but unavailable refund rates across the current and comparison periods. Their spending reversals are included and unknown differences are omitted.

## MCP

Use **Settings → MCP** to issue a token for the selected profile. Set `access` to `read` or `read_write` when creating a token through the browser API. The default is `read`, including for tokens created before write access was added. Send `Authorization: Bearer <token>` to `/mcp`. Tool discovery reflects the token's access. MCP credentials are usable only at `/mcp`.

| Workflow | Tools |
| --- | --- |
| Find an account or credit card | `search_accounts`, `get_account`, `get_balance_history`, `get_card_rewards` |
| Find transactions | `search_transactions`, `list_transactions`, `get_transaction` |
| Read a budget | `get_budget` with a month and currency, `list_categories` for category IDs |
| Create or edit a budget | `set_budget`, `set_flexible_budget`, `set_budget_rollover`, `set_savings_contribution` |
| Maintain financial records | Manual accounts and entries, categories and rules, transaction details and receipts, goals, debts and attachments, recurring schedules, saved reports, and CSV imports |
| Review financial data | Dashboard insights, investments, spending, reports, and sync status |

`search_transactions` supports account ID as `account`, category, amount flow, currency, dates, merchant, and general search. Omit filters to query all transactions for the connected profile. Pass the returned `nextAfter` as `after` until it is null. The older `list_transactions` retains its array response and accepts `account_id`.

`set_budget` uses the same month and category rules as the web app. This example sets an expense limit of USD 450 for December 2026.

```json
{
  "category_id": "<category ID from list_categories>",
  "body": {"month": "2026-12", "currency": "USD", "amount": 45000}
}
```

Tools that change records or open private notes and files require a read-and-write token. File uploads take base64 file data and use the same size and type limits as the web app. New bank links, sign-in, profile sharing, and credential management are browser workflows. MCP writes update Daymark's records. Bank syncing is a separate tool that requests data from linked providers.

Use `list_manual_holdings` and `search_market_assets` for manual investment accounts. `save_manual_holding` takes the account ID, a UUID for the holding, and quantity. Money fields in the holding body are decimal currency amounts. A manual `unit_price` may include `unit_currency`. Daymark keeps the entered unit price, source currency, and timestamp, and values the position in the account currency. For U.S. stocks and ETFs in USD or EUR accounts, set `market_symbol` with `asset_type` of `equity`. For manual values, send `name` and `unit_price`. `cost_basis` is the total amount paid for that position. `refresh_manual_market_quotes` fetches eligible Finnhub quotes and keeps existing values for any unavailable quotes.

Use `track_refund` with a pending or posted purchase ID and an `expected` amount in minor units. `get_refund_status` returns linked credits, remaining amounts, and candidates. Once the purchase posts, use `find_refund_credits` to search existing credits in the same currency, then `decide_refund_match` to link or dismiss a posted credit. `stop_refund_tracking` pauses matching and keeps linked credits.

Refunds and reimbursements follow the final total when the expected amount equals the full purchase or group total. Partial amounts are capped at the new total. The bank must keep the transaction ID or explicitly identify its pending predecessor. Reimbursement purchases include a `pending` flag.

## Browser workflows

Category management uses POST /categories, PATCH or DELETE /categories/{category}, and POST /categories/{category}/move under the profile route. Rule management uses POST /rules, PUT or DELETE /rules/{rule}, and POST /rules/apply. Every mutation is owner-only. Invalid or cross-profile category and rule references are rejected. GET /rules/{rule}/preview returns a fingerprint and the matches for that rule. POST /rules/{rule}/apply accepts the fingerprint as `preview` and returns 409 if the matches or rule changed. Manual category choices and splits are preserved.

`POST /links` accepts an optional `reconnect_item_id` from the snapshot's connection list. In reconnect mode, completion uses that existing Item without exchanging a public token. It returns `pending`, `closed`, or `reconnected`. A successful completion queues a sync and can be checked again safely.

For CSV import, send `kind` (`transactions` or `balances`), UTF-8 `csv`, and `accounts` (source name to destination account ID). Use the empty string as the source name for a file with no account column. Commit by resending that payload with `preview_token` from the response's `previewToken` and any `include_possible` row numbers the owner explicitly chose to keep. The API returns 409 if a change to the input or ledger invalidates the preview. Existing imported rows are preserved and exact re-imports are skipped. The write is atomic and serialized with a Plaid sync for the same profile.

Use `nextAfter` as the `after` query parameter for transaction history and `nextBefore` as the `before` parameter for balance history. Both cursors advance toward older dates. Imported notes and tags require a profile owner session or a read-and-write MCP token.

The owner can save a `note` of up to 4,000 characters and attach up to five photos per transaction. Send each image as a raw request body no larger than 1 MiB. Daymark validates the image, converts it to JPEG, and strips embedded metadata. Notes and photos are accessible only to the profile owner.

A warranty takes `name`, `purchased_on`, and optional `description`, `model_number`, `serial_number`, `retailer`, `price` with `currency`, and `transaction_id`. Send `term_length` with a `term_unit` of `day`, `month`, or `year`, or leave both out for a lifetime warranty. Daymark returns `expiresOn`, the last covered day, and the linked transaction with its receipt photo IDs. One transaction can be linked from several warranties, and removing a transaction unlinks its warranties without deleting them. Upload a file as a raw body of up to 5 MiB with its name URL-encoded in `X-Daymark-Filename`. Add `?kind=photo` to set the single product photo. Other uploads are documents, up to ten per warranty. Images are converted to JPEG with embedded metadata stripped, and PDFs are stored as sent. Warranties and their files are accessible only to the profile owner.

Set a claim with `{"status": ...}`, one of `none`, `filed`, `awaiting_return`, `awaiting_refund`, `awaiting_replacement`, `refunded`, `replaced`, or `rejected`. Any status can follow any other. The list returns `claimStatus` and `claimUpdatedAt`, the time of the last change, which is empty while the status is `none`. Saving the warranty itself leaves its claim unchanged.

Card rewards use the `cash` or `points` unit. `baseRate` and each category `rate` are hundredths of a percent or hundredths of a point per currency unit. `pointValue` is hundredths of a cent per point. `balance` is an optional manually recorded amount in hundredths of the reward unit. Daymark compares exact category rates, then group rates, then the card's base rate.

Use a `YYYY-MM` month and one ledger currency per report. Reports count posted transactions and exclude transfers and credit-card payments. Positive amounts assigned to expense categories reduce spending, such as for refunds. Pass `posted_only=true` alongside the report's filters to browse the matching ledger rows. Budget writes also take `month` and `currency` and are limited to assignable expense categories.
