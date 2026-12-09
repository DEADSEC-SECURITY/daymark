# Backend

Daymark uses FastAPI, PostgreSQL, Alembic, and Celery. Use the [root setup guide](../README.md) to start the services. Apply every migration with `uv run alembic upgrade head` before serving traffic.

## Authentik

Use an OAuth2/OpenID Connect application with a confidential client, authorization code flow, PKCE, and strict redirect matching. Match `DAYMARK_OIDC_ISSUER` to the issuer emitted by Authentik’s discovery document. Request `openid profile email`. Restrict the Authentik application to the people or groups you intend to admit. Daymark identifies people by issuer and subject and creates an empty personal profile on first sign-in.

For sharing, the recipient first signs in and must have a verified email claim. Configure Authentik to emit `email_verified` for addresses your provider has verified. A display name or unverified address never grants access. Invitees enter their own profiles by default and can select profiles explicitly shared with them.

## Plaid and background sync

Use separate databases and secrets for Sandbox and production. Daymark requests Plaid Transactions and reads balances from the account records. It stores encrypted access tokens and uses the sync cursor to import added, changed, and removed transactions. Pending-to-posted replacements preserve explicit category assignments. A profile owner can apply keyword and exact-merchant rules or remember a manual correction. Financial account writes and transfers are outside the integration.

When `DAYMARK_BROKER_URL` is configured, start a worker and one scheduler from `backend/`.

```sh
uv run celery -A daymark.worker:celery worker --loglevel=INFO
uv run celery -A daymark.worker:celery beat --loglevel=INFO
```

The scheduled sweep checks which connections are due for sync. Leave Beat disabled for those jobs if you run the sweep through Windmill instead. Without a broker, initial and manual sync use an in-process task for local development. The account connection view reports the last successful import, the timestamp Plaid provides for the upstream update, and reconnect-required states.

Keep the database, encryption key, and backups in separate protected locations. The initial schema uses indexed tables and preserves transaction history. Set a retention and export policy before adding destructive history jobs. Dates and monetary amounts are stored explicitly, and spending and balance summaries group by currency.

## Receipt storage

Create a private RustFS bucket and configure the [receipt S3 variables](../README.md#environment-variables) on the API and Celery worker. Give a dedicated application credential `GetObject`, `PutObject`, and `DeleteObject` on `receipts/*` in that bucket. Daymark uses path-style S3 with Signature V4 in `us-east-1`. The browser reads receipt photos, debt documents, and warranty files through Daymark's owner-only API. PostgreSQL stores attachment metadata, while RustFS holds the files. Back up both together. [RustFS S3 setup](https://docs.rustfs.com/en/administration/protocols/s3)

After `alembic upgrade head`, existing receipts remain readable. Run the backfill from `backend/` to copy and verify existing images, clearing each database image after verification. Repeat until it prints `0`.

```sh
uv run python -m daymark.receipts backfill --limit 50
```

The worker removes unreferenced objects during the scheduled sweep. For an installation without Celery, schedule `uv run python -m daymark.receipts cleanup`. Deleting an attachment revokes access in Daymark immediately. In a versioned bucket, previous versions remain subject to RustFS retention and backups.

## Hermes

In **Settings → MCP**, choose **Read only** or **Read and write**, create a bearer token, and copy the MCP URL. Daymark shows the token once, stores its digest, and binds it to the current profile. The owner can revoke it at any time. Add the deployed HTTPS MCP URL and token to Hermes as a Streamable HTTP server. Existing tokens keep read-only access. Use **Settings → API** for read-only script integrations. See the [MCP contract](API.md#mcp).

```yaml
mcp_servers:
  daymark:
    url: https://daymark.example.com/mcp
    headers:
      Authorization: Bearer <your-Daymark-credential>
```

Use a protected Hermes configuration or secret injection. After changing the token, reconnect the MCP server in Hermes so it discovers the tools available to that credential. Each call checks that the token is active and uses the profile tied to it. Bank sign-in, profile sharing, and issuing or revoking credentials continue through Daymark Settings.

## Upstream documentation

- [Authentik OIDC provider](https://docs.goauthentik.io/add-secure-apps/providers/oauth2/)
- [Plaid Hosted Link](https://plaid.com/docs/link/hosted-link/)
- [Plaid Transactions Sync](https://plaid.com/docs/api/products/transactions/#transactionssync)
- [Hermes MCP configuration](https://hermes-agent.nousresearch.com/docs/reference/mcp-config-reference)
