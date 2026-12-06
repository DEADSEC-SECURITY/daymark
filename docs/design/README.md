# Daylight design

The dashboard, navigation, and companion screens below were approved as Daymark's starting point. The screenshots contain synthetic data and are kept as design references. The Angular app renders the interface as accessible controls, text, tables, and charts.

| Screen | Reference | Behavior |
| --- | --- | --- |
| Overview | [Overview](overview.png) | Net worth leads, with cash and card balances alongside it. The range selection changes the history shown. Recent transactions fit below the chart. |
| Accounts | [Accounts](accounts.png) | Show bank accounts and cards together. Select an account for its activity and, where applicable, statement balance and due date. |
| Transactions | [Transactions](transactions.png) | Search and filter in place. Selecting a row opens details while retaining the list and filters. |
| Sharing | [Sharing](sharing.png) | Show outgoing view grants and incoming shared profiles independently. Profile changes preserve the signed-in identity. |
| Sign-in | [Sign-in](sign-in.png) | Start with an Authentik handoff. The local preview opens the sample session instead. |
| Add account | [Account selection](add-account.png) | Review masked accounts returned from a connection and choose which to import. The preview uses a fictional institution. |
| Settings | Angular preview | Sidebar entry for creating categories and groups, editing, moving, reordering, deleting, and managing rules. Only the profile owner can manage these settings. |

## UI decisions

- Warm off-white workspace, fine borders, warm-white surfaces, charcoal text, and restrained teal. Category markers use a small fixed palette and carry adjacent text labels.
- Inter for interface text, tabular amounts, a 16 px panel radius, and Lucide outline icons with a consistent 1.5 px stroke. The desktop sidebar scales up to 332 px and collapses to an icon rail. At small widths it starts collapsed and opens above the workspace.
- Dashboard hierarchy follows the reference. The chart uses a numeric USD axis and historical fixture values. Summary balances represent the latest snapshot regardless of chart range.
- Account and transaction detail panels stack on small screens. The filter bar wraps and the transaction table drops secondary columns where needed. The detail panel retains the hidden context.
- A preview disclosure appears in the sidebar. Categories and rules live in Settings. Transaction details explain automatic assignments and let the owner save a correction as a future rule for the same merchant.
- Category management uses collapsible groups, labeled Lucide action icons, a position picker, and a delete dialog that explains how linked transactions and rules will be handled. Automation rules have an On/Off switch and an edit icon.
- The sample catalog uses familiar category and group labels adapted from Monarch Settings. Daymark uses its own stable IDs and represents Uncategorized as an empty assignment. [Monarch default categories](https://help.monarch.com/hc/en-us/articles/360048883851-Default-Categories)
