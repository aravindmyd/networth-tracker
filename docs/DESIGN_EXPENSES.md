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
   - When logging an expense, users can select `payment_method='credit_card'` and optionally choose a card from Credit Cards (`#299`). This is completely optional and never required. New expenses only offer active cards; editing a historical expense linked to a closed card keeps that one closed option marked `(closed)` so saving does not clear the existing link.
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

### Default categories (`#349`)

Every household starts with a useful set of editable categories:

| Default category | Bucket | Counts in Spent? |
| --- | --- | --- |
| Housing, Groceries, Utilities, Transport, Health | `needs` | Yes |
| Outside Food, Shopping, Entertainment | `wants` | Yes |
| Investments | `investment` | No (excluded from Spent) |

No default `loan` category is created because manual Loan-bucket expenses are disallowed; loan spending comes only from recorded payments on the Loans tab.

New households receive defaults automatically during registration, and existing households are backfilled by the default-category Alembic migration. `GET /expense-categories` stays read-only; deleting a default does not cause it to be re-seeded on later reads. Seeding is idempotent, matches existing names case-insensitively, never overwrites custom names or bucket choices, and leaves existing custom categories untouched. Defaults are ordinary categories: buckets can be reclassified in Settings, and categories can be renamed, budgeted, or deleted through the category API.

### Category management and monthly budgets (`#359`)

- **Rename and bucket changes:** `PATCH /expense-categories/{id}` accepts a trimmed name of 1-80 characters. Names are unique per household case-insensitively; renaming to another category's name (any case) returns 409 Conflict, while a case-only rename of the same row is allowed. Empty or whitespace-only names return 400, and names over 80 characters return 422. A category that still has expenses cannot be moved to the `loan` bucket; unused categories can be reclassified freely.
- **Monthly budgets:** `monthly_budget_paise` is an optional integer paise amount (`>= 0`, bounded by signed 64-bit integer max). Create accepts an optional budget; PATCH leaves an omitted field unchanged, sets a supplied amount, and clears it when explicitly `null`. Negative or out-of-range values are rejected (422 at the API, `DomainError` in services/import). Blank input in Settings clears the budget. Budget progress only applies to `needs` and `wants` categories because other buckets are excluded from Spent; API/import still safely store budgets on excluded buckets, Settings marks them as ignored and offers an explicit clear without automatically erasing them on bucket changes, and Reports omits them with an explanatory note.
- **Delete:** `DELETE /expense-categories/{id}` deletes an unused household category and returns `{"status": "removed"}` with audit event `expense_category.deleted`. If any expense in the household references the category, the request returns 409 Conflict with a message including the reference count (for example `used by 2 expenses`); the category and expenses remain intact. Cross-household or missing IDs return 404.
- **Ordering:** `POST /expense-categories` appends new categories after existing ones when `sort_order` is omitted (`max(sort_order) + 10`), while an explicit `sort_order` (including `0`) and imported backup values are preserved. All category lists order by `sort_order, lower(name), id`, so defaults stay first in Settings, the picker, and Reports budgets, and new categories appear at the end.
- **Settings UI:** `Settings > Expense categories` supports inline rename with empty/duplicate validation and focus management (opening focuses the input; cancel or success restores the row trigger), optional monthly budget on creation for Needs/Wants (disabled with a hint for excluded buckets), inline budget edit/clear in rupees with invalid-amount errors, and delete with an inline `ConfirmPanel` confirmation. Categories in excluded buckets with legacy stored budgets show an ignored-budget explanation and an explicit clear action. Actions wrap cleanly at 390px without horizontal overflow.

## 4. Navigation & UI layout (aligned with `docs/DESIGN_GUIDE.md`)

- **Sidebar:** New group **`SPENDING`** between `WEALTH` and `RECORDS`:
  - `Expenses` (`/expenses`) - Expenses and Reports tabs
  - `Credit cards` (`/credit-cards`) - Credit Card Manager (`#299`)
