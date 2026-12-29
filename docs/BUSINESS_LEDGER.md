# Business capital-account ledger

This document describes the business/shop model in Wealth Tracker: how investments, profit and
capital withdrawals are recorded, how business value and returns are calculated, how the API
behaves and how the UI presents the statement. It is the reference for anyone changing business
features; `docs/LLD.md` §6.6 summarises the same feature.

## 1. Decisions locked with the owner

| # | Question | Decision |
|---|---|---|
| 1 | Business value in net worth | **1A**: total capital balance = out-of-pocket investments + reinvested profit − capital withdrawals. There is **no manual valuation** for a business. Profit taken out never sits in capital. |
| 2 | Recording a profit | **2A**: one profit entry with `amount_paise` = total profit and `reinvested_paise` = amount left in the business; the rest (`amount − reinvested`) is profit taken out. |
| 3 | Profit split across members | **3A**: one entry per member's share. The business total is the sum of all entries. |
| 4 | Capital withdrawal | **4A**: separate `capital_withdrawal` entry; reduces that member's capital and cannot take any member's balance below zero. |
| 5 | Statement views | **5A**: business statement with running balance and member / entry-type / month filters; per-member capital account plus business total; monthly profit history. |
| 6 | Returns | **6A**: XIRR per business and per member (money-weighted, dated cash flows, terminal capital counted today), total profit, monthly profit, monthly return = month's profit ÷ opening capital, simple return = total profit ÷ out-of-pocket invested. |
| 7 | Existing business data | **7A**: no real business data existed yet. Migration resets existing business ledger rows and business asset capital/value to 0. |

Not selected: combined all-business rollup statement (5D) and profit attribution by investment
tranche (5E). They are not built.

## 2. Data model

A business/shop is still an `assets` row with `category = 'business'`. Its value and invested
amount are **derived** from `business_transactions`; the columns are kept in sync for net worth
and list queries.

### 2.1 `business_transactions`

| Column | Type | Notes |
|---|---|---|
| `id` | int PK | |
| `asset_id` | FK `assets.id`, indexed | must point at a `business` asset |
| `kind` | varchar(20) | `investment`, `profit`, `capital_withdrawal` |
| `owner` | varchar(80), nullable | canonical family-member name from `owners`, or `NULL` = "Unassigned" |
| `on` | date | entry date; cannot be in the future |
| `amount_paise` | bigint | positive; total profit for `profit`, amount otherwise |
| `reinvested_paise` | bigint, default 0 | `profit` entries only; `0 ≤ reinvested ≤ amount`; must be 0 for other kinds |
| `note` | varchar(500), nullable | optional free text |
| `created_at` | timestamptz | |

Revision `83e80a78197a` (`migrations/versions/83e80a78197a_business_ledger_reinvested_profit_and_.py`)
adds `reinvested_paise` (server default 0) and, per decision 7A, deletes all prior
`business_transactions` rows and resets `assets.invested_paise = 0`,
`assets.current_value_paise = 0`, `assets.valuation_on = NULL` for every `business` asset. Asset
metadata (name, owner, notes, status) is untouched. Other asset categories are untouched.

### 2.2 Effect of each entry kind

| `kind` | User meaning | `invested_paise` | `profit_paise` | `reinvested_paise` | `profit_taken_paise` | `withdrawn_paise` | Capital balance | XIRR cash flow at `on` |
|---|---|---|---|---|---|---|---|---|
| `investment` | New out-of-pocket capital in | +amount | - | - | - | - | +amount | −amount (outflow) |
| `profit` | Profit earned for a member | - | +amount | +reinvested | + (amount − reinvested) | - | +reinvested | +(amount − reinvested) (inflow) if > 0 |
| `capital_withdrawal` | Member pulls capital out | - | - | - | - | +amount | −amount | +amount (inflow) |

### 2.3 Derived business asset columns

After every ledger change (create, edit, remove, opening investment), `_sync_business_asset` in
`src/wealthtracker/services/assets.py` recomputes:

