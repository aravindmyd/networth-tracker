# Credit Card Manager Design (`#299`, `#300`)

Status: **Revised draft (ready for design freeze)**

## 1. Goal

Provide a clean, self-hosted **Credit Card Manager** inside Wealth Tracker to track cards, monthly statement bills, bill splits (personal vs. reimbursable shares), credit utilization, annual fee waivers, and due-date reminders using the existing **Needs attention**, **bell notifications**, and **daily reminder email** pipeline.

The core workflow is intentionally lightweight for monthly review: open the page at the start of the month, enter each card's statement amount, split any shared/reimbursable spend to see **Own pocket**, record which app you paid with, and mark the bill **Paid**.

## 2. How this integrates with existing Wealth Tracker modules

| Existing module | Integration |
| --- | --- |
| **`upcoming.py` / `Needs attention` / Bell / Email** | Surfaces unpaid and overdue credit card bills (`kind='credit_card_bill'`) alongside EMIs, insurance premiums, and loan maturities. |
| **Household family members (`owners`)** | Bill splits dynamically reference existing household family members plus an `Others` bucket for external reimbursable spend. |
| **Dashboard `Total liabilities`** | Opt-in household setting to include unpaid billed statement amounts in net-worth liabilities (default: off). |
| **Cash Transaction Ledger (`#34`)** | Optional link when marking a bill paid to record a matching `withdrawal` entry in the selected bank account. |
| **Expense Tracking (`#297`)** | Individual expenses may optionally tag `payment_method='credit_card'` and a `credit_card_id`. No forced reconciliation is required between individual swipes and monthly statements; paying a bill is never double-counted as an expense. |
| **Activity log & Backup** | Logs `credit_card.created`, `credit_card.updated`, `credit_card_bill.saved`, `credit_card_bill.paid`. JSON/full-backup exports include `credit_cards` and `credit_card_bills` (with splits, reimbursed flags, notes and portable asset references); CSV exports cover both modules without password columns. Encrypted statement passwords are excluded from activity logs, list responses, MCP responses, and unencrypted exports. |

## 3. Data model (proposed Alembic migration)

All amounts are integer paise (`BigInteger`). All rows are scoped to `household_id`.

### `credit_cards`

| Column | Type | Required | Notes |
| --- | --- | --- | --- |
| `id` | `Integer` PK | Yes | |
| `household_id` | `Integer` FK(`households.id`), indexed | Yes | |
| `name` | `String(120)` | Yes | Card display name |
| `issuer` | `String(80)`, nullable | No | Issuing bank or institution |
| `last4` | `String(4)`, nullable | No | Display identifier only (never store full card number or CVV) |
| `owner` | `String(80)`, nullable | No | Primary household family member |
| `credit_limit_paise` | `BigInteger`, nullable | No | For utilization % |
| `statement_day` | `Integer`, nullable | No | `1..31` (clamped to month end for shorter months) |
| `due_day` | `Integer` | Yes | `1..31` (clamped to month end) |
| `annual_fee_paise` | `BigInteger`, default `0` | No | |
| `fee_waiver_spend_paise` | `BigInteger`, nullable | No | Annual spend threshold for fee waiver |
| `fee_renewal_month` | `Integer`, nullable | No | `1..12` |
| `statement_password_enc` | `Text`, nullable | No | Encrypted at rest (key derived from `WT_SECRET_KEY`); never returned in list responses, logs, MCP, or unencrypted exports |
| `notes` | `String(500)`, nullable | No | Optional card notes or reward summary |
| `status` | `String(20)`, default `'active'` | Yes | `active`, `closed` |
| `closed_on` | `Date`, nullable | No | Set to the business date (Asia/Kolkata) when moving `active` to `closed`; cleared on reopen; closing again records the new date. Existing closed rows may have no date. |
| `created_at` | `DateTime(timezone=True)` | Yes | |

### Security rules for `statement_password_enc`

- Full card numbers (PAN), CVV, PIN, and banking login passwords are **never** stored.
- If a user optionally stores a **PDF statement password**, it is encrypted at rest using authenticated encryption (`Fernet`, key derived via HKDF/SHA-256 from `WT_SECRET_KEY`).
- It is only decrypted and returned via a dedicated session-cookie-only endpoint (`GET /api/v1/credit-cards/{id}/statement-password`) with `Cache-Control: no-store`, never from agent tokens, MCP, list endpoints, or activity logs.

### `credit_card_bills`

