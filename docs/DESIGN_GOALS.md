# Financial Goals Design (`#312`)

Status: **Draft (ready for design freeze)**

## 1. Goal

Provide a lightweight **Financial Goals** module inside Wealth Tracker so households can define target corpus amounts with optional target dates, link them to existing assets or asset categories, and track funding progress, remaining gaps, and required monthly contributions in one place.

## 2. How this integrates with existing Wealth Tracker modules

| Existing module | Integration |
| --- | --- |
| **`assets`** | Goal progress is derived dynamically from active `assets` (`status = 'active'`) linked directly by `asset_id` or matched by `category`. Sold or archived assets do not inflate current funding. |
| **`owners`** | Goals carry an optional `owner` label matching a household family member (`NULL` means shared household goal). Owner-scoped asset values respect each asset's `owner_allocations` percentages. |
| **`custom_views` (Views)** | The `/goals` page respects the global header `owner` / `view_id` scope selector so households can filter goals and linked asset values by member or saved view. |
| **`monthly_snapshots`** | Goal definitions remain current-state targets; historical net-worth snapshots are unchanged. Future trend charts can optionally compare goal targets against `monthly_snapshots` totals without altering snapshot storage. |
| **`docs/DESIGN_GUIDE.md`** | Uses the existing design tokens, top-aligned `StatCard`s, progress bars, `Sheet` drawer for add/edit, and `ConfirmPanel` for destructive removal. |
| **Activity log & Backup** | Records `goal.created`, `goal.updated`, and `goal.removed`. Full backup / JSON export includes `goals` and `goal_links`. CSV export uses the `goals` module with columns `id, name, target_amount_paise, target_date, owner, status, notes, sort_order, links`, where `links` is a compact JSON array of `{link_type, asset_id, asset_name, category, allocation_pct}`; CSV import template omits `id` and resolves asset links by portable case-insensitive `asset_name` (fallback `asset_id` within the household, `asset_name` authoritative), validates categories/allocation 1–100 and the active-goal asset overlap guard, upserts existing case-insensitive names with full link replacement, and writes one `import.completed` event. |

## 3. Data model (proposed Alembic migration)

All monetary amounts are integer paise (`BigInteger`). All rows are scoped to `household_id`.

### `goals`

| Column | Type | Required | Notes |
| --- | --- | --- | --- |
| `id` | `Integer` PK | Yes | |
| `household_id` | `Integer` FK(`households.id`), indexed | Yes | |
| `name` | `String(120)` | Yes | Short display title (e.g., `Emergency fund`, `Home down payment`) |
| `target_amount_paise` | `BigInteger` | Yes | Check constraint: `> 0` |
| `target_date` | `Date`, nullable | No | Optional completion target date |
| `owner` | `String(80)`, nullable | No | Optional family member name; `NULL` = shared household goal |
| `status` | `String(20)`, default `'active'` | Yes | `active`, `achieved`, `paused`, `archived` |
| `notes` | `String(500)`, nullable | No | Optional context or assumptions |
| `sort_order` | `Integer`, default `0` | Yes | Manual ordering in `/goals` |
| `created_at` | `DateTime(timezone=True)` | Yes | Server default `now()` |
| `updated_at` | `DateTime(timezone=True)` | Yes | Server default `now()`, updated on write |

### `goal_links`

Links either a specific asset (`link_type='asset'`) or an entire asset category (`link_type='category'`) to a goal.

| Column | Type | Required | Notes |
| --- | --- | --- | --- |
| `id` | `Integer` PK | Yes | |
| `household_id` | `Integer` FK(`households.id`), indexed | Yes | Matches parent goal's household |
| `goal_id` | `Integer` FK(`goals.id`), indexed | Yes | `ON DELETE CASCADE` |
| `link_type` | `String(16)` | Yes | `'asset'` or `'category'` |
| `asset_id` | `Integer` FK(`assets.id`), nullable, indexed | No | Required when `link_type='asset'`, `NULL` otherwise; `ON DELETE CASCADE` |
| `category` | `String(40)`, nullable | No | Required when `link_type='category'`, `NULL` otherwise (matches `assets.category`) |
| `allocation_pct` | `Integer`, default `100` | Yes | Check constraint: `1..100` (percentage of the asset or category assigned to this goal) |
| `created_at` | `DateTime(timezone=True)` | Yes | Server default `now()` |

Constraints:
- Check constraint `ck_goal_links_target`: `(link_type = 'asset' AND asset_id IS NOT NULL AND category IS NULL) OR (link_type = 'category' AND category IS NOT NULL AND asset_id IS NULL)`.
- Check constraint `ck_goal_links_allocation_pct`: `allocation_pct >= 1 AND allocation_pct <= 100`.
- Partial unique index on `(goal_id, asset_id)` where `asset_id IS NOT NULL`.
- Partial unique index on `(goal_id, category)` where `category IS NOT NULL`.