- `assets.invested_paise` = sum of all `investment` amounts (out-of-pocket capital).
- `assets.current_value_paise` = total capital balance = `Σ investment + Σ reinvested profit − Σ capital_withdrawal`.
- `assets.valuation_on` = `NULL`.

A business created with an opening investment records the first `investment` entry
(`note="Opening investment"`, date = `acquired_on` or today). It is attributed to the single
owner when the business has exactly one owner allocation; otherwise it is unassigned and can be
edited later. If `invested_paise` is 0 no opening entry is created. `acquired_on` for a new
business cannot be in the future.

**CSV export/import:** CSV export module `business_transactions` writes
`id, asset_id, asset_name, kind, owner, on, amount_paise, reinvested_paise, note`; the import
template columns are `asset_name, kind, owner, on, amount_paise, reinvested_paise, note`
(required: `asset_name`, `kind`, `amount_paise`). `asset_name` must uniquely match an active
`business` asset in the household; `owner` must already exist or be blank; `on` defaults to
today and cannot be in the future; `amount_paise` is positive; `reinvested_paise` defaults 0,
is only allowed for `profit`, and cannot exceed `amount_paise`. Rows are appended in file order
through the business ledger service, so per-member non-negative capital balances and
reinvested-profit validation apply and the business asset's derived invested/capital value is
re-synced after each row. Import is atomic with rolled-back dry-run preview, row/column errors,
and one `import.completed` audit event; there is no duplicate guard (re-importing appends
duplicates).

## 3. Calculations

Core pure logic lives in:

- `src/wealthtracker/domain/business.py`: `BusinessEntry`, `member_balances`, `summarize_business`.
- `src/wealthtracker/domain/returns.py`: `xirr` (annualised money-weighted return, ACT/365).

All money is integer paise. Percentages are `Decimal`, formatted half-up to one decimal with
`format_percent` and returned as strings (e.g. `"5.7%"`), or `null` when undefined.

### 3.1 Totals

For the business overall and for each owner group:

- `total_invested_paise`: sum of `investment` amounts.
- `total_profit_paise`: sum of `profit` amounts (total profit earned, whether or not reinvested).
- `total_reinvested_paise`: sum of `reinvested_paise` on profit entries.
- `total_profit_taken_paise`: `total_profit_paise − total_reinvested_paise`.
- `total_withdrawn_paise`: sum of `capital_withdrawal` amounts.
- `capital_balance_paise`: `total_invested_paise + total_reinvested_paise − total_withdrawn_paise`.
- `simple_return_pct`: `total_profit_paise ÷ total_invested_paise × 100`; `null` if invested ≤ 0.
- `xirr_pct`: see below.

Owner grouping is case-insensitive; display names come from the stored canonical owner name.
`by_owner` contains only owners with at least one entry (plus `owner: null` for unassigned) and
is sorted alphabetically with unassigned last.

### 3.2 XIRR

`xirr(cash_flows)` takes `(date, signed amount)` pairs:

1. Drop zero amounts. Return `None` if empty or if there is no sign change (no outflows or no
   inflows).
2. If all flows fall on one date: return `0.0` if they sum to zero, otherwise `None`.
3. Solve `NPV(r) = Σ amount / (1 + r)^(days/365) = 0`, where `days` is measured from the
   earliest flow date. Use ACT/365.
4. Bracket with `low = -0.999999`, `high = 1.0`, doubling `high` up to 80 times until the sign
   changes; return `None` if no bracket is found. Bisection runs up to 200 iterations; rates
   within `1e-9` of zero are normalised to `0.0` (avoids `-0.0%`).
5. Return the annualised decimal rate, or `None`; `business.py` multiplies by 100 and formats.

**Cash-flow construction** for a scope (whole business or one owner), with `as_of = today`:

- `investment`: `(on, −amount)`.
- `profit`: `(on, +(amount − reinvested))` if taken-out amount > 0; reinvested profit is not a
  cash flow to the member, it stays inside capital.
