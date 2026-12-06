# Security policy

Please use GitHub's private **Report a vulnerability** action in the repository's Security tab. Include the version, impact, and reproduction steps using synthetic data. Keep Plaid credentials, financial records, Authentik tokens, and agent credentials out of reports.

Daymark keeps bank access read-only and its MCP offers read tools for one authorized profile. Run the application behind HTTPS for any non-loopback deployment. Keep production secrets in your deployment's secret store and protect the database, backups, and encryption key separately.

If a credential is exposed, revoke or rotate it at its source. For a Daymark MCP credential, use **Settings → Hermes access**.
