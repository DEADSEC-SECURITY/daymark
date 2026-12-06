# Daymark

Daymark is an MIT-licensed, self-hosted personal finance dashboard. It connects bank accounts and cards through Plaid, stores a ledger in PostgreSQL, and gives Hermes scoped, read-only MCP access. Authentik OIDC provides separate sign-ins. Profile owners can share balances and transactions with other Daymark users.

## Try the sample dashboard

Requires a [supported Node version for Angular 22](https://angular.dev/reference/versions).

```sh
npm ci
npm start
```

Open [the sample dashboard](http://127.0.0.1:4200). The sample session resets on reload.

## Run with connected data

1. Start PostgreSQL and Redis or create a dedicated Daymark database and broker. The included Compose file runs both dependencies on loopback. Supply a private `DAYMARK_POSTGRES_PASSWORD` when starting it.
2. Copy [.env.example](.env.example) to `backend/.env` and fill in the server-side settings. Generate a session secret with `openssl rand -hex 32`. After installing Python dependencies, generate an encryption key with `uv run python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'`. Store both separately from your database backups.
3. Register a confidential OIDC application in Authentik. Set its strict redirect URI to `http://127.0.0.1:4200/api/auth/callback` for local development, or the matching HTTPS URL for a hosted instance. Copy its discovery issuer and client settings into the backend environment.
4. Copy your Plaid **Sandbox** client ID and secret into the backend environment. Open **Accounts → Add account**, open Plaid in its own tab, finish with Sandbox credentials, and check the connection back in Daymark.

Run the API from `backend/` with Python 3.12+ and uv.

```sh
uv sync --locked
uv run alembic upgrade head
uv run uvicorn daymark.app:create_app --factory --host 127.0.0.1 --port 8000 --no-access-log
```

Run the connected Angular app from the repository root.

```sh
npm ci
npm run start:live
```

OAuth needs the same external origin the browser sees. For a hosted install, serve the production Angular build and proxy `/api/*` and `/mcp` to FastAPI on that HTTPS origin. Keep the database and broker private. See the [backend guide](backend/README.md) for Celery, Authentik sharing configuration, and Hermes.

### Install as an app

The production build includes a web app manifest and service worker. Serve the build over HTTPS and use your browser’s Install or Add to Home Screen option. Serve `ngsw.json` and `ngsw-worker.js` with revalidation so installed clients can check for updates.

The offline cache contains the interface and static assets. Signing in, reading the latest balances, and syncing banks require a connection. Auth callbacks, API responses, and MCP requests go directly to the server.

## Verify

- Frontend tests and build use `npm test` and `npm run build`.
- Backend integration tests use `uv run pytest -q` in `backend/`. Set `DAYMARK_TEST_DATABASE_URL` to an isolated PostgreSQL database to test that dialect.
- The [API contract](backend/API.md) documents profile permissions, mutations, and MCP access.
- Report security issues through [private vulnerability reporting](SECURITY.md).