- `capital_withdrawal`: `(on, +amount)`.
- Terminal value: after processing all entries, if the scope's capital balance is > 0, add
  `(as_of, +capital_balance)`. Capital still in the business is treated as returned today.

Consequences: profit taken out early counts as an inflow when received; reinvested profit
raises terminal capital; an owner whose capital has been fully withdrawn has only actual cash
flows; a single investment still in the business shows an XIRR of approximately 0% (terminal
value equals investment); a business with no investments but profit taken out has no negative
flow, so XIRR is `null`.

XIRR is displayed as `—` when `null`.

### 3.3 Monthly profit history

`monthly` has one row per month (`YYYY-MM`) that contains at least one entry, in chronological
order (the UI shows newest first). For each month:

| Field | Meaning |
|---|---|
| `month` | `YYYY-MM` |
| `opening_capital_paise` | capital balance at the end of the previous included month |
| `invested_paise` | investment amounts in the month |
| `profit_paise` | total profit earned in the month (reinvested + taken out) |
| `reinvested_paise` | profit left in during the month |
| `profit_taken_paise` | `profit_paise − reinvested_paise` |
| `withdrawn_paise` | capital withdrawn in the month |
| `closing_capital_paise` | `opening + invested + reinvested − withdrawn` |
| `return_pct` | `profit_paise ÷ opening_capital_paise × 100`; `null` when opening capital ≤ 0 |

Monthly history is whole-business only (not split per member in this version). Return depends
on the profit earned in the month, as requested; there is no business valuation input.

### 3.4 Validation rules (all return HTTP 400 `{"detail": "..."}`)

- Only `business` assets support business transactions and the business summary.
- Transactions can only be added, edited or removed while the asset is `active`.
- `amount_paise > 0`.
- `on` cannot be in the future; if omitted on create it defaults to today, on edit it keeps the
  existing date.
- `kind` must be `investment`, `profit` or `capital_withdrawal`.
- `reinvested_paise` must be between 0 and `amount_paise` for `profit` entries and must be 0 for
  other kinds (UI sends 0).
- `owner` is validated against the household's owners (case-insensitive, canonicalised; blank
  becomes unassigned); unknown owner → `"owner not found"`.
- Every owner's capital balance must remain ≥ 0 after the add/edit/remove. Error:
  `"<Owner>'s capital balance cannot go below zero"` (or `"Unassigned's ..."`). Removing an
  opening investment can therefore fail if that member has since withdrawn or used it.
- Valuation is rejected for businesses: `POST /assets/{id}/valuations` → 400; PATCHing a
  business's `invested_paise`, `current_value_paise` or `valuation_on` → 400.
- Disposal is rejected for businesses: `POST /assets/{id}/disposals` → 400. Closing a business
  means withdrawing capital in the ledger and archiving the asset (or leaving remaining capital
  in it).
- Changing an asset's category to or from `business` via PATCH → 400.

## 4. Net worth integration

`src/wealthtracker/services/networth.py`:

- Household view sums `assets.current_value_paise` for active assets. For a business this is the
  total capital balance; `assets_paise - invested` therefore reflects reinvested profit net of
  withdrawals, not capital gains.
- Owner view (`?owner=<name>`) previously applied `owner_allocations`. For `business` assets it
  now walks that business's ledger and counts only entries assigned to the owner:
  - value = owner's capital balance (`investments + reinvested profit − withdrawals`);
  - invested = owner's out-of-pocket investments;
  - the category line is shown only if the owner's capital balance is > 0.
  Owners must be attributed on each ledger entry for the owner view to include it. Existing
  `owner_allocations` on a business do not split ledger capital in the owner view (except for
  the single-owner attribution of the opening investment at creation). Editing a business's
  `owner_allocations` through the asset ownership editor/PATCH validates and stores the split
  metadata (audit `asset.owners_updated`) but never redistributes existing ledger capital; use
  ledger transactions for capital/profit attribution.
