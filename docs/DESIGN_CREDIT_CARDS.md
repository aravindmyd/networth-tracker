# Credit Card Manager Design (`#299`, `#300`)

Status: **Draft (awaiting design freeze before implementation)**

## 1. Goal

Replace the separate spreadsheet tracking **16 credit cards** with a first-class Credit Card Manager inside Wealth Tracker. It tracks card metadata, billing cycles, statement bills, utilization, annual fee-waiver progress, and plugs directly into Wealth Tracker's existing **Needs attention**, **bell notifications**, and **daily reminder email** pipeline.

## 2. How this clubs with the existing Wealth Tracker service

| Existing Wealth Tracker module | How Credit Cards integrate |
| --- | --- |
| **`upcoming.py` / `Needs attention` / Bell / Email** | Adds upcoming and overdue credit card bills (`kind='credit_card_bill'`) alongside EMIs, insurance premiums, and loan maturities. No separate alert system needed. |
| **Dashboard `Total liabilities`** | Optional household setting to include **unpaid billed statement amounts** in net-worth liabilities (default: **off** initially until confirmed, or **on** if preferred). |
| **Cash Transaction Ledger (`#34`)** | Marking a bill paid with a linked bank account optionally appends a `withdrawal` entry in `cash_transactions` so bank balance stays reconciled. |
| **Expense Tracking (`#297`)** | Swipes link to `credit_card_id` to auto-sum unbilled/annual spend for **fee-waiver progress**; paying the bill itself is **never** double-counted as an expense. |
| **Owners / Custom views** | Cards belong to a household family member (`owner`), so the header scope filter works automatically. |
| **Activity log & Backup** | Logs `credit_card.created`, `credit_card.updated`, `credit_card_bill.added`, `credit_card_bill.paid`; included in `full_backup` / JSON export. |

## 3. Data model (proposed Alembic migration)

All amounts are integer paise (`BigInteger`). All rows are scoped to `household_id`.

### `credit_cards`

| Column | Type | Notes |
| --- | --- | --- |
| `id` | `Integer` PK | |
| `household_id` | `Integer` FK(`households.id`), indexed | |
| `name` | `String(120)` | e.g., `HDFC Infinia`, `ICICI Amazon Pay` |
| `issuer` | `String(80)`, nullable | Bank/issuer name |
| `last4` | `String(4)`, nullable | Display identifier only (never store full PAN/CVV!) |
| `owner` | `String(80)`, nullable | Household family member |
| `credit_limit_paise` | `BigInteger`, default `0` | For utilization % |
| `statement_day` | `Integer`, nullable | 1..31 (clamped to month end for Feb/30-day months) |
| `due_day` | `Integer`, nullable | 1..31 (clamped to month end) |
| `due_offset_days` | `Integer`, nullable | Optional alternative (e.g., `statement_date + 20 days`) |
| `annual_fee_paise` | `BigInteger`, default `0` | |
| `fee_waiver_spend_paise` | `BigInteger`, nullable | Spend threshold to waive annual fee |
| `fee_renewal_month` | `Integer`, nullable | 1..12 |
| `reward_notes` | `String(300)`, nullable | Optional short hint (e.g., `5% Amazon`, `3.3% base`) |
| `status` | `String(20)`, default `'active'` | `active`, `closed` |
| `created_at` | `DateTime(timezone=True)` | |

Security note: **never** store full card numbers, CVV, PIN, expiry secrets, or banking passwords. Only `name`, `issuer`, and optional `last4`.

### `credit_card_bills`

| Column | Type | Notes |
| --- | --- | --- |
| `id` | `Integer` PK | |
| `household_id` | `Integer` FK(`households.id`), indexed | |
| `credit_card_id` | `Integer` FK(`credit_cards.id`), indexed | |
| `billing_month` | `String(7)` | `YYYY-MM`, unique per card |
| `statement_date` | `Date`, nullable | |
| `due_date` | `Date`, indexed | Used by `upcoming.py` reminders |
| `statement_amount_paise` | `BigInteger` | Total amount due (integer paise) |
| `minimum_due_paise` | `BigInteger`, default `0` | Optional |
| `paid_amount_paise` | `BigInteger`, default `0` | Supports full or partial payments |
| `paid_on` | `Date`, nullable | |
| `paid_from_asset_id` | `Integer` FK(`assets.id`), nullable | Optional link to bank account (`#34`) |
| `status` | `String(20)`, default `'unpaid'` | `unpaid`, `partial`, `paid` |
| `note` | `String(500)`, nullable | |
| `created_at` | `DateTime(timezone=True)` | |

