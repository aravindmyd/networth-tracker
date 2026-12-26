# Wealth Tracker design guide

Version 2.0 · clean, compact household-wealth UI inspired by Zerodha's simplicity.

## Design principles

- **Background:** pure white (`#FFFFFF`).
- **Primary blue:** `#387ED1`.
- **Text:** dark charcoal (`#222222`).
- **Secondary text:** muted grey (`#777777`).
- **Borders:** light grey (`#EAEAEA`).
- **Positive values:** green (`#15945C`).
- **Negative values:** red (`#D14343`).
- **Cards:** minimal 1px borders, 8px radius, no unnecessary shadows.
- **Typography:** Inter, compact and readable, with tabular numerals for money.

## Tokens

| Token | Value | Use |
| --- | --- | --- |
| `--bg` | `#FFFFFF` | Page and surface background |
| `--primary` | `#387ED1` | Primary buttons, active navigation, links, focus, charts |
| `--primary-soft` | `#EAF3FD` | Active nav fill, icon tiles, selected states |
| `--text` | `#222222` | Headings, figures, body copy |
| `--muted` | `#777777` | Labels, metadata, dates, helper text |
| `--border` | `#EAEAEA` | Cards, tables, inputs and dividers |
| `--positive` | `#15945C` | Gains and positive change |
| `--negative` | `#D14343` | Losses, liabilities, overdue reminders, destructive actions |
| `--warning` | `#8A5A00` | Stale valuation warning text (badge and detail note) |
| `--warning-soft` | `#FFF4E5` | Stale valuation badge/note fill |
| `--warning-border` | `#F0D3A6` | Stale valuation badge/note border |

The theme lives in `apps/web/src/theme.css` and is loaded after the legacy base stylesheet.

## Component standards

| Component | Standard |
| --- | --- |
| Sidebar | 220px desktop; hidden on tablet/mobile with bottom navigation |
| Header | 56px, sticky; household selector, search (`Cmd/Ctrl+K`), notifications bell, avatar |
| Content max width | 1440px |
| Page padding | 24px desktop / 16px mobile |
| Cards | 8px radius, 1px `#EAEAEA` border, white fill |
| Inputs | 40px height, 8px radius, 1px border, blue focus ring |
| Tables | Compact 48px rows, light header strip, right-aligned figures, overflow menus |
| Filter chips | Rounded pills; active pill is solid blue with white text |
| Tabs | Underlined section tabs; active tab is blue with a 2px underline |
| Summary cards | Small blue/red/green icon tile, muted label, bold tabular figure |
| Breakpoints | 768px (mobile cards and 16px padding) and 1024px (mobile shell) |
| Motion | 100–120ms response to interaction; respect `prefers-reduced-motion` |

## Page coverage

1. **Dashboard** — Net Worth, Total Assets, Total Liabilities and Total Invested, each
   compared with the previous month-end snapshot; high-level asset allocation donut
   (Business, Equity, Real Estate, Debt, Gold & Silver, Cash, Other); loan summary; **Coming
   up** (household-wide unpaid EMIs, insurance premiums and loan/gold-loan maturities due in
   the next 60 days and overdue, grouped by urgency with links to loan/insurance); net worth
   trend and recent activity. Month-end snapshots save automatically on the last day of each
   month at 23:55 IST.
