# Import & export

Wealth Tracker can export your household ledger as a portable JSON backup or as per-module
CSV files, and import a JSON backup back into the current household. The same functions are
available in **Settings → Import & export** and through the REST API.

All amounts in exports are integer **paise** (`invested_paise`, `amount_paise`, …); dates are
ISO `YYYY-MM-DD`; months are `YYYY-MM`. Exports never include login credentials, password
hashes, sessions or agent tokens.

> **Before importing in replace mode:** download a fresh JSON backup (or run
> `./scripts/backup.sh` for the database). Replace mode deletes the current household ledger.
> If validation fails, nothing is changed.

## JSON export

`GET /api/v1/export` returns a downloadable, versioned JSON document with
`Content-Disposition: attachment; filename="wealth-tracker-backup-YYYYMMDD-HHMMSS.json"`.

Top-level shape (`format: "wealthtracker.export"`, `version: 1`):

| Field | Contents |
|---|---|
| `household` | `name`, `timezone`, `financial_year_start_month` |
| `owners` | Family members (`name`, `active`) |
| `custom_views` | Saved views (`name`, `members`) |
| `assets` | Assets, each with nested `valuations`, `disposals`, `business_transactions` and `investment_transactions` (gold/silver purchase lots live in `details.metal_purchases`) |
| `loans` | Loans, each with nested `schedule` items and `payments` |
| `insurance_policies` | Policies, each with nested `premiums` |
| `income` | Monthly take-home records (`month`, `owner`, `take_home_paise`) |
| `snapshots` | Monthly net-worth snapshots (`month`, `source`, balances, `locked`, `note`) |
| `activity` | Reduced activity trail (`occurred_at`, `actor`, `source`, `action`, `summary`); entity references and `before_json`/`after_json` are not exported |
| `exported_at` | UTC timestamp of the export |
| `format` / `version` | Required file format identifier (`wealthtracker.export`) and schema version (`1`) |

Global metal rates are **not** part of a household export or import (they are an instance-wide
setting captured by database backups via `scripts/backup.sh`). Existing stored values are
exported as-is even if legacy data contains values that new imports reject (for example a
negative paise amount); export never silently drops allocations or crashes on such rows.

Example:

```bash
curl -sS -b /tmp/wt.cookies \
  "https://localhost:8443/api/v1/export" \
  -o wealth-tracker-backup.json
```

## CSV exports

`GET /api/v1/export/{module}.csv` returns a UTF-8 CSV with a header row. Nested values
(`owner_allocations`, `details`, `collateral`, `due_rule`, `members`) are compact JSON strings.
Text cells beginning with `=`, `+`, `-`, `@`, tab or carriage return are prefixed with `'` to
prevent spreadsheet formula injection.

| Module | Columns |
|---|---|
| `assets` | `id, category, name, status, acquired_on, valuation_on, invested_paise, current_value_paise, monthly_investment_paise, owner_allocations, notes, details` |
| `valuations` | `id, asset_id, asset_name, on, value_paise, source, note` |
| `loans` | `id, type, name, lender, owner, principal_paise, annual_rate_pct, tenure_months, emi_paise, first_due_on, start_on, maturity_on, opening_paid_instalments, outstanding_principal_paise, remaining_total_paise, status, closed_on, closure_type, collateral` |
| `loan_payments` | `id, loan_id, loan_name, on, amount_paise, principal_paise, interest_paise, fees_paise, mode, note, is_prepayment` |
| `insurance` | `id, category, name, owner, insurer, policy_no, covered, sum_insured_paise, premium_paise, frequency, next_due_on, status, due_rule` |
| `premiums` | `id, policy_id, policy_name, on, amount_paise, period_covered, note` |
| `income` | `id, month, owner, take_home_paise` |
| `business_transactions` | `id, asset_id, asset_name, kind, owner, on, amount_paise, reinvested_paise, note` |
| `investment_transactions` | `id, asset_id, asset_name, kind, on, amount_paise, note` |
| `snapshots` | `id, month, source, assets_paise, liabilities_paise, net_worth_paise, invested_paise, note, locked` |
| `owners` | `id, name, active` |
| `custom_views` | `id, name, members` |

Example:

```bash
curl -sS -b /tmp/wt.cookies \
  "https://localhost:8443/api/v1/export/assets.csv" \
  -o assets.csv
```

An unknown module returns `404`.

## JSON import

`POST /api/v1/import` accepts a JSON export document as the request body. It requires the
normal authenticated session cookie **and** the `X-CSRF-Token` header, like every other unsafe
REST call. The request body is capped by `WT_IMPORT_MAX_BYTES` (default 10 MiB); larger bodies
return HTTP `413`.

Query parameters:

| Parameter | Values | Default | Notes |
|---|---|---|---|
| `mode` | `merge` or `replace` | `merge` | Merge is additive; replace is a destructive full restore |
| `confirm` | `replace` | — | Required only for `mode=replace`; omitted/mismatched returns `400` |

