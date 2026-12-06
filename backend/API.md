# Daymark API contract

The browser and FastAPI share one origin. Authentik handles sign-in through confidential OIDC authorization code with PKCE. The browser gets an opaque HTTP-only session cookie. Mutations require the CSRF header returned by the session endpoint. Profile IDs in URLs never grant access.

| Route | Purpose |
| --- | --- |
| GET /api/health | Check database connectivity |
| GET /api/auth/login and /api/auth/callback | Start and finish Authentik sign-in |
| GET /api/session | Get the signed-in identity, owned and shared profiles, and CSRF token |
| POST /api/logout | Revoke the session |
| GET /api/profiles/{profile}/snapshot | Read accounts, categories, rules and up to 500 recent transactions |
| POST /api/profiles/{profile}/links | Start owner-only Plaid Hosted Link |
| POST /api/profiles/{profile}/links/{link}/complete | Check an owner-bound Hosted Link and queue its first import |
| POST /api/profiles/{profile}/sync | Queue an owner-requested sync |
| POST /api/profiles/{profile}/viewers | Give an existing verified user view access |
| DELETE /api/profiles/{profile}/viewers/{viewer} | Revoke view access |
| PATCH /api/profiles/{profile}/transactions/{transaction} | Set or clear a category and optionally remember the merchant |
| POST /api/profiles/{profile}/mcp-tokens | Issue a scoped credential, returned once |
| GET /api/profiles/{profile}/mcp-tokens | List the owner's credentials without their secrets |
| DELETE /api/profiles/{profile}/mcp-tokens/{token} | Revoke a credential |
| POST /mcp | Run the read-only MCP over Streamable HTTP using a Daymark bearer token |

Anonymous requests receive HTTP 401. A nonexistent or inaccessible profile receives HTTP 404. Viewers get HTTP 403 from owner operations on a profile they can view. External provider failures return a safe error. Auth responses and financial data use no-store.

Category management uses POST /categories, PATCH or DELETE /categories/{category}, and POST /categories/{category}/move under the profile route. Rule management uses POST /rules, PUT or DELETE /rules/{rule}, and POST /rules/apply. Every mutation is owner-only. Invalid or cross-profile category and rule references are rejected.
