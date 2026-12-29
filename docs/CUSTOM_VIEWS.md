# Custom views (saved groups of family members)

A **custom view** is a saved, named group of family members, for example "Me + Spouse" =
Asha + Priya. Picking it in the global Viewing bar shows their **combined** net worth,
assets, loans, insurance and income-based EMI ratio everywhere the global filter applies.

## 1. Behaviour

- Managed in **Settings → Custom views** (`/settings#views`): create (name + checkboxes for
  family members), edit (name/members), remove (with confirmation). A "Manage views" link in the
  global Viewing bar jumps to this section.
- Custom views appear as tabs in the global Viewing bar after active members (e.g.
  `Viewing  Household  Asha  Priya  Joint  Me + Spouse`). Selecting one is remembered in
  `localStorage` like a member filter (`wt.ownerFilter.<household_id>` stores `view:<id>`; plain
  stored owner names from earlier versions still work).
- If the selected view is removed (or missing), the selector falls back to **Household**. If a
  selected single member is deactivated, it also falls back to Household.
- The view filter applies to **Dashboard, Assets, Loans and Insurance**; Settings and History stay
  household-level (History shows the household-level note). It combines with the existing type
  filters (`/assets?category=real_estate`, `/loans?type=personal`) and status tabs.
- New asset/loan/policy forms default their owner to the selected member; for a custom view
  they default to Unassigned unless the view contains exactly one member.
- Detail pages remain full records. A business opened from a custom-view, a member-filtered or
  Household list is always the shared business page with **all** members' entries.

## 2. Data model & API

Table `custom_views` (migration `eb8fdacf889b`):

| Column | Type | Notes |
|---|---|---|
| `id` | int PK | |
| `household_id` | FK `households.id`, indexed | tenant scope |
| `name` | varchar(80) | trimmed; unique per household case-insensitively (enforced in service) |
| `members` | JSON list[str] | canonical owner names, unique, non-empty |
| `created_at` | timestamptz | |

Routes (`/api/v1`, session + CSRF like other writes):

| Method | Path | Body / result |
|---|---|---|
| `GET` | `/views` | list of `{id, name, members}` ordered by name |
| `POST` | `/views` | `{name, members: [names]}` → created view |
| `PATCH` | `/views/{id}` | `{name?, members?}` → updated view |
| `DELETE` | `/views/{id}` | remove view (members/records untouched) |

Validation (HTTP 400 unless noted): view name required/non-blank, ≤ 80 chars, unique per household
case-insensitively; at least one member; each member must exist in the household's owners
(`resolve_owner_name`, canonicalised, duplicates removed, blank entries ignored, unknown member →
"owner not found"). Unknown view id → 404 (another household's view is also 404). Audit actions:
`view.created`, `view.updated`, `view.removed`.

### View query parameter

`GET /networth`, `GET /assets`, `GET /loans` and `GET /insurance-policies` accept
`view_id=<id>` in addition to `owner=<name>` / status / type / category filters. Sending both a
non-blank `owner` and `view_id` returns 400 ("use either owner or view_id, not both"). The view is
resolved to its canonical member names by `services/views.py::view_members`; unknown view → 404.

Frontend API helpers: `listViews`, `createView`, `updateView`, `deleteView`; `netWorth(owner?,
viewId?)`, `listAssets(status, owner?, category?, viewId?)`, `listLoans(status, owner?, type?,
viewId?)`, `listPolicies(status, owner?, viewId?)`.

CSV export module `custom_views` columns are `id, name, members` (`members` is a compact JSON
array of canonical owner names). CSV import template columns are `name, members` (both
required); `name` follows the same trim/max-80/case-insensitive-uniqueness rule, and `members`
is a JSON array of existing household family member names (blank entries ignored, canonical
names resolved/deduplicated, at least one required). New views are created atomically; an
existing household view with the same case-insensitive name is skipped with a warning (members
are not changed), otherwise duplicate names within the same file are row errors.

## 3. Combined calculations for selected members (`owners`)

### Net worth (`services/networth.py::compute_net_worth(..., owners=[...])`)

- **Non-business assets**: sum the selected members' `owner_allocations` percentages
  (case-insensitive, only positive values) for each active asset; if the total share > 0, value =
  `round_half_up(current_value × share / 100)`, invested = same on `invested_paise`. Example:
  asset owned 30% Asha + 30% Priya + 40% Joint → the Asha+Priya view counts 60%;
  an asset owned 100% Joint is excluded.
- **Business assets**: sum `business_transactions` capital balances and out-of-pocket investments
  for the selected members (same ledger rules as owner view: investments + reinvested profit −
  capital withdrawals; contributed = investment amounts). Included when combined capital > 0.
- **Loans**: active loans whose `owner` is in the selected members (case-insensitive); unassigned
  and other members' loans excluded. Remaining total / principal / EMI aggregate normally.
- **Income**: sum of **each selected owner's latest recorded month** take-home (`_owner_latest_income`
  per member). Example: Asha's latest is Dec ₹50,000 and Priya's latest is Dec ₹30,000 →
  view income ₹80,000 even if another household member also has Dec income.
- **Asset lines**: categories are aggregated across the selected members; `share_pct` is relative
  to the selected view's total assets.
- **Household (no owner/view)** still sums everything including unassigned and other members.
- Single `owner=` behaviour is unchanged (now expressed as a one-member selection).
- All combined calculations read the current `assets.owner_allocations` live; correcting a
  split on an existing asset (`PATCH /assets/{id}` or `/assets/{id}/owners`) immediately changes
  view net worth/list values after the next read, while historical monthly snapshots stay as
  recorded. Split validation allows `{}` (Unassigned) or positive whole-number household-owner
  percentages totaling 100; see `docs/API_AND_MCP.md`.

