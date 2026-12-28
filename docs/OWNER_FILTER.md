# Global owner filter and shared business page

This document describes the household / family-member selector that applies across the app and
the business page that is always shared across all members.

## 1. Behaviour

- A single **Viewing: Household / <member> …** bar is rendered in `Layout` above every page
  (desktop and mobile). It is the only owner selector; the Dashboard no longer has a local one.
- **Custom views** (saved groups of members, e.g. "Me + Spouse") also appear as options in this
  bar after active members; selecting one requests `view_id=<id>` from the API for combined
  totals. Managed in Settings → Custom views; see `docs/CUSTOM_VIEWS.md`.
- The selected member or custom view is stored in `localStorage` key
  `wt.ownerFilter.<household_id>` (per household) and restored on navigation/reload (owner name
  for a member, `view:<id>` for a custom view). Choosing **Household** clears the entry.
- Active owners come from `GET /api/v1/owners` via `OwnerFilterProvider`. Settings dispatches
  `wt:owners-changed` when a member is added/deactivated, which reloads the list. If the selected
  member is deactivated or missing, the filter falls back to Household automatically.
- The filter applies to **Dashboard, Assets, Loans and Insurance**. It also drives new-record
  defaults: Add asset, Add loan and Add policy pre-select the selected member as owner
  (still editable, and Unassigned remains available).
- **Not filtered**: Settings (household management, owners, income, metal rates) and History
  (monthly snapshots and activity are household-level; History shows a note when a member filter
  is active). Activity on the Dashboard is household-level; the net-worth chart is hidden in a
  member view as before.
- Detail pages (`/assets/:id`, `/loans/:id`) always load the full record, not a scaled list view. Investment-account detail also shows derived per-member sub-ledgers scaled by the current split on read (`GET /assets/{id}/investment-ledger`); household totals stay full.

## 2. API owner parameters

| Endpoint | Behaviour with `?owner=<name>` |
|---|---|
| `GET /api/v1/networth?owner=` | Existing owner view: non-business assets at the member's `owner_allocations` share; business at their ledger capital; loans tagged to the member; income from that member's latest month. Now case-insensitive for allocation keys, business ledger owners and loan owners. |
| `GET /api/v1/loans?status=&owner=` | Only loans whose `owner` matches case-insensitively; unassigned loans excluded. Status filter still applies. |
| `GET /api/v1/insurance-policies?status=&owner=` | Only policies whose `owner` matches case-insensitively; unassigned excluded. |
| `GET /api/v1/assets?status=&owner=` | Owner-scoped list (see §3). |
| Any of the above with `view_id=<id>` | Custom view: members resolved from the saved view and combined (see `docs/CUSTOM_VIEWS.md`). `owner` and `view_id` are mutually exclusive (400 if both sent). |

Without `owner` or `view_id`, all endpoints return the household view of everything, including
unassigned records.

### Editing ownership splits

Asset detail shows the current ownership (each canonical owner and percentage, or
`Unassigned (not allocated to a family member)`) with an **Edit ownership** action. The edit
panel's **Ownership split** editor supports single or multiple owner rows with whole-number
percentages, Add family member, Remove, live total/remaining/over-100 feedback, client validation and a
single-row **Unassigned** option (plus Make unassigned for multi-owner splits); single-owner
editing remains a one-row Family member/Share form.

Backend updates use `PATCH /api/v1/assets/{id}` or the dedicated `GET/PATCH
/api/v1/assets/{id}/owners` (`{owner_allocations: {...}}` or direct owner-name mapping). Empty
`{}` = Unassigned; non-empty splits must reference existing household owners (ordered Unicode
casefold canonical names; existing active or inactive owners are accepted on create/update,
consistent with ledger/CSV resolution; the UI only offers active owners for new rows), with
unique positive whole-number integer percentages 1–100 totaling 100; duplicates, unknown/
cross-household owners, legacy ambiguous casefold-duplicate names, zero/negative/out-of-range
shares and wrong totals return 400, and fractional/string/boolean shares 422. Changes write `asset.owners_updated` and immediately change
owner-filter/custom-view net worth and asset lists because all of those are computed on read;
historical monthly snapshots are not rewritten. Household total is unchanged by a pure split
edit. Archived/sold assets can still have ownership metadata edited but remain excluded from
active totals. Business `owner_allocations` remains metadata only (owner view uses ledger
capital); loans and insurance policies have a single owner, not split percentages. See
`docs/API_AND_MCP.md#editing-an-assets-owner-split` and `tests/integration/test_asset_owner_splits_api.py`.

### Insurance owner

`insurance_policies.owner` (varchar(80), nullable) was added in migration `5483abce7074`.
`PolicyCreate`/`PolicyUpdate`/`PolicyOut` include `owner`; create and update validate the owner
through `resolve_owner_name` (canonical family-member name, case-insensitive; blank/null =
Unassigned). `PATCH` with `"owner": null` clears the owner. Add/Edit policy forms have a
"Family member" select; the list meta shows "for <owner>".

## 3. Owner-scoped assets list (G3A)

`GET /assets?owner=<name>` returns `AssetOut` rows valued at that member's share:

- **Non-business assets**: look up the member in `owner_allocations` (case-insensitive). Only
  assets with a positive share are returned. `current_value_paise` and `invested_paise` are
  rounded half-up to the member's percentage (e.g. 40% of a ₹2,00,000 asset → ₹80,000; invested
  scaled the same way). Other fields (name, category, full `owner_allocations`, details) are
  returned unchanged so links to the detail page still work.
