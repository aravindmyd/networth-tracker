# Investment-account ledger (NPS, EPF, stocks, mutual funds)

This document is the reference for the investment-account feature: how monthly investments,
redemptions and value updates are recorded, how the asset value, cost basis, gain, XIRR and
simple return are calculated, how the API behaves, how the UI presents the statement and how the
migration treats existing data. See `docs/LLD.md` for the surrounding system.

## 1. Decisions locked with the owner

| # | Question | Decision |
|---|---|---|
| N1 | Retirement category | Remove "Retirement and FI"; add **NPS** and **EPF** as separate categories (not one combined category). Existing `retirement` assets are migrated to `nps` so no data is lost. |
| N2 | Ledger entry types | **A** — monthly investment, redemption and value update (interest/market growth). Statement shows Date, Type, Amount, Invested, Value after and Note; the running value reconciles to the current value. |
| N3 | Redemption | **A** — partial or full, any amount up to the value available on that date. Value drops by the redeemed amount; invested cost is reduced proportionally; realised gain/loss is tracked; contributions can continue afterwards. |
| N4 | Monthly investment UX | **A** — manual "Add a ledger entry" form each month; date defaults to today and any non-future date works; entries can be edited or removed. The optional fixed monthly plan also supports manual one-click and scheduled monthly creation (N7). |
| N5 | Scope | **B** — **NPS, EPF, Stocks and Mutual funds** all use this ledger. Gold/silver, real estate, bank, cash, other and business do not. (Business keeps its own capital-account ledger in `docs/BUSINESS_LEDGER.md`.) |
| N6 | Returns shown | **A** — current value, invested, gain, XIRR and simple return, plus a statement filtered by entry type and month. |
| N7 | Recurring monthly automation (issue #25) | Automate the existing optional `monthly_investment_paise` plan. A daily 09:00 IST scheduler job creates one current-month contribution per active ledger asset per business month (Asia/Kolkata), using the existing `investment_transactions` row and an `activity_events` dedupe marker (no migration). Manual one-click/edits remain; an existing `"Monthly investment"` entry or a previously auto-processed month is never duplicated. Missed closed months are skipped, not backfilled. |

## 2. Categories and migration

- `AssetCategory` enum: `business`, `real_estate`, `nps`, `epf`, `gold`, `silver`, `stocks`,
  `mutual_funds`, `bank`, `cash`, `other`. `retirement` is removed from the API enum (creating or
  updating to `retirement` returns 422); `bank_cash` was later split into `bank` and `cash`
  (migration `97500caf4cc6` maps existing `bank_cash` rows to `bank`).
- Migration `5483abce7074`:
  1. creates `investment_transactions` and adds nullable `insurance_policies.owner`;
  2. maps any existing `assets.category = 'retirement'` rows to `'nps'`;
  3. backfills opening ledger entries for existing assets in `nps`, `epf`, `stocks`,
     `mutual_funds`:
     - if `invested_paise > 0`, an `investment` entry dated `acquired_on` (or today), note
       `"Opening investment"`, amount = existing `invested_paise`;
     - if `current_value_paise <> invested_paise`, a `value_update` entry on the same date,
       note `"Opening value"`, amount = existing `current_value_paise`.
  After backfill the ledger replays to the same `invested_paise` and `current_value_paise` the
  asset had before the migration. Downgrade maps `nps` back to `retirement`, drops the new column
  and table (new NPS/EPF ledger entries are lost on downgrade).

## 3. Data model

`investment_transactions` (model `InvestmentTransaction` in `src/wealthtracker/models.py`):

| Column | Type | Notes |
|---|---|---|
| `id` | int PK | |
| `asset_id` | FK `assets.id`, indexed | must be a category in `nps`, `epf`, `stocks`, `mutual_funds` |
| `kind` | varchar(20) | `investment`, `redemption`, `value_update` |
| `on` | date | entry date; cannot be in the future |
| `amount_paise` | bigint | contribution/redemption amount, or **new total current value** for `value_update` |
| `note` | varchar(500), nullable | optional |
| `created_at` | timestamptz | |

The ledger is the source of truth for the asset: `assets.invested_paise` = current cost basis,
`assets.current_value_paise` = latest replayed value, `assets.valuation_on` = date of the latest
`value_update` (or `NULL` if none). `valuation_on` is shown as "Last value update" on the asset
page. `assets.invested_paise`/`current_value_paise` are rejected on PATCH; category changes to
or from a ledger category are rejected.

### 3.1 Entry effects and replay (`domain/investments.py`)

Entries are replayed in chronological order **by `on` then `id`** (so same-day entries apply in
the order they were created/edited; an edit keeps its id order). State starts at invested cost
`C = 0`, account value `V = 0`.

| Kind | Validation | Effect on state | Statement Amount | XIRR cash flow |
|---|---|---|---|---|
| `investment` | amount > 0 | `C += amount`, `V += amount` | `+amount` | `−amount` at `on` |
| `redemption` | amount > 0 and `amount ≤ V` at that point | `cost_removed = round_half_up(C × amount / V)` (clamped to `C`); `C −= cost_removed`; `V −= amount`; realised gain `= amount − cost_removed` | `−amount` | `+amount` at `on` |
| `value_update` | amount ≥ 0 | `V = amount`; `C` unchanged | change `= new V − previous V` (`+` gain / `−` loss) | none |

Every row returned by the summary carries `invested_after_paise` (cost basis after the entry),
`value_after_paise`, `amount_delta_paise` (as in the Amount column) and
`realised_gain_paise` (redemption only, otherwise 0).

Validation errors are HTTP 400 with a user-facing message, e.g.
`"redemption of ₹20,000 exceeds the account value of ₹10,000 on 15/10/2026"`. Adding, editing or
removing an entry replays the whole ledger with the change (or without the removed entry), so a
backdated change or removal that would make a later redemption exceed the value available then
is rejected. Only `active` assets accept ledger changes.

### 3.2 Totals, gain, simple return and XIRR

From the replayed ledger:

- `total_contributions_paise` = Σ `investment` amounts.
- `total_redemptions_paise` = Σ `redemption` amounts.
- `total_realised_gain_paise` = Σ redemption realised gains.
- `invested_paise` = final `C` (current cost basis; synced to the asset).
- `current_value_paise` = final `V` (synced to the asset).
- `gain_paise` = `V + total_redemptions − total_contributions` = total economic gain to date
  (unrealised `V − C` plus realised gains).
- `simple_return_pct` = `gain_paise ÷ total_contributions × 100` (1 decimal, half-up); `null`
  when there are no contributions.
- `xirr_pct` = XIRR using `domain/returns.py` on dated cash flows: contributions are outflows,
  redemptions are inflows, and the current value `V` is a terminal inflow today when `V > 0`.
  `value_update` entries are not cash flows. `null` when there is no solution (e.g. a
  value-update-only holding with no contributions); a single contribution still in the account
  yields about 0.0%.

Both return percentages are returned as formatted strings (e.g. `"33.3%"`) or `null`.

### 3.3 Opening entries on asset creation

`POST /assets` for a ledger category records:

- an `investment` entry for `invested_paise` when > 0 (note `"Opening investment"`, date =
  `acquired_on` or today);
- a `value_update` entry when the desired opening value differs from the opening investment,
  where desired value = `current_value_paise` if `current_value_paise > 0`, otherwise the
  opening investment. So a blank/zero current value in the UI means "same as opening amount".
  If `invested_paise = 0` and `current_value_paise > 0` only a `value_update` is created (e.g. a
  gifted holding; simple return and XIRR are then `null`).
- A future `acquired_on` is rejected for ledger categories (as for business).

## 4. API

All routes under `/api/v1`; unsafe methods need session cookie + `X-CSRF-Token`.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/assets/{id}/investment` | Summary + statement rows (chronological in JSON; UI reverses for newest first) |
| `POST` | `/assets/{id}/investment-transactions` | `{kind, amount_paise, on?, note?}` → created row with running fields |
| `PATCH` | `/assets/{id}/investment-transactions/{txn_id}` | Full edit `{kind, amount_paise, on?, note?}`; `on` defaults to existing date; returns updated row with running fields |
| `DELETE` | `/assets/{id}/investment-transactions/{txn_id}` | Remove entry; revalidate replay; re-sync asset totals |

Blocked for ledger categories: `POST /assets/{id}/valuations` (400 "record a value update in the
investment ledger instead of a valuation"), `POST /assets/{id}/disposals` (400 "record a
redemption in the investment ledger instead of a disposal"), PATCH of `invested_paise`,
`current_value_paise`, `valuation_on`, and PATCH of category to/from a ledger category (or
business). Audit events: `asset.investment`, `asset.redemption`, `asset.value_update`,
`asset.investment_updated`, `asset.investment_removed`; scheduled monthly contributions use
`asset.investment` with `source="system"` and `actor="scheduler"`.

`GET /assets/{id}/investment` also returns **`monthly_plan`** for the current business month
(Asia/Kolkata), derived from `assets.monthly_investment_paise`, this month's ledger rows and
the scheduler's dedupe marker (no schema change):

| Field | Meaning |
|---|---|
| `amount_paise` | Current fixed monthly amount (0 when unset). |
| `month` | Business month evaluated, `YYYY-MM`. |
| `status` | `unset` (amount 0), `recorded` (this month's `"Monthly investment"` entry exists; takes precedence even if the asset was later archived), `inactive` (asset not active and no matching entry / plan paused), `pending` (active plan awaiting this month's entry), or `skipped` (auto-run already processed this month and no matching current-month entry exists, e.g. the auto entry's note was edited away or the auto entry was removed; not re-added this month). |
| `source` | For `recorded`: `auto` when created by the scheduler, `manual` when recorded by the user; otherwise `null`. |
| `recorded_transaction_id`, `recorded_paise`, `recorded_on` | Matching row when `recorded`; otherwise `null`. |

A matching current-month entry is `kind="investment"` with note exactly `"Monthly investment"`
and `on` in the evaluated month. Regular extra/variable contributions with other notes remain
extra contributions and do not suppress the monthly plan.

Example response (`GET /assets/{id}/investment`):

```json
{
  "transactions": [
    {
      "id": 1,
      "kind": "investment",
      "on": "2026-01-05",
      "amount_paise": 5000000,
      "note": "Opening investment",
      "invested_after_paise": 5000000,
      "value_after_paise": 5000000,
      "amount_delta_paise": 5000000,
      "realised_gain_paise": 0
    },
    {
      "id": 2,
      "kind": "value_update",
      "on": "2026-01-05",
      "amount_paise": 6000000,
      "note": "Opening value",
      "invested_after_paise": 5000000,
      "value_after_paise": 6000000,
      "amount_delta_paise": 1000000,
      "realised_gain_paise": 0
    }
  ],
  "total_contributions_paise": 5000000,
  "total_redemptions_paise": 0,
  "total_realised_gain_paise": 0,
  "invested_paise": 5000000,
  "current_value_paise": 6000000,
  "gain_paise": 1000000,
  "simple_return_pct": "20.0%",
  "xirr_pct": "20.7%",
  "monthly_plan": {
    "amount_paise": 0,
    "month": "2026-12",
    "status": "unset",
    "source": null,
    "recorded_transaction_id": null,
    "recorded_paise": null,
    "recorded_on": null
  }
}
```

(XIRR depends on the server date; the value above was observed with 2026-12-25.)

## 5. UI (`apps/web/src/pages/Assets.tsx` / `AssetDetail.tsx` — `InvestmentPanel`)

- **Add asset**: categories NPS, EPF, Stocks, Mutual funds. Fields: Name, Owner, Opening
  contribution (₹), optional Current value (₹) (blank = same as opening; a different amount
  becomes an opening value update), Opening investment date, Notes. For business, current value
  is hidden and opening investment is labelled separately; the same Add form supports all
  categories.
- **Investment asset detail page**:
  - Top figure "Current value"; secondary line shows unrealised gain/loss vs remaining cost
    (e.g. "Unrealised gain ₹12,500 on remaining cost"); key/value rows include Invested (cost
    basis) and "Last value update"; no retro/valuation/disposal forms ("Update valuation" and
    "Record sale" are hidden).
  - **Investment account** section with four stats: account value; invested cost (with total
    contributed); total gain (credit/debit) with simple return; XIRR. Tally line: contributed,
    redeemed, realised gain, remaining cost.
  - **Statement**: newest first. Columns Date, Entry (kind label; value updates show "new value
    ₹…"; redemptions show "realised gain/loss ₹…" when non-zero; plus the note), Amount
    (`+` contribution, `−` redemption; value updates show the gain/loss change; redemptions and
    losses terracotta, gains green), Invested (cost basis after entry), Value after, and
    Edit/Remove when active. Filters: Entry type (all/investment/redemption/value update) and
    Month (months present in the ledger) with Clear filters; empty-filter state.
  - **Add a ledger entry** (active only): Entry type select (Investment (contribution) /
    Redemption (withdrawal) / Value update (interest / market growth)); amount label and hint
    change with type ("Investment amount", "Redemption amount", "New current value"); Date
    (defaults today, non-future enforced server-side); Note. Submit button labels: Add
    investment / Redeem / Update value. Client validates positive amounts and non-negative
    value updates; server errors (e.g. over-redemption) show inline.
  - **Edit ledger entry** panel: same fields; changing type changes the amount label; Save entry
    / Cancel. **Remove** confirmation panel. Removing/editing recalculates stats, the statement
    and the top-level asset value.
- **Edit asset** for ledger categories: category is locked, acquired date and invested/current
  value fields are hidden, with a note that the ledger manages them. Name, owner and notes remain
  editable.
- **Assets list / Dashboard / net worth** use the synced `current_value_paise` (account value)
  and `invested_paise` (cost basis). Owner-filtered net worth and asset lists use the member's
  `owner_allocations` percentage of both (see `docs/OWNER_FILTER.md`).

### 5.1 Monthly investment plan (one-click + scheduled monthly contribution)

For NPS/EPF/stocks/mutual funds, an optional fixed monthly amount can be saved on the asset:

- **Storage/API:** `assets.monthly_investment_paise` (bigint, default 0; migration
  `0475fd7ba6ba`). Read on `AssetOut`; set/cleared via `PATCH /assets/{id}`
  `{"monthly_investment_paise": 200000}` (0 or blank input clears it). Validated: cannot be
  negative; must be 0 for non-ledger categories (positive on real estate/other → 400). Also
  accepted on `POST /assets` for ledger categories. Not part of the ledger totals; purely a
  saved plan amount.
- **Scheduled job:** the APScheduler job `monthly_investments` runs **daily at 09:00 IST**
  (Asia/Kolkata) and is idempotent per asset/month:
  - For every household, active `nps`/`epf`/`stocks`/`mutual_funds` asset with
    `monthly_investment_paise > 0` is eligible. Archived/sold assets, non-ledger categories
    and zero/unset amounts are skipped.
  - If this month already has a matching `investment` row (note exactly `"Monthly
    investment"`) it is respected (manual one-click or a prior auto entry) and nothing is
    added. The auto-run marker in `activity_events.after_json` also stores an immutable
    creation fingerprint for the auto row (`id`, `asset_id`, `kind`, `note`, normalised
    `created_at`; no schema change), so a manual replacement that reuses a deleted SQLite
    rowid is still reported as `source = "manual"` and never mislabelled auto.
  - Otherwise it adds a normal `investment` entry dated **that run's business day** (typically
    the 1st; a later daily run catches up within the same month), with amount
    `monthly_investment_paise` and note `"Monthly investment"`, replays the full ledger using
    the existing validation, re-syncs asset cost/value, and records an `asset.investment`
    audit event with `source="system"`, `actor="scheduler"` and `after_json` containing
    `monthly_investment: true`, `month`, `transaction_id`, `transaction_fingerprint`,
    `amount_paise` and `dedupe_key` (`monthly_investment:asset:<id>:<YYYY-MM>`).
  - **Edit / removal / skip semantics:**
    - An amount- or date-only edit to an auto entry keeps the same row creation identity, so
      it stays `recorded` with `source = "auto"` and is not duplicated.
    - Editing an auto entry's note away from `"Monthly investment"` leaves no matching
      current-month entry while the auto marker remains, so the month becomes `skipped` and
      the scheduler does not recreate it for the rest of that month.
    - Removing an auto entry also leaves the marker in place: the month is `skipped` and not
      recreated until next month.
    - Editing/removing a **manual** one-click entry has no auto marker; if no matching entry
      remains, the month returns to `pending` and the next daily run auto-creates it.
  - **Missed/postponed months:** only the current business month is ever processed. A missed
    run earlier in the same month is caught up on the next daily run (entry dated that day);
    a month with no run at all is **skipped** (no retroactive backfill in a later month).
    Users can still add a manual entry for a missed month.
  - Households are processed under a `SELECT ... FOR UPDATE` household row lock on PostgreSQL
    (SQLite ignores it; use one scheduler process), with per-asset savepoints and rollback
    isolation so one failure does not block other assets/households; on SQLite an explicit
    outer transaction is started before savepoints because pysqlite does not begin one for
    SELECT-only transactions (otherwise a released SAVEPOINT could commit early). No
    network/email. A narrow manual-vs-scheduler race remains because the manual HTTP add
    endpoint does not take the household lock; concurrent scheduler workers are serialized on
    PostgreSQL and deduped by the marker. Commit failures roll back the whole household and
    are not counted as created in the run summary.
