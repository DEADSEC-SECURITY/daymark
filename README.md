# Daymark

Daymark is a self-hosted personal finance app for tracking spending, investments and net worth across accounts and currencies. Start with manual entries, import a statement or connect a bank. Follow a number from a cash-flow chart back to the purchases behind it.

[Try the demo](#try-the-sample-dashboard) · [Self-host](#run-with-connected-data) · [User guide](docs/using-daymark.md) · [Integrations](docs/integrations/README.md) · [Configuration](docs/configuration.md) · [Contribute](CONTRIBUTING.md)

![Daymark overview showing six months of net worth, upcoming payments and recent transactions with fictional data](docs/screenshots/overview.png)

Both screenshots come from the local demo. All names, balances and transactions are fictional.

## Try the sample dashboard

Use Node.js 24.15 or later in the 24.x series, or another [version supported by the frontend](frontend/package.json). From a terminal, run

```sh
git clone https://github.com/DEADSEC-SECURITY/daymark.git
cd daymark
npm ci
npm start
```

Open [127.0.0.1:4200](http://127.0.0.1:4200). Try **Reports → Cash Flow**, then open **Transactions** and change a category. Reload to reset the sample ledger. The preview runs entirely in the browser. Some screens, including bank linking and company research, require the connected app.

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

## Before you connect accounts

Most of Daymark was built by **vibe coding with AI**. The software is [MIT-licensed](LICENSE). Review the code and configuration for your use case, test with fictional data first and verify your backups before relying on the app.

- **Storage.** FastAPI stores the ledger in PostgreSQL. Optional attachments use a private [S3-compatible bucket](backend/README.md#receipt-storage). Back up the database, files and original encryption key. A CSV export alone cannot restore an instance. [Backup and restore](backend/README.md#backup-and-restore)
- **External services.** Bank and market data providers receive requests for the connections and lookups you use. Coverage, permissions and charges depend on the provider. Daymark does not initiate bank transfers or place trades.
- **Optional AI.** Transaction suggestions and chat start disabled. An administrator enables them for all profiles. The selected model provider can receive transaction descriptions or relevant financial records. Read the [AI data flow](docs/integrations/ai-models.md) before enabling either feature.
- **API and MCP.** API keys are read-only. MCP tokens belong to one profile and default to read-only. Grant write access only to clients you trust to change Daymark records and access private files. [Hermes setup](backend/README.md#hermes) · [API and tool reference](backend/API.md)

## Run with connected data

The connected app uses Authentik for sign-in, including for manual accounts. Bank providers are optional. The bundled [Docker Compose stack](compose.app.yaml) runs the Angular frontend, FastAPI, PostgreSQL, Redis, a Celery worker and one Beat scheduler. You supply Authentik and any optional services.

### 1. Prepare the environment

From the repository root, create these files once. Keep populated copies out of Git.

```sh
cp .env.compose.example .env
cp .env.example backend/.env
```

| File | Values to set |
| --- | --- |
| [Root .env](.env.compose.example) | Set `DAYMARK_POSTGRES_PASSWORD` to a fresh random hex value. The bundled stack builds the internal database URL with this password. |
| [backend/.env](.env.example) | Set `DAYMARK_SESSION_SECRET`, `DAYMARK_ENCRYPTION_KEY` and the three OIDC settings below. For local development outside containers, also replace the password in `DAYMARK_DATABASE_URL`. |

Run each command separately. Save the first result as the database password, the second as the session secret and the third as the Fernet key. Protect the key separately from the database.

```sh
openssl rand -hex 24
openssl rand -hex 32
openssl rand 32 | openssl base64 -A | tr '+/' '-_' && echo
```

### 2. Configure Authentik sign-in

Register a confidential OAuth2/OIDC provider and application in Authentik with authorization code and PKCE. Register the strict local redirect URI `http://127.0.0.1:4200/api/auth/callback`. Set `DAYMARK_OIDC_ISSUER` to the issuer reported by Authentik's discovery document, including the trailing slash if present, then set `DAYMARK_OIDC_CLIENT_ID` and `DAYMARK_OIDC_CLIENT_SECRET` in `backend/.env`. Use the same origin in your browser and `DAYMARK_ORIGIN`. [Authentik OAuth2 provider](https://docs.goauthentik.io/add-secure-apps/providers/oauth2/)

Daymark requests `openid profile email`. Sharing by email requires the recipient to sign in first and Authentik to provide a verified email claim. [Backend guide](backend/README.md#authentik)

### 3. Start Daymark

Choose one method. Both use port 4200. Stop the sample server first.

**Docker Compose** runs the full stack and applies migrations. From the repository root, run

```sh
docker compose -f compose.yaml -f compose.app.yaml up -d --build
docker compose -f compose.yaml -f compose.app.yaml ps
curl -fsS http://127.0.0.1:4200/api/health
```

Wait for the API to become healthy. Open [Daymark](http://127.0.0.1:4200) and sign in. The Compose override supplies the internal database and Redis URLs. For remote use, [configure HTTPS](#host-daymark-and-install-the-pwa) first.

<details>
<summary>Development setup with the API and frontend running on the host</summary>

Install Python 3.12+, [uv](https://docs.astral.sh/uv/getting-started/installation/) and Node.js. The base Compose file starts only PostgreSQL and Redis on loopback.

```sh
docker compose up -d --wait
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

### 4. Add your first account

- **Manual.** Choose **Accounts → Add account → Manual account**. Enter the balance before the first transaction you plan to record, then open the account and choose **Record transaction**.
- **Plaid Sandbox.** Set `DAYMARK_PLAID_ENVIRONMENT=sandbox` and add the client ID and Sandbox secret under **Admin → Bank connections** or in `backend/.env` as `DAYMARK_PLAID_CLIENT_ID` and `DAYMARK_PLAID_SECRET`. Recreate the services after editing environment files. Follow the [Plaid instructions](docs/integrations/plaid.md) to connect a test institution. Use separate databases and secrets for Sandbox and production.
- **Other providers.** See [Enable Banking](docs/integrations/enable-banking.md) for European accounts and [Interactive Brokers](docs/integrations/interactive-brokers.md) for Flex reports. Use one feed per account to avoid counting it twice.

## Import from Monarch

Open **Settings → Data → Import history**. Map the CSV to your accounts and preview potential duplicates before confirming. Daymark also accepts generic CSV and single-account OFX or QFX statements. [Monarch walkthrough](docs/using-daymark.md#import-from-monarch) · [Supported columns and formats](backend/README.md#backup-and-restore)

## Environment variables

See the [configuration reference](docs/configuration.md) for database, broker, identity, email, file storage, banking, market data and model settings. Supply the same settings to the API and worker. With the full Compose stack, rerun the Compose command after editing environment files.

### Managing integration credentials in Admin

Map the boolean `daymark_admin` claim in Authentik to a dedicated group and sign in again. Admin can manage selected provider credentials, email and AI features. Stored overrides take precedence over the corresponding server defaults. [Administration and recovery](docs/configuration.md#site-administration)

## Host Daymark and install the PWA

For a standalone frontend, run `npm run build` and serve `frontend/dist/daymark/browser/` over HTTPS. Route app pages to `index.html` and proxy `/api/*` and `/mcp` to FastAPI on the same origin. Update `DAYMARK_ORIGIN` and the Authentik redirect URI to match. Keep PostgreSQL and the broker private.

Use your browser’s **Install** or **Add to Home Screen** option. While Daymark is open, it checks for updates about once a minute and when you return to the app or reconnect. Once the new build is ready, Daymark refreshes automatically after you finish any open edit. Serve `ngsw.json`, `ngsw-worker.js`, and `index.html` with revalidation so clients can discover releases. The offline cache contains the interface and static assets. Signing in, reading the latest balances, and syncing banks require a connection.

For the bundled stack, put an HTTPS reverse proxy in front of the web container. Preserve the original host and update the public-facing origin and callback in Daymark and Authentik.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for the development workflow, frontend and backend checks, and pull request guidelines. Report vulnerabilities through the [security policy](SECURITY.md).