## 4. Progress math & zero double-counting rules

All calculations run server-side from live `assets` rows in integer paise (rounded to the nearest paisa where division is required).

### Zero double-counting rules

1. **Deduplication within a single goal:** An active asset matched by both a direct `asset` link and a `category` link on the *same* goal is counted **once**, using the direct `asset` link's `allocation_pct` (explicit overrides category).
2. **Preventing over-allocation across goals (recommended guard):** Across all `active` goals in the same household, the sum of explicit `asset`-link `allocation_pct` values for a single `asset_id` cannot exceed `100%` (returns HTTP `409 Conflict` with the conflicting goal names). If an asset is matched only via a `category` link, each goal reads its own `allocation_pct` and the API returns an `overlapping_asset_ids` warning list when total effective allocation across active goals exceeds `100%`.
3. **Owner and view scope:** When filtered by `owner` or `view_id`, each asset's `current_value_paise` is first scaled by the matching share from `owner_allocations` before applying the link's `allocation_pct`.

### Progress formulas

For each goal evaluated on reference date `today` (in the household's configured timezone):

- **Current amount:**
  `current_paise = sum(round(scoped_asset_value_paise * effective_allocation_pct / 100))` across deduplicated active linked assets.
- **Progress percentage:**
  `progress_pct = round(current_paise * 100 / target_amount_paise, 1)` (may exceed `100.0` when overfunded; progress bar fill is clamped visually to `100%`).
- **Remaining gap:**
  `remaining_paise = max(0, target_amount_paise - current_paise)`.
- **Months left** (when `target_date` is set):
  - If `target_date <= today`: `months_left = 0`.
  - Otherwise: `months_left = max(1, (target_date.year - today.year) * 12 + (target_date.month - today.month) + (1 if target_date.day > today.day else 0))`.
- **Simple required monthly contribution** (when `target_date` is set):
  - If `remaining_paise == 0`: `required_monthly_paise = 0`.
  - If `months_left == 0` and `remaining_paise > 0`: `required_monthly_paise = NULL` (goal is past due; UI displays `Past due`).
  - Otherwise: `required_monthly_paise = ceil(remaining_paise / months_left)`.
  - Note: Phase 1 uses a simple straight-line calculation (no assumed investment return rate) so numbers remain transparent and deterministic.

### Summary rollups

- `total_target_paise`: sum of `target_amount_paise` across active goals in scope.
- `total_current_paise`: sum of unique active asset value attributed across active goals in scope (each asset capped at 100% of its scoped value in the rollup so summary totals never double-count).
- `total_remaining_paise`: sum of `remaining_paise` across active goals.
- `total_required_monthly_paise`: sum of non-null `required_monthly_paise` across active goals with remaining gaps and future target dates.

## 5. UI layout (aligned with `docs/DESIGN_GUIDE.md`)

- **Sidebar:** Add `Goals` (`/goals`) inside the **`Wealth`** sidebar group (after `Businesses`), and add `Add goal` to the mobile quick-add sheet (`QUICK_ADD_ITEMS` -> `/goals?new=1`).
- **Header:** Shared `PageHead` with title `Goals`, subtitle `<Scope> · N active goals`, and the primary `Add goal` button (`IconPlus`, focus-return target for the add sheet).
- **Summary cards (4 top-aligned `StatCard`s in `.summary-cards summary-cards-4 goal-summary`):**
  1. `Target corpus` (blue; value `formatInrSummary`, hint `N active goal(s)`, singular aware).
  2. `Funded` (green; hint `<pct>% of target`).
  3. `Remaining gap` (amber when `> 0`, green when `0`; hint `Across active goals` or `All targets funded`).
  4. `Required / month` (blue; hint `Simple monthly pace`).
  - Before summary data resolves, values show `…` with a hint of `Loading…`; if the summary request fails while the list succeeds, values show `…` with a hint of `Not available` so the list remains usable and zero values never flash.
- **Status filter pills:** `Active` | `Achieved` | `Paused` | `Archived` (default `Active`) in a `.goal-filters` row below the summary cards. The pills use the shared `.pills`/`.pill` styles, wrap at narrow widths and keep 40px mobile targets.
- **Overlap warning:** When the API returns `overlapping_asset_ids`, a `.notice notice-warn goal-overlap-notice` message appears after the filters and before the list. The warning explains the issue in text and uses the warning border, soft fill and text tokens.
- **Goal list / cards:** A single-column stacked list (`ul.goal-list` with `article.goal-card` items) ordered by priority/sort order. Each card shows:
  - Header: goal name (`h2`), owner or `Shared household` with icon, `Target <short date>` or `No target date` with icon, status pill (`Active`, `Achieved`, `Paused`, `Archived`), optional `Past due` pill, and 40x40 Edit and Remove icon buttons with accessible names that include the goal name.
  - Progress: exact funded and target amounts (`Money` + `formatInr`), exact `% funded` text (including over-100%), and an 8px progress meter clamped to 0..100 for width with `role="progressbar"` and exact `aria-valuetext`.
  - Metrics: `Remaining` (`Fully funded` in positive tone when zero), `Required / month` (`None` or `Not set` when unavailable), and `Time left` (`No deadline`, `0 months left` for past due, or `N months left`).
  - Links footer: `Funded by` followed by asset or category chips with allocation percentages. Category links use title-case labels, missing assets read `Inactive or unavailable asset`, long names wrap inside chips, and goals without links show `Not linked to any assets yet`.
- **States:** Initial load shows only `Loading goals…`; initial failure shows `ErrorBlock` with `Try again` (reloads both list and summary). Once loaded, summary cards and filters stay visible while a tab switch loads or errors; filtered empty states use a `.card.empty-card` wrapper and only the active tab offers the primary `Add goal` action. Other tabs offer `Show active goals`.
- **Add / Edit goal sheet (`FormSheet` side sheet, `.goal-form`):** Fields use `.form-grid`: `Name` (full width), `Target amount (₹)`, `Target date`, `Owner` (active members plus an inactive fallback when editing an existing inactive owner), `Status`, and full-width `Notes`. Field-level validation lives in `apps/web/src/goals.ts` and covers required name, positive target amount, link target selection, whole-number allocation from 1 to 100 and duplicate link rows. Inline errors render under each field with `aria-invalid` and `aria-describedby`; `FormErrorSummary` shows a compact count or the server error, focus moves to the first invalid field, and server errors keep the sheet open with entered values retained.
- **Funding links editor:** A labelled `Funding links` section with a hint, `Add link` button (disabled when no active assets exist) and one row per link (`Type`, `Asset` or `Category`, `Allocation %`, remove button). Desktop rows use a `96px minmax(0, 1fr) 88px 40px` grid with the remove button aligned to the input top; at `<= 560px` rows stack Type and Target full width with Allocation and Remove sharing the last row. Changing type resets that row's target and clears its target error.
- **Remove confirmation:** Inline danger `ConfirmPanel` (`Remove this goal?`) with `Remove goal` and `Cancel`. Escape restores focus to the Remove trigger; a successful removal focuses the first remaining goal Edit button, or the header `Add goal` button when the list is empty.
- **Responsive rules:**
  - `<= 1024px`: summary cards use 2x2 columns (shared `.summary-cards-4` rule).
  - `<= 768px`: summary labels keep a two-line min-height so values share a baseline; form grid fields stack to one column; card metrics stay 3 columns.
  - `<= 560px`: funding link rows stack to two columns and three visual rows; `Add link` becomes full width.
  - `<= 520px`: filter spacing tightens, card names use 16px, and metrics use 2 columns with `Time left` spanning full width.
  - Reduced-motion preference disables progress and icon button transitions.

## 6. API routes

All endpoints live under `/api/v1`, require household auth, and follow existing error and activity-log conventions:

| Method & Path | Purpose |
| --- | --- |
| `GET /api/v1/goals?status=&owner=&view_id=` | List goals in scope with computed progress fields, linked targets, and overlapping-asset warnings. |
| `GET /api/v1/goals/summary?owner=&view_id=` | Return top-level rollup totals for `StatCard`s. |
| `GET /api/v1/goals/{id}` | Retrieve a single goal with progress breakdown per linked asset. |
| `POST /api/v1/goals` | Create a goal and its initial `goal_links` in one transaction. |
| `PATCH /api/v1/goals/{id}` | Update goal fields and optionally replace `goal_links`. |
| `DELETE /api/v1/goals/{id}` | Delete a goal (cascades `goal_links`). |

## 7. Phased PR plan (after design freeze)

1. **PR 1 (Schema + Backend):**
   - Alembic migration adding `goals` and `goal_links` with constraints and indexes.
   - SQLAlchemy models in `src/wealthtracker/models.py`.
   - Progress service computing deduplicated current amounts, gaps, months left, and required monthly contributions with owner/view scoping.
   - REST endpoints under `/api/v1/goals`, activity log events, backup/export inclusion, OpenAPI regeneration, and unit/integration tests covering edge cases (direct + category overlap, >100% conflict, past-due date, zero-remaining, sold assets excluded).
2. **PR 2 (Goals UI):**
   - Add `Goals` to `NAV_GROUPS` (`wealth` group) and `QUICK_ADD_ITEMS` in `apps/web/src/navigation.ts`, register `/goals` route and icon.
   - Build `/goals` page with 4 top-aligned `StatCard`s, progress bars, status filter pills, Add/Edit `Sheet` with link editor, `ConfirmPanel` deletion, and mobile-responsive layout.
   - Add frontend tests and verify screenshots against `docs/DESIGN_GUIDE.md`.
