# Expense Tracking & Money Flow Design (`#297`, `#298`)

Status: **Revised draft (ready for design freeze)**

## 1. Goal

Provide a native **Expenses & Money Flow** module inside Wealth Tracker so households can track day-to-day spending and generate monthly/all-time reports in the same app that already manages income, loans, insurance, and investments.

## 2. How this integrates with existing Wealth Tracker modules

| Bucket | Source in Wealth Tracker | Editable from `/expenses`? |
| --- | --- | --- |
| **Income** | `income_records` (summed for selected month & owner/view scope) | Yes (add/edit/remove writes straight to `income_records`) |
| **Loan repayment** | `loan_payments` (payments + prepayments in selected month) | Managed on the Loans tab, not as manual expenses |
| **Invested** | `investment_transactions` (`kind='investment'`) + `business_transactions` (`kind='investment'`) | Yes (quick-add/edit/remove writes to ledger, plus optional manual entry for untracked investments) |
| **Insurance** | `premium_payments` in selected month (rolls into Needs or its own subtle row) | Yes (quick-add/edit/remove writes to `premium_payments`) |
| **Spent: Needs & Wants** | New `expenses` table (excluding any category mapped to `loan`, `investment`, or `excluded`) | Yes (full CRUD + generic CSV import) |
| **Cash in hand / Overspent** | Computed: `Income - (Needs + Wants + Loan repayment + Invested)` | Server-computed |

### Zero double-counting rules

1. **Loan payments, investments, and insurance premiums** recorded natively in Wealth Tracker always come from their authoritative ledgers.
2. When importing historical expenses from another tracker/CSV, any category mapped to `loan` or `investment` can be flagged `excluded` so overlapping months never double-count against native Wealth Tracker entries.
3. **Optional credit card tagging (no forced reconciliation):**
   - When logging an expense, users can select `payment_method='credit_card'` and optionally choose a card from Credit Cards (`#299`). This is completely optional and never required.
   - Paying a monthly credit card bill is a **balance transfer**, never counted as an expense in Money Flow.
4. **Transfers between own bank/cash accounts** are excluded from Spent.

## 3. Data model (proposed Alembic migration)

All amounts are integer paise (`BigInteger`). All rows are scoped to `household_id`.

### `expense_categories`

| Column | Type | Notes |
| --- | --- | --- |
| `id` | `Integer` PK | |
| `household_id` | `Integer` FK(`households.id`), indexed | |
| `name` | `String(80)` | Unique per household (case-insensitive) |
| `bucket` | `String(20)` | `needs`, `wants`, `loan`, `investment`, `excluded` |
| `color` | `String(16)`, nullable | Optional chart hex color |
| `monthly_budget_paise` | `BigInteger`, nullable | Optional monthly budget target |
| `sort_order` | `Integer`, default `0` | |
| `created_at` | `DateTime(timezone=True)` | |

### `expenses`

| Column | Type | Notes |
| --- | --- | --- |
| `id` | `Integer` PK | |
| `household_id` | `Integer` FK(`households.id`), indexed | |
| `on` | `Date`, indexed | Purchase date |
| `label` | `String(200)` | Short description (e.g., `Groceries`, `Dinner`) |
| `amount_paise` | `BigInteger` | Always positive |
| `category_id` | `Integer` FK(`expense_categories.id`), nullable | `NULL` shown as `Uncategorized`. Uncategorized expenses count as `wants` in both the Money Flow summary and the `bucket=wants` filter (and are not excluded from spent). |
| `owner` | `String(80)`, nullable | Matches household family member |
| `payment_method` | `String(20)` | `upi`, `bank`, `cash`, `credit_card`, `debit_card`, `other` |
| `asset_id` | `Integer` FK(`assets.id`), nullable | Optional link to bank/cash account |
| `credit_card_id` | `Integer` FK(`credit_cards.id`), nullable | Optional link when paid by card (`#299`) |
| `note` | `String(500)`, nullable | |
| `source` | `String(20)` | `web`, `import`, `agent` |
| `external_ref` | `String(120)`, nullable | Idempotent dedupe key for CSV imports |
| `created_at` | `DateTime(timezone=True)` | |

Unique constraint (nullable-safe): `(household_id, source, external_ref)` when `external_ref` is not null, so re-importing the same CSV never creates duplicates.

## 4. Navigation & UI layout (aligned with `docs/DESIGN_GUIDE.md`)

- **Sidebar:** New group **`SPENDING`** between `WEALTH` and `RECORDS`:
  - `Expenses` (`/expenses`) - Expenses and Reports tabs
  - `Credit cards` (`/credit-cards`) - Credit Card Manager (`#299`)