- Loans and income are unchanged; household net worth, owner tabs and EMI ratio reuse the same
  service.

## 5. REST API

All routes are under `/api/v1`; unsafe methods require session cookie + `X-CSRF-Token`.

| Method | Path | Body / purpose |
|---|---|---|
| `GET` | `/assets/{asset_id}/business` | Full statement summary + transactions (date, id ascending) |
| `POST` | `/assets/{asset_id}/business-transactions` | `{kind, amount_paise, reinvested_paise?, owner?, on?, note?}` → created txn |
| `PATCH` | `/assets/{asset_id}/business-transactions/{txn_id}` | Same body shape as POST; full replacement of ledger entry fields; date defaults to existing when omitted |
| `DELETE` | `/assets/{asset_id}/business-transactions/{txn_id}` | Remove entry, re-sync business totals |
| `POST` | `/assets/{asset_id}/valuations` | **Rejected 400** for business assets |
| `POST` | `/assets/{asset_id}/disposals` | **Rejected 400** for business assets |

`POST /assets` for a business: send `category: "business"`, `name`, `invested_paise` (opening
capital), optional `acquired_on` (opening investment date), `owner_allocations`. Any
`current_value_paise` sent is ignored and overwritten by the ledger sync. Audit events written:
`business.investment`, `business.profit`, `business.capital_withdrawal`,
`business.transaction_updated`, `business.transaction_removed`.

### 5.1 Example response (`GET /assets/{id}/business`)

Matches the worked example in §7 (paise integers; strings shown as returned):

```json
{
  "transactions": [
    {"id": 1, "kind": "investment", "owner": "Asha", "on": "2026-01-10", "amount_paise": 100000000, "reinvested_paise": 0, "note": "Opening investment"},
    {"id": 2, "kind": "investment", "owner": "Priya", "on": "2026-02-10", "amount_paise": 250000000, "reinvested_paise": 0, "note": "Second capital"},
    {"id": 3, "kind": "profit", "owner": "Asha", "on": "2026-06-30", "amount_paise": 20000000, "reinvested_paise": 12000000, "note": "Q1 profit"},
    {"id": 4, "kind": "capital_withdrawal", "owner": "Asha", "on": "2026-10-15", "amount_paise": 30000000, "reinvested_paise": 0, "note": "Pulled out capital"}
  ],
  "total_invested_paise": 350000000,
  "total_profit_paise": 20000000,
  "total_reinvested_paise": 12000000,
  "total_profit_taken_paise": 8000000,
  "total_withdrawn_paise": 30000000,
  "capital_balance_paise": 332000000,
  "xirr_pct": "6.6%",
  "simple_return_pct": "5.7%",
  "by_owner": [
    {
      "owner": "Asha",
      "invested_paise": 100000000,
      "profit_paise": 20000000,
      "reinvested_paise": 12000000,
      "profit_taken_paise": 8000000,
      "withdrawn_paise": 30000000,
      "capital_balance_paise": 82000000,
      "xirr_pct": "23.2%",
      "simple_return_pct": "20.0%"
    },
    {
      "owner": "Priya",
      "invested_paise": 250000000,
      "profit_paise": 0,
      "reinvested_paise": 0,
      "profit_taken_paise": 0,
      "withdrawn_paise": 0,
      "capital_balance_paise": 250000000,
      "xirr_pct": "0.0%",
      "simple_return_pct": "0.0%"
    }
  ],
  "monthly": [
    {"month": "2026-01", "opening_capital_paise": 0, "invested_paise": 100000000, "profit_paise": 0, "reinvested_paise": 0, "profit_taken_paise": 0, "withdrawn_paise": 0, "closing_capital_paise": 100000000, "return_pct": null},
    {"month": "2026-02", "opening_capital_paise": 100000000, "invested_paise": 250000000, "profit_paise": 0, "reinvested_paise": 0, "profit_taken_paise": 0, "withdrawn_paise": 0, "closing_capital_paise": 350000000, "return_pct": "0.0%"},
    {"month": "2026-06", "opening_capital_paise": 350000000, "invested_paise": 0, "profit_paise": 20000000, "reinvested_paise": 12000000, "profit_taken_paise": 8000000, "withdrawn_paise": 0, "closing_capital_paise": 362000000, "return_pct": "5.7%"},
    {"month": "2026-10", "opening_capital_paise": 362000000, "invested_paise": 0, "profit_paise": 0, "reinvested_paise": 0, "profit_taken_paise": 0, "withdrawn_paise": 30000000, "closing_capital_paise": 332000000, "return_pct": "0.0%"}
  ]
}
```