| Column | Type | Required | Notes |
| --- | --- | --- | --- |
| `id` | `Integer` PK | Yes | |
| `household_id` | `Integer` FK(`households.id`), indexed | Yes | |
| `credit_card_id` | `Integer` FK(`credit_cards.id`), indexed | Yes | |
| `billing_month` | `String(7)` | Yes | `YYYY-MM`, unique per card |
| `statement_date` | `Date`, nullable | No | |
| `due_date` | `Date`, indexed | Yes | Auto-computed from `statement_day`/`due_day`, editable |
| `statement_amount_paise` | `BigInteger` | Yes | `>= 0` (`₹0` allowed and treated as no due) |
| `paid_amount_paise` | `BigInteger`, default `0` | Yes | Supports full or partial payment |
| `paid_on` | `Date`, nullable | No | |
| `paid_via_app` | `String(80)`, nullable | No | Payment app label (e.g., bank app, UPI app, bill-pay app) |
| `paid_from_asset_id` | `Integer` FK(`assets.id`), nullable | No | Optional linked bank account (`#34`) |
| `status` | `String(20)`, default `'unpaid'` | Yes | `unpaid`, `partial`, `paid` |
| `note` | `String(500)`, nullable | No | |
| `created_at` | `DateTime(timezone=True)` | Yes | |

Unique constraint: `(credit_card_id, billing_month)`.

### `credit_card_bill_splits`

Replaces hardcoded name columns with dynamic, household-scoped splits:

| Column | Type | Notes |
| --- | --- | --- |
| `id` | `Integer` PK | |
| `bill_id` | `Integer` FK(`credit_card_bills.id`), indexed | Cascade delete |
| `member_label` | `String(80)` | Family member name or `Others` |
| `amount_paise` | `BigInteger` | Must be `> 0`; sum of splits cannot exceed `statement_amount_paise` |
| `reimbursed` | `Boolean`, default `False` | Toggle tracking whether the share has been paid back |
| `note` | `String(200)`, nullable | |

Auto-computed on read (never stored stale):
- **`own_pocket_paise = statement_amount_paise - sum(split.amount_paise)`**

## 4. Billing cycle & reminder math

- Month-end clamping: if `statement_day` or `due_day` is `29..31` in a shorter month, clamp to the last valid day of that month.
- If `statement_day` is set and `due_day <= statement_day`, default `due_date` rolls into the following calendar month.
- When `statement_amount_paise == 0`, default status may be saved directly as `paid` (no due).
- **Utilization %:**
  - Per card: `unpaid_amount_paise / credit_limit_paise`
  - Household total: `sum(unpaid_amount_paise) / sum(credit_limit_paise)` across active cards with a limit.
- **Reminders (`upcoming.py`):**
  - Overdue unpaid bills appear first in red.
  - Upcoming unpaid bills within 7 and 30 days appear in `Needs attention`, bell popover, and daily email digest.
  - Marking a bill `paid` immediately clears it from reminders.

## 5. UI layout (aligned with `docs/DESIGN_GUIDE.md`)