- **Mobile bottom bar:** Add `Expense` as the top entry in the `+ Add` quick-add sheet for fast daily logging.
- **Expenses page (`/expenses`):**
  - The default Expenses tab retains the recent expense list and entry flow; Reports contains Money Flow, charts, and ledger actions. Period and household/owner scope remain shared when switching tabs. The list is the entry point for the planned calendar.
  1. **Header:** Title `Expenses`, subtitle `<Scope> · <Month> · N expenses on record`, controls `< Month YYYY >` stepper + `This month` / `All time` toggle, primary button `+ Add expense`.
  2. **5 Summary Cards (top-aligned `StatCard`):**
     - `Income` (blue)
     - `Spent` (amber/neutral, `%` of income, hint: `Needs + wants · excl. loans & investments`)
     - `Loan repayment` (red, `%` of income)
     - `Invested` (green, `%` of income)
     - `Cash in hand` (green if `>= 0`, red `Overspent` if `< 0`, `%` of income)
  3. **Money flow bar card:** Stacked proportional horizontal bar (`Needs` · `Wants` · `Loan repayment` · `Invested` · `Overspent`/`Surplus`) + collapsible **`Category mapping`** accordion to re-classify any category server-side with one click.
  4. **Charts row (2-column desktop, stacked mobile):**
     - `Spending by category` donut chart with percentage + amount legend
     - `Top expense categories` horizontal bar chart (top 8 categories, compact `₹Xk` / `₹X.XL` axis)
  5. **Recent expenses table:** `Date` (`formatShortDate`), `Label`, `Category`, `Payment` (UPI / bank / optional card), `Amount` (`formatInr`, right-aligned), row actions (`Edit`, `Remove` via `ConfirmPanel`). Filters: search, category, bucket, owner, payment method.

## 5. API, Backup & Scope integration

- **REST (`/api/v1`):**
  - `GET /expenses/summary?month=YYYY-MM&scope=month|all&owner=&view_id=`
  - `GET /expenses`, `POST /expenses`, `PATCH /expenses/{id}`, `DELETE /expenses/{id}` (cursor-paginated using the `#43` pattern)
  - `GET /expense-categories`, `POST /expense-categories`, `PATCH /expense-categories/{id}`
  - `POST /expenses/import/csv` (generic column-mapped CSV preview + commit with deduplication)
- **Household scope & views:** Respects the header `owner` / `view_id` scope selector.
- **Activity log:** Records `expense.created`, `expense.updated`, `expense.removed`, `expense.imported`, `expense_category.updated`.
- **Full backup / JSON export:** Includes `expense_categories` and `expenses`.

### Calendar data API

`GET /api/v1/expenses/calendar/totals` takes inclusive `date_from` and `date_to`
(at most 62 days) and returns sparse `days: [{on, total_paise}]`. Totals are
computed across all matching records, independently of list pagination.
`GET /api/v1/expenses/calendar/entries?on=YYYY-MM-DD` returns
`{items, next_cursor}`; pass the cursor back with the same date and filters.
Entries are ordered by kind descending, then ID descending, and identify their
source with `kind` (`expense` or `loan_payment`). Loan entries have `loan_id`;
their category, payment method and card are null. Both endpoints accept the
expense filters `category_id`, `bucket`, `owner`, `view_id`, `payment_method`,
`credit_card_id`, and `q`. Owner and view are mutually exclusive. Search matches
expense label/note or loan name/payment note. Loans match `bucket=loan` or no
bucket; category, payment-method or card filters exclude loan rows because those
fields are not mapped to expenses. Failed queries fail the request, rather than
returning partial totals.

Calendar loan rows use existing recorded `loan_payments` (including
prepayments), dated no later than the household's today; schedules and opening
paid instalment counts are never synthesized. The data model has no paid flag,
so existing past payment records are treated as recorded payments, consistent
with Money Flow; their paid status cannot be independently verified. Existing
or CSV-imported loan-bucket expenses remain available in the expense and backup
APIs but are excluded from calendar entries and totals to avoid double counting.
New manual expense writes cannot select a loan bucket; use the Loans tab.
Existing records can be corrected or reclassified without deleting them, and
CSV/backup import remains supported. A category containing expenses cannot be
changed to the loan bucket.

## 6. Phased implementation plan (after freeze)

1. **PR 1 (Schema + Backend):** Alembic migration (`expense_categories`, `expenses`), CRUD + Money Flow summary service integrating `income_records`, `loan_payments`, `investment_transactions`, `business_transactions`, and `premium_payments`.
2. **PR 2 (Expenses UI):** Sidebar link, `/expenses` Money Flow dashboard (5 cards, stacked bar, category mapping, donut, top-categories bar, recent expenses table), `+ Add expense` sheet with optional card picker.
3. **PR 3 (CSV Import & Backup):** Generic CSV importer with preview + deduplication, plus `full_backup` / JSON export inclusion.
4. **PR 4 (MCP & Polish):** Optional MCP tools, mobile quick-add polish, E2E + UI audit screenshots.
