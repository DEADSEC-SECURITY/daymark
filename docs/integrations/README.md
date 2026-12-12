# Daymark integration setup

Configure the integrations you want to use. Each profile owner authorizes their own bank connections. Use a single feed per account so balances and transactions are counted once.

| Integration | Setup |
| --- | --- |
| Enable Banking | [Connect European payment accounts](enable-banking.md) |
| Plaid | [Configure Sandbox or production and connect a bank](plaid.md) |
| Interactive Brokers | [Set up Flex Web Service and choose brokerage accounts](interactive-brokers.md) |
| Authentik | [Set up sign-in and account recovery](../../backend/README.md#authentik) |
| Brevo or SMTP | [Configure email delivery](../../backend/README.md#notifications) |
| RustFS or other S3-compatible storage | [Configure attachment storage](../../backend/README.md#receipt-storage) |
| Finnhub and asset data providers | [Set credentials in Admin](../../README.md#managing-integration-credentials-in-admin) and check [supported environment variables](../../README.md#environment-variables) |
| OpenAI, Claude, and compatible AI providers | [Configure models for each AI task](ai-models.md) |
| Hermes and other MCP clients | [Configure the MCP endpoint and its credentials](../../backend/README.md#hermes) |
