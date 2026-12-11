# Daymark

Daymark is an MIT-licensed, self-hosted personal finance dashboard. It connects bank accounts and cards through Plaid, stores a ledger in PostgreSQL, and gives Hermes profile-scoped MCP access with optional write permissions. Authentik OIDC provides separate sign-ins. Profile owners can share balances and transactions with other Daymark users.

Use **Recurring** to confirm patterns in posted activity and see an estimated schedule. **Review** supports bulk categorization, merchant names, tags, and splits while notes and receipts stay private to the owner. **Budget** supports category limits, rollovers, and shared flexible spending limits. **Reports** saves date ranges and filters with transaction drilldowns. Overview net-worth history uses recorded balances from bank syncs and imported balance history.

In **Goals**, follow the full balances of one or more accounts, set aside fixed amounts, or combine both. Open a goal to see contribution history and an estimated completion month. The estimate averages up to six completed months of actual contributions recorded in Budget, or the net posted activity in accounts linked by full balance when contributions have yet to be recorded.

Use **Debts** to track personal loans, daily simple interest, and repayments by person. In **Debts → People**, link a contact with the verified email they use to sign in to Daymark. When you share a debt, that person sees a read-only ledger and an unread notice in **Debts → Shared with me**. Notes and attached contracts stay private to the owner.

In **Transactions**, open a purchase someone will pay you back for and choose **Track a reimbursement**. The card works like refund tracking: it shows what is expected, received, and still owed, suggests incoming payments that match, and lets you link or dismiss them. Select several purchases to track them as one reimbursement. **Reimbursements** on the Transactions page lists who still owes you.

Use **Warranties** to record what you bought, how long it is covered, and where the receipt is. Choose a preset length, a custom one, or a lifetime warranty, and Daymark shows the last covered day and flags warranties ending within 90 days. Link the purchase from **Transactions** to fill in the date, store, and price and to show that transaction's receipt photos. You can also add a product photo, a model number, a serial number, and PDF or photo documents. Search by product, store, model, or serial number when you need to make a claim. Open a warranty and choose **Start a claim** to follow it from filed, through awaiting a return, refund, or replacement, to refunded, replaced, or rejected. Select a later step, then what you are waiting for or how it ended. The **Open claims** filter lists the ones still in progress. Warranties stay private to the owner.

Use **Taxes** to see each tax year's income and realized investment gains and losses for every country you report to. Add your tax places in **Settings**, then **Taxes**, with the currency each one reports in, the day its tax year starts, and whether it counts everything you own and earn or only accounts held in that country. Say where each account is held, and choose accounts, income categories, or single transactions to always count or never count in a place. Daymark converts each amount at the ECB rate for its date. Income comes from transactions in income categories and is grouped as employment, interest, dividends, rental, or other income. Daymark picks the group from each category's name, and you can choose it yourself under **Income categories**. Realized results come from the result your broker reports for each closing trade and are marked as an estimate when a trade is in another currency than the tax place. Daymark also shows when the shares in each sale were bought. It reads the purchase dates from the closed lots in your Interactive Brokers report. Without closed lots, it matches each sale to your oldest purchases on record, first in, first out. The page also lists what to check before you file, such as deposits without a category, accounts with no country, and amounts with no exchange rate. Select a total to see the transactions or trades behind it, or download the year as a CSV file. For Portugal and the United States, the page also estimates the tax on interest, dividends, rental income, and net realized gains. It shows each step of the sum and lists what it leaves out. Portugal compares the flat rates with englobamento. The United States estimate is federal only. It taxes sales held for more than one year at the long-term rates and the rest at ordinary rates. It shows a range, because Daymark does not know which dividends are qualified. A sale with no purchase date on record is counted both ways. Answer the estimate's questions, such as filing status and other income, to tax the income at your own rate. Daymark does not estimate tax on employment income, apply treaty relief or credits for tax paid in another country, or fill in a return. Each country's rates are one small file per tax year. To add a country or a year, see [`backend/daymark/tax_rules/README.md`](backend/daymark/tax_rules/README.md). Taxes are private to the owner.