XIRR values depend on `as_of = today`; the values above were observed with the server date
2026-12-25.

## 6. UI (`apps/web/src/pages/AssetDetail.tsx`: `BusinessPanel`)

The business detail page is the **shared business page**: it always shows every member's entries
and the whole business's totals, even when opened from a member-filtered Assets list or the
Dashboard (see `docs/OWNER_FILTER.md`). The global Household/member bar remains visible above it,
but only the local Member filter inside the panel changes what the statement shows.

For a business asset, the detail page shows:

- **Header summary**: "Capital balance" (instead of "Current value") with the explanation
  "Capital currently in the business (investments + reinvested profit − withdrawals)". There is
  no "Last valued" row, no "Update valuation" form and no "Record sale" form. A note explains
  that businesses are closed by withdrawing capital and using Remove to archive.
- **Business capital account**
  - Four stats: capital balance, profit earned to date, XIRR (annualised, money-weighted),
    simple return (profit ÷ invested).
  - Tally line: invested, reinvested profit, withdrawn, profit taken out.
  - **Statement**: newest first, with columns Date, Entry (kind + note; profit rows also show
    "total profit ₹…"), Member, Investment, Reinvested, Taken out, Withdrawn, Balance after and
    Edit / Remove (when active).
    - Filters: Member (default "All members (whole business)"; includes "Unassigned" when
      present), Entry type (all/investment/profit/capital withdrawal), Month (all months found
      in the ledger). "Clear filters" appears when any filter is active.
    - **Running balance**: computed chronologically over the entries in the selected member
      scope *before* applying type and month filters. So "Balance after" is always the true
      capital balance of the business (all-members view) or that member (member view) right
      after that entry, even when type/month filtering hides other rows.
    - Selecting a member shows a member snapshot line (capital balance, profit earned, XIRR,
      simple return) above the table.
    - Empty states: no entries at all vs no entries matching filters (with clear link).
  - **Monthly profit history**: newest first; columns Month, Opening capital, Investment in,
    Profit earned, Reinvested, Taken out, Withdrawn, Closing capital, Return. Caption explains
    "Whole business · return = month's profit ÷ opening capital".
  - **By family member**: rows per member with Capital balance, Invested, Profit earned,
    Reinvested, Taken out, Withdrawn, XIRR, Simple return and "View statement" (sets the member
    filter, resets type/month, scrolls up to Statement; shows "Showing" for the selected member).
  - **Add ledger entry** (active businesses only): Entry type (Investment (capital in) /
    Profit earned / Capital withdrawal (capital out)); Family member (active owners +
    Unassigned); amount (label switches between Investment amount / Total profit / Amount
    withdrawn); for profit a "Reinvested profit (₹)" field with a live "Taken out: ₹…" line
    (`total profit − reinvested`; blanks = 0; client rejects reinvested > total); Date (defaults
    today, cannot be future); Note. Client-side validation messages mirror backend rules; server
    errors are shown inline.
  - **Edit ledger entry**: opens in a panel above the add form; pre-fills all fields including
    reinvested; Entry type can change between all three kinds; reinvested field shown only for
    profit; Save changes / Cancel.
  - **Remove**: confirmation panel; removing recalculates balances/totals; blocked with the
    server error if it would make a member negative.
