# Teller

Teller connects supported US banks and credit cards. Choose Sandbox for synthetic data or Development for real-account testing. Check Teller’s current enrollment allowance and production eligibility before using real accounts. [Teller environments](https://teller.io/docs/guides/environments/)

1. In your [Teller Dashboard](https://teller.io/dashboard), get the application ID and token signing public key. Download the client certificate and private key for Development or Production.
2. In Daymark, open **Admin → API keys → Teller bank connections**. Select the environment and enter the credentials. To configure the API and worker through the deployment, use the [`DAYMARK_TELLER_*` environment variables](../../README.md#environment-variables). Settings saved in Admin take precedence.
3. Each profile owner can go to **Accounts → Add account → Teller**, open Teller Connect, and authorize their bank. Check the connection status and first sync under **Accounts → Connections**. Use **Reconnect** if Teller later needs authorization for the same account.

[Teller quickstart](https://teller.io/docs/guides/quickstart/) · [Client certificate and API authentication](https://teller.io/docs/api/authentication/)
