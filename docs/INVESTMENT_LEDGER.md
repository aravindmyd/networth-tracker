# Investment-account ledger (NPS, EPF, stocks, mutual funds)

This document is the reference for the investment-account feature: how monthly investments,
redemptions and value updates are recorded, how the asset value, cost basis, gain, XIRR and
simple return are calculated, how the API behaves, how the UI presents the statement and how the
migration treats existing data. See `docs/LLD.md` for the surrounding system.

## 1. Decisions locked with the owner

| # | Question | Decision |
|---|---|---|
| N1 | Retirement category | Remove "Retirement and FI"; add **NPS** and **EPF** as separate categories (not one combined category). Existing `retirement` assets are migrated to `nps` so no data is lost. |
| N2 | Ledger entry types | **A**: monthly investment, redemption and value update (interest/market growth). Statement shows Date, Type, Amount, Invested, Value after and Note; the running value reconciles to the current value. |
| N3 | Redemption | **A**: partial or full, any amount up to the value available on that date. Value drops by the redeemed amount; invested cost is reduced proportionally; realised gain/loss is tracked; contributions can continue afterwards. |
| N4 | Monthly investment UX | **A**: manual "Add ledger entry" form each month; date defaults to today and any non-future date works; entries can be edited or removed. The optional fixed monthly plan also supports manual one-click and scheduled monthly creation (N7). |
| N5 | Scope | **B**: **NPS, EPF, Stocks and Mutual funds** all use this ledger. Gold/silver, real estate, bank, cash, other and business do not. (Business keeps its own capital-account ledger in `docs/BUSINESS_LEDGER.md`.) |
| N6 | Returns shown | **A**: current value, invested, gain, XIRR and simple return, plus a statement filtered by entry type and month. |
| N7 | Recurring monthly automation (issue #25) | Automate the existing optional `monthly_investment_paise` plan. A daily 09:00 IST scheduler job creates one current-month contribution per active ledger asset per business month (Asia/Kolkata), using the existing `investment_transactions` row and an `activity_events` dedupe marker (no migration). Manual one-click/edits remain; an existing `"Monthly investment"` entry or a previously auto-processed month is never duplicated. Missed closed months are skipped, not backfilled. |
| N8 | Per-member sub-ledgers (issue #39) | Derived **on read** from the existing ledger plus the asset's current validated `owner_allocations`; no new table/column/migration. Historical flows are scaled by the current split (the same semantics as owner-filtered net worth/asset-list scaling); Unassigned `{}` has no member ledgers while the household ledger is unchanged; member XIRR uses scaled dated flows and reports flow-count/coverage honestly. |
| N9 | Stocks/MF units + NAV (issue #32) | Optional asset-level `assets.units` Decimal(20,6) and `assets.nav_paise` Decimal(20,4) for `stocks`/`mutual_funds`; value = `round_half_up(units × nav_paise)` in paise. Units/NAV updates append a normal `value_update` ledger row carrying the snapshot, so existing contributions/redemptions/cost basis/XIRR/monthly plans/ownership/export-import keep working; legacy rupee-only assets keep NULL columns and unchanged values. |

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
- Migration `c8f2a6d4e1b9` (after `e5b8c2a1f4d7`; 18th revision, still 27 application tables)
  adds nullable `assets.units`/`assets.nav_paise` and
  `investment_transactions.units`/`investment_transactions.nav_paise` with paired/positive
  CHECK constraints (`ck_assets_units_nav_pair`, `ck_assets_units_positive`,
  `ck_assets_nav_paise_positive`, `ck_investment_transactions_units_nav_pair`,
  `ck_investment_transactions_units_positive`,
  `ck_investment_transactions_nav_paise_positive`). SQLite stores the decimals exactly as
  canonical text (`VARCHAR(40)`) to avoid REAL/double corruption; PostgreSQL uses
  `NUMERIC(20,6)`/`NUMERIC(20,4)`; positivity checks use `CAST(... AS NUMERIC) > 0` so TEXT
  columns enforce numeric checks on SQLite. Existing rows are untouched and stay NULL (no
  quantity/NAV basis exists to backfill; legacy rupee-only values and ledgers are preserved).
  Downgrade drops the constraints/columns cleanly.

## 3. Data model

`investment_transactions` (model `InvestmentTransaction` in `src/wealthtracker/models.py`):

| Column | Type | Notes |
|---|---|---|
| `id` | int PK | |
| `asset_id` | FK `assets.id`, indexed | must be a category in `nps`, `epf`, `stocks`, `mutual_funds` |
| `kind` | varchar(20) | `investment`, `redemption`, `value_update` |
| `on` | date | entry date; cannot be in the future |
| `amount_paise` | bigint | contribution/redemption amount, or **new total current value** for `value_update` |
| `units` | ExactDecimal(20,6), nullable | units snapshot for stocks/MF `value_update` rows (migration `c8f2a6d4e1b9`; SQLite exact text, PostgreSQL NUMERIC) |
| `nav_paise` | ExactDecimal(20,4), nullable | NAV per unit in Decimal paise snapshot; paired with `units` |
| `note` | varchar(500), nullable | optional |
| `created_at` | timestamptz | |

The ledger is the source of truth for the asset: `assets.invested_paise` = current cost basis,
`assets.current_value_paise` = latest replayed value, `assets.valuation_on` = date of the latest
`value_update` (or `NULL` if none). For stocks/mutual funds, optional `assets.units` and
`assets.nav_paise` mirror the chronologically latest `value_update` row's snapshot (NULL when
legacy/manual). `valuation_on` is shown as "Last value update" on the asset page.
`assets.invested_paise`/`current_value_paise` are rejected on PATCH; category changes to or from
a ledger category are rejected. `AssetOut` exposes `units`/`nav_paise` as canonical decimal
strings (`null` for NPS/EPF and legacy assets); statement rows expose the same snapshot fields.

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

### 3.4 Per-member sub-ledgers (issue #39, no migration)

Per-member sub-ledgers are **derived on read** from the existing `investment_transactions`
ledger and the asset's current `owner_allocations` split. No schema change or Alembic migration
is added: there is no per-entry owner column and no historical ownership snapshot table.

**Ownership-change semantics.** The asset's current validated ownership split is applied
retrospectively to every historical household entry (opening contributions, later
contributions, redemptions and value updates). This is intentionally the same convention as
owner-filtered net worth and owner-scoped asset lists in `docs/OWNER_FILTER.md`: correcting
`owner_allocations` through `PATCH /assets/{id}`, `PATCH /assets/{id}/owners`, the UI ownership
editor or an import immediately rescales every member sub-ledger on the next read, while the
household ledger, household totals and historical monthly snapshots are unchanged. There is no
attempt to reconstruct who actually contributed each historical entry; adding per-entry
attribution would require a schema migration and is explicitly out of scope for this issue.

**Shares and rounding.** Positive stored shares are sorted by Unicode casefold/name for
deterministic penny tie-breaks (earlier alphabetical owner wins a tied remainder). Validated
splits are whole-number percentages summing to 100 (`docs/API_AND_MCP.md#editing-an-assets-owner-split`):

- Each household investment, redemption and value-update amount is apportioned to members by
  **largest remainder**: exact `amount × share ÷ 100` values are floored, then remaining paise
  are assigned one each by descending fractional remainder (ties by owner order). For valid
  100% splits, member flows therefore sum **penny-exact** to the household flow with no drift.
- Redemption amounts are capped at each member's available value before any overflow is
  redistributed among uncapped members in share proportion; value-update losses are likewise
  capped at each member's balance. This guarantees no negative member value even in rare
  largest-remainder cases where independently rounding a redemption could otherwise exceed an
  owner's rounded balance.
- Redemption cost basis removed (`amount − realised gain` from the household replay) is
  apportioned across members in proportion to their cost basis before the redemption, capped at
  each member's cost basis. For legacy partial splits (total shares below 100%) the household
  cost-removal target is first scaled by the same ownership factor
  (`round_half_up(cost_removed × total_share ÷ 100)`) before apportionment, matching how flows
  are attributed; validated 100% splits and over-100 normalisation are unchanged. Member cost
  basis never goes negative and sums to the household cost basis for validated 100% splits.
- `value_update` entries are applied as the **change** in household value allocated by current
  shares: members receive a non-negative share of gains and a capped share of losses (member
  balances never go negative), while cost basis is unchanged. Rounding may assign 0 paise to a
  very small holder, so a member's delta never moves opposite to the account sign but may be
  zero. Each member row records that member's new value after the update and the allocated delta.
- Member totals for contributions, redemptions, realised gain, invested/cost basis, current
  value and total gain reconcile exactly to the full household ledger for validated 100%
  splits (`reconciliation.reconciles = true`, all difference fields `0`).

**Edge states:**

- **Unassigned `{}`**: `ownership_state = "unassigned"`, `members = []`, member count 0; the
  household block and `GET /assets/{id}/investment` are unchanged. Reconciliation reports the
  full household amounts as unallocated (`share_total_pct = "0.0%"`,
  `unallocated_share_pct = "100.0%"`) and `reconciles = false` when any household amount is
  non-zero.
- **Inactive owners**: allocations referencing existing inactive household members remain
  valid; the member sub-ledger is still shown with `owner_active = false` (unknown legacy owner
  names also return `false`). Archiving the asset does not hide or alter member sub-ledgers:
  reads still return the current split/ledger with `status = "archived"` (or `"sold"`).
- **Zero-value / full-redemption histories** work normally: after full redemption member value
  and cost basis are 0 while contributions/redemptions/gain remain visible. A value-update-only
  holding has no contribution inflow, so simple return and XIRR are `null`; an asset with no
  entries returns zero totals and empty member transactions.
- **Legacy JSON backup allocations** (JSON import intentionally accepts finite numeric 0–100
  shares that may be partial/fractional or total above 100): positive entries are used as
  stored. When positive shares total less than 100%, only `round_half_up(amount × total ÷ 100)`
  is attributed for flows and redemption cost removal is scaled by the same ownership factor;
  the remainder stays unallocated (`ownership_state = "partial"`, `unallocated_share_pct > 0`,
  member totals below household -> `reconciles = false`). When the total exceeds 100%, shares
  are normalised proportionally for allocation so member flows never exceed the household amount
  (`ownership_state = "over_allocated"`, `share_total_pct` reports the stored total such as
  `"120.0%"`). Reconciliation and member `share_pct` values preserve fractional precision
  instead of rounding away small remainders (e.g. `99.99%` with `0.01%` unallocated, or
  `100.04%` over-allocated). Zero/non-positive/invalid legacy entries are ignored.

**XIRR and coverage.** Each member's XIRR uses the exact same `domain/returns.py::xirr`
methodology as the household/account ledger on the member's **scaled dated flows**
(contributions outflows, redemptions inflows, terminal member value as `business_today()`;
value updates are not cash flows). Each member and the household block include
`xirr_cash_flow_count` (dated non-zero flows considered, including the terminal value when
positive) and `xirr_covered` (`true` iff a solution exists); `xirr_pct` is `null` (UI `—`) when
there is no solution (e.g. a value-update-only holding with no contribution outflow). The
response's `member_count` and `xirr_member_count` count the returned members and how many have
a solution; the UI captions show the dated-flow count/unavailable state rather than implying
coverage.

**Derived fields per member:** `owner`, `share_pct` (formatted, e.g. `"60.0%"`),
`owner_active`, `total_contributions_paise`, `total_redemptions_paise`,
`total_realised_gain_paise`, `invested_paise` (remaining cost basis), `current_value_paise`,
`gain_paise` (`value + redemptions − contributions`), `simple_return_pct` (gain ÷
contributions), `xirr_pct`, `xirr_cash_flow_count`, `xirr_covered`, and `transactions` (same
run-replay fields as the household statement: `id`, `kind`, `on`, `amount_paise`,
`invested_after_paise`, `value_after_paise`, `amount_delta_paise`, `realised_gain_paise`; for a
member's `value_update`, `amount_paise` is that member's new value). The top-level response also
has `asset_id`, `asset_name`, `category`, `status`, `as_of`, `ownership_state`
(`unassigned`/`allocated`/`partial`/`over_allocated`), `filtered_owner`, `household` totals,
`members`, and `reconciliation` (share totals, member value/invested totals, value/invested/
contributions/redemptions/gain differences and `reconciles`). An optional `owner` query filter
matches case-insensitively and narrows only `members`/`member_count`/`xirr_member_count`;
`household` and `reconciliation` always describe the full asset ownership split.

**Import/export:** JSON backups keep assets' `owner_allocations` and nested
`investment_transactions`. CSV export module `investment_transactions` keeps columns
`id, asset_id, asset_name, kind, on, amount_paise, units, nav_paise, note` (no
`member_ledgers`/per-member columns). CSV import template columns are
`asset_name, kind, on, amount_paise, units, nav_paise, note` (required: `asset_name`, `kind`,
`amount_paise`): `asset_name` must uniquely match an active NPS/EPF/stocks/mutual-funds asset,
`on` defaults to today and cannot be future, `amount_paise` is positive for
investment/redemption and non-negative for value_update, and optional paired `units`/`nav_paise`
(6/4 decimal places) are allowed only for stocks/mutual-funds `value_update` rows with
`round_half_up(units × nav_paise) == amount_paise`. Rows append through the investment ledger
service (replay redemption rules, value-update rules, units/NAV tracking date rules); preview
is rolled back, commit is atomic with row/column errors and one `import.completed` audit event,
and there is no duplicate guard. Member breakdowns are always recomputed from stored
allocations and entries on read, so backups and CSV flows remain compatible and importing a
backup derives the same member split.

### 3.5 Stocks/MF units + NAV tracking (issue #32, migration `c8f2a6d4e1b9`)

`stocks` and `mutual_funds` assets may optionally be valued from a quantity and NAV per unit:

- `assets.units` (Decimal, 6 dp, positive, ≤1e12) and `assets.nav_paise` (Decimal paise per unit,
  4 dp, positive, ≤1e14) must be provided together or both omitted; they are rejected for
  NPS/EPF/other categories. `current_value_paise = round_half_up(units × nav_paise)` using
  Decimal half-up to integer paise in an explicit 60-digit context (the default 28-digit
  context mis-rounds high-precision products) and must be ≥1 paisa and fit BigInteger paise.
  Values are stored exactly as canonical decimal text on SQLite and NUMERIC on PostgreSQL;
  bounds/rounding are mirrored exactly in the SPA with BigInt arithmetic
  (`apps/web/src/investmentUnits.ts`) against shared `tests/fixtures/units_nav_vectors.json`.
- **Create:** `POST /assets` accepts optional `units`/`nav_paise` (strings) for stocks/MF. A
  supplied `current_value_paise` must be blank/0 or equal the computed value; otherwise 400.
  Opening ledger rows are the normal opening `investment` (when `invested_paise > 0`) plus an
  opening `value_update` carrying the units/NAV snapshot (always recorded so units history starts
  at acquisition, even if the computed value equals the opening contribution).
- **Update:** `POST /assets/{id}/units-nav` (`{units, nav_paise, on?, note?}`) on an active
  stocks/MF asset validates the pair/computed value/date (not future, not before the latest
  `value_update`), replays the full ledger with the new `value_update` candidate (later
  redemptions cannot exceed the new value), adds a `value_update` row with `units`/`nav_paise`
  snapshot, re-syncs asset totals and `valuation_on`, and records `asset.units_nav_updated`
  (`before_json`/`after_json` with strings + `current_value_paise`/`valuation_on` and
  `transaction_id`/`units_value_paise`). `GET /assets/{id}/units-nav` returns newest-first
  snapshots `{id, on, units, nav_paise, value_paise, note}`. Both are household-scoped, cookie
  or bearer scoped, and rejected 400 for non-stocks/MF. All ledger mutation paths (add/edit/
  remove entry and units/NAV update) lock the asset row with `SELECT ... FOR UPDATE` +
  `populate_existing` on PostgreSQL (SQLite ignores locks) before reading history.
- **Interactions:** contributions/redemptions/XIRR/monthly investments continue unchanged; a
  units/NAV update is a valuation (not a cash flow). Because contributions/redemptions adjust
  ledger value/cost between snapshots, the latest snapshot value may differ from current ledger
  value until the next units/NAV update; asset-level `units`/`nav_paise` always mirror the latest
  snapshot. While units tracking is active: manual `value_update` additions/edits are rejected;
  units snapshot rows cannot be edited; deleting the latest snapshot rolls asset `units`/`nav_paise`
  back to the previous snapshot or legacy rupee mode; archived/sold assets reject updates but
  history remains readable; generic `PATCH /assets/{id}` rejects `units`/`nav_paise` (use
  `/units-nav`).
- **Backward compatibility / imports:** existing rows stay NULL and behave exactly as before.
  JSON exports include canonical asset `units`/`nav_paise` and transaction snapshots; JSON and
  full-backup restore validate pairs, category, precision, computed snapshot values,
  transaction snapshot amounts and latest-snapshot pairing, and replay every investment
  ledger to require `invested_paise`/`current_value_paise` equal the replayed cost/value.
  Ledger value may differ from the latest units×NAV snapshot after post-snapshot
  contributions/redemptions/monthly-plan entries; tampered totals or un-replayable ledgers
  are rejected before writes. Older backups and CSV files without the fields import as legacy
  assets; CSV exports/template carry optional `units`/`nav_paise` (CSV import assets validates
  through the asset service). MCP adds `units`/`nav_paise` to asset serializers/create_asset
  and a `record_units_nav` write tool (agent source/actor audit, domain validation returned as
  MCP tool error).

## 4. API

All routes under `/api/v1`; unsafe methods need session cookie + `X-CSRF-Token`.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/assets/{id}/investment` | Summary + statement rows (chronological in JSON; UI reverses for newest first) |
| `GET` | `/assets/{id}/investment-ledger` (alias `/assets/{id}/investment-ledger/member-ledgers`) | Derived per-member sub-ledgers, household totals, coverage and reconciliation; optional `?owner=<name>` (case-insensitive) narrows returned members. Cookie session or bearer `wealth:read`; cross-household/missing asset 404; non-ledger category 400. No mutation/audit. |
| `POST` | `/assets/{id}/investment-transactions` | `{kind, amount_paise, on?, note?}` → created row with running fields |
| `PATCH` | `/assets/{id}/investment-transactions/{txn_id}` | Full edit `{kind, amount_paise, on?, note?}`; `on` defaults to existing date; returns updated row with running fields |
| `DELETE` | `/assets/{id}/investment-transactions/{txn_id}` | Remove entry; revalidate replay; re-sync asset totals (removing latest units snapshot reverts to prior snapshot/legacy) |
| `GET` | `/assets/{id}/units-nav` | Units/NAV valuation snapshots newest-first (`id, on, units, nav_paise, value_paise, note`); stocks/MF only |
| `POST` | `/assets/{id}/units-nav` | Record `{units, nav_paise, on?, note?}`; appends `value_update` snapshot + audit `asset.units_nav_updated`; returns `AssetOut` |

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

## 5. UI (`apps/web/src/pages/Assets.tsx` / `AssetDetail.tsx`: `InvestmentPanel`)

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
  - **By family member (issue #39)**: a bordered panel below the household stats/tally with
    accessible member tabs (roving tabindex; Left/Right/Up/Down arrows, Home/End and click/Enter
    selection) showing each owner and formatted share %, plus an `Inactive` tag when the owner
    is inactive. The selected member tab panel shows member stats (share value, invested cost
    with contributed amount, total gain with simple return, XIRR with dated-flow/unavailable
    caption), a contributed/redeemed/realised/remaining-cost tally, and a read-only newest-first
    member statement table (Date, Entry with notes/new value/realised gain details, Amount,
    Invested, Value after) scaled from the household ledger. Ownership caption says the
    current split applies to every historical entry. Explicit states: **Unassigned** message
    when `{}` (no member tabs; household ledger unchanged), partial/over-allocated legacy
    ownership notice, no-entries message for a zero-history member, loading and error/retry
    blocks. The section stays read-only (entries are edited in the shared household ledger) and
    is visible for archived assets; changing ownership elsewhere updates it on reload/refetch.
  - **Units & NAV** (stocks/mutual funds only): bordered panel above member sub-ledgers shows
    tracked state (Units, NAV per unit, Latest snapshot value = units × NAV; a notice explains
    when contributions/redemptions changed ledger value after the snapshot) or a "Rupee ledger"
    state with Set units & NAV. Active assets expose an inline form (`#units-nav-units`,
    `#units-nav-price`, `#units-nav-date`, `#units-nav-note`) with exact BigInt live preview
    rounded half-up and pair/precision/positive validation; archived/sold assets show history
    read-only. A **Valuation history** table lists newest-first snapshots (`Date`, `Units`,
    `NAV per unit`, `Value`, `Note`) from the statement; statement `value_update` rows show the
    units × NAV note and hide Edit for snapshot rows. The Add asset form (stocks/MF) adds
    optional Units and NAV per unit (₹) fields with live exact preview/read-only calculated
    current value; saved values persist through export/import/CSV.
  - **Add ledger entry** (active only): Entry type select (Investment (contribution) /
    Redemption (withdrawal) / Value update (interest / market growth)); amount label and hint
    change with type ("Investment amount", "Redemption amount", "New current value"); Date
    (defaults today, non-future enforced server-side); Note. Submit button labels: Add
    investment / Redeem / Update value. Client validates positive amounts and non-negative
    value updates; server errors (e.g. over-redemption) show inline.
  - **Edit ledger entry** panel: same fields; changing type changes the amount label; Save changes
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
  month`, a "Change amount" link, and (when the state is `pending` and the asset is active)
  a primary button **Invest ₹X for <Month>** (e.g. "Invest ₹2,000 for December 2026"). Clicking
  opens an inline confirmation box ("Record ₹2,000 as an investment in NPS Tier 1 dated today
  (25/12/2026)?"); confirming posts a normal `POST /assets/{id}/investment-transactions`
  `{kind:"investment", amount_paise: monthly_investment_paise, on: today, note:"Monthly
  investment"}`, which the job recognises as already recorded for the month.
- **Recorded state:** the block uses `monthly_plan` from `GET /assets/{id}/investment` (and
  finds this month's matching entry). When recorded it shows `Recorded for <Month>: ₹X on
  <dd/mm/yyyy>` for a manual entry or `Auto-recorded for <Month>: ₹X on <dd/mm/yyyy>` for the
  scheduler, hides the quick button for the rest of the month, and changing the monthly amount
  keeps the month marked recorded. The regular **Add ledger entry** form remains available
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

- `tests/integration/test_convenience_api.py::test_monthly_investment_setting_and_contribution`:
  monthly amount PATCH/create/validation (negative, non-ledger rejected, 0 clears), NPS quick
  contribution as a normal investment transaction updates contributions/value and persists the
  monthly setting.
- `tests/integration/test_metals_service.py::test_background_jobs_are_scheduled_in_kolkata_time`:
  asserts `monthly_investments` is registered at 09:00 Asia/Kolkata alongside the unchanged
  existing jobs.
- `tests/integration/test_monthly_investments.py`: fixed-date/Asia-Kolkata month-boundary
  handling, idempotent reruns, manual one-click respect, manual-note variants not suppressing
  the plan, catch-up within the current month (including after a same-month value update) and
  skipped missed closed months, auto-entry note-edit skip / amount-edit auto retention /
  removal skip then next-month resume, manual one-click removal returning to pending then
  auto-created, SQLite rowid-reuse manual replacement source=`manual` regression, unset/zero/
  non-ledger/archived/sold skips, multiple households/assets with post-flush per-asset
  savepoint rollback, household commit-failure rollback and run-summary counts, redemption
  interaction, audit markers/fingerprints, API `monthly_plan` states, PostgreSQL household
  lock SQL and non-raising scheduler wrapper.
- `tests/unit/domain/test_investments.py`: replay rows/running balances, proportional cost
  basis (including rounding and loss), full redemption, value-update-only holding, XIRR 10%
  one-year, redemption exceeding available value, invalid kinds/amounts.
- `tests/integration/test_capital_and_owners_api.py`:
  `test_investment_ledger_nps_contributions_redemption_and_value_update` (opening entries,
  contribution, value update, redemption, asset sync, net worth, validation, blocked
  valuation/disposal/PATCH, edit recompute, invalid edit, remove recompute, blocked removal,
  non-ledger rejection) and `test_investment_ledger_categories_and_opening_behaviour` (EPF,
  stocks, mutual funds, gifted value-update-only, retirement rejected, future date, archived
  lock).
- `tests/unit/domain/test_investments.py` additionally covers per-member allocation (50/50
  reconciliation + XIRR, three-owner 33/33/34 rounding without drift, capped redemption with no
  negative balance, loss/value-update allocation, value-update-only null XIRR/coverage counts,
  unassigned/partial/over-allocated/zero-entry legacy cases and deterministic alphabetical
  penny ties), partial-split and fractional partial redemption cost-basis scaling (no-gain
  realised 0), redemption with embedded loss/negative realised gain, negative member XIRR,
  seven-owner/larger rounding sequences and fractional share formatting (`99.99%`/`0.01%`,
  `100.04%`).
- `tests/unit/domain/test_units_nav.py` (5 unit tests, including shared boundary vectors) and
  `tests/integration/test_units_nav_api.py` (10 integration tests): pair/precision/bounds/
  exact 60-digit half-up rounding, create/update/history/audit/ledger+XIRR interaction, replay
  rejection for backdated low valuations, removal/fallback to legacy, contribution/redemption
  behavior, tenant/CSRF/bearer scope/agent audit + MCP serializer/tool contract, JSON/CSV
  round-trip and legacy backups/CSV compatibility/validation failures, post-snapshot ledger
  JSON/full-backup restore + tampered-ledger rejection, SQLite high-precision/max-bound exact
  storage, and asset row lock compile/mutation-path tests.
- `tests/integration/test_oauth_mcp.py` MCP runtime test covers `record_units_nav` scopes,
  invalid input, replay rejection, not-found/cross-household, and agent audit attribution.
- `tests/integration/test_asset_units_nav_migration.py` (4 tests) and
  `apps/web/tests/investmentUnits.test.mjs` (5 Node tests, `npm run test:units`): migration
  fresh upgrade/downgrade/re-upgrade, existing-data preservation/NULL backfill, SQLite exact
  text type/storage + cast CHECK enforcement, DDL compile + PostgreSQL offline SQL, and exact
  frontend BigInt preview/input formatting + shared boundary vector parity.
- `tests/integration/test_investment_member_ledgers_api.py`: API auth/household isolation/
  validation for the member-ledger endpoints, 60/40 reconciliation/history/owner filter/
  ownership-change rescaling/Unassigned household preservation, three-owner rounding +
  inactive owner + archived asset, zero-history/gift/full-redemption states, JSON/CSV export/
  import contract and round-trip, legacy partial/over-allocated JSON import behaviour, and
  fractional partial (`99.99%`/`0.01%`) / fractional over (`100.05%`) formatting.
- `apps/web/tests/investmentLedger.test.mjs` (`npm run test:ledger`) covers the frontend
  `resolveMemberLedger`, `ownershipNotice` and `xirrCoverageCaption` helpers.
- Migration `5483abce7074` adds the member-ledger support schema.

## 8. Known limits / possible extensions

- Units/NAV tracking is asset-level for stocks/mutual funds only (no per-lot purchase NAV,
  FIFO cost basis or quantity-aware partial disposals yet). Each units/NAV update is a whole-
  account valuation snapshot, and contributions/redemptions still adjust ledger value/cost
  between snapshots; record a new units/NAV update to revalue from units × NAV.
- No per-month summary table for investment accounts (the statement has type/month filters; each
  row shows running invested and value).
- Recurring monthly contributions are optional per-asset fixed amounts; there is no separate
  skip/postpone queue or per-month schedule editor. Missed closed months are skipped; the
  current month's auto entry can be skipped by editing its note away from `"Monthly
  investment"` or removing it (amount/date-only edits stay recorded/auto; removing a manual
  one-click entry returns the month to `pending` and allows auto-creation on the next run).
- Redemption validation is chronological and amount-based; EPF/NPS statutory withdrawal rules
  and tax treatment are not enforced.
- Per-member sub-ledgers are derived on read from the current `owner_allocations` split; there
  is no per-entry owner attribution or historical ownership snapshot. Editing a split
  retrospectively rescales all historical member flows (matching owner-filter scaling) while the
  household ledger and historical monthly snapshots stay unchanged. Imported legacy partial/
  over-100 allocations are handled as documented in §3.4 but are best corrected through the
  strict ownership editor/API.
- MCP exposes asset serialization with `units`/`nav_paise`, `create_asset` units/NAV inputs
  and the `record_units_nav` write tool; general investment ledger entry tools and per-member
  sub-ledger endpoints remain REST-only.
