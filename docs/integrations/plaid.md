# Plaid

Daymark uses Plaid Hosted Link and imports balances and transactions. Use a separate Daymark database and secrets for Sandbox and production.

1. In the [Plaid Dashboard](https://dashboard.plaid.com/developers/keys), copy your team’s client ID and environment-specific secret. For live connections, confirm your team has access to Transactions in production.
2. Configure the client ID and secret under **Admin → Bank connections → Plaid** or set `DAYMARK_PLAID_CLIENT_ID` and `DAYMARK_PLAID_SECRET` for the API and worker. Set `DAYMARK_PLAID_ENVIRONMENT` to `sandbox` or `production` and set `DAYMARK_PLAID_COUNTRY_CODES` to the regions approved for your team. [Environment variables](../../README.md#environment-variables)
3. Open **Accounts → Add account → Plaid** in your own Daymark profile. Complete Plaid Hosted Link, return to Daymark, and select **Check connection**. Check the first import under **Accounts → Connections**. If a connection needs attention later, select **Reconnect** to keep its history.

Use [Plaid Sandbox](https://plaid.com/docs/sandbox/) and [test credentials](https://plaid.com/docs/sandbox/test-credentials/) to practice. Check your team’s current quotas before creating connections with real banks. [Plaid billing](https://plaid.com/docs/account/billing/) · [Hosted Link](https://plaid.com/docs/link/hosted-link/)

For webhook and scheduled sync options, see [the backend guide](../../backend/README.md#plaid-and-background-sync).

### Test the first import

Use a Sandbox institution such as First Platypus Bank with the test credentials `user_good` and `pass_good` if prompted. Return to Daymark and choose **Check connection**. Allow a few minutes for the initial sync. In **Accounts → Connections**, check when the last import completed. If your browser blocked the new tab, use **Open Plaid** to continue.