- **Manual one-click/UI:** the Investment account section shows a **Monthly investment** block
  above the statement with a status pill (`Pending`, `Recorded`, `Auto-recorded`, `Paused`,
  `Skipped this month`). With no amount it shows "Set amount"; clicking reveals
  `#investment-monthly-amount` and "Save monthly amount". With an amount it shows `₹X per
  month`, a "Change amount" link, and — when the state is `pending` and the asset is active —
  a primary button **Invest ₹X for <Month>** (e.g. "Invest ₹2,000 for December 2026"). Clicking
  opens an inline confirmation box ("Record ₹2,000 as an investment in NPS Tier 1 dated today
  (25/12/2026)?"); confirming posts a normal `POST /assets/{id}/investment-transactions`
  `{kind:"investment", amount_paise: monthly_investment_paise, on: today, note:"Monthly
  investment"}`, which the job recognises as already recorded for the month.
- **Recorded state:** the block uses `monthly_plan` from `GET /assets/{id}/investment` (and
  finds this month's matching entry). When recorded it shows `Recorded for <Month>: ₹X on
  <dd/mm/yyyy>` for a manual entry or `Auto-recorded for <Month>: ₹X on <dd/mm/yyyy>` for the
  scheduler, hides the quick button for the rest of the month, and changing the monthly amount
  keeps the month marked recorded. The regular **Add a ledger entry** form remains available
  for extra or variable contributions; notes other than `"Monthly investment"` do not suppress
  the monthly plan. Editing/removing auto entries is allowed in the statement like any other
  investment: note edits away from `"Monthly investment"` or removal of the auto entry leave
  the month `skipped` (no re-creation this month), while amount/date-only edits keep it
  `recorded` / `Auto-recorded`; removing a manual one-click entry returns the month to
  `pending` so the next scheduler run can create it.
- **No migration:** this feature adds no table/column/index; the auto-run dedupe marker lives
  in the existing `activity_events.after_json` and the contribution lives in
  `investment_transactions`.

## 6. Worked example (verified in headless Chromium)

NPS Tier 1 created with opening contribution ₹50,000, opening current value ₹60,000, date
2026-01-05:

| Date | Entry | Amount | Invested after | Value after |
|---|---|---|---|---|
| 2026-01-05 | Investment (Opening investment) | +₹50,000 | ₹50,000 | ₹50,000 |
| 2026-01-05 | Value update (Opening value) | +₹10,000 | ₹50,000 | ₹60,000 |
| 2026-02-05 | Investment (Monthly SIP) | +₹10,000 | ₹60,000 | ₹70,000 |
| 2026-06-30 | Value update (Annual statement) | +₹10,000 | ₹60,000 | ₹80,000 |
| 2026-10-15 | Redemption (Partial withdrawal) | −₹20,000 | ₹45,000 | ₹60,000 |

After the redemption: contributed ₹60,000, redeemed ₹20,000, realised gain ₹5,000 (cost removed
= 60,000 × 20,000 / 80,000 = ₹15,000), remaining cost ₹45,000, account value ₹60,000, total gain
₹20,000, simple return 33.3%, XIRR 37.4% (as of 2026-12-25). The top detail line shows
"Unrealised gain ₹15,000 on remaining cost".

Editing the redemption to ₹30,000 gives cost removed ₹22,500, invested after ₹37,500, value
after ₹50,000, realised gain ₹7,500, total gain ₹20,000 and simple return 33.3%. Setting the
June value update to ₹10,000 is rejected because the later ₹20,000 redemption would exceed the
available value; adding a ₹70,000 redemption against the current ₹60,000 is rejected with
"redemption of ₹70,000 exceeds the account value of ₹60,000 on 01/11/2026".

EPF created with opening ₹40,000 and no current value shows one opening investment row, value
₹40,000. Stocks created with opening ₹30,000 and current ₹36,000 shows opening investment +
opening value update (+₹6,000, value after ₹36,000).

## 7. Tests

- `tests/integration/test_convenience_api.py::test_monthly_investment_setting_and_contribution` —
  monthly amount PATCH/create/validation (negative, non-ledger rejected, 0 clears), NPS quick
  contribution as a normal investment transaction updates contributions/value and persists the
  monthly setting.
- `tests/integration/test_metals_service.py::test_background_jobs_are_scheduled_in_kolkata_time` —
  asserts `monthly_investments` is registered at 09:00 Asia/Kolkata alongside the unchanged
  existing jobs.
- `tests/integration/test_monthly_investments.py` — fixed-date/Asia-Kolkata month-boundary
  handling, idempotent reruns, manual one-click respect, manual-note variants not suppressing
  the plan, catch-up within the current month (including after a same-month value update) and
  skipped missed closed months, auto-entry note-edit skip / amount-edit auto retention /
  removal skip then next-month resume, manual one-click removal returning to pending then
  auto-created, SQLite rowid-reuse manual replacement source=`manual` regression, unset/zero/
  non-ledger/archived/sold skips, multiple households/assets with post-flush per-asset
  savepoint rollback, household commit-failure rollback and run-summary counts, redemption
  interaction, audit markers/fingerprints, API `monthly_plan` states, PostgreSQL household
  lock SQL and non-raising scheduler wrapper.
- `tests/unit/domain/test_investments.py` — replay rows/running balances, proportional cost
  basis (including rounding and loss), full redemption, value-update-only holding, XIRR 10%
  one-year, redemption exceeding available value, invalid kinds/amounts.
- `tests/integration/test_capital_and_owners_api.py` —
  `test_investment_ledger_nps_contributions_redemption_and_value_update` (opening entries,
  contribution, value update, redemption, asset sync, net worth, validation, blocked
  valuation/disposal/PATCH, edit recompute, invalid edit, remove recompute, blocked removal,
  non-ledger rejection) and `test_investment_ledger_categories_and_opening_behaviour` (EPF,
  stocks, mutual funds, gifted value-update-only, retirement rejected, future date, archived
  lock).
- Migration `5483abce7074` was also run against a seeded SQLite database (see
  `docs/VALIDATION.md`).

## 8. Known limits / possible extensions

- No unit/NAV tracking (quantity, purchase NAV, units sold); amounts are rupee values. Stocks/MF
  are tracked as a rupee account ledger for now.
- No per-month summary table for investment accounts (the statement has type/month filters; each
  row shows running invested and value).
- Recurring monthly contributions are optional per-asset fixed amounts; there is no separate
  skip/postpone queue or per-month schedule editor. Missed closed months are skipped; the
  current month's auto entry can be skipped by editing its note away from `"Monthly
  investment"` or removing it (amount/date-only edits stay recorded/auto; removing a manual
  one-click entry returns the month to `pending` and allows auto-creation on the next run).
- Redemption validation is chronological and amount-based; EPF/NPS statutory withdrawal rules
  and tax treatment are not enforced.
- A single ledger per asset; owner shares remain on `assets.owner_allocations` (no per-member
  investment sub-ledgers), editable from the asset detail ownership editor/PATCH with the shared
  validation rules (positive whole-number percentages totaling 100 or Unassigned) and immediate
  owner-filter recalculation.
- MCP tools do not yet expose the investment ledger endpoints (the asset-category description in
  the MCP tool was updated to the new categories).
