# Environment variables

[Setup instructions](../README.md#run-with-connected-data) · [Provider guides](integrations/README.md)

Compose reads the repository-root `.env`. The API, Alembic, and Celery read `backend/.env` when run from `backend/`. You can also supply these values through the corresponding process environment. Keep populated files out of Git and store API secrets on the backend host.

| Variable | Where | Default or example | Purpose |
| --- | --- | --- | --- |
| `DAYMARK_POSTGRES_PASSWORD` | Root `.env` | Required for Compose | Initializes the local PostgreSQL password. |
| `DAYMARK_VERSION` | Root `.env` | Release tag | Sets both GHCR image tags. The setup script uses the Git release tag. If the variable is empty or missing, Compose uses `latest`. |
| `DAYMARK_BACKEND_IMAGE`, `DAYMARK_FRONTEND_IMAGE` | Root `.env` | Unset | Optional full image references for custom registries. Each overrides `DAYMARK_VERSION` for that image. Remove both for a standard install. |
| `DAYMARK_PORT` | Root `.env` | `4200` | Web port on 127.0.0.1. Keep `DAYMARK_ORIGIN` in sync when accessing the port directly. |
| `DAYMARK_DATABASE_URL` | `backend/.env` | `postgresql+psycopg://daymark:<password>@127.0.0.1:5432/daymark` | PostgreSQL connection used by the API, migrations, and worker. The code default uses the same host and database without a password. The full Compose stack overrides this with its internal PostgreSQL hostname. |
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
| `DAYMARK_PUBLIC_ORIGIN` | `backend/.env` | Optional | Additional HTTPS origin without a trailing slash. For SSO register its strict Authentik callback and have the reverse proxy pass its hostname as the upstream Host. |
| `DAYMARK_SESSION_SECRET` | `backend/.env` | Required, at least 32 characters | Random secret for sign-in state and CSRF protection. |
| `DAYMARK_ENCRYPTION_KEY` | `backend/.env` | Required, generated Fernet key | Encrypts provider credentials and integration settings stored in PostgreSQL. Preserve the original key for restores. |
| `DAYMARK_LOCAL_AUTH` | `backend/.env` | Enabled without OIDC | Set `true` for both methods or `false` to require SSO. [Create an administrator](../README.md#3-create-the-first-administrator). |
| `DAYMARK_OIDC_ISSUER` | `backend/.env` | Only for SSO | Exact issuer value from Authentik discovery. |
| `DAYMARK_OIDC_RECOVERY_PATH` | `backend/.env` | Unset | Authentik flow path used for the password-reset link on the sign-in page. |
| `DAYMARK_OIDC_EMAIL_VERIFICATION_PATH` | `backend/.env` | Unset | Authentik flow path used to confirm the registered address from Settings → Notifications. |
| `DAYMARK_OIDC_CLIENT_ID` | `backend/.env` | Only for SSO | Authentik OAuth client ID. |
| `DAYMARK_OIDC_CLIENT_SECRET` | `backend/.env` | Only for SSO | Authentik confidential-client secret. |
| `DAYMARK_PLAID_ENVIRONMENT` | `backend/.env` | `sandbox`, or `production` | Selects the Plaid environment. |
| `DAYMARK_PLAID_CLIENT_ID` | `backend/.env` | Only for Plaid | Client ID from the Plaid Dashboard. |
| `DAYMARK_PLAID_SECRET` | `backend/.env` | Only for Plaid | Plaid secret that matches the selected environment. |
| `DAYMARK_FINNHUB_API_KEY` | `backend/.env` | Optional | Enables Finnhub public company profiles, U.S. ticker lookup, and quotes for USD and EUR accounts. |
| `DAYMARK_RECEIPT_S3_ENDPOINT` | `backend/.env` | `https://s3.example.com` | Private RustFS S3 endpoint. HTTP is supported only on loopback. |
| `DAYMARK_RECEIPT_S3_BUCKET` | `backend/.env` | `daymark-receipts` | Existing private bucket for receipt photos, debt documents, and warranty files. |
| `DAYMARK_RECEIPT_S3_ACCESS_KEY`, `DAYMARK_RECEIPT_S3_SECRET_KEY` | `backend/.env` | Required for uploads | Dedicated RustFS credentials for `receipts/` in the selected bucket. |
| `DAYMARK_RECEIPT_S3_CA_BUNDLE` | `backend/.env` | Optional | PEM trust bundle for a private RustFS CA. |

See [receipt storage](../backend/README.md#receipt-storage) for bucket permissions and moving existing receipts to RustFS.

## Additional settings

| Variable | Default | Purpose |
| --- | --- | --- |
| `DAYMARK_SSO_ENVIRONMENT_ONLY` | `false` | Use the deployment OIDC secret during recovery. Restart the API after changing it. |
| `DAYMARK_CARAPI_API_KEY` | Unset | Optional vehicle lookups. See [vehicle settings](using-daymark.md#vehicles). |
| `DAYMARK_VEHICLE_VIN_LOOKUP`, `DAYMARK_VEHICLE_PLATE_LOOKUP`, `DAYMARK_VEHICLE_ESTIMATES` | `true`, `false`, `true` respectively | Control VIN lookup, plate lookup and valuation previews. |
| `DAYMARK_COINGECKO_API_KEY`, `DAYMARK_MARKETCHECK_API_KEY`, `DAYMARK_RENTCAST_API_KEY`, `DAYMARK_WATCHCHARTS_API_KEY`, `DAYMARK_PRICECHARTING_API_KEY` | Unset | Optional [asset pricing providers](using-daymark.md#track-a-manual-account). |

## AI providers and search

AI features are disabled by default. See [AI features and data sharing](integrations/ai-models.md) before turning them on. Model lists and compatible origins use JSON arrays.

Supply these optional variables to both the API and worker, for example in `backend/.env` for the bundled Compose stack. Saved Admin changes take precedence over the corresponding server-configured connection. Removing a saved override restores its server configuration when present. Configuring a provider does not turn on any features.

| Variable | Use |
| --- | --- |
| `DAYMARK_AI_OPENAI_API_KEY`, `DAYMARK_AI_OPENAI_MODELS` | Default OpenAI connection and JSON array of model IDs. |
| `DAYMARK_AI_ANTHROPIC_API_KEY`, `DAYMARK_AI_ANTHROPIC_MODELS` | Default Claude connection and JSON array of model IDs. |
| `DAYMARK_AI_COMPATIBLE_BASE_URL`, `DAYMARK_AI_COMPATIBLE_MODELS`, `DAYMARK_AI_COMPATIBLE_API_KEY` | Optional compatible connection. Its base URL also authorizes that origin. Set the key only if the server requires it. |
| `DAYMARK_AI_COMPATIBLE_ORIGINS` | JSON array of authorized origins for compatible connections added from Admin. |
| `DAYMARK_BRAVE_SEARCH_API_KEY` | Optional Brave Search key for assistant web searches. |
| `DAYMARK_AI_CA_BUNDLE` | Optional PEM CA bundle path for model endpoints. |

## Site administration

Local administrators can [add users and manage invitations](../README.md#add-more-users) for one hour after sign-in. If SSO is enabled, your identity provider can grant Daymark site administration by including the boolean claim `daymark_admin: true` in Daymark's verified OIDC ID token. Map that claim to a dedicated administrator group. Non-admin sessions, API keys, and MCP tokens cannot use the admin API. Administrator access lasts one hour after SSO sign-in. Sign in again after changing group membership.

Open **Admin → API keys** to save or replace the Finnhub key and test an AAPL quote and company profile. Daymark encrypts the key in PostgreSQL with its server encryption key, and the saved key takes precedence over `DAYMARK_FINNHUB_API_KEY`. The API and worker read the saved value without restarting. With SSO, **Admin → Users** links to the identity provider for user, group, and SSO management.

Open **Admin → Email** to set the SMTP server that sends opt-in digests and alerts. Enter the host, port, security, optional username and password, and sender address. Daymark connects and signs in to the server before saving and sends no message. It encrypts the settings in PostgreSQL with its server encryption key and never returns the password. Saved settings take precedence over the `DAYMARK_SMTP_*` variables, which take precedence over Brevo. **Send test email** sends a short message to your own sign-in address through whichever of the three is in use. **Remove saved settings** returns to the server environment. Scheduled email also needs `DAYMARK_BROKER_URL`, a Celery worker, and one scheduler.

### Managing integration credentials in Admin

Use **Admin → AI providers** to connect OpenAI, Anthropic Claude, or a compatible endpoint such as vLLM or Ollama. Daymark loads models when you save the connection. In **Admin → AI features**, choose a global default, override the model for individual features and enable each feature for all profiles. Both features start off. Enable **Daymark assistant** there to ask about finances, view investment details or review a proposed budget in the bottom-right chat. Optional web searches use a separate query and a Brave Search key in **Admin → API keys**. The [AI setup guide](integrations/ai-models.md) covers provider credentials, compatible endpoints, and the worker.

**Admin → Bank connections** manages Plaid credentials and opens per-profile Enable Banking setup. **Admin → API keys** manages Brevo, Finnhub, and asset data providers. The API and worker read Admin overrides from encrypted storage. The server settings controls restore the corresponding environment variables. Configure SMTP under **Admin → Email**. Daymark uses Brevo when SMTP is unconfigured. Scheduled email requires the Celery worker and scheduler.

Under **Admin → Users**, an SSO administrator can rotate the Authentik client secret for the configured OAuth application. Daymark activates the candidate only after an Authentik round trip verifies the same administrator. To revert to the server secret, choose **Verify server secret**. Set `DAYMARK_SSO_ENVIRONMENT_ONLY=true` and restart the API to force the deployment secret during recovery. The issuer and client ID, database and broker URLs, encryption key, and session secret remain deployment settings.