In **Debts → Payoff planner**, linked credit and loan accounts appear alongside manual accounts and personal loans you owe. Add APR and statement payment amounts to compare scheduled payments, avalanche, and snowball. Compare extra monthly payments or a one-time extra payment to see projected payoff dates and interest. Simulations do not create payments or update budgets.

In **Reports**, switch between Cash Flow, Spending, and Income. Use the flow diagram to see where money went, or use trend bars to compare months. Donut, ranked bar, and treemap views show which groups account for the most spending or income. Select a chart segment or breakdown row to open its transactions. Saved reports keep the chosen chart, grouping, and filters.

In **Settings → Categories**, edit a group or category to choose a different icon. The icon appears in the category list, transactions, budget, and category report breakdowns.

In **Budget**, set monthly income targets, expense limits, and planned contributions for savings goals. A negative expense amount reduces the plan. Limits within flexible spending allocate part of the shared pool. Savings targets can repeat from the selected month, and each month's contributed amount is recorded separately.

In **Debts**, track personal loans, due dates, and partial repayments in your own profile. Each repayment updates the outstanding amount and stays in the loan history.

In **Accounts**, open a credit card to enter its base rate, category bonuses, and optional manual rewards balance. On the **Overview**, search spending categories or expand the ten categories with the highest posted spending over 90 days. Daymark compares the rates you enter, using your estimated value per point for points and miles. Plaid identifies cards through account data. Its consumer-facing Accounts and Liabilities APIs do not include reward balances. [Plaid Accounts](https://plaid.com/docs/api/accounts/) · [Plaid Liabilities](https://plaid.com/docs/api/products/liabilities/)

[Try the sample dashboard](#try-the-sample-dashboard) · [Run with connected data](#run-with-connected-data) · [Import from Monarch](#import-from-monarch) · [Environment variables](#environment-variables) · [Contribute](CONTRIBUTING.md)

## Try the sample dashboard

Install a [supported Node version for Angular 22](https://angular.dev/reference/versions). From the repository root, run:

```sh
npm ci
npm start
```

Open [http://127.0.0.1:4200](http://127.0.0.1:4200). The sample session resets on reload and runs without a database, Authentik, or Plaid keys.

## Run with connected data

Install Python 3.12 or newer, [uv](https://docs.astral.sh/uv/getting-started/installation/), and the Node version above. You also need an Authentik instance and a Plaid developer account. Use Docker Compose for PostgreSQL and Redis, or supply your own services.

### 1. Start PostgreSQL and Redis

Copy [.env.compose.example](.env.compose.example) to `.env` **at the repository root**. Replace `DAYMARK_POSTGRES_PASSWORD` with a local password, such as the output of `openssl rand -hex 24`.

```sh
cp .env.compose.example .env
# Edit .env before starting the services.
docker compose up -d --wait
docker compose ps
```

[compose.yaml](compose.yaml) runs the two dependencies. PostgreSQL listens on `127.0.0.1:5432` with database and user `daymark`. Redis listens on `127.0.0.1:6379`. Named volumes preserve both services' data across restarts. The PostgreSQL container uses the configured password when it first initializes its volume. To change an existing database password, rotate it in PostgreSQL and update the application URL. [Docker Compose environment files](https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation/) · [PostgreSQL image](https://hub.docker.com/_/postgres)

To run the application in containers too, complete the backend environment and OIDC setup below and use the Compose override. It builds the app from this checkout, applies migrations, and starts the web UI, API, worker, and scheduler with the bundled database and broker. The web UI listens on loopback at port 4200. For remote access, put it behind your HTTPS reverse proxy and set the matching Daymark origin and OIDC callback.

```sh
docker compose -f compose.yaml -f compose.app.yaml up -d --build
```

For recoverable full-instance backups, follow the [PostgreSQL and RustFS restore guide](backend/README.md#backup-and-restore).

### 2. Create the backend configuration

Copy [.env.example](.env.example) to **`backend/.env`** and run API, migration, and Celery commands from `backend/`. Use the same PostgreSQL password from the Compose file in `DAYMARK_DATABASE_URL`. URL-encode any reserved characters in the username or password.

```sh
cp .env.example backend/.env
cd backend
uv sync --locked

# Copy each generated value into its corresponding backend/.env variable.
openssl rand -hex 32
uv run --locked python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
```

`openssl rand -hex 32` generates `DAYMARK_SESSION_SECRET`. The Python command generates `DAYMARK_ENCRYPTION_KEY`. Keep both private and preserve the encryption key separately from database backups so Daymark can reopen stored Plaid credentials. For existing PostgreSQL or Redis services, set their connection URLs in `backend/.env`. To start just one bundled dependency, add `postgres` or `redis` to the Compose command. Compose still reads the root `.env` when parsing the file.

### 3. Configure Authentik sign-in

Register a confidential OAuth2/OIDC provider and application in Authentik with authorization code and PKCE. Register the strict local redirect URI `http://127.0.0.1:4200/api/auth/callback`. Set `DAYMARK_OIDC_ISSUER` to the issuer reported by Authentik's discovery document, including the trailing slash if present, then set the client ID and secret in `backend/.env`. Use the same origin in your browser and `DAYMARK_ORIGIN`. [Authentik OAuth2 provider](https://docs.goauthentik.io/add-secure-apps/providers/oauth2/)

Daymark requests `openid profile email`. Sharing by email requires the recipient to sign in first and Authentik to provide a verified email claim. [Backend guide](backend/README.md#authentik)

### 4. Configure Plaid Sandbox

In the [Plaid Dashboard](https://dashboard.plaid.com/developers/keys), open **Build → Keys** for your team. Copy the **Client ID** and **Sandbox secret** into `DAYMARK_PLAID_CLIENT_ID` and `DAYMARK_PLAID_SECRET` in `backend/.env`. Keep `DAYMARK_PLAID_ENVIRONMENT=sandbox` for testing. The UI uses Plaid Hosted Link and imports synthetic balances and transactions in this mode. [Plaid Sandbox](https://plaid.com/docs/sandbox/)

For a production deployment, use a separate PostgreSQL database and Daymark secrets. Configure your production Plaid credentials and set `DAYMARK_PLAID_ENVIRONMENT=production` once your Plaid team has access to Transactions in production. Connect real institutions using that deployment. [Plaid Hosted Link](https://plaid.com/docs/link/hosted-link/)

Daymark can also sync European accounts through Enable Banking and US accounts through Teller. Both can run alongside Plaid and Interactive Brokers. See [Enable Banking and Teller setup](backend/README.md#enable-banking-and-teller).

### 5. Run the API, worker, and frontend

Run the database migration and start the API from `backend/`.

```sh
uv run --locked alembic upgrade head
uv run --locked uvicorn daymark.app:create_app --factory --host 127.0.0.1 --port 8000 --no-access-log
```

From another terminal, check `curl -fsS http://127.0.0.1:8000/api/health`. A healthy response is `{"status":"ok"}`.

The example enables Redis as the Celery broker. If that URL is configured, start the worker before linking your first account. Start one Beat scheduler for periodic syncs. Run each command in a separate terminal from `backend/`.

```sh
uv run --locked celery -A daymark.worker:celery worker --loglevel=INFO
```

```sh
uv run --locked celery -A daymark.worker:celery beat --loglevel=INFO
```

For a local setup with initial and manual sync only, omit `DAYMARK_BROKER_URL` from `backend/.env`. The API runs those syncs in process. [Background sync guide](backend/README.md#plaid-and-background-sync)

In a separate terminal at the repository root, run:

```sh
npm ci
npm run start:live
```

Open [http://127.0.0.1:4200](http://127.0.0.1:4200) and sign in. To connect a Sandbox bank:

1. Go to **Accounts → Add account → Plaid**.
2. In the Plaid tab that opens, choose a test institution, such as First Platypus Bank. If the browser blocks the new tab, select **Open Plaid** in Daymark. Use the Sandbox username `user_good` and password `pass_good` if prompted. [Plaid test credentials](https://plaid.com/docs/sandbox/test-credentials/)
3. Return to Daymark and select **Check connection**. The first sync may take a few minutes. In **Accounts**, select **Refresh status** to see when the import finishes.

If a bank asks you to sign in again, go to **Accounts → Bank connections → Reconnect**. Finish the same bank’s sign-in on Plaid and return to **Check connection**. Daymark resumes syncing the original connection with its existing accounts and history. [Plaid update mode](https://plaid.com/docs/link/update-mode/)

## Connect Interactive Brokers

Open **Accounts → Add account → Interactive Brokers** for the guided setup.
Create an IBKR Activity Flex Query scoped to the brokerage accounts you want in
Daymark. Check the accounts in **Delivery Configuration → Add/Edit Account(s)**
even if you already selected them in the portal header. Include the base-currency NAV section with Account ID, Account Alias,
Currency, Report Date, and Total. Choose XML and Last Business Day, with a
year-month-day date format. The guided setup lists the optional Open Positions
and Trades sections. In Trades, choose Executions and Closed Lots so that
**Taxes** knows when the shares in each sale were bought. Paste the query ID and Flex Web Service token into
Daymark. The existing worker syncs daily account values and balance history.
Use **Accounts → Connections → Update connection** to replace an expired token
or authorize a changed query. This connection uses IBKR directly and consumes
no Plaid connection. [IBKR Flex setup](https://www.interactivebrokers.com/docs/web-api/flex-web-service/introduction)

## Research a company

Open a listed holding in **Investments** for its company profile and your positions. Use **Find a company** to search U.S. tickers or company names, including investments you do not hold. Available Finnhub data includes quotes, valuation and financial ratios, dividends, quarterly EPS versus estimates, analyst recommendations and price targets, reported annual figures, share ownership, and recent news. The page labels missing values and sections that Finnhub restricts under the current key. Search and profile coverage vary by listing and Finnhub plan. The price chart builds from saved quotes.

The overview links to separate reports for valuation, growth forecasts, past performance, financial health, dividends, ownership and management, and news and filings. Past performance includes fiscal-year revenue and expense breakdowns, quarterly EPS comparisons, and free cash flow where the filing supplies the inputs. Peer multiples use Daymark’s saved company records.

With Celery beat and a Finnhub key configured, Daymark refreshes distinct held listings at midnight America/New_York. Searches and unheld profiles refresh on demand after 24 hours. Public data is shared in the server database. Daymark sends lookup terms and ticker symbols to Finnhub. Position quantities, costs, account names, and profile IDs stay in Daymark.

## Track a manual account

For investments, choose **Investment** and enter the cash available in the account. Open the account and use **Add holding** to look up a U.S. stock or ETF, or give an asset a name and set its value per unit. You can record the total cost basis to see unrealized gain or loss. Use a manual value for private shares or physical holdings, such as a collection of gold coins.

The Investments page includes manual and connected accounts in its portfolio selector and value history. You can update a holding as its quantity or valuation changes. Opening cash and holdings are added together. A holding records a position you own, and cash deposits or withdrawals are entered separately through the manual ledger.

Get a [Finnhub API key](https://finnhub.io/register) and save it from **Admin → API keys** or set `DAYMARK_FINNHUB_API_KEY` in `backend/.env` (or the server environment for the API and Celery). Finnhub powers company profiles, U.S. stock and ETF lookup, and quotes for USD and EUR manual investment accounts. U.S. quotes in EUR accounts are converted using the ECB reference rate for the quote date or the most recent rate before it. Custom assets, direct commodities, and assets outside that quote coverage can use manual values. Existing holdings keep their last recorded quotes when coverage or a refresh is unavailable. Use **Refresh quotes** in Accounts or run the Celery worker and scheduler to refresh eligible holdings every four hours.

In a manual investment account, select **Add holding → Gold or silver coin**. Search the dealer catalog and built-in presets such as the George V Full Sovereign and Half-Sovereign, or enter a coin's gross weight in grams or troy ounces and its purity as a percentage. Daymark multiplies the fine metal content by the EUR spot price. The original holding value and optional cost basis are in EUR. Other account currencies use Daymark's dated ECB conversion for account totals. **Dealer prices** shows recent U.S. asking prices for coins in the dealer catalog. Coin search and spot pricing work without API keys. Use **Refresh quotes** to update the valuation, or run the existing Celery worker and scheduler for automatic refreshes. If a quote is unavailable, Daymark keeps the last recorded value. Use **Manual value** for a collectible valuation that includes a premium. [Bullion Price Check](https://bullionpricecheck.com/developers/), [Gold API](https://gold-api.com/docs), [The Royal Mint](https://www.royalmint.com/sovereign/weight/)

In **Add holding → Manual value**, choose **Trading card**, **Watch**, **Crypto**, **Motorcycle**, **RV**, or **Real estate**. Each type accepts a manual value with the relevant details. Crypto is also available in a manual crypto wallet. Optional lookup keys can be set under **Admin → API keys** or through the server environment.

| Provider | Environment variable | What Daymark uses |
| --- | --- | --- |
| [CoinGecko Demo](https://support.coingecko.com/articles/9471335603-user-guide-how-to-sign-up-for-coingecko-demo-api-and-generate-an-api-key) | `DAYMARK_COINGECKO_API_KEY` | EUR prices by CoinGecko ID such as `bitcoin`. Enable **Use automatic EUR quotes** to refresh net worth. |
| [MarketCheck](https://docs.marketcheck.com/docs/get-started/api/introduction) | `DAYMARK_MARKETCHECK_API_KEY` | U.S. motorcycle and RV dealer asking-price ranges by make, model, year, and optional mileage. |
| [RentCast](https://developers.rentcast.io/reference/value-estimate) | `DAYMARK_RENTCAST_API_KEY` | An estimate and comparable range for a U.S. property address. The address is sent only when you request the estimate. |
| [WatchCharts](https://watchcharts.com/api) | `DAYMARK_WATCHCHARTS_API_KEY` | An appraisal for a used watch with box and papers. Enter brand and reference or a WatchCharts UUID. |
| [PriceCharting](https://www.pricecharting.com/api-documentation) | `DAYMARK_PRICECHARTING_API_KEY` | A price-guide estimate for a specific trading card product ID and grade. |

Only add WatchCharts and PriceCharting keys if the provider license covers your installation and its users. Non-crypto lookups appear alongside your recorded value. They do not automatically change net worth. Real estate outside the U.S. uses manual valuations.

### Vehicles

Use **Accounts → Add account → Car** to record a vehicle and a dated value in its original currency. The vehicle appears in net worth and has its own valuation history. Link an existing loan to see equity when both use the same currency.

Configure lookups in **Admin → API keys → CarAPI.dev** or set these variables in `backend/.env` or the server environment. Restart the API after editing environment variables. Changes saved in Admin take effect immediately and override the corresponding server defaults. **Use server settings** and **Use server key** restore environment precedence independently.

| Variable | Default | Purpose |
| --- | --- | --- |
| `DAYMARK_VEHICLE_VIN_LOOKUP` | `true` | Allow free NHTSA VIN autofill for U.S.-market cars. |
| `DAYMARK_CARAPI_API_KEY` | empty | Enable authenticated CarAPI.dev requests when the corresponding option is enabled. |
| `DAYMARK_VEHICLE_PLATE_LOOKUP` | `false` | Allow CarAPI.dev U.S. plate lookup with a registration state. VIN autofill must also be enabled. |
| `DAYMARK_VEHICLE_ESTIMATES` | `true` | Allow on-demand CarAPI.dev previews for U.S. and Portuguese resale markets when a key is configured. |

CarAPI.dev previews are shown live. Saved valuations are entered by the profile owner. Admin shows CarAPI.dev requests recorded by this installation, which may differ from the provider's account-wide usage. **Settings → API** and **Settings → MCP** show each credential’s last use and activity across the current and previous 29 UTC days. MCP activity counts tool calls. Daymark counts activity from the time this version starts running.

### Managing integration credentials in Admin

**Admin → API keys** can update Plaid credentials for the deployed environment, the Brevo API key and verified sender address, Finnhub, and vehicle settings. The API and worker read these overrides from encrypted storage. The server settings controls restore the corresponding environment variables. Configure SMTP under **Admin → Email**. Daymark uses Brevo when SMTP is unconfigured. Scheduled email requires the Celery worker and scheduler.

Under **Admin → Users**, an administrator can rotate the Authentik client secret for the configured OAuth application. Daymark activates the candidate only after an Authentik round trip verifies the same administrator. To revert to the server secret, choose **Verify server secret**. Set `DAYMARK_SSO_ENVIRONMENT_ONLY=true` and restart the API to force the deployment secret during recovery. The issuer and client ID, database and broker URLs, encryption key, and session secret remain deployment settings.

Go to **Accounts → Add account → Manual account** and enter the opening balance before the first transaction you plan to record. Manual accounts work without Plaid credentials. Open the account and select **Record transaction** to log an expense, income, a deposit, or a withdrawal. Deposits and withdrawals are treated as transfers. Expenses and income appear in cash flow and reports. Each entry updates the account balance and its history from the transaction date onward.

## Track a refund

Open a posted purchase in **Transactions** and choose **Track a refund**. Enter the full or partial amount you expect.

Daymark links a posted credit automatically when the account, currency, merchant evidence, and outstanding amount identify one matching purchase within 180 days. Different amounts, amount-only matches, and competing purchases appear under **Possible refunds**. Use **Link refund** to confirm a credit or **Dismiss** to remove it from the suggestions. The purchase shows amounts returned and still due, with links to the individual credits. Each credit links back to its purchase.

If the credit has already posted, choose **Link a transaction** to find it by amount, merchant, statement text, or account. You can select a credit in the same currency from another account in your profile.

## Import from Monarch

1. In Monarch on the web, open **Settings → Data** and download your transactions or your account balances. You can also export from an individual account. [Monarch history export](https://help.monarch.com/hc/en-us/articles/15526600975764-Downloading-Transaction-or-Account-History)
2. In Daymark, connect the destinations and wait for Plaid's initial sync so the preview can detect overlap. Open **Settings → Data → Import history**, choose **Transactions** or **Balance history**, select a CSV, and map each source to its Daymark account. For a single-account file with no `Account` column, select the destination for the entire file.
3. Select **Preview import**. Daymark skips previously imported transactions and identical balance entries. A transaction with the same account, date, and amount as an existing ledger entry is a possible duplicate. Include it only if it is a separate charge. If a balance for the date already exists with a different value, review the conflict and correct the source file as needed. Daymark preserves the existing balance.
4. Confirm the import. Find older transactions with search or the month filter in **Transactions**. To see imported balances, select the account and choose **View balance history**.

Import files up to 2 MB and 5,000 rows at a time. Use UTF-8 and dates in `YYYY-MM-DD` format. Amounts use the destination account's currency. Daymark preserves the exported balance sign and keeps historical balances separate from the current bank balance. Transaction imports retain the original description, notes, and tags when included. The owner can see imported notes and tags in transaction details.

For a manual account, import records dated before its opening date. The opening balance should already reflect that earlier activity.

## Environment variables

Compose reads the repository-root `.env`. The API, Alembic, and Celery read `backend/.env` when run from `backend/`. You can also supply these values through the corresponding process environment. Keep populated files out of Git and store API secrets on the backend host.

| Variable | Where | Default or example | Purpose |
| --- | --- | --- | --- |
| `DAYMARK_POSTGRES_PASSWORD` | Root `.env` | Required for Compose | Initializes the local PostgreSQL password. |
| `DAYMARK_DATABASE_URL` | `backend/.env` | `postgresql+psycopg://daymark:<password>@127.0.0.1:5432/daymark` | PostgreSQL connection used by the API, migrations, and worker. The code default uses the same host and database without a password. Set the full URL when using Compose. |
| `DAYMARK_BROKER_URL` | `backend/.env` | Unset by default. The example uses `redis://127.0.0.1:6379/0`. | Celery broker. Leave unset for in-process initial and manual syncs during local development. |
| `DAYMARK_PLAID_COUNTRY_CODES` | `backend/.env` | `["US","CA"]` | JSON list of Plaid Link regions enabled for the client. |
| `DAYMARK_PLAID_WEBHOOKS` | `backend/.env` | `false` | Enable signed Plaid transaction webhooks through a publicly reachable HTTPS origin. |
| `DAYMARK_PLAID_LIABILITIES` | `backend/.env` | `false` | Request Plaid Liabilities for new connections when supported and import statement APR and minimums. Check your Plaid plan before enabling. |
| `DAYMARK_BREVO_API_KEY` | `backend/.env` | Unset | Brevo transactional email API key. |
| `DAYMARK_BREVO_SENDER_EMAIL` | `backend/.env` | Unset | Verified Brevo sender for opt-in digests and alerts. |
| `DAYMARK_SMTP_HOST` | `backend/.env` | Unset | SMTP server for opt-in digests and alerts. Set it with `DAYMARK_SMTP_SENDER_EMAIL`. SMTP takes precedence over Brevo. |
| `DAYMARK_SMTP_PORT` | `backend/.env` | `587` | SMTP port, from 1 to 65535. |
| `DAYMARK_SMTP_SECURITY` | `backend/.env` | `starttls` | `starttls`, `tls` for a TLS-only port such as 465, or `none`. `none` is accepted only for a loopback host. |
| `DAYMARK_SMTP_USERNAME`, `DAYMARK_SMTP_PASSWORD` | `backend/.env` | Unset | SMTP sign-in. Set both, or leave both unset for a server that needs no sign-in. |
| `DAYMARK_SMTP_SENDER_EMAIL` | `backend/.env` | Unset | From address for SMTP email. |
| `DAYMARK_SMTP_CA_BUNDLE` | `backend/.env` | Unset | PEM file that adds a private CA for server-configured SMTP. TLS still verifies the server hostname. |
| `DAYMARK_PUSH_PRIVATE_KEY` | `backend/.env` | Unset | Dedicated VAPID private key for browser notifications. |
| `DAYMARK_PUSH_CONTACT_EMAIL` | `backend/.env` | Unset | VAPID contact address for the instance operator. |
| `DAYMARK_ORIGIN` | `backend/.env` | `http://127.0.0.1:4200` | Browser-facing origin without a trailing slash. Use HTTPS outside loopback. |
| `DAYMARK_PUBLIC_ORIGIN` | `backend/.env` | Optional | Additional HTTPS origin without a trailing slash. Register its strict Authentik callback and have the reverse proxy pass its hostname as the upstream Host. |
| `DAYMARK_SESSION_SECRET` | `backend/.env` | Required, at least 32 characters | Random secret for sign-in state and CSRF protection. |
| `DAYMARK_ENCRYPTION_KEY` | `backend/.env` | Required, generated Fernet key | Encrypts stored Plaid access credentials, the Finnhub key, and SMTP settings saved in Admin. |
| `DAYMARK_OIDC_ISSUER` | `backend/.env` | Required | Exact issuer value from Authentik discovery. |
| `DAYMARK_OIDC_RECOVERY_PATH` | `backend/.env` | Unset | Authentik flow path used for the password-reset link on the sign-in page. |
| `DAYMARK_OIDC_EMAIL_VERIFICATION_PATH` | `backend/.env` | Unset | Authentik flow path used to confirm the registered address from Settings → Notifications. |
| `DAYMARK_OIDC_CLIENT_ID` | `backend/.env` | Required | Authentik OAuth client ID. |
| `DAYMARK_OIDC_CLIENT_SECRET` | `backend/.env` | Required | Authentik confidential-client secret. |
| `DAYMARK_PLAID_ENVIRONMENT` | `backend/.env` | `sandbox`, or `production` | Selects the Plaid environment. |
| `DAYMARK_PLAID_CLIENT_ID` | `backend/.env` | Required for bank linking | Client ID from the Plaid Dashboard. |
| `DAYMARK_PLAID_SECRET` | `backend/.env` | Required for bank linking | Plaid secret that matches the selected environment. |
| `DAYMARK_TELLER_ENVIRONMENT` | `backend/.env` | `sandbox` | Set `development` to test with real accounts or `production` for an approved live app. |
| `DAYMARK_TELLER_APPLICATION_ID` | `backend/.env` | Optional | Teller application ID. |
| `DAYMARK_TELLER_SIGNING_KEY` | `backend/.env` | Required for Teller | Teller's token signing public key. |
| `DAYMARK_TELLER_CERTIFICATE` | `backend/.env` | Required for live Teller data | Client certificate PEM. |
| `DAYMARK_TELLER_PRIVATE_KEY` | `backend/.env` | Required for live Teller data | Client private key PEM. |
| `DAYMARK_FINNHUB_API_KEY` | `backend/.env` | Optional | Enables Finnhub public company profiles, U.S. ticker lookup, and USD market quotes. |
| `DAYMARK_RECEIPT_S3_ENDPOINT` | `backend/.env` | `https://s3.example.com` | Private RustFS S3 endpoint. HTTP is supported only on loopback. |
| `DAYMARK_RECEIPT_S3_BUCKET` | `backend/.env` | `daymark-receipts` | Existing private bucket for receipt photos, debt documents, and warranty files. |
| `DAYMARK_RECEIPT_S3_ACCESS_KEY`, `DAYMARK_RECEIPT_S3_SECRET_KEY` | `backend/.env` | Required for uploads | Dedicated RustFS credentials for `receipts/` in the selected bucket. |
| `DAYMARK_RECEIPT_S3_CA_BUNDLE` | `backend/.env` | Optional | PEM trust bundle for a private RustFS CA. |

See [receipt storage](backend/README.md#receipt-storage) for bucket permissions and moving existing receipts to RustFS.

## Host Daymark and install the PWA

Run `npm run build` and serve `frontend/dist/daymark/browser/` over HTTPS. Route app pages to `index.html` and proxy `/api/*` and `/mcp` to FastAPI on the same origin. Update `DAYMARK_ORIGIN` and the Authentik redirect URI to match. Keep PostgreSQL and the broker private.

Use your browser’s **Install** or **Add to Home Screen** option. While Daymark is open, it checks for updates about once a minute and when you return to the app or reconnect. Once the new build is ready, Daymark refreshes automatically after you finish any open edit. Serve `ngsw.json`, `ngsw-worker.js`, and `index.html` with revalidation so clients can discover releases. The offline cache contains the interface and static assets. Signing in, reading the latest balances, and syncing banks require a connection.

For agent access, see [Hermes setup](backend/README.md#hermes) and the [MCP contract](backend/API.md#mcp).

## Primary currency display

Choose a primary currency in **Settings**, then **General**. The light or dark appearance is on the same page and is remembered on each device. The **Show in** switch at the bottom of the sidebar toggles the converted view. Transactions keep the original amount and show a separate conversion. Account and portfolio summaries and reports use the selected currency when rates are available. Budget limits, goals, and debt terms are still entered and edited in their original currency.

Daymark uses the ECB reference rate on or before the date of a transaction, balance snapshot, or valuation. Current balances and future estimates use the latest available rate. Missing rates leave original amounts visible or an unavailable conversion in the ledger. Reports identify dates excluded because a rate could not be found.

When adding a holding with a manual value, choose the currency you are entering. Daymark preserves the entered unit price and the UTC time of entry, and records its value in the account currency. Changing the primary display currency recalculates converted values from the saved source. An edit to quantity or cost basis keeps the original valuation timestamp.

## Site administration

Your identity provider can grant Daymark site administration by including the boolean claim `daymark_admin: true` in Daymark's verified OIDC ID token. Map that claim to a dedicated administrator group. Other users, existing sessions, API keys, and MCP tokens cannot use the admin API. Administrator access lasts one hour after SSO sign-in. Sign in again after changing group membership.

Open **Admin → API keys** to save or replace the Finnhub key and test an AAPL quote and company profile. Daymark encrypts the key in PostgreSQL with its server encryption key, and the saved key takes precedence over `DAYMARK_FINNHUB_API_KEY`. The API and worker read the saved value without restarting. **Admin → Users** links to the identity provider for user, group, and SSO management.

Open **Admin → Email** to set the SMTP server that sends opt-in digests and alerts: host, port, security, optional username and password, and sender address. Daymark connects and signs in to the server before saving and sends no message. It encrypts the settings in PostgreSQL with its server encryption key and never returns the password. Saved settings take precedence over the `DAYMARK_SMTP_*` variables, which take precedence over Brevo. **Send test email** sends a short message to your own sign-in address through whichever of the three is in use. **Remove saved settings** returns to the server environment. Scheduled email also needs `DAYMARK_BROKER_URL`, a Celery worker, and one scheduler.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for the development workflow, frontend and backend checks, and pull request guidelines. Report vulnerabilities through the [security policy](SECURITY.md).
