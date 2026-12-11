# Enable Banking

Enable Banking can sync balances and posted transactions for supported European payment accounts. Check your institution and account type with Enable Banking. [Institution coverage](https://enablebanking.com/open-banking-apis)

1. In your Daymark profile, go to **Accounts → Add account → Enable Banking** and copy the redirect URL. Use the same Daymark hostname when you register and when you link an account.
2. In the [Enable Banking Control Panel](https://enablebanking.com/cp/applications), register a **Sandbox** application for test accounts or a **Production** application for your own bank. Use the exact redirect URL from Daymark. For Production, enter a description and an email address monitored by the person responsible for data protection. Copy the privacy and terms URLs from the setup dialog or **Settings → General → Legal**.
3. Enable Banking provides an application ID and downloads an RSA private key. Enter the ID in Daymark, choose the downloaded **.pem** file, and select **Save application**. You can also paste the key. Daymark verifies the credentials with Enable Banking, encrypts the key, and stores it with your profile. An administrator can open the same setup from **Admin → Bank connections**.
4. For personal production use, choose **Activate by linking accounts** in Enable Banking and complete the bank’s consent flow. This restricts the application to the accounts you authorize. [Personal production activation](https://enablebanking.com/docs/api/linked-accounts/)
5. Back in Daymark, select your country and institution, then choose **Continue to bank** and approve the connection. For Millennium BCP, look for **Portugal → Banco Comercial Portugues**. Open **Accounts → Connections** to review the first sync and the consent expiration date. Use **Renew consent** and select the same accounts when access expires.

If Daymark shows **Application credentials verified** but cannot load institutions, check the application status in the Enable Banking Control Panel. An **Inactive** production application still needs activation before Daymark can connect a bank.

The first sync requests up to 90 days of history, subject to the bank’s coverage. With the worker and scheduler running, Daymark checks for updates about every 12 hours. Use **Sync now** for an on-demand refresh.

Daymark’s Danish privacy and terms pages open without a Daymark login. On a private installation, readers still need network access to its hostname. Enable Banking’s restricted personal activation skips verification of the email and policy URLs. If you operate an installation for other people, adapt the notices to your deployment and provide an appropriate contact. [Enable Banking FAQ](https://enablebanking.com/docs/faq/) · [Control Panel guide](https://enablebanking.com/docs/api/control-panel/)