- **Business assets**: walk `business_transactions` for that member. `current_value_paise` =
  their capital balance (`Σ investment + Σ reinvested profit − Σ capital_withdrawals`),
  `invested_paise` = their out-of-pocket investments, `valuation_on = null`. The asset is
  included only when their capital balance is > 0 (matching owner-filtered net worth). If they
  have withdrawn everything, open the business from the Household view or the Dashboard list.
- Rows are sorted by owner-scoped current value descending, then name.
- `GET /assets/{id}` remains the full record. In particular, clicking a business from a
  member-filtered Assets list opens the **shared business page** with the full company capital
  (all members), not just the member's share.

The backend helper is `services/assets.py::list_assets_for_owner`; the list route calls it for
both household (`owner` absent/blank) and member views.

## 4. Shared business page and Dashboard businesses

- `BusinessPanel` on `/assets/:id` always shows all members' ledger entries and the whole
  business's capital/totals. It has its own local **Member** filter for reading the statement
  (default "All members (whole business)"), independent of the global owner selector. The statement
  caption notes it is shared by all members. Clicking a business from Household or from any
  member-filtered list leads to this same full page.
- The **Assets** list links every row (including business) to `/assets/:id`.
- The **Dashboard** now has a **Businesses** section listing active businesses (Household: all;
  member view: only businesses where the member has a positive capital balance). Each row is a
  link to `/assets/:id`:
  - Household row: business total capital, meta "Shared capital account · all members".
  - Member row: the member's capital balance, meta "<Member>'s capital balance · open shared
    business page".
  This implements the household example: clicking **Demo Shop** on the Dashboard opens the shared
  Demo Shop page showing all members' investments.
- Owner-filtered net worth counts a business at the member's ledger capital; the household net
  worth uses the full capital balance (`assets.current_value_paise`).

## 5. Frontend files

- `apps/web/src/ownerFilter.tsx` — `OwnerFilterProvider` + `useOwnerFilter()`; fetches owners,
  persists selection per household, listens for `wt:owners-changed`, falls back to Household for
  inactive members.
- `apps/web/src/App.tsx` — wraps `Layout` with `OwnerFilterProvider` inside `RequireAuth`.
- `apps/web/src/components/Layout.tsx` — `OwnerBar` (Tabs) above `Outlet`.
- `apps/web/src/pages/Dashboard.tsx` — reads global owner; loads net worth/loans/sold/active
  assets with `owner`; no local tabs; Businesses section.
- `apps/web/src/pages/Assets.tsx` — `listAssets(status, owner)`, owner-aware subtitle, Add asset
  form `defaultOwner`.
- `apps/web/src/pages/Loans.tsx` — `listLoans('all', owner)`, stats/subtitle from filtered loans,
  Add loan form `defaultOwner`.
- `apps/web/src/pages/Insurance.tsx` — `listPolicies('all', owner)`, owner select in Add/Edit
  policy, owner in list meta, empty copy for member with no policies, `defaultOwner`.
- `apps/web/src/pages/History.tsx` — household-level note when a member filter is active.
- `apps/web/src/pages/Settings.tsx` — copy updated (owners appear in the global selector; no
  filtering of settings). Owner/income forms reload on `wt:owners-changed`.
- `apps/web/src/api.ts` — `listAssets(status, owner?)`, `listLoans(status, owner?)`,
  `listPolicies(status, owner?)`; Policy types include `owner`.

## 6. Tests and verification

- `tests/integration/test_capital_and_owners_api.py::test_global_owner_filters_assets_loans_and_insurance`:
  shared asset percentage scaling, owner-only assets, business ledger capital, exclusion of
  Priya-only/unassigned assets, detail endpoints staying full, business summary containing all
  owners, loan owner filter (case-insensitive, status + owner), policy owner create/validate/
  filter/reassign/clear.
- Existing `tests/integration/test_account_api.py::test_owner_creation_and_owner_filtered_networth`
  covers owner-filtered net worth. `test_networth_service.py` covers aggregation.
- `tests/integration/test_asset_owner_splits_api.py` covers editing splits on existing assets and
  the immediate owner-filter/custom-view/net-worth/list recalculation, validation, audit, bearer/
  CSRF isolation, archived behavior and JSON/CSV export-import compatibility.
- Headless Chromium (desktop + 390px mobile, 0 page errors): global bar present on
  loans/insurance/history/settings; owner selection persists across navigation and reload;
  Asha-filtered Assets shows only his four assets with his share (Demo Shop ₹1,00,000);
  Priya-filtered Assets shows her three assets (Demo Shop ₹50,000 in the list) but clicking
  Demo Shop opens the common page with ₹1,50,000 and both members' entries; Priya Dashboard
  balance sheet (Business ₹50,000, Stocks ₹36,000, Other ₹50,000, total assets ₹1,36,000) and
  Businesses row click opens the common page; Household/Asha dashboard values; History note;
  Loans and Insurance lists filter, new forms default to the selected owner, and policy owner
  edit to Unassigned removes it from the member's list.

## 7. Known limits

- Global filter does not filter the activity feed or monthly snapshots (no per-owner data in
  those tables). History shows a note.
- A member with zero capital in a business does not see that business in their Assets list; they
  can still open it from Household or the Dashboard Businesses section.
- Asset detail and loan detail ignore the filter by design (full record).
- Owner filter is a UI/client state; API consumers pass `owner` explicitly per request. MCP tools
  do not read the UI selection.
