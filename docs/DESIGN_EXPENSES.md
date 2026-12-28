# Expense Tracking & Money Flow Design (`#297`, `#298`)

Status: **Draft (awaiting design freeze before implementation)**

## 1. Goal

Replace Expensave and the standalone monthly Claude report with a native **Spending** module inside Wealth Tracker. Instead of manually re-entering EMIs, insurance premiums, and investments into a separate tool, the Money Flow dashboard reads them directly from the tables Wealth Tracker already maintains.

## 2. How this clubs with the existing Wealth Tracker service

| Bucket in Expensave Report | Source in Wealth Tracker | Manual entry needed? |
| --- | --- | --- |
| **Income** | `income_records` (summed for selected month & owner/view scope) | No, already tracked in Settings |
| **Loan Repayment** | `loan_payments` (payments + prepayments in selected month) | No, already tracked in Loans |
| **Invested** | `investment_transactions` (`kind='investment'`) + `business_transactions` (`kind='investment'`) | No, already tracked in Assets/Businesses |
| **Insurance** (optional Needs sub-row) | `premium_payments` in selected month | No, already tracked in Insurance |
| **Spent: Needs & Wants** | New `expenses` table (excluding any category mapped to `loan`, `investment`, or `excluded`) | Yes (quick-add or Expensave CSV import) |
| **Cash in Hand / Overspent** | Computed: `Income - (Needs + Wants + Loan Repayment + Invested)` | Server-computed |

### Zero double-counting rules

1. **Loan payments, investments, and insurance premiums** recorded natively in Wealth Tracker are always pulled from their authoritative ledgers.
2. When importing historical data from Expensave, any category mapped to `loan` (e.g., `EMI`, `Gold Loan`) or `investment` (e.g., `Silver`, `MF`) can be flagged `excluded` or `historical_only` so it does not double-count against native Wealth Tracker entries for months that overlap.
3. **Credit card swipes vs. card bill payments:**
   - Individual swipes recorded as `expenses` (with `payment_method='credit_card'` and `credit_card_id`) count toward **Spent (Needs / Wants)** in the month of purchase.
   - Paying the monthly credit card bill is a **balance transfer** (reduces bank cash ledger, settles the bill in Credit Cards) and is **never** counted as an expense in Money Flow.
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
| `label` | `String(200)` | Short description (e.g., `Grocery`, `Dinner`) |
| `amount_paise` | `BigInteger` | Always positive |
| `category_id` | `Integer` FK(`expense_categories.id`), nullable | `NULL` shown as `Uncategorized` |
| `owner` | `String(80)`, nullable | Matches household family member |
| `payment_method` | `String(20)` | `upi`, `bank`, `cash`, `credit_card`, `debit_card`, `other` |
| `asset_id` | `Integer` FK(`assets.id`), nullable | Optional link to bank/cash account |
| `credit_card_id` | `Integer` FK(`credit_cards.id`), nullable | Optional link when paid by card (`#299`) |
| `note` | `String(500)`, nullable | |
| `source` | `String(20)` | `web`, `import`, `agent` |
| `external_ref` | `String(120)`, nullable | Idempotent dedupe key for Expensave CSV import |
| `created_at` | `DateTime(timezone=True)` | |

Unique constraint (partial/nullable-safe): `(household_id, source, external_ref)` when `external_ref` is not null, so re-importing the same Expensave CSV never creates duplicates.

## 4. Navigation & UI layout (aligned with `docs/DESIGN_GUIDE.md`)

- **Sidebar:** Add a new group **`SPENDING`** between `WEALTH` and `RECORDS`:
  - `Expenses` (`/expenses`) - Money Flow dashboard + Recent expenses table
  - `Credit cards` (`/credit-cards`) - 16-card manager (`#299`)
- **Mobile bottom bar:** Keep `+ Add` quick-add sheet; add `Expense` as the top quick-add entry so daily logging takes under 5 seconds.
- **Expenses page (`/expenses`):**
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
  5. **Recent expenses table:** `Date` (`formatShortDate`), `Label`, `Category`, `Payment` (UPI / bank / card), `Amount` (`formatInr`, right-aligned), row actions (`Edit`, `Remove` via `ConfirmPanel`). Filters: search, category, bucket, owner, payment method.

## 5. API, MCP, Backup & Scope integration

- **REST (`/api/v1`):**
  - `GET /expenses/summary?month=YYYY-MM&scope=month|all&owner=&view_id=` (returns 5-card totals, money flow breakdown, category donut, top categories)
  - `GET /expenses`, `POST /expenses`, `PATCH /expenses/{id}`, `DELETE /expenses/{id}` (cursor-paginated using the `#43` pattern)
  - `GET /expense-categories`, `POST /expense-categories`, `PATCH /expense-categories/{id}` (bucket re-classification saved server-side)
  - `POST /expenses/import/expensave` (preview + commit with duplicate detection via `external_ref`)
- **Household scope & views:** Respects existing `owner` and `view_id` scope selector in the header.
- **Activity log:** Records `expense.created`, `expense.updated`, `expense.removed`, `expense.imported`, `expense_category.updated`.
- **Full backup / JSON export:** Includes `expense_categories` and `expenses` so restores remain lossless.
- **MCP tools:** Optional follow-up (`get_money_flow_summary`, `list_expenses`, `log_expense`).

## 6. Expensave migration plan

1. Inspect a sample CSV/JSON export from your self-hosted Expensave instance (columns: date, label, category, amount, notes).
2. Map each existing category to a bucket (`needs`, `wants`, `loan`, `investment`, `excluded`).
3. Provide a two-step **Preview → Import** UI inside `Settings → Import & export` (or Expenses header menu) showing new vs. duplicate rows before saving.

## 7. Phased implementation plan (after freeze)

1. **PR 1 (Schema + Backend):** Alembic migration (`expense_categories`, `expenses`), CRUD + Money Flow summary service integrating `income_records`, `loan_payments`, `investment_transactions`, `business_transactions`, and `premium_payments`.
2. **PR 2 (Expenses UI):** Sidebar link, `/expenses` Money Flow dashboard (5 cards, stacked bar, category mapping, donut, top-categories bar, recent expenses table), `+ Add expense` sheet.
3. **PR 3 (Expensave Import & Backup):** CSV/JSON importer with preview + deduplication, plus `full_backup` / JSON export inclusion.
4. **PR 4 (MCP & Polish):** Optional MCP tools, mobile quick-add polish, E2E + UI audit screenshots.

## 8. Open questions to confirm before freeze

1. Should **Insurance premiums** (`premium_payments`) roll into **Needs** automatically on Money Flow, or show as their own subtle line?
2. For historical overlapping months imported from Expensave, do you prefer auto-excluding `EMI` / `Gold Loan` / `Silver` rows from Expensave (relying on native Wealth Tracker ledgers) or keeping a per-month toggle?
3. Do you have a sample Expensave CSV header row you can share so the importer matches it exactly?