- The Asset add form hides "Current value (₹)" for business and labels the invested field
  "Opening investment (₹)". The Edit asset form hides invested/current values, acquired date and
  any valuation for business; the opening investment date/amount are edited as ledger entries.
  Business assets list rows show the synced capital balance as current value.

## 7. Worked example (verified in headless Chromium)

As of 2026-12-25, household with Asha + Priya:

| Date | Entry | Member | Amount | Reinvested | Taken out | Capital after |
|---|---|---|---|---|---|---|
| 2026-01-10 | Investment (opening) | Asha | ₹10,00,000 | - | - | ₹10,00,000 |
| 2026-02-10 | Investment | Priya | ₹25,00,000 | - | - | ₹35,00,000 |
| 2026-06-30 | Profit earned | Asha | ₹2,00,000 total | ₹1,20,000 | ₹80,000 | ₹36,20,000 |
| 2026-10-15 | Capital withdrawal | Asha | ₹3,00,000 | - | - | ₹33,20,000 |

Business totals: invested ₹35,00,000; profit earned ₹2,00,000; reinvested ₹1,20,000; taken out
₹80,000; withdrawn ₹3,00,000; capital balance ₹33,20,000 (household net worth asset value);
XIRR 6.6%; simple return 5.7%.

| Member | Capital balance | Invested | Profit | Reinvested | Taken out | Withdrawn | XIRR | Simple return |
|---|---|---|---|---|---|---|---|---|
| Asha | ₹8,20,000 | ₹10,00,000 | ₹2,00,000 | ₹1,20,000 | ₹80,000 | ₹3,00,000 | 23.2% | 20.0% |
| Priya | ₹25,00,000 | ₹25,00,000 | ₹0 | - | - | - | 0.0% | 0.0% |

Owner-filtered net worth: Asha ₹8,20,000 (business line, share 100.0%, invested ₹10,00,000);
Priya ₹25,00,000. Editing the profit entry's reinvested amount to ₹1,00,000 changes capital to
₹33,00,000, reinvested to ₹1,00,000 and taken out to ₹1,00,000, and recalculates the statement's
running balances (Jun 30 row balance after = ₹36,00,000; Oct 15 = ₹33,00,000); monthly history
and member tables update from the same summary.

## 8. Tests

- `tests/unit/domain/test_business.py`: XIRR (one-year 10%, same-day, no sign change/empty),
  member balances, totals, by-owner, monthly rows and return % for the worked example.
- `tests/integration/test_modules_api.py::test_business_capital_account_ledger`: end-to-end
  API: business create ignores manual current value, valuation/PATCH value/disposal rejected,
  investments/profits/withdrawals, asset sync, household and owner-filtered net worth, summary
  totals/by-owner/monthly, validation (over-withdrawal, reinvested > profit, reinvested on
  investment, future date), removing opening investment blocked when balance would go negative.
- `tests/integration/test_modules_api.py::test_business_transactions_per_family_member` and
  `test_business_investments_profits_and_return`: per-member owner fields and legacy summary
  shapes updated to `simple_return_pct`.
- `tests/integration/test_account_api.py`: owner-filtered net worth for shared assets uses a
  non-business shared asset (business owner value now comes from the ledger).
- Migration verified on SQLite from `738e274069ca` with seeded business + gold rows: business
  rows cleared, business values reset, gold untouched.

## 9. Known limits / possible extensions

- No multi-business rollup statement or tranche-level profit attribution (5D/5E not selected).
- Monthly history is whole-business; per-member monthly profit is only available by filtering
  (the statement filter shows that member's rows, but the monthly table stays whole-business).
- A business sold via API is blocked; closing is withdrawal + archive. Cash proceeds from a
  business sale are not modelled separately.
- No automatic profit splitting by ownership/capital: each member's profit share is entered as
  its own profit entry.
- Editing a business's `owner_allocations` does not redistribute existing ledger capital; only
  the opening investment's owner assignment at creation uses the allocation.
