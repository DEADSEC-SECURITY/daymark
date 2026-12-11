# Backend

Daymark uses FastAPI, PostgreSQL, Alembic, and Celery. Use the [root setup guide](../README.md) to start the services. Apply every migration with `uv run alembic upgrade head` before serving traffic.

## Authentik

Use an OAuth2/OpenID Connect application with a confidential client, authorization code flow, PKCE, and strict redirect matching. Match `DAYMARK_OIDC_ISSUER` to the issuer emitted by Authentik’s discovery document. Request `openid profile email`. Restrict the Authentik application to the people or groups you intend to admit. Daymark identifies people by issuer and subject and creates an empty personal profile on first sign-in.

Configure Authentik recovery and set `DAYMARK_OIDC_RECOVERY_PATH` to its flow path, for example `/if/flow/default-recovery-flow/`. Daymark shows the link on its sign-in page. If you have a separate email verification flow, set `DAYMARK_OIDC_EMAIL_VERIFICATION_PATH` so users can start it from Settings → Notifications. Both links use the issuer host. Authentik owns the reset and verification email delivery.

With a running worker and an outgoing mail transport, Daymark queues a welcome message after a new account first signs in with a verified email, then sends a notice for each successful sign-in. Each email includes the registered address and sign-in time. Delivery uses the OIDC provider's verified address and retries for up to a day without holding up sign-in.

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