### Asset list (`services/assets.py::list_assets_for_owner(..., owners=...)`)

- Non-business assets: sum selected owners' shares; include when > 0; scale current value and
  invested; category/status filters combine.
- Business assets: sum selected members' ledger capital/contributed investments; include when
  combined capital > 0; `valuation_on = null`.
- Rows sorted by view-scoped current value descending then name. Full record remains at
  `GET /assets/{id}`.
- `GET /loans?view_id=&status=&type=` filters by loans owned by selected members, then status/type.
- `GET /insurance-policies?view_id=&status=` filters by policies owned by selected members.
- Loans list / Insurance list UI keeps existing type filters and stats, now computed from the
  view-filtered data. Assets page totals strip uses the view-filtered rows.

## 4. UI details

- `apps/web/src/ownerFilter.tsx`: context now holds `owner | view | viewId | label |
  defaultOwnerName`, plus `views` (fetched from `/views`, reloads on `wt:views-changed` or
  `wt:owners-changed`). Storage: empty/Household, a member name, or `view:<id>`. Validation
  effects reset missing/invalid selections to Household.
- `apps/web/src/components/Layout.tsx`: `OwnerBar` options: Household, active owners, then views
  (`view:<id>` values); `Manage views` link to `/settings#views`.
- `apps/web/src/pages/Settings.tsx`: `CustomViewsSection` (`id="views"`): list of views with
  members, Edit/Remove, add/edit form (`#view-name`, `.owner-check` checkboxes, Add view / Save
  changes / Cancel). Members are kept in owner order; inactive owners already in a view remain
  selectable while editing. Hash navigation now scrolls to any section id (`#views`, `#agent`).
- Dashboard subtitle: `Showing <view name>: <member> + <member> combined`; Businesses list meta
  says `<view> combined capital · open shared business page`; net-worth chart hidden under any
  member/view filter.
- Assets/Loans/Insurance subtitles include `<view name> (<members joined by +>)`; Assets value
  caption appends `· <view name>`.

## 5. Worked example (verified in headless Chromium)

Household: Asha, Priya, Joint. Shared real estate ₹10,000 (30/30/40), A stocks ₹2,000,
J MF ₹1,000, Joint gold ₹500, unassigned cash ₹100, business Demo Shop ₹19,000 (A capital ₹11,000,
J capital ₹5,000, Joint capital ₹3,000). Loans: A personal ₹1,000, J shop ₹2,000, Joint gold
₹500, unassigned personal ₹250. Income Dec: A ₹50,000, J ₹30,000, Joint ₹20,000 (J also Nov
₹10,000).

View **Me + Spouse (Asha + Priya)**:

- Assets = 60% × ₹10,000 = ₹6,000 + ₹2,000 + ₹1,000 + business (₹11,000+₹5,000) = **₹25,000**.
- Invested = ₹5,400 + ₹1,500 + ₹800 + ₹15,000 = **₹22,700**.
- Liabilities = ₹1,000 + ₹2,000 = **₹3,000**; net worth = **₹22,000**.
- Balance sheet: Business ₹16,000 (64%), Real estate ₹6,000 (24%), Stocks ₹2,000 (8%),
  Mutual funds ₹1,000 (4%). Joint gold and unassigned cash excluded.
- Loan breakdown: Personal loans (1) ₹1,000, Shop loans (1) ₹2,000; no gold loans.
- Income = ₹50,000 + ₹30,000 = **₹80,000**.
- Assets list: Demo Shop ₹16,000, Shared plot ₹6,000, A stocks ₹2,000, J MF ₹1,000; with category
  Real estate → Shared plot ₹6,000 / invested ₹5,400.
- Loans list: J shop ₹2,000 + A personal ₹1,000; with type Personal → A personal only.
- Insurance: only A policy and J policy.
- Clicking Demo Shop still opens the shared business page showing full ₹19,000 and all members'
  entries (Asha, Priya, Joint).
- Editing the view to "Spouse" (Priya only) makes Dashboard show Priya's combined view:
  assets ₹9,000, liabilities ₹2,000, net worth ₹7,000, income ₹30,000; selection persists after
  reload. Removing the view falls back to Household (assets ₹32,600, liabilities ₹3,750, net worth
  ₹28,850).

## 6. Tests

- `tests/integration/test_views_api.py`: view CRUD/validation (name trim/duplicate/blank,
  members canonicalisation/dedupe/unknown/empty, 404 unknown view, delete), owner+view conflict
  400 across all endpoints, combined net worth and asset lines, per-owner latest income sum,
  combined asset list with category filter, combined loans with type filter, combined insurance,
  updated members/re-derived owner equivalence, view removed → 404.
- Existing owner/household net-worth and filter tests continue to pass.
- Headless Chromium (desktop + 390px mobile, 0 page errors): creation via Settings from "Manage
  views", selector tab appears without reload, combined Dashboard/Assets/Loans/Insurance,
  asset category + loan type filters under a view, shared business page all-member entries, edit
  view updates selector + reloads data, selection persists after reload, delete falls back to
  Household.

## 7. Known limits

- Members are stored by owner name (like assets/loans/income); renaming an owner in the owners
  API would not rewrite existing views (the owner rename UI is not built).
- Custom views are combinations of whole members; there is no per-view custom weight or
  exclusion of individual assets.
- Monthly snapshots/activity/history chart remain household-level.
- MCP tools still use household scope (no view_id parameter exposed in MCP tools yet).