```bash
# Safe additive import (default)
curl -sS -b /tmp/wt.cookies -X POST \
  "https://localhost:8443/api/v1/import?mode=merge" \
  -H 'Content-Type: application/json' \
  -H "X-CSRF-Token: $(awk '$6 == "wt_csrf" { print $7 }' /tmp/wt.cookies)" \
  --data-binary @wealth-tracker-backup.json

# Destructive full restore
curl -sS -b /tmp/wt.cookies -X POST \
  "https://localhost:8443/api/v1/import?mode=replace&confirm=replace" \
  -H 'Content-Type: application/json' \
  -H "X-CSRF-Token: $(awk '$6 == "wt_csrf" { print $7 }' /tmp/wt.cookies)" \
  --data-binary @wealth-tracker-backup.json
```

### Merge vs replace

| Data | Merge (default) | Replace |
|---|---|---|
| Household settings | Kept unchanged | Overwritten from `household` |
| Owners | Reused by case-insensitive name; missing names added | Replaced with imported owners |
| Custom views | Existing view name skipped; new views added | Replaced with imported views |
| Assets, loans, insurance policies and their history | Appended as new records (importing the same file twice duplicates them) | Current rows deleted, then imported rows restored |
| Income | Upserted by `(month, owner)` | Replaced |
| Snapshots | Updated by month; existing locked snapshots are skipped | Replaced |
| Activity | Existing history kept; adds `import.completed` | Existing activity replaced by exported activity summaries, then adds `import.completed` |
| Global metal rates | Never touched | Never touched |
| Login users, sessions, agent tokens | Never touched | Never touched |

Referenced owner names that are missing from the `owners` list are created automatically
(active) so imports from older data still work. Importing into `replace` while validation
fails leaves the existing ledger untouched.

Response example:

```json
{
  "mode": "merge",
  "household_updated": false,
  "imported": {
    "assets": 5,
    "loans": 1,
    "insurance_policies": 1,
    "income_records": 1,
    "snapshots": 1
  },
  "skipped": {"custom_views": 1, "owners": 2},
  "message": "Merge import complete: 5 assets, 1 loans, 1 policies, 1 income records, 1 snapshots."
}
```

### Validation and safety

- The document must have `format: "wealthtracker.export"` and `version: 1`. Unknown
  format/version returns `400`.
- The full document is validated before any writes (missing metadata/unknown fields or wrong
  JSON shapes return `422`; business-rule problems return `400`). Required metadata is
  `format: "wealthtracker.export"` and `version: 1`.
- Validation includes:
  - non-negative paise amounts and rates within 0–1000% p.a.; `quantity_sold` non-negative;
  - known asset categories, loan types/statuses, policy categories/frequencies/statuses,
    transaction kinds, and a valid IANA `household.timezone`;
  - business transactions only on business assets, investment transactions only on
    NPS/EPF/stocks/mutual-funds assets, no valuations/disposals on business or
    investment-ledger assets, monthly investment only on investment accounts;
  - `reinvested_paise ≤ amount_paise` for profit entries and zero for other business kinds;
  - positive amounts for investment/redemption ledger entries;
  - unique schedule item numbers per loan, unique snapshot months, unique income keys per
    `(month, owner)`, unique owner/view names (case-insensitive);
  - closed loans require `closed_on`; owner/view/asset/loan/policy names must be non-blank
    and within database column lengths.
- Auth, sessions, password hashes, agent tokens and global metal rates are never imported or
  deleted. Concurrent imports for the same household are serialized with a row lock on
  PostgreSQL (SQLite serializes writes at the database level).
- Size limits: request body ≤ 10 MiB (`WT_IMPORT_MAX_BYTES`), total imported rows ≤ 100,000
  (including distinct referenced owner names), and per-list caps (owners/views 1,000; assets
  20,000; loans/policies 10,000; income 20,000; snapshots 5,000; activity 50,000; per-asset
  owner allocations 100, valuations 10,000, disposals 2,000, ledger entries 50,000; per-loan
  schedule 5,000, payments 50,000; per-policy premiums 50,000).
- An `import.completed` audit event is written with the merged/replaced counts. Activity
  imported in replace mode contains only the summary fields listed above (entity references
  and diff payloads are not restored).

### Not yet implemented

The original Excel-spreadsheet importer and CSV import (uploading CSV templates back into
the app) are still planned; see [`TODO.md`](TODO.md#2-import-export--backup). Use JSON import
for restoring backups and CSV exports for spreadsheet analysis today.

## In the UI

**Settings → Import & export** provides:

- **Download JSON backup** — saves the full export file.
- **CSV export** — choose a module and download its CSV.
- **Import** — choose a `.json` backup, pick **Merge** or **Replace** (replace requires typing
  `replace`), and import. On success the page reloads and shows a summary notice.