Set `DAYMARK_PLAID_COUNTRY_CODES` to a JSON array of the regions enabled for your Plaid client, for example `["US","CA","PT"]`. Plaid controls regional and institution coverage. To enable signed transaction webhooks, expose `POST /api/webhooks/plaid` over the public origin and set `DAYMARK_PLAID_WEBHOOKS=true`. New connections register automatically. For an existing connection, an authenticated profile owner can send `PUT /api/profiles/{profile_id}/connections/{item_id}/webhook` with the normal browser session and CSRF header. Scheduled sync provides a fallback if a webhook is delayed. [Plaid Link regions](https://plaid.com/docs/api/link/) · [Plaid webhook verification](https://plaid.com/docs/api/webhooks/webhook-verification/)

## Enable Banking and Teller

Daymark reads balances and posted transactions from both providers using the existing Celery worker and Beat schedule. The first sync requests up to 90 days of history, subject to bank coverage. Connections refresh about every 12 hours and can be refreshed from **Accounts → Sync now**. A reconnect preserves the Daymark account and transaction IDs. Each profile owner authorizes their own connections. If a bank is already connected through another provider, use a single feed for it to avoid counting the same account twice. Use a test profile or installation for Sandbox accounts.

### Enable Banking

1. In Daymark, open **Accounts → Add account → Enable Banking** and copy the displayed redirect URL. Use the same Daymark hostname throughout setup and linking.
2. Register an application in the Enable Banking Control Panel with that exact URL. Choose **Sandbox** for test accounts or **Production** for live data. For personal use in production, activate the app by linking your own accounts in the Control Panel.
3. In Daymark, enter the application ID and the downloaded RSA private key. These credentials are encrypted and bound to your profile.
4. Choose a country and institution, such as **Portugal → Banco Comercial Portugues**, and approve access in the bank's flow. Daymark queues the first sync after the redirect. **Accounts → Connections** shows the consent expiration date and lets you renew access by selecting the same accounts.

The personal tier is restricted to the application owner's authorized accounts. Bank product coverage varies. [Enable Banking setup](https://enablebanking.com/docs/api/linked-accounts/) · [Portugal coverage](https://enablebanking.com/open-banking-apis?country=PT)

### Teller

1. In the Teller Dashboard, get your application ID and token signing public key. Download the mTLS certificate and private key for development or production.
2. In **Admin → API keys → Teller bank connections**, select the environment and enter those credentials. Alternatively, set the `DAYMARK_TELLER_*` variables from [the environment table](../README.md#environment-variables) on both API and worker. PEM values can be multiline or use literal newline escapes. Settings saved in Daymark take precedence over the environment.
3. In each person's own Daymark profile, open **Accounts → Add account → Teller** and authorize the bank. Use Sandbox first. Development is the free real-data test environment and allows 100 enrollments created. Teller requires approval for production use and may charge for it. [Teller environments](https://teller.io/docs/guides/environments/) · [Teller authentication](https://teller.io/docs/api/authentication/)

## Notifications

**Settings → Notifications** shows due debts, pending reimbursements, upcoming recurring charges, return deadlines, expiring warranties, and reconnect requests. Optional email needs a mail service, `DAYMARK_BROKER_URL`, a Celery worker, and one Celery Beat scheduler. The worker sends it hourly. The profile owner must opt in with a verified OIDC email. Emails contain reminder counts and a link to Daymark.

Daymark uses the first mail service configured, in this order:

1. SMTP settings a site administrator saves in **Admin → Email**. They are encrypted in the `instance_secrets` table, and the API and worker read them without restarting.
2. SMTP from the environment. Set `DAYMARK_SMTP_HOST` and `DAYMARK_SMTP_SENDER_EMAIL` on the API and worker. `DAYMARK_SMTP_PORT` defaults to `587` and `DAYMARK_SMTP_SECURITY` to `starttls`. Use `tls` for a TLS-only port such as 465. `none` is accepted only for `localhost`, `127.0.0.1`, or `::1`. Set `DAYMARK_SMTP_USERNAME` and `DAYMARK_SMTP_PASSWORD` together, or leave both unset for a server that needs no sign-in. For a private relay, set `DAYMARK_SMTP_CA_BUNDLE` to a mounted PEM file. Daymark adds the private CA to the system trust roots and still checks the relay hostname.
3. Brevo's HTTP API. Set `DAYMARK_BREVO_API_KEY` and `DAYMARK_BREVO_SENDER_EMAIL`, with a verified sender in Brevo. [Brevo transactional email](https://developers.brevo.com/reference/send-transac-email)

Daymark verifies the SMTP server certificate against the system trust store and waits up to 10 seconds for the server. **Send test email** in **Admin → Email** sends a short message from the API process to the administrator's own sign-in address.

To enable browser notifications, set `DAYMARK_PUSH_PRIVATE_KEY` and `DAYMARK_PUSH_CONTACT_EMAIL` on the API and worker. From `backend/`, generate a dedicated key with the command below and store the output with your deployment secrets. The user enables notifications per device. A compatible browser, a service worker, and a secure origin are required. iOS users open the installed PWA to subscribe. Device notifications have a generic reminder message. [Angular push notifications](https://angular.dev/ecosystem/service-workers/push-notifications) · [Apple Web Push](https://developer.apple.com/documentation/usernotifications/sending-web-push-notifications-in-web-apps-and-browsers)

```sh
uv run --locked python -c 'from base64 import urlsafe_b64encode; from cryptography.hazmat.primitives.asymmetric import ec; key = ec.generate_private_key(ec.SECP256R1()); print(urlsafe_b64encode(key.private_numbers().private_value.to_bytes(32)).decode().rstrip("="))'
```

## Receipt storage

Create a private RustFS bucket and configure the [receipt S3 variables](../README.md#environment-variables) on the API and Celery worker. Give a dedicated application credential `GetObject`, `PutObject`, and `DeleteObject` on `receipts/*` in that bucket. Daymark uses path-style S3 with Signature V4 in `us-east-1`. The browser reads receipt photos, debt documents, and warranty files through Daymark's owner-only API. PostgreSQL stores attachment metadata, while RustFS holds the files. Back up both together. [RustFS S3 setup](https://docs.rustfs.com/en/administration/protocols/s3)

After `alembic upgrade head`, existing receipts remain readable. Run the backfill from `backend/` to copy and verify existing images, clearing each database image after verification. Repeat until it prints `0`.

```sh
uv run python -m daymark.receipts backfill --limit 50
```

The worker removes unreferenced objects during the scheduled sweep. For an installation without Celery, schedule `uv run python -m daymark.receipts cleanup`. Deleting an attachment revokes access in Daymark immediately. In a versioned bucket, previous versions remain subject to RustFS retention and backups.

For local receipt recognition install Tesseract with its English language data on the API host. The container image includes both. Adding a receipt photo in the warranty editor offers **Scan receipt** when the binary is available. Daymark suggests a total and date for review and processes the image on the API host.

## Backup and restore

**Settings → Data** exports the profile's transactions as CSV. A full instance backup needs PostgreSQL, the private RustFS bucket, and a separately protected copy of the runtime configuration, including the original Daymark encryption key.

The import preview accepts Monarch CSVs, other CSVs with `Date` and `Amount` columns, and single-account OFX or QFX transaction statements. For CSV, use dates in `YYYY-MM-DD` format and negative amounts for spending. Optional `Account`, `Merchant` or `Description`, `Currency`, `Category`, `Notes`, `Tags`, and `Id` columns preserve context. Balance history requires CSV with `Date` and `Balance`. For manual accounts, imported history must predate the opening balance.

1. Quiesce the API, Celery worker, and scheduler so rows and attachment objects stay in sync.
2. Dump the dedicated database with `pg_dump --format=custom --file=daymark.dump`. Supply the PostgreSQL connection through a service file or other supported private configuration. For the bundled Compose database, run `docker compose exec -T postgres pg_dump -U daymark -d daymark -Fc > daymark.dump` from the repository root.
3. Snapshot the dedicated RustFS bucket or copy its `receipts/` prefix to encrypted backup storage using an S3 client with list and read access. Keep the database dump and object backup from the same maintenance window, then restart the services.
4. To verify a backup, restore the dump to a fresh isolated database with `pg_restore --exit-on-error --no-owner --dbname=daymark_restore daymark.dump` and copy the objects into a private test bucket under their existing keys. Set that instance's original encryption key, point it at the restored services, and use an isolated Authentik client. Verify the expected data and sample attachments before switching traffic. Keep scheduled provider syncs and email off during restore testing.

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

The bearer endpoints return HTTP 429 and `Retry-After` when their per-process request budget is exhausted. Multi-replica installations can enforce a shared request budget at the trusted reverse proxy.

## Upstream documentation

- [Authentik OIDC provider](https://docs.goauthentik.io/add-secure-apps/providers/oauth2/)
- [Plaid Hosted Link](https://plaid.com/docs/link/hosted-link/)
- [Plaid Transactions Sync](https://plaid.com/docs/api/products/transactions/#transactionssync)
- [Hermes MCP configuration](https://hermes-agent.nousresearch.com/docs/reference/mcp-config-reference)