- **Mobile bottom bar:** Add `Expense` as the top entry in the `+ Add` quick-add sheet for fast daily logging.
- **Expenses page (`/expenses`):**
  - Two tabs: **Expenses** (default, mobile-first daily logging) and **Reports** (summaries and analysis). The household/owner/view scope remains shared when switching tabs.
  - **Expenses tab:**
    1. **Calendar toolbar:** `Month` / `Week` view toggle, previous/next period, `Today`, primary `+ Add expense` button, and shared filters (search, category, bucket, payment method).
    2. **Spending calendar:** accessible month grid (Monday to Sunday, including adjacent-month days) or seven-day week row. Each day shows its complete recorded spending total; compact cell labels omit the rupee glyph and never use an ellipsis at 390px, while the full `₹` amount stays in the day button `aria-label` and tooltip/title. Loading, empty, and explicit error/retry states are handled without showing incomplete totals as complete. Mobile month arrows are at least 40x40px touch targets.
    3. **Selected-day panel:** long date heading, full day total, `Add expense` prefilled for that date, and cursor-paginated day entries. Expenses show category, payment method/card, owner, note, amount, `Edit` and `Remove` actions. Removing an expense opens a modal dialog above the mobile day tray and bottom nav at both 1440x1000 and 390x844; the heading is focused, `Remove expense` and `Cancel` are visible and hit-testable, and Escape or Cancel restores focus to the row trash button. Recorded paid loan payments appear on their payment date tagged **Loan payment** and link to the loan.
    4. **Add/Edit expense sheet:** date, label, amount, searchable category picker with inline `+ Add "<name>"` (new categories default to Wants), owner, payment method, optional credit card and note. When adding a new expense, entering a label automatically selects a matching category (exact case-insensitive category name match first, then most frequent/recent exact match from household expense history, then unambiguous whole-word/phrase match) with an `"Auto-selected from label"` hint; manually changing or clearing the category disables auto-selection for that form session, and editing an existing expense never overwrites its saved category. During validation, date, label, and amount are checked individually with `FormErrorSummary`, inline field errors, `aria-invalid`/`aria-describedby`, and focus moved to the first invalid control; server errors stay in the summary alert and entered values/category stay preserved. Manual expense entries cannot use the Loan bucket; loan spending comes only from recording payments on the Loans tab. The category picker chevron is a 40x40px touch target on mobile with input padding reserved so text never sits under it.
  - **Reports tab:**
    1. **Period controls:** `< Month YYYY >` stepper and a dynamic period pill that reads `This month` only for the current month (otherwise `Selected month`) plus `All time`; ledger actions remain available while loading or when summary fails. `Add expense` defaults to today when the viewed month is the current month, to a date clamped inside the viewed month otherwise, and to today in `All time`. In `All time`, the Income card action reads `Edit income` and opens the income sheet for the selected month.
    2. **5 Summary Cards (top-aligned `StatCard`):** at <=440px they form a compact 2-column grid with the fifth card spanning the full row, keeping cards aligned without horizontal overflow.
       - `Income` (blue)
       - `Spent` (amber/neutral, `%` of income, hint: `Needs + wants · excl. loans & investments`)
       - `Loan repayment` (red, `%` of income)
       - `Invested` (green, `%` of income)
       - `Cash in hand` (green if `>= 0`, red `Overspent` if `< 0`, `%` of income)
    3. **Money flow bar card:** Stacked proportional horizontal bar (`Needs` · `Wants` · `Loan repayment` · `Invested` · `Overspent`/`Surplus`), source/exclusion explanation, `Manage categories` link to Settings, and quick ledger actions for income, loan payments, investments, and insurance premiums.
    4. **Category budgets panel:** Uses category `monthly_budget_paise` and selected-month `summary.by_category` spending. Lists every budgeted `needs`/`wants` category, including zero-spend budgets, with spent of budget, percent used, a clamped accessible progress bar, and remaining or over-budget state. Rows are ordered for decisions: over-budget first, then Needs before Wants, then highest percent used, with category name as the tie-breaker. Budgets on excluded buckets (`loan`, `investment`, `excluded`) are not shown as permanent zero progress; if any exist, a note explains that those buckets are not counted in Spent. Spending in unbudgeted or uncategorized categories is summarized without a misleading progress bar. Owner/view scope limits spending totals to the selected scope; budgets remain household targets. When `All time` is selected, the panel explains that budgets are monthly instead of showing progress. Loading, error/retry, and no-budget empty states are handled, and the panel links to `/settings#expense-categories`.
    5. **Charts row (2-column desktop, stacked mobile):**
       - `Spending by category` donut chart with percentage + amount legend; selecting a category returns to the Expenses calendar filtered to it.
       - `Top expense categories` horizontal bar chart (top 8 categories, compact `₹Xk` / `₹X.XL` axis).

## 5. API, Backup & Scope integration

- **REST (`/api/v1`):**
  - `GET /expenses/summary?month=YYYY-MM&owner=&view_id=`
  - `GET /expenses/calendar/totals?date_from=&date_to=&...`
  - `GET /expenses/calendar/entries?on=&limit=&cursor=&...`
  - `GET /expenses`, `POST /expenses`, `PATCH /expenses/{id}`, `DELETE /expenses/{id}` (cursor-paginated using the `#43` pattern)
  - `GET /expense-categories`, `POST /expense-categories`, `PATCH /expense-categories/{id}`, `DELETE /expense-categories/{id}`
  - `POST /expenses/import/csv` (generic column-mapped CSV preview + commit with deduplication)
- **Household scope & views:** Respects the header `owner` / `view_id` scope selector.
- **Activity log:** Records `expense.created`, `expense.updated`, `expense.removed`, `expense.imported`, `expense_category.created`, `expense_category.updated`, `expense_category.deleted`.
- **Full backup / JSON export:** Includes `expense_categories` and `expenses` (with portable asset/credit-card indexes and descriptive card references). CSV export/import covers `expenses` with category/asset/card names and dedupe; JSON import restores categories and expenses in merge or replace mode.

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