2. **Assets** — summary cards (Total Assets, Total Invested, active count and **Portfolio
   XIRR**), grouped filter pills (All, Real Estate, Business, Equity, Debt, Other), search,
   status filter, desktop table and mobile cards. Gain/Loss is shown in rupees and XIRR as an
   annualised percentage; each asset also shows its high-level class. FD and RD categories
   are available, and any asset can override its chart class.
   - XIRR requires a purchase/opening date (or dated contribution history) and at least 30
     days of history; otherwise it shows “—” with a tooltip instead of an absurd one-day
     annualised figure.
   - For EPF/NPS accumulated over years, enter the first contribution date and total
     contributed for an opening-date approximation, or record yearly contributions in the
     investment ledger for exact XIRR. To simply track from today, use today as the first
     contribution date and set both opening contribution and current value to the current
     balance; add monthly contributions and value updates from the asset page. XIRR then
     measures performance since tracking started (shown after 30 days of dated history).
   - Gold and silver holdings support **purchase lots**: add each purchase with its date,
     grams and amount paid. Total grams, invested cost and current metal value update from
     the lots, and XIRR uses each dated purchase as a cash outflow and the current value as
     the terminal inflow.
   - **Stale valuations** show an amber `Valuation stale · N days old · Last valued on
     <date>` badge on the Assets table/mobile cards and asset detail, plus one actionable
     hint on detail, when a known `valuation_on` exceeds `WT_STALE_VALUATION_DAYS`.
   - **Portfolio XIRR** is money-weighted from combined dated cash flows across covered
     assets — not a simple average of each asset’s XIRR. For example, 1L of stocks at 100%
     plus 1cr of real estate at 5% over the same period contributes roughly
     `(1L×100% + 1cr×5%) / 1.01cr ≈ 5.94%`; with different purchase dates, combined cash
     flows weight each investment by both amount and time. The hint shows how many active
     assets are included.
3. **Loans** — Remaining Total as the headline figure with Outstanding Principal beneath it,
   monthly EMI and active-loan summary; active/closed tabs; search and type filter; progress;
   **Last Payment / Closed** date column (last payment for active loans, closing date for closed
   loans); **Record Payment** dropdown.
4. **Insurance** — policy summary, category pills, annualised premium, next-due countdown,
   status pills, renewal reminders and row actions.
5. **Businesses** — business list with capital, invested, profit and XIRR; business detail
   with Overview (capital contributions + monthly profit chart), Transactions, Profit History
   and Members tabs.
6. **Settings** — content constrained to 1120px with section cards (Import & export uses nested
   transfer cards; Agent access groups OAuth grants in client cards and REST agent tokens in a
   compact ledger with one-time copy panel); single-row sticky active section navigator on
   desktop (scrollable chip row on mobile), 40px inputs/buttons with 42px file-picker rows, and
   clear primary/secondary actions.
7. **Mobile** — 56px top bar, 5-item bottom navigation (Home, Assets, Loans, Insurance, More),
   floating add button on list pages, stacked cards and bottom-sheet dialogs.
8. **Notifications** — header bell popover (latest 8 reminders, compact rows, loading/error/empty
   states, link to all) and `/notifications` page listing persisted daily reminder alerts with
   kind labels, due/period countdown, recorded time, amount and links to the loan, policy or
   asset. Empty state points to Dashboard **Coming up** for live upcoming obligations.

## Loan payment UX

**Record Payment** remains the primary row action on the Loans page. It opens a menu with:

- **Mark as Paid** — records the next scheduled EMI using its principal/interest split.
- **Record Partial Payment** — records an amount received against the outstanding balance.
- **Add Payment with Date** — records an amount and the date it was paid.
- **View Payment History** — lists payments and prepayments for that loan.

Each option opens a focused dialog or bottom sheet; history is read-only. The loan detail
page keeps direct payment, prepayment, close and edit workflows.

### Gold loan payments

Gold loans use simple interest on the outstanding principal for the days since the previous
payment (or pledge date), using an actual-days / 365 convention. A payment clears accrued
interest first; only the remainder reduces principal, and subsequent interest is calculated
on the lower principal. Remaining Total = outstanding principal + accrued unpaid interest.

## Writing and data rules

- Sentence case for labels and actions; actions name the outcome.
- Amounts use Indian grouping (`₹1,01,88,573`), with compact forms (`₹1.14 Cr`) on dense
  screens and allocation centres.
- Dates in tables use `DD Mon YYYY` (for example `29 Jan 2027`); dialogs and detail metadata
  may use `DD/MM/YYYY`.
- Green means a gain or positive change; red means a loss, liability, overdue item or
  destructive action. Never use colour as the only signal — include an arrow, sign or label.
- Do not wrap whole sections in shadows or gradients. Only floating layers (menus, dialogs,
  popovers, FAB) use elevation to separate them from the page.
