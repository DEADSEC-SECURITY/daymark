# Using Daymark

[Getting started](../README.md) · [Integrations](integrations/README.md) · [Backup and restore](../backend/README.md#backup-and-restore)

## Spending and planning

In **Reports**, switch between Cash Flow, Spending, and Income. Use the flow diagram to see where money went, or use trend bars to compare months. Donut, ranked bar, and treemap views show which groups account for the most spending or income. Select a chart segment or breakdown row to open its transactions. Saved reports keep the chosen chart, grouping, and filters.

In **Settings → Categories**, edit a group or category to choose a different icon. The icon appears in the category list, transactions, budget, and category report breakdowns.

In **Budget**, set monthly income targets, expense limits, and planned contributions for savings goals. A negative expense amount reduces the plan. Limits within flexible spending allocate part of the shared pool. Savings targets can repeat from the selected month, and each month's contributed amount is recorded separately.

In **Goals**, follow the full balances of one or more accounts, set aside fixed amounts, or combine both. Open a goal to see contribution history and an estimated completion month. The estimate averages up to six completed months of actual contributions recorded in Budget, or the net posted activity in accounts linked by full balance when contributions have yet to be recorded.

In **Accounts**, open a credit card to enter its base rate, category bonuses, and optional manual rewards balance. On the **Overview**, search spending categories or expand the ten categories with the highest posted spending over 90 days. Daymark compares the rates you enter, using your estimated value per point for points and miles. Plaid identifies cards through account data. Its consumer-facing Accounts and Liabilities APIs do not include reward balances. [Plaid Accounts](https://plaid.com/docs/api/accounts/) · [Plaid Liabilities](https://plaid.com/docs/api/products/liabilities/)

## Track a refund

Open a pending or posted purchase in **Transactions** and choose **Track a refund**. Enter the full or partial amount you expect. Matching and manual linking start when the purchase posts.

If you expect the full amount, Daymark follows the final charge. A partial amount stays fixed up to the final charge. Choose **Edit expected refund** to change it before or after posting.

Daymark links a posted credit automatically when the account, currency, merchant evidence, and outstanding amount identify one matching purchase within 180 days. Different amounts, amount-only matches, and competing purchases appear under **Possible refunds**. Use **Link refund** to confirm a credit or **Dismiss** to remove it from the suggestions. The purchase shows amounts returned and still due, with links to the individual credits. Each credit links back to its purchase.

If the credit has already posted, choose **Link a transaction** to find it by amount, merchant, statement text, or account. You can select a credit in the same currency from another account in your profile.

A linked refund follows the purchase category. If a $60 clothing order has a $20 refund, the clothing report shows $40 spent when the date range includes both entries. Change the category on the purchase to update the linked refund.

### Refunds in another currency

In **Reports → Spending** or **Cash Flow**, the **Breakdown** lists each refund under its category with the original purchase date. A second line shows any exchange gain or loss. Select the refund to open the credit. Expand **Refund exchange differences** to see the two values for each credit. Select a merchant to open the refund transaction.

For example, a $125 purchase converts to €100 on the purchase date. The full $125 refund converts to €105 a month later. The original month shows €100 spent. The refund month shows −€100 spent and a €5 exchange gain. Across both months the category totals €0, and net cash flow includes the €5 gain. A refund worth €95 would instead show a €5 exchange loss. The ledger keeps both original dollar amounts.

Partial refunds reverse only the returned amount at the purchase rate. For a split purchase, credits apply to the categories in saved order until each part is covered. Include both entries in the report filters to see the cancellation. If only the refund rate is missing, Daymark still reverses the spending and flags the missing exchange difference.

## Reimbursements

In **Transactions**, open a pending or posted purchase and choose **Track a reimbursement**. Select a person, enter their share and save. Choose **Include other purchases** to group several purchases in the same currency. You can link a posted repayment even while the purchase is pending.

The full amount follows the final purchase total. A partial amount stays fixed up to that total. For example, if a $60 dinner posts at $72 with a tip, a $30 share stays at $30. Choose **Edit reimbursement** to change it to $36. **Reimbursements** on the Transactions page lists who still owes you.

If a friend paid before the purchase posted, suggestions look back seven days before the first purchase. Search by amount, merchant, description or account to check older credits in the same currency. You can link a payment once it posts.

## Loans and payoff plans

Use **Debts** to track personal loans, daily simple interest, and repayments by person. In **Debts → People**, link a contact with the verified email they use to sign in to Daymark. When you share a debt, that person sees a read-only ledger and an unread notice in **Debts → Shared with me**. Notes and attached contracts stay private to the owner.

In **Debts → Payoff planner**, linked credit and loan accounts appear alongside manual accounts and personal loans you owe. Add APR and statement payment amounts to compare scheduled payments, avalanche, and snowball. Compare extra monthly payments or a one-time extra payment to see projected payoff dates and interest. Simulations do not create payments or update budgets.

## Purchases and warranties

Use **Warranties** to record what you bought, how long it is covered, and where the receipt is. Choose a preset length, a custom one, or a lifetime warranty, and Daymark shows the last covered day and flags warranties ending within 90 days. Link the purchase from **Transactions** to fill in the date, store, and price and to show that transaction's receipt photos. You can also add a product photo, a model number, a serial number, and PDF or photo documents. Search by product, store, model, or serial number when you need to make a claim. Open a warranty and choose **Start a claim** to follow it from filed, through awaiting a return, refund, or replacement, to refunded, replaced, or rejected. Select a later step, then what you are waiting for or how it ended. The **Open claims** filter lists the ones still in progress. Warranties stay private to the owner.

[Set up private file storage and receipt scanning](../backend/README.md#receipt-storage) to attach supporting documents.

## Taxes

Use **Taxes** to see each tax year's income and realized investment gains and losses for every country you report to. Add your tax places in **Settings**, then **Taxes**, with the currency each one reports in, the day its tax year starts, and whether it counts everything you own and earn or only accounts held in that country. Say where each account is held, and choose accounts, income categories, or single transactions to always count or never count in a place. Daymark converts each amount at the ECB rate for its date.

Income comes from transactions in income categories and is grouped as employment, interest, dividends, rental, or other income. Daymark picks the group from each category's name, and you can choose it yourself under **Income categories**. Realized results come from the result your broker reports for each closing trade and are marked as an estimate when a trade is in another currency than the tax place. Daymark also shows when the shares in each sale were bought. It reads the purchase dates from the closed lots in your Interactive Brokers report. Without closed lots, it matches each sale to your oldest purchases on record, first in, first out.

The page also lists what to check before you file, such as deposits without a category, accounts with no country, and amounts with no exchange rate. Select a total to see the transactions or trades behind it, or download the year as a CSV file.

For Portugal and the United States, the page also estimates the tax on interest, dividends, rental income, and net realized gains. It shows each step of the sum and lists what it leaves out. Portugal compares the flat rates with englobamento. The United States estimate is federal only. It taxes sales held for more than one year at the long-term rates and the rest at ordinary rates. It shows a range, because

Daymark does not know which dividends are qualified. A sale with no purchase date on record is counted both ways. Answer the estimate's questions, such as filing status and other income, to tax the income at your own rate.

Daymark does not estimate tax on employment income, apply treaty relief or credits for tax paid in another country, or fill in a return. Each country's rates are one small file per tax year. To add a country or a year, see [`backend/daymark/tax_rules/README.md`](../backend/daymark/tax_rules/README.md). Taxes are private to the owner.

## Primary currency display

Choose a primary currency in **Settings**, then **General**. The light or dark appearance is on the same page and is remembered on each device. The **Show in** switch at the bottom of the sidebar toggles the converted view. Transactions keep the original amount and show a separate conversion. Account and portfolio summaries and reports use the selected currency when rates are available. Budget limits, goals, and debt terms are still entered and edited in their original currency.

Daymark uses the ECB reference rate on or before the date of a transaction, balance snapshot, or valuation. Current balances and future estimates use the latest available rate. Missing rates leave original amounts visible or an unavailable conversion in the ledger. Reports identify dates excluded because a rate could not be found.

When adding a holding with a manual value, choose the currency you are entering. Daymark preserves the entered unit price and the UTC time of entry, and records its value in the account currency. Changing the primary display currency recalculates converted values from the saved source. An edit to quantity or cost basis keeps the original valuation timestamp.

## Track a manual account

Go to **Accounts → Add account → Manual account** and enter the opening balance before the first transaction you plan to record. Manual accounts work without Plaid credentials. Open the account and select **Record transaction** to log an expense, income, a deposit, or a withdrawal. Deposits and withdrawals are treated as transfers. Expenses and income appear in cash flow and reports. Each entry updates the account balance and its history from the transaction date onward.

For investments, choose **Investment** and enter the cash available in the account. Open the account and use **Add holding** to look up a U.S. stock or ETF, or give an asset a name and set its value per unit. You can record the total cost basis to see unrealized gain or loss. Use a manual value for private shares or physical holdings, such as a collection of gold coins.

The Investments page includes manual and connected accounts in its portfolio selector and value history. You can update a holding as its quantity or valuation changes. Opening cash and holdings are added together. A holding records a position you own, and cash deposits or withdrawals are entered separately through the manual ledger.

Get a [Finnhub API key](https://finnhub.io/register) and save it from **Admin → API keys** or set `DAYMARK_FINNHUB_API_KEY` in `backend/.env` (or the server environment for the API and Celery). Finnhub powers company profiles, U.S. stock and ETF lookup, and quotes for USD and EUR manual investment accounts. U.S. quotes in EUR accounts are converted using the ECB reference rate for the quote date or the most recent rate before it. Custom assets, direct commodities, and assets outside that quote coverage can use manual values. Existing holdings keep their last recorded quotes when coverage or a refresh is unavailable. Use **Refresh quotes** in Accounts or run the Celery worker and scheduler to refresh eligible holdings every four hours.

In a manual investment account, select **Add holding → Gold or silver coin**. Search the dealer catalog and built-in presets such as the George V Full Sovereign and Half-Sovereign, or enter a coin's gross weight in grams or troy ounces and its purity as a percentage. Daymark multiplies the fine metal content by the EUR spot price. The original holding value and optional cost basis are in EUR. Other account currencies use Daymark's dated ECB conversion for account totals. **Dealer prices** shows recent U.S. asking prices for coins in the dealer catalog. Coin search and spot pricing work without API keys. Use **Refresh quotes** to update the valuation, or run the existing Celery worker and scheduler for automatic refreshes. If a quote is unavailable, Daymark keeps the last recorded value. Use **Manual value** for a collectible valuation that includes a premium. [Bullion Price Check](https://bullionpricecheck.com/developers/), [Gold API](https://gold-api.com/docs), [The Royal Mint](https://www.royalmint.com/sovereign/weight/)

In **Add holding → Manual value**, choose **Trading card**, **Watch**, **Crypto**, **Motorcycle**, **RV**, or **Real estate**. Each type accepts a manual value with the relevant details. Crypto is also available in a manual crypto wallet. Optional lookup keys can be set under **Admin → API keys** or through the server environment.

| Provider | Environment variable | What Daymark uses |
| --- | --- | --- |
| [CoinGecko Demo](https://support.coingecko.com/articles/9471335603-user-guide-how-to-sign-up-for-coingecko-demo-api-and-generate-an-api-key) | `DAYMARK_COINGECKO_API_KEY` | EUR prices by CoinGecko ID such as `bitcoin`. Enable **Use automatic EUR quotes** to refresh net worth. |
| [MarketCheck](https://docs.marketcheck.com/docs/get-started/api/introduction) | `DAYMARK_MARKETCHECK_API_KEY` | U.S. motorcycle and RV dealer asking-price ranges by make, model, year, and optional mileage. |
| [RentCast](https://developers.rentcast.io/reference/value-estimate) | `DAYMARK_RENTCAST_API_KEY` | An estimate and comparable range for a U.S. property address. The address is sent only when you request the estimate. |
| [WatchCharts](https://watchcharts.com/api) | `DAYMARK_WATCHCHARTS_API_KEY` | An appraisal for a used watch with box and papers. Enter brand and reference or a WatchCharts UUID. |
| [PriceCharting](https://www.pricecharting.com/api-documentation) | `DAYMARK_PRICECHARTING_API_KEY` | A price-guide estimate for a specific trading card product ID and grade. |

Only add WatchCharts and PriceCharting keys if the provider license covers your installation and its users. Non-crypto lookups appear alongside your recorded value. They do not automatically change net worth. Real estate outside the U.S. uses manual valuations.

### Vehicles

Use **Accounts → Add account → Car** to record a vehicle and a dated value in its original currency. The vehicle appears in net worth and has its own valuation history. Link an existing loan to see equity when both use the same currency.

Configure lookups in **Admin → API keys → CarAPI.dev** or set these variables in `backend/.env` or the server environment. Restart the API after editing environment variables. Changes saved in Admin take effect immediately and override the corresponding server defaults. **Use server settings** and **Use server key** restore environment precedence independently.

| Variable | Default | Purpose |
| --- | --- | --- |
| `DAYMARK_VEHICLE_VIN_LOOKUP` | `true` | Allow free NHTSA VIN autofill for U.S.-market cars. |
| `DAYMARK_CARAPI_API_KEY` | empty | Enable authenticated CarAPI.dev requests when the corresponding option is enabled. |
| `DAYMARK_VEHICLE_PLATE_LOOKUP` | `false` | Allow CarAPI.dev U.S. plate lookup with a registration state. VIN autofill must also be enabled. |
| `DAYMARK_VEHICLE_ESTIMATES` | `true` | Allow on-demand CarAPI.dev previews for U.S. and Portuguese resale markets when a key is configured. |

CarAPI.dev previews are shown live. Saved valuations are entered by the profile owner. Admin shows CarAPI.dev requests recorded by this installation, which may differ from the provider's account-wide usage. **Settings → API** and **Settings → MCP** show each credential’s last use and activity across the current and previous 29 UTC days. MCP activity counts tool calls. Daymark counts activity from the time this version starts running.

## Research a company

Open a listed holding in **Investments** for its company profile and your positions. Use **Find a company** to search U.S. tickers or company names, including investments you do not hold. Available Finnhub data includes quotes, valuation and financial ratios, dividends, quarterly EPS versus estimates, analyst recommendations and price targets, reported annual figures, share ownership, and recent news. The page labels missing values and sections that Finnhub restricts under the current key. Search and profile coverage vary by listing and Finnhub plan. The price chart builds from saved quotes.

The overview links to separate reports for valuation, growth forecasts, past performance, financial health, dividends, ownership and management, and news and filings. Past performance includes fiscal-year revenue and expense breakdowns, quarterly EPS comparisons, and free cash flow where the filing supplies the inputs. Peer multiples use Daymark’s saved company records.

With Celery beat and a Finnhub key configured, Daymark refreshes distinct held listings at midnight America/New_York. Searches and unheld profiles refresh on demand after 24 hours. Public data is shared in the server database. Daymark sends lookup terms and ticker symbols to Finnhub. Position quantities, costs, account names, and profile IDs stay in Daymark.

## Import from Monarch

1. In Monarch on the web, open **Settings → Data** and download your transactions or your account balances. You can also export from an individual account. [Monarch history export](https://help.monarch.com/hc/en-us/articles/15526600975764-Downloading-Transaction-or-Account-History)
2. In Daymark, create the destination accounts and wait for any initial sync so the preview can detect overlap. Open **Settings → Data → Import history**, choose **Transactions** or **Balance history**, select a CSV, and map each source to its Daymark account. For a single-account file with no `Account` column, select the destination for the entire file.
3. Select **Preview import**. Daymark skips previously imported transactions and identical balance entries. A transaction with the same account, date, and amount as an existing ledger entry is a possible duplicate. Include it only if it is a separate charge. If a balance for the date already exists with a different value, review the conflict and correct the source file as needed. Daymark preserves the existing balance.
4. Confirm the import. Find older transactions with search or the month filter in **Transactions**. To see imported balances, select the account and choose **View balance history**.

Import files up to 2 MB and 5,000 rows at a time. Use UTF-8 and dates in `YYYY-MM-DD` format. Amounts use the destination account's currency. Daymark preserves the exported balance sign and keeps historical balances separate from the current bank balance. Transaction imports retain the original description, notes, and tags when included. The owner can see imported notes and tags in transaction details.

For a manual account, import records dated before its opening date. The opening balance should already reflect that earlier activity.
