# Tax rates

Daymark estimates the tax on investment income from the files in this folder. Each file holds one country's rates for
one tax year, at `<country code>/<year>.json`. To add a country or a new year, add a file. No code changes are needed.

Daymark checks every file when it starts and refuses to start if one is malformed. `backend/tests/test_tax_estimate.py`
checks the estimates against sums worked by hand. Add a worked example there for each file you add, and cite an
official source in the file.

## How a file works

Every step is the same sum: the tax that some income adds when it sits on top of other income in a table of rates.

- A flat rate is a table with one row.
- Progressive rates are a table with one row per bracket. The income to tax is stacked on the owner's other income.
- A surcharge above a threshold is a table whose first row has a rate of 0.

A scenario is a list of steps whose tax is added up. A file can hold several scenarios, such as Portugal's flat rates
and englobamento, and Daymark shows each one with its working.

## Fields

| Field | Meaning |
| --- | --- |
| `country`, `year` | Must match the file's folder and name. `year` is the year the tax year starts in. |
| `currency` | The currency of every amount in the file. A tax place must report in it to get an estimate. |
| `title` | The name of the tax, shown above the estimate. |
| `sources` | Where the rates come from, as `{"label", "url"}`. At least one. |
| `inputs` | Questions for the owner. See below. |
| `amounts` | Named amounts in whole currency units, such as a standard deduction. |
| `tables` | Named rate tables. Each is a list of `[upper limit, rate]` rows in rising order. The last limit is `null`. |
| `compare` | `"choice"` when the owner picks a scenario, so the lowest counts. `"range"` when Daymark cannot tell which applies, so it shows the lowest and highest. |
| `scenarios` | The ways the income can be taxed. See below. |
| `longTerm` | Optional. When a sale counts as long-term, as `{"moreThanYears": 1}`. See "Long-term and short-term gains". |
| `notes` | What the estimate leaves out, in plain sentences. |

An input with `options` is a choice. Without `options` it is an amount the owner types. `default` sets the starting
value. `defaultByScope` sets it by what the tax place counts: `worldwide` or `source`. `help` explains the question.

A table or an amount can differ by the answer to a choice. Write it as `{"by": "<input id>", "values": {...}}` with
one value for each option.

A scenario has an `id`, a `label`, and `steps`. An optional `when` limits it to owners who gave certain answers, such
as `{"residence": "resident"}`. Each step has:

- `label`: the line shown in the working.
- `table`: the rate table to use.
- `on`: the income to tax.
- `under`: the income it is stacked on. Leave it out to tax from the bottom of the table.
- `hideWhenZero`: set to `true` for a surcharge, so the line shows only when it applies.

`on` and `under` are lists of terms that are added up:

- A kind of income Daymark totals: `interest`, `dividends`, `rental`, `gains`, `employment`, or `other`. A net loss
  on sales counts as zero.
- `input:<id>` for an amount the owner entered.
- `amount:<name>` for an amount from the file.
- A leading `-` subtracts the term, as in `-amount:deduction`.

## Long-term and short-term gains

Leave `longTerm` out when a country taxes every gain the same way, and use `gains` in the steps.

With `longTerm`, Daymark finds when each sale's shares were bought. It uses the broker's closed lots, or matches the
sale to the oldest purchases on record. A sale is long-term when it was held for more than `moreThanYears` years. The
steps then name the two sides instead of `gains`:

- `gains_long` and `gains_short`: the net result on each side. A net loss on one side reduces the gain on the other.

Some sales have no purchase on record. A scenario that names the two sides says where those go, with
`"unknownTerm": {"gains": "long", "losses": "short"}`. Give one scenario the cheapest placing and another the dearest,
and set `compare` to `"range"`, so the estimate shows both ends. `labelUnknown` is an optional label used in place of
`label` when the year has such sales. `US/2026.json` is a full example.

## Example

A country with a 15% flat rate on interest and dividends and a 20% rate on gains above an allowance of 1,000:

```json
{
  "country": "XX",
  "year": 2026,
  "currency": "EUR",
  "title": "Income tax",
  "sources": [{"label": "Tax authority rate table", "url": "https://example.org/rates"}],
  "inputs": [],
  "amounts": {},
  "tables": {
    "savings": [[null, 0.15]],
    "gains": [[1000, 0], [null, 0.2]]
  },
  "compare": "choice",
  "scenarios": [
    {
      "id": "standard",
      "label": "Standard rates",
      "steps": [
        {"label": "Interest and dividends at 15%", "table": "savings", "on": ["interest", "dividends"]},
        {"label": "Gains above the allowance at 20%", "table": "gains", "on": ["gains"]}
      ]
    }
  ],
  "notes": ["Rental income is not estimated."]
}
```
