# Daymark

Daymark is a self-hosted personal finance app for tracking spending, investments and net worth across accounts and currencies. Use local accounts or optional Authentik SSO. Start with manual entries, import a statement or connect a bank. Follow a number from a cash-flow chart back to the purchases behind it.

[Screenshot tour](#screenshot-tour) · [Refund example](docs/screenshots/refund-exchange.png) · [Self-host](#run-with-connected-data) · [User guide](docs/using-daymark.md) · [Integrations](docs/integrations/README.md) · [Configuration](docs/configuration.md) · [Contribute](CONTRIBUTING.md)

![Daymark overview showing six months of net worth, upcoming payments and recent transactions with fictional data](docs/screenshots/overview.png)

All screenshots use fictional data.

## What you can do

| Task | How it works |
| --- | --- |
| Reconcile purchases | [Link a full or partial refund](docs/using-daymark.md#track-a-refund) to reduce spending in the original category. Track [reimbursements](docs/using-daymark.md#reimbursements) across multiple purchases and match incoming payments. |
| Plan a month | Set income targets, flexible spending limits and savings contributions. Link accounts to a goal, review recurring charges and compare [debt payoff plans](docs/using-daymark.md#loans-and-payoff-plans). |
| Track net worth | Combine cash, investments, debts, vehicles and [physical assets](docs/using-daymark.md#track-a-manual-account). Keep original amounts and view [dated currency conversions](docs/using-daymark.md#primary-currency-display). |
| Follow investments | Import positions and trades from [Interactive Brokers](docs/integrations/interactive-brokers.md), enter holdings manually and [research companies](docs/using-daymark.md#research-a-company) with Finnhub. |
| Keep purchase records | Attach receipts, track [warranties and claims](docs/using-daymark.md#purchases-and-warranties) and set up [reminders](backend/README.md#notifications). |
| Share selectively | Share one account, grant profile viewing access or let a household editor update budgets, goals and transaction categories. |
| Prepare records | Export transactions as CSV and review [tax-year income and realized gains](docs/using-daymark.md#taxes). Estimates have limited coverage and require your review. |

![Cash flow report in dark mode showing how sample income splits between spending categories and retained cash](docs/screenshots/reports.png)

## Screenshot tour

**How does a refund affect spending?** If a March purchase cost €100 and the April refund converts to €105, the two months together show €0 spent and a €5 exchange gain. [See the calculation](docs/using-daymark.md#refunds-in-another-currency).

![Cash flow report showing exchange gains and losses separately for two refunded purchases](docs/screenshots/refund-exchange.png)

Expand a section for more screenshots. Market data and AI responses are simulated.

<details>
<summary><strong>Accounts, balances and bank connections</strong></summary>

Open an account to check recent activity, inspect balance history or archive it while keeping its records. The connections list shows when a bank last synced and where to disconnect it.

![Accounts grouped by type alongside a checking balance and recent deposit](docs/screenshots/accounts.png)

![Dated balances for the checking account](docs/screenshots/history.png)

Choose a provider or create a manual account. The [connection guides](docs/integrations/README.md) cover Plaid, Enable Banking and Interactive Brokers.

![Provider picker with bank, brokerage, manual account and vehicle options](docs/screenshots/add-account.png)

![Enable Banking application setup with callback, legal links and PEM upload](docs/screenshots/enable-banking.png)

![Interactive Brokers Flex Query instructions and connection fields](docs/screenshots/interactive-brokers.png)

</details>

<details>
<summary><strong>Manual accounts, vehicles and card rewards</strong></summary>

Choose the account type, currency and opening balance. Record new activity by hand or track a vehicle’s value, mileage and sale.

![Manual account form with type, currency, starting balance and date](docs/screenshots/manual-account.png)

![Manual activity form with transaction type, amount, date, category and note](docs/screenshots/manual-transaction.png)

![Vehicle account with mileage, current value and controls to update the value or record a sale](docs/screenshots/vehicle.png)

Enter a card’s base rate and category bonuses. The Overview guide compares saved rates when you search for a spending category.

![Credit card reward settings with a base rate and grocery bonus](docs/screenshots/card-rewards.png)

![Card recommendations by spending category on Overview](docs/screenshots/rewards-guide.png)

</details>

<details>
<summary><strong>Transactions, receipts, splits, refunds and reimbursements</strong></summary>

Search the ledger by merchant, account, category or date. Open a purchase to edit its details and tags, add notes and receipts, flag it for review or start a warranty.

![Transaction search, date and category filters, totals and tracking badges](docs/screenshots/transactions.png)

![Merchant and tag editor for a market purchase](docs/screenshots/transaction-details.png)

![A grocery receipt fully allocated between groceries and general shopping](docs/screenshots/transaction-split.png)

For a return, [track the expected refund](docs/using-daymark.md#track-a-refund) and link the credit to offset the original category. For shared costs, [group purchases under a person](docs/using-daymark.md#reimbursements) and confirm the incoming payment. Here, Robin owes half of a $72.74 dinner.

A full refund cancels the purchase in its original spending category when both entries are in the report. Expand [Refund exchange differences](docs/using-daymark.md#refunds-in-another-currency) to compare each credit at the purchase and refund rates.

![Book purchase with the expected refund, amount received and remaining balance](docs/screenshots/refund.png)

![A proposed $36.37 repayment matching Robin’s share of dinner, with Link payment and Dismiss actions](docs/screenshots/reimbursement.png)

</details>

<details>
<summary><strong>Review inbox, categories and rules</strong></summary>

Review uncategorized purchases and unusual activity. Organize categories and subcategories, preview rule matches and narrow a rule by account or amount. Manual choices take priority.

![Review inbox with three uncategorized transactions and new merchant flags](docs/screenshots/review.png)

![Category groups alongside matching rules and their on and off switches](docs/screenshots/categories.png)

![Coffee rule with match type, account, amount limits, category and review flag](docs/screenshots/category-rule.png)

</details>

<details>
<summary><strong>Budgets, recurring bills and cash forecasts</strong></summary>

Plan income, category limits, flexible spending and savings contributions together. Review suggested recurring charges before adding them to the schedule. The 30-day forecast uses cash balances and upcoming recurring activity.

![Monthly budget with planned income, expenses, savings and funds left to budget](docs/screenshots/budget.png)

![Scheduled bills, projected low balance and two suggested recurring patterns](docs/screenshots/recurring.png)

![Monthly calendar showing rent, internet and electricity due dates](docs/screenshots/recurring-calendar.png)

</details>

<details>
<summary><strong>Savings goals and funding accounts</strong></summary>

Track progress toward each target. A goal can follow an account’s full balance or reserve a fixed amount from one or more accounts. Open a goal to compare the estimated finish date with your deadline.

![Travel and emergency savings goals with progress, amounts remaining and dates](docs/screenshots/goals.png)

![Emergency reserve with monthly contribution history and estimated completion](docs/screenshots/goal-progress.png)

![Goal editor assigning a fixed amount from a savings account](docs/screenshots/goal-funding.png)

</details>

<details>
<summary><strong>Personal loans, people and debt payoff</strong></summary>

Track money owed in either direction, including open reimbursements. Open a loan to check interest, principal and repayments or attach an agreement. For [payoff planning](docs/using-daymark.md#loans-and-payoff-plans), compare the current schedule with avalanche and snowball strategies.

![Loans and an outstanding reimbursement grouped under Personal loans](docs/screenshots/personal-loans.png)

![People directory for finding or adding a counterparty](docs/screenshots/people.png)

![Loan detail with outstanding principal, interest, a repayment and a document upload](docs/screenshots/loan-details.png)

![Projected balances, payoff dates and interest under three payment strategies](docs/screenshots/payoff-planner.png)

</details>

<details>
<summary><strong>Reports, filters and taxes</strong></summary>

Alongside the cash-flow diagram above, compare income over time or break down spending. Filter by date, account, category, merchant or tag, then save the report to reuse its settings.

![Spending by category with a donut chart, percentages and amounts](docs/screenshots/spending.png)

![Six months of paycheck income shown as monthly bars](docs/screenshots/income.png)

![Spending report with account, date, category, merchant and tag filters expanded](docs/screenshots/report-filters.png)

Control which accounts and categories count for each tax location. The [tax report](docs/using-daymark.md#taxes) includes income, broker-reported realized gains, limited estimates and CSV export.

![Tax location and account inclusion settings](docs/screenshots/tax-settings.png)

![Yearly income, realized results, estimate coverage and export controls](docs/screenshots/taxes.png)

</details>

<details>
<summary><strong>Investments, allocation and company research</strong></summary>

Select one portfolio or combine accounts. Compare account value over time with the holdings breakdown, which shows allocation, market value and gains or losses.

![Portfolio history, account selector, gains and allocation](docs/screenshots/investments.png)

![Holdings table showing investment weights, market values and unrealized results](docs/screenshots/holdings.png)

Open a symbol to [research the company](docs/using-daymark.md#research-a-company). These examples use simulated prices and financial statements for a fictional company.

![Alto Robotics share price, company overview and research tabs](docs/screenshots/company-profile.png)

![Five years of annual revenue, gross profit and net income for Alto Robotics](docs/screenshots/company-performance.png)

</details>

<details>
<summary><strong>Manual holdings, precious metals and physical assets</strong></summary>

Track a holding using market prices, metal content or a value you enter yourself. For coins, search the catalog or enter weight and purity. Dealer prices are separate from the metal valuation.

![Manual portfolio showing cash, individual holdings and the Add holding action](docs/screenshots/manual-holdings.png)

![Gold and silver coin form with search, metal, weight, purity, quantity and cost](docs/screenshots/precious-metals.png)

Keep an inventory of physical items, record appraisals and sales, link purchases and warranties, and export the inventory. Daymark also has fields for watches, trading cards, property, motorcycles, RVs and crypto.

![Collectibles inventory with a trading card’s value history and cost basis](docs/screenshots/physical-assets.png)

![Watch entry with brand and reference number](docs/screenshots/watch.png)

![Real estate entry with address, country and manual valuation](docs/screenshots/real-estate.png)

![Crypto holding with a CoinGecko reference, quantity and unit value](docs/screenshots/crypto.png)

</details>

<details>
<summary><strong>Warranties, claims and reminders</strong></summary>

See which warranties expire soon. Open a purchase to file a claim or attach a receipt, photo or warranty document. Review upcoming reminders and choose whether to get weekly digests and time-sensitive email alerts.

![Covered purchases with expiration dates, remaining time and status filters](docs/screenshots/warranties.png)

![Espresso machine warranty with claim status and file attachments](docs/screenshots/warranty-details.png)

![Notification preferences and upcoming bill and warranty reminders](docs/screenshots/notifications.png)

</details>

<details>
<summary><strong>Imports, duplicate detection and CSV exports</strong></summary>

Import Monarch transactions or balance history, a bank CSV or an OFX statement. Map the source accounts and inspect possible duplicates before committing any rows. Export the ledger in its original currencies from Settings.

![Data settings with file import and transaction CSV download](docs/screenshots/data-settings.png)

![A CSV preview with two ready rows and one possible duplicate excluded from import](docs/screenshots/import-preview.png)

</details>

<details>
<summary><strong>Profiles, sharing, currency and appearance</strong></summary>

Share an individual account or a profile. Viewers can read a profile, while household editors can also update budgets, goals and transaction categories. Use the sidebar profile switcher to change households.

![Profile owner, household editor and separate account sharing options](docs/screenshots/sharing.png)

Choose a theme and [primary currency](docs/using-daymark.md#primary-currency-display). The sidebar switch lets you compare converted and original amounts without rewriting the ledger.

![System, light and dark themes and the primary currency setting](docs/screenshots/display-settings.png)

</details>

<details>
<summary><strong>API keys and MCP access</strong></summary>

Copy the endpoint for a [read-only API client](backend/API.md) or [connect Hermes](backend/README.md#hermes) with a profile-scoped MCP token. Check recent usage and revoke credentials you no longer need. MCP write access is optional.

![API base URL, key creation and 30-day request activity](docs/screenshots/api-access.png)

![MCP URL, read-only access selector, token creation and tool call activity](docs/screenshots/mcp-access.png)

</details>

<details>
<summary><strong>Optional AI suggestions and assistant</strong></summary>

Administrators can connect OpenAI, Anthropic or an OpenAI-compatible endpoint, choose a global model and override it by feature. Category suggestions and chat can be enabled independently. Check [what data the provider receives](docs/integrations/ai-models.md) first.

![New model provider form with connection name and advanced model settings](docs/screenshots/ai-providers.png)

![Installation-wide default model and separate switches for transaction suggestions and the assistant](docs/screenshots/ai-features.png)

The assistant opens alongside the current page. This example uses a simulated provider and shows the suggested questions before a chat starts.

![Daymark assistant with questions about spending, diversification and savings goals](docs/screenshots/assistant.png)

</details>

<details>
<summary><strong>Sign-in and instance administration</strong></summary>

Manage local users in Admin → Users. These screenshots show an installation with optional Authentik SSO. Admin separates provider credentials, bank connections and mail delivery from personal settings.

![Daymark sign-in with Authentik](docs/screenshots/sign-in.png)

![Identity provider, administrator session and Authentik settings](docs/screenshots/admin-users.png)

![Integration credential status and setup actions for market and asset data](docs/screenshots/admin-keys.png)

![Plaid and Enable Banking setup in Admin](docs/screenshots/admin-banking.png)

![Email delivery settings for SMTP host, port, security, credentials and sender](docs/screenshots/admin-email.png)

</details>

<details>
<summary><strong>Daymark on a phone</strong></summary>

Install the PWA from a supported browser. Check net worth, look up a transaction or compare reward rates while shopping.

<p>
<a href="docs/screenshots/mobile-overview.png"><img src="docs/screenshots/mobile-overview.png" alt="Mobile net worth and asset breakdown" width="32%"></a>
<a href="docs/screenshots/mobile-transactions.png"><img src="docs/screenshots/mobile-transactions.png" alt="Mobile transaction filters and ledger in dark mode" width="32%"></a>
<a href="docs/screenshots/mobile-rewards.png"><img src="docs/screenshots/mobile-rewards.png" alt="Mobile card recommendations by spending category" width="32%"></a>
</p>

</details>

## Before you connect accounts

Most of Daymark was built by **vibe coding with AI**. The software is [MIT-licensed](LICENSE). Review the code and configuration for your use case, test with fictional data first and verify your backups before relying on the app.

- **Storage.** FastAPI stores the ledger in PostgreSQL. Optional attachments use a private [S3-compatible bucket](backend/README.md#receipt-storage). Back up the database, files and original encryption key. A CSV export alone cannot restore an instance. [Backup and restore](backend/README.md#backup-and-restore)
- **External services.** Bank and market data providers receive requests for the connections and lookups you use. Coverage, permissions and charges depend on the provider. Daymark does not initiate bank transfers or place trades.
- **Optional AI.** Transaction suggestions and chat start disabled. An administrator enables them for all profiles. The selected model provider can receive transaction descriptions or relevant financial records. Read the [AI data flow](docs/integrations/ai-models.md) before enabling either feature.
- **API and MCP.** API keys are read-only. MCP tokens belong to one profile and default to read-only. Grant write access only to clients you trust to change Daymark records and access private files. [Hermes setup](backend/README.md#hermes) · [API and tool reference](backend/API.md)

## Run with connected data

**Start with local sign-in.** One person or a household can track manual accounts without an identity provider, mail server or bank connection. Each user gets a private profile. The bundled [Docker Compose stack](compose.yaml) runs the Angular frontend, FastAPI, PostgreSQL, Redis, a Celery worker and one Beat scheduler.

### 1. Prepare the environment

For a fresh installation, use Git, Bash, OpenSSL and Docker with the Compose plugin. Clone the tagged release and generate private settings once.

```sh
git clone --branch v0.1.1 --depth 1 https://github.com/DEADSEC-SECURITY/daymark.git
cd daymark
bash deploy/init-compose.sh
```

The [setup script](deploy/init-compose.sh) pins both images to the checked-out release, generates a database password, a session secret and an encryption key, and refuses to overwrite either environment file. Back up `.env` and `backend/.env` privately. Losing the encryption key can make saved credentials unreadable.

<details>
<summary>Configure the environment by hand instead</summary>

```sh
cp .env.compose.example .env
cp .env.example backend/.env
```

| File | Values to set |
| --- | --- |
| [Root .env](.env.compose.example) | Set `DAYMARK_POSTGRES_PASSWORD` to a fresh random hex value and `DAYMARK_VERSION` to the release tag. |
| [backend/.env](.env.example) | Set `DAYMARK_SESSION_SECRET` and `DAYMARK_ENCRYPTION_KEY`. For local development outside containers, also replace the password in `DAYMARK_DATABASE_URL`. |

Run each command separately. Save the first result as the database password, the second as the session secret and the third as the Fernet key. Protect the key separately from the database.

```sh
openssl rand -hex 24
openssl rand -hex 32
openssl rand 32 | openssl base64 -A | tr '+/' '-_' && echo
```

</details>

### 2. Start Daymark

Keep the defaults for local accounts. For SSO, [configure Authentik](#optional-authentik-sso) before starting. If port 4200 is busy, change `DAYMARK_PORT` in `.env` and the port in `DAYMARK_ORIGIN` in `backend/.env` together.

```sh
docker compose pull
docker compose up -d --wait
docker compose ps -a
curl -fsS http://127.0.0.1:4200/api/health
```

Compose pulls public Linux images for AMD64 or ARM64. PostgreSQL and Redis stay on the private Compose network. The migration container should exit with code 0. The API, worker and scheduler then start, followed by the web interface. When the health check returns `{"status":"ok"}`, [create the first administrator](#3-create-the-first-administrator). For remote use, [configure HTTPS](#host-daymark-and-install-the-pwa) first.

**Check or upgrade the images.** Run `docker compose config --images` to check the tags. The API, migrations, worker and scheduler share `ghcr.io/deadsec-security/daymark-backend`. The web interface uses `ghcr.io/deadsec-security/daymark-frontend`. Published releases get the release tag and `sha-<full commit>`. Only the latest stable release updates `latest`.

Before upgrading, back up the database and both environment files. Check the release notes, update the checkout and set `DAYMARK_VERSION` to the matching tag in `.env`. If upgrading from v0.1.0, remove the old `DAYMARK_BACKEND_IMAGE` and `DAYMARK_FRONTEND_IMAGE` lines, which override the shared version. Keep the original project directory and volumes. Run the pull and startup commands again.

**Build from source.** To build the full stack locally, use `docker compose -f compose.yaml -f compose.build.yaml up -d --build --wait`. This uses separate local image names.

<details>
<summary>Development setup with the API and frontend running on the host</summary>

Install Python 3.12+, [uv](https://docs.astral.sh/uv/getting-started/installation/) and [a supported Node.js version](frontend/package.json). Start only PostgreSQL and Redis with their loopback ports enabled.

```sh
docker compose -f compose.yaml -f compose.dev.yaml up -d --wait postgres redis
cd backend
uv sync --locked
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

In a separate terminal at the repository root, start Angular with the API proxy.

```sh
npm ci
npm run start:live
```

</details>

### 3. Create the first administrator

Daymark has no default password or public signup. Once migrations have run, create a local administrator from a terminal on the server. Skip this step for SSO-only installations.

**Docker Compose** — run from the repository root.

```sh
docker compose exec api python -m daymark.local_auth create-admin
```

**Source install** — run from `backend/` with the same environment as the API.

```sh
uv run --locked python -m daymark.local_auth create-admin
```

Enter your email, display name and a password of 15 to 256 characters. The server trusts the administrator address you enter, so double-check it. The password prompt hides your input. Open [Daymark](http://127.0.0.1:4200) using the exact origin in `DAYMARK_ORIGIN` and sign in with that email and password. If you’re the only user, [add your first account](#4-add-your-first-account).

#### Add more users

Open **Admin → Users → Add user**. Enter a name and email address, then choose how the person gets access.

- **Set temporary password** works without email delivery. Choose a unique temporary password and share it privately along with the Daymark URL and login email. The person must replace it before opening their profile. With mail configured, they can verify the address under **Settings → General → Verify login email** to enable password recovery, email reminders and sharing.
- **Send email invitation** appears when you configure SMTP in **Admin → Email** or supply a Brevo sender and API key. Set a reachable HTTPS origin before inviting someone on another device. Daymark sends a single-use link that verifies the address and lets the recipient set a password. It expires in 24 hours. **Resend** replaces the previous link and **Revoke** cancels a pending invitation.

New users have no administrator privileges or access to other profiles. To add another local administrator, run the server command again with a different address. Administrator access lasts one hour after sign-in. Sign out and back in to renew it.

#### Change or recover a local password

- **Signed in** — open **Settings → General → Change password** and enter the current and new passwords.
- **Forgotten password** — choose **Forgot password?** on the sign-in page. If outgoing email is configured and the address is verified, Daymark sends a single-use link valid for 30 minutes. Open it, set a password and sign in again.
- **Administrator reset** — in **Admin → Users**, choose **Reset password** beside a regular local user and set a temporary password. This option is always available, including when email is configured. Share the password privately. The user must change it at next sign-in.
- **Locked-out administrator or server recovery** — run the same command for your installation, replacing `create-admin` with `reset-password`. Enter the account email and a replacement password. For a regular user the replacement is temporary and must be changed at sign-in. For an administrator it becomes the new password. This works without SMTP.

Changes and resets end existing browser sessions and invalidate outstanding password links. SSO users recover their password through Authentik.

### 4. Add your first account

- **Manual.** Choose **Accounts → Add account → Manual account**. Enter the balance before the first transaction you plan to record, then open the account and choose **Record transaction**.
- **Plaid Sandbox.** Set `DAYMARK_PLAID_ENVIRONMENT=sandbox` and add the client ID and Sandbox secret under **Admin → Bank connections** or in `backend/.env` as `DAYMARK_PLAID_CLIENT_ID` and `DAYMARK_PLAID_SECRET`. Recreate the services after editing environment files. Follow the [Plaid instructions](docs/integrations/plaid.md) to connect a test institution. Use separate databases and secrets for Sandbox and production.
- **Other providers.** See [Enable Banking](docs/integrations/enable-banking.md) for European accounts and [Interactive Brokers](docs/integrations/interactive-brokers.md) for Flex reports. Use one feed per account to avoid counting it twice.

## Optional Authentik SSO

Configure all three OIDC values together in `backend/.env`. Existing SSO installations remain SSO-only. To offer both methods, set `DAYMARK_LOCAL_AUTH=true` **before** adding OIDC to a local installation. Recreate the services after changes. Local sign-in runs independently of Authentik group and MFA policies. Matching email addresses never merge local and SSO profiles.

Register a confidential OAuth2/OIDC provider and application in Authentik with authorization code and PKCE. Register the strict local redirect URI `http://127.0.0.1:4200/api/auth/callback`. Set `DAYMARK_OIDC_ISSUER` to the issuer reported by Authentik's discovery document, including the trailing slash if present, then set `DAYMARK_OIDC_CLIENT_ID` and `DAYMARK_OIDC_CLIENT_SECRET` in `backend/.env`. Use the same origin in your browser and `DAYMARK_ORIGIN`. [Authentik OAuth2 provider](https://docs.goauthentik.io/add-secure-apps/providers/oauth2/)

Daymark requests `openid profile email`. For SSO users, sharing by email requires the recipient to sign in first and Authentik to provide a verified email claim. [Backend guide](backend/README.md#authentik)

## Import from Monarch

Open **Settings → Data → Import history**. Map the CSV to your accounts and preview potential duplicates before confirming. Daymark also accepts generic CSV and single-account OFX or QFX statements. [Monarch walkthrough](docs/using-daymark.md#import-from-monarch) · [Supported columns and formats](backend/README.md#backup-and-restore)

## Environment variables

See the [configuration reference](docs/configuration.md) for database, broker, identity, email, file storage, banking, market data and model settings. Supply the same settings to the API and worker. With the full Compose stack, rerun the Compose command after editing environment files.

### Managing integration credentials in Admin

Use a local administrator or map the boolean `daymark_admin` claim in Authentik to a dedicated group and sign in again. Admin can manage selected provider credentials, email and AI features. Stored overrides take precedence over the corresponding server defaults. [Administration and recovery](docs/configuration.md#site-administration)

## Host Daymark and install the PWA

For a standalone frontend, run `npm run build` and serve `frontend/dist/daymark/browser/` over HTTPS. Route app pages to `index.html` and proxy `/api/*` and `/mcp` to FastAPI on the same origin. Update `DAYMARK_ORIGIN` and, if using SSO, the Authentik redirect URI to match. Keep PostgreSQL and the broker private.

Use your browser’s **Install** or **Add to Home Screen** option. While Daymark is open, it checks for updates about once a minute and when you return to the app or reconnect. Once the new build is ready, Daymark refreshes automatically after you finish any open edit. Serve `ngsw.json`, `ngsw-worker.js`, and `index.html` with revalidation so clients can discover releases. The offline cache contains the interface and static assets. Signing in, reading the latest balances, and syncing banks require a connection.

For the bundled stack, put an HTTPS reverse proxy in front of the web container. Preserve the original host and update the public-facing origin in Daymark. If using SSO, update the callback in Authentik too.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for the development workflow, frontend and backend checks, and pull request guidelines. Report vulnerabilities through the [security policy](SECURITY.md).
