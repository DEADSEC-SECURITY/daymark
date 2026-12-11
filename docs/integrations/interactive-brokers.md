# Interactive Brokers

Daymark reads IBKR Flex reports directly. This uses no Plaid connection.

1. In IBKR Client Portal, go to **Performance & Reports → Flex Queries**. Enable Flex Web Service and generate a token. [IBKR Client Portal configuration](https://www.interactivebrokers.com/docs/web-api/flex-web-service/client-portal-configuration/)
2. Create an **Activity Flex Query** with XML format, **Last Business Day**, and a year-month-day date format. In **Delivery Configuration → Add/Edit Account(s)**, select every IBKR account to sync. Keep account IDs in the report. Include the base-currency NAV section with Account ID, Account Alias, Currency, Report Date, and Total. [IBKR Activity Flex Query guide](https://www.ibkrguides.com/clientportal/performanceandstatements/activityflex.htm)
3. To import holdings, include **Open Positions**. To import trades and tax lots, include **Trades** with **Executions** and **Closed Lots**. The guided setup under **Accounts → Add account → Interactive Brokers** lists the report fields.
4. Paste the query ID and Flex Web Service token into Daymark’s guided setup. Check the accounts and balance history in Daymark after the first sync and open **Investments** to verify holdings and trades. To update an expired token or a changed query, use **Accounts → Connections → Update connection**.