Unique constraint: `(credit_card_id, billing_month)`.

## 4. Billing cycle & reminder math

- Month-end clamping: if `statement_day=31` in February, the effective statement date is Feb 28 (or 29 in leap years).
- If `due_offset_days` is set, `due_date = statement_date + due_offset_days`; otherwise use `due_day` in the following month (or same month when `due_day > statement_day`).
- **Utilization %:**
  - Per card: `unpaid_amount_paise / credit_limit_paise`
  - Household total: `sum(unpaid_amount_paise) / sum(credit_limit_paise)` (across active cards with `limit > 0`)
- **Reminder schedule:** Reuse `upcoming.py` directly:
  - Overdue unpaid bills: immediate red alert in `Needs attention` + bell popover.
  - Due in 7 days / 30 days: surfaced in `Needs attention` and daily 08:00 IST email digest.
  - Marking a bill `paid` immediately clears it from reminders.

## 5. UI layout (aligned with `docs/DESIGN_GUIDE.md`)

- **Sidebar:** Under `SPENDING` group -> `Credit cards` (`/credit-cards`).
- **Summary cards (4 top-aligned `StatCard`s):**
  1. `Unpaid bills` (red if `> 0`, blue if `₹0`; hint: `N bills pending`)
  2. `Due in 7 days` (red if overdue, amber/blue otherwise)
  3. `Total limit` (blue; hint: `16 active cards`)
  4. `Utilization` (blue `< 30%`, amber `30-50%`, red `> 50%`)
- **Tabs:** `Bills due` | `All cards (16)` | `Fee waivers` | `Closed`
- **Bills due view (optimized for quick monthly settlement):**
  - Sorted by soonest `due_date` (overdue first).
  - One-click **`Mark paid`** action opening a compact inline sheet (amount, date, optional bank account from `#34`).
- **All cards table:** `Card` (`name` + `••1234`), `Issuer`, `Limit`, `Statement / Due`, `Unpaid bill`, `Utilization`, `Actions`.
- **Fee waivers tab:** Shows annual fee, renewal month, billed spend YTD (sum of statement bills or linked expenses), progress bar toward waiver threshold.
- **CSV import:** One-time import from your existing 16-card spreadsheet (supports preview before saving).

## 6. Phased implementation plan (after freeze)

1. **PR 1 (Schema + Backend):** Alembic migration (`credit_cards`, `credit_card_bills`), billing-cycle date helpers, CRUD + mark-paid service (with optional `#34` cash ledger withdrawal), REST routes, OpenAPI/TS generation, unit + integration tests.
2. **PR 2 (Notifications integration):** Wire unpaid/overdue bills into `upcoming.py`, bell popover, and daily email digest (with unit tests).
3. **PR 3 (Credit Cards UI):** `/credit-cards` page, 4 stat cards, `Bills due` / `All cards` / `Fee waivers` tabs, Add/Edit card sheet, Add/Mark-paid bill sheet, mobile card layout.
4. **PR 4 (Spreadsheet Import & Liabilities toggle):** CSV import preview/commit + optional setting to include unpaid billed balance in Dashboard `Total liabilities`.

## 7. Open questions to confirm before freeze

1. Should unpaid billed amounts be **included** in Dashboard `Total liabilities` by default, or opt-in via Settings toggle?
2. When you mark a bill paid, should it optionally create a matching withdrawal in your linked bank's Cash Ledger (`#34`)?
3. Do you track **reward points / cashback** or **no-cost EMI** splits on your 16-card sheet, or just statement amount, due date, limit, and fee waiver?
4. Can you share the column headers from your 16-card spreadsheet so the CSV importer matches it directly?