- **Sidebar:** Under `SPENDING` group -> `Credit cards` (`/credit-cards`).
- **Header:** billing month stepper with human month label (`December 2026`), separate Month (`January`–`December`) and Year dropdowns (dynamic year range plus any years present in loaded bills), `Current month` button (shown when viewing any month other than the current household month, restoring focus to the Month dropdown on activation), and `+ Add card`.
- **Zero-card empty state:** when no cards exist, show only the header and a single onboarding empty state; zero-valued summary tiles and tabs are hidden, and no misleading `All bills paid` hint is shown.
- **Summary cards (4 top-aligned `StatCard`s):**
  1. `Unpaid bills` (red if `> 0`, blue if `₹0`; hint: `N bills pending`, includes carried-over earlier-month bills; `No unpaid bills` when clear)
  2. `Own pocket` (blue; total household share across the selected month's bills)
  3. `Total limit` (blue; hint: `N active cards`)
  4. `Utilization` (blue `< 30%`, amber `30-50%`, red `> 50%`; computed from all outstanding unpaid/partial bills across active cards through the selected month, including carried-over balances, and labelled `All outstanding`)
- **Tabs:** `Bills due (pending count)` | `All cards` | `Fee waivers` | `Closed` (shortened on mobile to `Bills` | `Cards` | `Waivers` | `Closed` so all four fit comfortably on 390px). The `Bills due` count matches the pending-bill summary, not the number of monthly rows.
- **Carried-over bills (P1):** prior billing months' unpaid/partial bills stay visible in `Bills due` until paid, are included in `Unpaid bills`, pending count and utilization, and show a prominent notice above the tabs (`₹X unpaid from earlier months`, source months, and `Review bills` when on another tab). Each carried-over row is tagged with its source month and keeps Mark paid, Edit bill and menu actions; editing uses the bill's own billing month.
- **Bills table (monthly workflow):**
  - 7 columns: `Card`, `Due date`, `Statement` (with `Stmt <date>` and partial paid amount folded as sub-lines), `Splits` (chip per member/`Others` with reimbursed toggle), `Own pocket`, `Status` (with `via <app>` folded as a sub-line), `Action` (`Mark paid` / `Enter bill` + `⋮` aligned on one horizontal line).
  - Sortable headers for `Card`, `Due date`, `Statement` (sorts by statement date), and `Status` use accessible buttons with `aria-sort`, ascending/descending toggles, and a visible sort indicator. Before a header is chosen the default order is unpaid/partial bills first, then due date. Status sorting groups Overdue, Partial, Unpaid, Paid, No bill; paid bills never count as overdue.
  - Mobile has a compact sort control (`Urgency (default)`, due/statement date, card, status) and both desktop and mobile expose `Clear sort` to return to the default urgency order. The All cards tab has the same sort control (including Issuer and Renewal sorting) on both desktop and mobile.
  - Clicking the card name opens the stats modal directly (no duplicate stats icon button), and `View stats` remains available in the action menu. Accessible names read `ending in NNNN` instead of masked bullets.
  - Mobile All cards cards omit the redundant `Active` badge, keep `Edit card` + `⋮` aligned in a single-divider footer, and move `Reveal PDF password` into the card row menu (showing a compact inline revealed strip only when revealed).
  - The Due date is shown explicitly in the desktop table and mobile cards. Unpaid/partial bills due in fewer than 7 days (`daysUntil < 7`, including overdue and today) render with red `cc-due-urgent` styling plus a relative due label (for example `Due in 3 days`) so urgency is never conveyed by color alone. Paid bills are never marked urgent.
  - Inline or sheet editor lets you set statement amount, add/remove splits, choose `Paid via app`, optionally link a bank account, and mark `Paid`.
- **All cards table:** 6 streamlined columns: `Card` (`name` + `••last4`, with `Issuer · Owner` as a sub-line), `Limit`, `Stmt / Due day`, `Annual fee` (with `Renews <month>` as a sub-line), `PDF password` (click-to-reveal encrypted statement password when set), `Actions` (compact `Edit card` button + `ActionMenu` aligned on one horizontal line). The redundant `Status` column is removed on the active tab (kept with closed date on the **Closed** tab). `Card`, `Limit`, `Stmt / Due day`, and `Annual fee` headers are sortable directly, and the toolbar `Sort` select exposes all sort options including `Issuer` and `Renewal`. A **Columns** popover toggles visibility of optional columns (`Limit`, `Stmt / Due day`, `Annual fee`, `PDF password`) with `localStorage` persistence while keeping `Card` and `Actions` always accessible. When at least one active card has a saved statement PDF password, a `Show passwords` / `Hide passwords` toggle (`aria-pressed`) at the top of the **All cards** tab reveals or hides all passwords across visible rows using `GET /api/v1/credit-cards/{id}/statement-password`; clicking `Show passwords` also ensures the `PDF password` column is visible. Decrypted values are kept only in transient component state and cleared immediately on hide, tab change, editor open, or unmount (never persisted or logged). Each row keeps its visible `Edit card` action (accessible name `Edit card <name>` or `Edit card <name>, ending in NNNN`) with a 40px target, opening the prefilled card sheet.
- **Card stats modal:** Clicking a card name, the 40px stats icon button, or `View stats` opens a centered desktop modal (max-width 720px, max-height `min(80vh, 720px)`) with a sticky header showing card name/accessible `ending in NNNN`, owner, issuer and status (including closed date), plus a scrollable body. On mobile it is a full-height dialog with sticky header and tabs, safe-area padding and background scroll lock. Focus is trapped, Escape/backdrop/Close dismiss, focus returns to the trigger, body scroll locks, and each open resets to the default `Spending history` tab at scroll top.
  - **Header edit action:** The sticky header includes an `Edit card` button (accessible name `Edit card <name>` or `Edit card <name>, ending in NNNN`) that closes the stats modal and opens the prefilled edit sheet. Saving reloads cards and bills, shows `<name> updated.`, and restores focus after the refreshed list arrives to a visible stats trigger, card Edit trigger, header `Add card` or main content fallback (rather than a detached trigger). Cancel and Escape restore focus to the visible stats trigger without changing data.
  - **Tabs:** proper `tablist`/`tab`/`tabpanel` semantics with roving tabindex and Left/Right/Home/End keys. Labels are `Spending history` (default) and `Card details`; switching tabs resets body scroll to the top.
  - **Spending history:** prominent `Total billed` (sum of monthly statement amounts; excludes payments and logged expenses) with hint, compact 2-column mobile / 3-column desktop secondary metrics (YTD, average statement, paid, outstanding, splits, own pocket), hiding the duplicate YTD tile when it equals Total billed. Monthly breakdown is newest-first with human month labels (`Dec 2026`), statement amount, status/paid info, own pocket and a `View month` action that sets the page billing month and closes the modal; focus moves to that card's visible stats trigger in the selected month, falling back to main content if no trigger remains. Closed cards stop at their closure month and show the closed note (bills after the closure month are excluded from totals and history); active/closed cards with no bills show a focused empty state (`Enter bill` only for active cards) instead of misleading totals.
  - **Card details:** plain read-only `dl` grid with issuer, owner, status including closed date, credit limit, statement day, due day, annual fee, fee renewal, fee waiver target and notes. The PDF password reveal is not shown in the stats modal; it stays on the All cards row.
- **Closed tab:** Shows `Closed <date>` when `closed_on` is recorded (desktop, mobile, and stats modal header/details). In month-scoped `Bills due` views, closed cards remain visible in billing months strictly prior to their closure month (`billing_month < closed_on.slice(0, 7)`) and are hidden from their closure month onward (while carried-over unpaid bills remain surfaced until paid). Reopening clears `closed_on`; closing again stamps the new business date. Closed cards also expose visible `Edit card` actions in the middle `Edit` column on the desktop table (with `ActionMenu` on the far right) and in mobile cards, with the same card-specific accessible labels and 40px mobile targets.
- **Card confirmations:** Close card, delete card and delete bill confirmations use a true modal dialog via the shared `Sheet` default variant/modal stack (centered overlay on desktop, bottom sheet on mobile) rather than an inline `ConfirmPanel` at the top of the page. The dialog has `role="dialog"`, `aria-modal="true"`, heading focus on open, focus trap, Escape/Cancel/backdrop dismissal, busy labels and disabled actions/buttons during requests (Escape and backdrop clicks are ignored while busy), inline request errors, and focus restoration to the trigger (or main content when the affected row is removed). Close card keeps the explanatory copy that closed cards move to the Closed tab and past bills remain intact, records `closed_on`, moves the card to Closed, shows the moved notice, and reloads cards and bills. Saving a card edit that changes active/closed status also restores focus after the refreshed list arrives instead of leaving it on a removed row.
- **Expenses integration:** In the `/expenses` Add/Edit Expense sheet, the credit card select offers active cards only for new expenses. Users can choose a **Default card** in **Credit cards > All cards** (persisted in `localStorage` under `wt_cc_default_card_id_v1`, with a `Default` badge on that card); switching payment method to `Credit card` on a new expense pre-selects that active default card. If the default card is closed or deleted, the stale preference is cleared and new expenses fall back to no card selected. When editing a historical expense already linked to a closed card, that single linked closed card remains as an option marked `(closed)` so saving preserves the existing link.
- **Fee waivers tab:** Annual fee, renewal month, billed spend YTD, progress toward waiver target, and a per-row/card `Edit` action (accessible name `Edit fee waiver for <card name>`) that opens the prefilled card editor with an `Annual fee and waiver` section. Saving reloads cards and bills so waiver progress stays current, shows the updated notice, and restores focus to the triggering Edit control; if the edit removes the card from the tab (fee and target cleared or card closed), focus falls back to the header `Add card` button. The fee-waiver Edit action stays distinct from the card `Edit card` actions.
- **CSV import:** Optional generic CSV importer with column mapping and preview before saving.

## 6. Phased implementation plan (after freeze)

1. **PR 1 (Schema + Backend):** Alembic migration (`credit_cards`, `credit_card_bills`, `credit_card_bill_splits`), encrypted statement password helper, billing-cycle date helpers, CRUD + split validation + mark-paid service, REST routes, OpenAPI/TS generation, unit + integration tests.
2. **PR 2 (Notifications integration):** Wire unpaid/overdue bills into `upcoming.py`, bell popover, and daily reminder email digest.
3. **PR 3 (Credit Cards UI):** `/credit-cards` page, 4 stat cards, monthly stepper, `Bills due` / `All cards` / `Fee waivers` / `Closed` tabs, Add/Edit card sheet, bill split editor, `Mark paid` flow with `paid_via_app`, mobile card layout.
4. **PR 4 (CSV Import & Optional Liabilities Toggle):** Generic CSV import preview/commit + optional Settings toggle to include unpaid billed balance in Dashboard `Total liabilities`.
