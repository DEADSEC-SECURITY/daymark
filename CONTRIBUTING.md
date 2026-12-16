# Contributing to Daymark

For frontend development with fictional fixtures, run `npm ci` and `npm start` from the repository root and open http://127.0.0.1:4200. For authentication and persistent data, follow the [self-hosting instructions](README.md#run-with-connected-data). Use Plaid Sandbox and a separate development PostgreSQL database for integration work.

## Development workflow

1. Fork or clone the repository and create a branch for your change.
2. Keep the change focused. Extend the existing tests when behavior changes, especially around profile access, Plaid sync, and the boundary between read-only and read-write MCP tokens.
3. Run the relevant checks below. For a UI change, include screenshots from phone and tablet widths when they help explain the result.
4. Open a pull request against `main`. Explain the change, describe how you tested it, and include any migration or configuration steps reviewers need.

The Angular app is in [frontend/](frontend/). FastAPI, Plaid, Celery, and MCP code is in [backend/daymark/](backend/daymark/), with migrations in [backend/migrations/](backend/migrations/).

Wrap native dropdowns in [`<daymark-select>`](frontend/src/app/form-select.ts) and import `FormSelect` in the owning component. Keep the label, options, and form bindings on the surrounding form and its native `<select>`. The shared component supplies the field styling and chevron.

For choosing a category, use [`<daymark-category-select>`](frontend/src/app/category-select.ts) and import `CategorySelect` instead of a native dropdown. It lists categories under their groups with icons and a search field. Bind `value`, pass fixed entries such as “Uncategorized” through `choices`, and set `groups` where a whole group can be chosen.

[Shared control styles](frontend/src/controls.css) cover native inputs, date and month pickers, text areas, and dropdowns. Use the `button`, `icon-button`, and `text-action` classes on native actions. For an on/off setting, import [`FormSwitch`](frontend/src/app/form-switch.ts) and put `daymarkSwitch` on a button with its own accessible label, `[checked]`, and click handler.

Use [`<daymark-modal>`](frontend/src/app/ui.ts) for dialogs and `modal-actions` for their button row inside the form or content. For tables, put `data-table` on the native table inside a `table-frame` wrapper. Add `data-table-stacked` and `table-mobile-label` labels for wider tables that need to stack on small screens. [Shared surface styles](frontend/src/surfaces.css)

## Local checks

From the repository root, run the frontend tests and production build.

```sh
npm ci
npx --no-install tsc --noEmit -p frontend/tsconfig.app.json
npm test
npm run build
```

From `backend/`, install the locked dependencies and run the backend tests.

```sh
uv sync --locked
uvx --from ruff==0.15.2 ruff check --select E9,F63,F7,F82 .
uv run --locked pytest -q
```

The local backend test suite uses temporary SQLite databases by default. Set `DAYMARK_TEST_DATABASE_URL` to a disposable PostgreSQL database to exercise the same database engine as CI. For schema changes, point `DAYMARK_DATABASE_URL` at a development database, apply the migration, and check that it matches the models.

```sh
uv run --locked alembic upgrade head
uv run --locked alembic check
```

Pull requests run frontend and PostgreSQL-backed backend CI, CodeQL, dependency review, and secret scanning. Use synthetic fixtures and keep populated environment files, provider credentials, and real financial records out of commits, issues, and screenshots.

## Security reports

Follow [SECURITY.md](SECURITY.md) for private vulnerability reporting.
