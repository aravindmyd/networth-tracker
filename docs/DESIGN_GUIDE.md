# Wealth Tracker design guide

Version 3.0 · calm, high-trust household balance sheet inspired by Copilot Money, Mercury, Stripe Dashboard, Linear, and Monarch Money.

## Design philosophy

Six core tenets govern every screen in Wealth Tracker:

1. **Calm density (breathe between groups, pack inside them):** Keep generous negative space between sections (`20-24px`) and crisp, predictable alignment inside rows and cards (`48px` desktop table rows, `14px` cell inset).
2. **Tabular financial precision:** Every currency figure, percentage, date, EMI, XIRR, and delta uses `font-variant-numeric: tabular-nums`, right-alignment in tables, and Indian group-separator wrapping (`Money` component). Signals pair colour with an explicit sign (`+`, `−`) or text label, never colour alone.
3. **One primary action per surface:** Every page header, card, and row gets at most one filled primary action. Secondary actions use quiet outlined buttons or move into `ActionMenu` (`…`). Destructive actions sit last with danger styling and confirmation panels.
4. **Progressive disclosure over clutter:** Lead with the headline figure, key comparisons, actionable queue, and breakdown. Advanced inputs (notes, registration/brokerage fees, rate history, amortization tables, ownership splits) start collapsed or live on dedicated tabs and right-side `FormSheet`s.
5. **Quiet chrome, loud data:** Navigation, borders, icons, and labels frame the numbers rather than compete with them. Hairline borders, low-chroma sidebar fills, and single-hue brand accents let the eye land immediately on net worth, cash-flow alerts, and anomalies.
6. **Zero-flash light and dark parity:** Light and dark are co-equal first-class themes driven strictly by semantic tokens (`--bg`, `--surface`, `--surface-raised`, `--border`, `--primary-fill`). Theme selection resolves via an inline pre-paint script in `index.html` so neither theme flashes on reload.

### Inspiration mapping

| Product | Specific patterns adopted | Where it lands |
| --- | --- | --- |
| **Mercury** | Cool canvas (`#F6F8FA`) framing white cards, hairline borders, calm ledger tables with subtle hover fills and right-aligned amounts | Dashboard cards, Assets / Loans / Insurance / Credit cards tables, sidebar shell |
| **Linear** | Obsidian neutral dark mode (`#0B0E14` to `#1E2534`) with translucent hairlines, quiet sidebar chrome with soft active pill, keyboard-first palette | Dark theme token ladder, `Layout.tsx` sidebar and topbar, `SearchPalette`, `ActionMenu` |
| **Stripe Dashboard** | Composed `StatCard` rhythm (eyebrow label, dominant tabular value, compact delta), aligned single-row filter toolbars, consistent status badges | KPI strips on Dashboard/Assets/Loans, list filter bars, `StaleValuationBadge` and status pills |
| **Copilot Money** | Approachable personal-finance hierarchy: hero net-worth figure with immediate MoM delta, warm semantic colours, friendly allocation storytelling | Dashboard Net Worth hero, Allocation donut and legend, Expenses calendar |
| **Monarch Money** | Clear household-scope framing (Household vs Member vs Custom view), clean goal/budget progress bars, actionable upcoming bills queue | Topbar household view selector, Goals and Budget meters, Needs Attention card |

### Surface elevation ladder (Light and Dark)

| Token | Light (`:root`) | Dark (`:root[data-theme='dark']`) | Role |
| --- | --- | --- | --- |
| `--bg` | `#F6F8FA` | `#0B0E14` | App canvas behind cards and main workspace |
| `--sidebar-bg` | `#FAFBFD` | `#0E1219` | Left navigation rail |
| `--surface` | `#FFFFFF` | `#11161F` | Primary cards, panels, tables |
| `--surface-soft` | `#F0F3F6` | `#151B25` | Table header strip, nested wells, disabled inputs |
| `--surface-hover` | `#F4F6F9` | `#1B2331` | Table row hover, quiet button hover, sidebar hover |
| `--surface-raised` | `#FFFFFF` | `#171D28` | Sticky topbar, active tab containers, chart tooltips |
| `--surface-overlay` | `#FFFFFF` | `#1E2534` | `Sheet`, `FormSheet`, `ActionMenu`, `SearchPalette` |
| `--border` | `#DDE3EA` | `rgba(255, 255, 255, 0.09)` | Card, panel, and table outer borders |
| `--border-soft` | `#EBF0F5` | `rgba(255, 255, 255, 0.055)` | Inner table row dividers |
| `--primary` | `#2564B8` | `#6AA5F5` | Brand text, links, active tab indicator, chart stroke |
| `--primary-fill` | `#2564B8` | `#2E6FD1` | Solid primary button fill (`#FFFFFF` text >=5.0:1 in both themes) |

### Canonical page archetypes

Every route maps to one of four templates:

1. **Overview (Dashboard):** `PageHead`, 2-column asymmetric hero row (Net worth hero + Needs attention queue), 4-up KPI `StatCard` strip, and 2-column allocation donut + loan summary row. Stacks vertically on mobile in reading priority.
2. **Ledger / Table (Assets, Deposits, Loans, Insurance, Credit cards, Businesses):** `PageHead`, scoped KPI strip, single-row aligned filter toolbar (pills/tabs + search + sort/status), hairline-bordered table with `--surface-soft` header and right-aligned `tabular-nums` figures, and mobile ledger cards below 768px.
3. **Calendar + Reports (Expenses, Cash flow):** `PageHead` with month switcher and primary add action, underline mode tabs, 7-column month calendar beside day-detail panel, and horizontal budget/category progress meters.
4. **Settings / Configuration (`/settings` and `/settings#<section>`):** `PageHead`, signed-in profile summary card, 2-column desktop split (`240px` grouped sub-nav + focused right panel), and searchable accordion on mobile below 1024px.

## Design principles

- **Background:** cool neutral canvas (`#F6F8FA` light / `#0B0E14` dark) framing crisp elevated cards.
- **Primary blue:** `#2564B8` light / `#6AA5F5` dark text & stroke, paired with `--primary-fill` for solid buttons (`>=5.0:1` white label contrast).
- **Text:** high-contrast ink (`#141923` light / `#EEF2F7` dark).
- **Secondary text:** muted slate (`#5E6B7E` light / `#8E9BB0` dark).
- **Borders:** hairline cards/dividers (`#DDE3EA` light / `rgba(255, 255, 255, 0.09)` dark); darker form-control outlines (`#7A8699` light / `#5F6D84` dark, >=3:1 non-text contrast).
- **Positive values:** green (`#0D7A4D` light / `#3ED28E` dark).
- **Negative values:** red (`#B93138` light / `#F27074` dark).
- **Cards and controls:** minimal 1px borders, `14px` radius for cards/panels/tables/sheets (`--radius-lg`), `10px` radius for buttons/inputs/nav items (`--radius`), `6px` for small chips (`--radius-sm`), subtle card shadow in light mode only (`--shadow-card`).
- **Typography:** Inter, compact and readable, with tabular numerals for money.

## Tokens

| Token | Value | Use |
| --- | --- | --- |
| `--bg` | `#FFFFFF` | Page and surface background |
| `--primary` | `#2F6FBD` | Primary buttons, active navigation, links, focus, charts |
| `--primary-dark` | `#235A9C` | Primary hover and focused chart points |
| `--primary-soft` | `#EAF3FD` | Active nav fill, icon tiles, selected states |
| `--text` | `#222222` | Headings, figures, body copy |
| `--muted` | `#666666` | Labels, metadata, dates, helper text (5.7:1 on white) |
| `--border` | `#CBD3DC` | Cards, panels, tables and dividers |
| `--border-soft` | `#E3E8EE` | Inner row separators and soft dividers |
| `--border-control` | `#7D8794` | Inputs, selects, textareas and outlined controls (3.6:1 on white, 3.4:1 on `--surface-soft`, WCAG 1.4.11) |
| `--border-control-hover` | `#5F6B78` | Hover outline for form controls |
| `--border-control-disabled` | `#B3BCC6` | Disabled/read-only control outline (non-interactive state) |
| `--text-body` | `15px` | Base body copy |
| `--text-label` | `13px` | Field labels and form group labels |
| `--text-input` | `14px` | Desktop input/select/textarea text (16px on mobile) |
| `--text-sm` | `13px` | Secondary labels, buttons and compact metadata |
| `--text-xs` | `12px` | Helper hints, chart labels and smallest meta text (never smaller) |
| `--positive` | `#0F7A48` | Gains and positive change |
| `--negative` | `#B83232` | Losses, negative returns, overdue reminders, destructive actions |
| `--warning` | `#8A5A00` | Stale valuation warning text (badge and detail note) |
| `--warning-soft` | `#FFF4E5` | Stale valuation badge/note fill |
| `--warning-border` | `#F0D3A6` | Stale valuation badge/note border |
| `--radius-sm` | `6px` | Small controls and inner chips |
| `--radius` | `10px` | Standard buttons, inputs, nav items, and search pill |
| `--radius-lg` | `14px` | Cards, panels, tables, sheets, popovers, and command palette |
| `--shadow-card` | `0 1px 2px rgba(16, 24, 40, 0.04)` (`none` in dark) | Subtle light-mode elevation for cards, panels, and tables |
| `--page-inset` | `24px` (`16px` at ≤768px) | Left/right edge of the page container and the top bar |
| `--space-1` … `--space-7` | `4 / 8 / 12 / 16 / 20 / 24 / 32px` | Spacing scale. Used where a literal already matches a step (for example `.form` gap, `.back-link`, detail overview and detail-summary column gap). Off-scale literals are kept |
| `--card-pad-x` / `--card-pad-y` | `20px` / `18px` (`14px` / `16px` at ≤768px) | Inner padding of `.card`, `.panel`, `.detail-summary`, `.transfer-card`, `.empty-card` and `.detail-panel` / `.settings-panel` sections on mobile; `.data-table` first-column left inset |
| `--cell-pad-x` / `--cell-pad-y` | `14px` / `9px` | Table header and body cell padding |
| `--grid-gap` | `16px` | `.form-grid` and `.form-grid-2` row and column gap, desktop detail/loan form row gap, mobile detail-summary row gap |

Layout tokens are defined in the `:root` block of `apps/web/src/theme.css`. Only `--page-inset`,
`--card-pad-x` and `--card-pad-y` are overridden at ≤768px. `.pagehead` uses `--space-5` bottom
margin on desktop and `--space-4` on mobile. Remaining off-scale literals stay as they were:
`.pagehead` (14px row gap), `.panel` (18px top margin), `.detail-summary` (22px row gap),
`.loan-schedule` (22px top padding) and the mobile `.detail-forms`/`.loan-forms` row gap (14px).

`designTokens.test.mjs` checks that each layout token is defined and referenced, that `--space-5`
and `--card-pad-x` are each used at least twice, and that the `.page`, `.pagehead`, `.detail-page`
and `.settings-page` rules set no left inset. `.detail-page` and `.settings-page` set no width cap
of their own and inherit the 1440px `max-width` of `.page`. `.pagehead` has no width cap of its own.

The theme lives in `apps/web/src/theme.css` and is loaded after the legacy base stylesheet.
Primary, muted, positive and negative tokens are slightly deeper than the original palette so
normal text, button labels and semantic text meet WCAG AA contrast on white and on the soft
blue/green/red fills; meaning and hue family stay unchanged.

### Typography & contrast scale
- Body copy is 15px with a 1.55 line height; field labels are 13px, desktop inputs 14px and
  mobile inputs 16px. Secondary metadata lives in the 12–13.5px range; nothing in the theme is
  authored below 12px.
- Cards/panels use the calm `--border` token, while interactive controls use `--border-control`
  so inputs/selects/textareas remain distinguishable before focus (≥3:1 non-text contrast).
- Placeholder text uses `--muted` at full opacity (5.7:1 on white); disabled/read-only controls
  switch to `--surface-soft` with the disabled outline and muted text. Focus uses the primary
  border plus a 3px ring and a 2px `:focus-visible` outline for keyboard users.
- The web unit suite includes `designTokens.test.mjs` to guard these contrast and minimum-size
  invariants.

## Component standards

| Component | Standard |
| --- | --- |
| Sidebar | 220px desktop; grouped links Home (Dashboard), Wealth (Assets, Loans, Insurance, Businesses), Records (History, Activity, Notifications), Household (Members, Views, Settings); hidden on tablet/mobile with bottom navigation |
| Header | 56px desktop, sticky; household view selector, one search control (full field desktop, icon mobile, `Cmd/Ctrl+K`), notifications bell, avatar; mobile header uses a second row for the full-width selector |
| Content max width | 1440px |
| Page padding | 24px desktop / 16px mobile |
| Cards | 8px radius, 1px `--border` (`#CBD3DC`) border, white fill |
| Inputs | 40px height, 8px radius, 1px `--border-control` (`#7D8794`) border, blue focus ring/outline |
| Tables | Compact 48px rows, light header strip, right-aligned figures, overflow menus |
| Filter chips | Rounded pills; active pill is solid blue with white text |
| Tabs | Underlined section tabs; active tab is blue with a 2px underline. Entity pages use and enable arrow/Home/End keyboard navigation with labelled tabpanels |
| Summary cards | Small blue/red/green/neutral icon tile, muted fixed-height two-line label, bold tabular figure that wraps only at group separators |
| Breakpoints | 768px (mobile cards and 16px padding) and 1024px (mobile shell) |
| Motion | 100–120ms response to interaction; respect `prefers-reduced-motion` |
| Charts | Net-worth line charts show compact INR Y-axis ticks with aligned hairline gridlines; the scale keeps ticks near the data for tiny ranges and falls back safely for zero/single/negative/huge inputs. Visible snapshot markers use nearest-x pointer/touch selection (no overlapping hit circles), one roving tab stop with Arrow/Home/End navigation, accessible point labels and a hover/focus/touch tooltip with month + full amount; Escape dismisses the tooltip without moving focus and there is no duplicate native `<title>` tooltip. The asset-allocation donut highlights the active slice (dimming neighbours and widening its stroke) with a rich tooltip for label, full INR amount, canonical share % and an action (`View assets in <class filter>`; Cash and Other map to `View assets in Other`, while Silver / Gold Coins and Jewellery open their own filters); keyboard focus shows a distinct primary-dark/white double ring. It uses contiguous angle hit testing, one roving tab stop with Arrow/Home/End, concise slice labels plus `aria-describedby` instructions (no duplicated tooltip description), Enter/synthetic click to open the matching `/assets?category=...` filter, Escape dismissal without moving focus, hover previews that restore keyboard focus unless dismissed, a fixed viewport-clamped tooltip that flips below the sticky header and stacks above it (roomier side fallback), legend hover/focus as an accessible proxy, canonical legend/tooltip share labels, first/second touch tap with outside-tap dismissal and pointercancel reset, and reduced-motion-safe transitions. Legend rows are 40px touch targets on mobile and the mobile donut is larger (116px at 390px). |

## Lists, tables and row actions

- **Table headers:** every list header stays on one line at 1440px. The Assets return column uses the concise `Return (XIRR)` label with its info hint inline and `Annualised return (XIRR)` as the accessible title/description.
- **Column alignment:** text columns are left aligned; numeric, money and date columns are right aligned; header cells resolve to the same alignment as their body cells. Numeric and date columns use `num` on both headers and cells; action headers use `cell-action` (body action cells use `cell-action` or `cell-actions`), all right aligned. `tableColumnClass` in `src/tableLayout.ts` documents the header classes. Column alignment is checked across Assets, Loans, Insurance, Businesses and Business detail statement tables.
- **Row actions:** the title link (desktop) and card row link (mobile, above the separate action footer) are the primary navigation targets. When a row has a meaningful quick action, it stays visible as an outlined button: **Record payment** for active loans and **Record paid** for active policies with a premium above zero. **Record paid** is the visible primary action and is intentionally not duplicated in the policy menu; inactive or zero-premium policies do not show it. All secondary actions live in one `ActionMenu` (`…`) with the same labels and order on desktop tables and mobile cards. Navigation (`View details`) comes first, domain actions follow, and destructive actions are always last with `danger: true` (`is-danger`). List-row overflow menus are not single-item navigation duplicates; a detail-sheet menu may contain one destructive action (for example Delete policy).
- **Empty states:** `EmptyState` provides primary and secondary action slots. Creating the first item uses a primary button (`Add asset`, `Add loan`, `Add policy`, `Add business`, `Add snapshot`). Filtered or search-empty results offer a secondary text-link recovery action (`Clear filters`, `Show active assets` or `Show all loans`) and never show the Add-first action when household records already exist. Sold/Archived views with existing active assets offer **Show active assets** (or Clear filters when combined with search/group filters). Assets checks household presence from the unfiltered asset list; only Assets filter pills hide zero-count groups unless selected (Insurance keeps zero-count categories visible). The Assets desktop filter bar keeps group pills, search and status on one aligned row.

## Accessibility & interaction

- Normal text and controls keep at least 4.5:1 contrast in default and hover states; placeholder, `kbd`, select-chevron and logo/favicon colours use the primary/muted tokens. Form-control boundaries meet 3:1 non-text contrast in default and hover states via `--border-control`; focus states meet 3:1 via the primary border/ring and outline.
- Navigation uses labelled groups on desktop (`role="group"` with heading ids) and one active link per view with `aria-current="page"`; `/history` and `/history?tab=activity` are tracked separately, as are Settings, Members (`/settings#members`) and Views (`/settings#views`). The mobile bottom bar has Home, Wealth, + Add, Activity (`/history?tab=activity`) and More. + Add opens a Sheet with Add asset, Add loan, Add policy, Add snapshot (`/history?new=1`) and Add business; More opens a Sheet with Wealth links (Loans, Insurance, Businesses), Records (History, Notifications), Household (Members, Views, Settings, Agent access), Search and Sign out. Both sheets share the modal stack and restore focus to their trigger. There is one search control per breakpoint (full field on desktop, icon on mobile, both open the palette; `Cmd/Ctrl+K` works everywhere). The scope selector is always in the header, while the Household-wide chip or active scope banner only appears on scoped routes (Dashboard, Assets, Loans, Insurance, Businesses) and is hidden on Settings, History, Notifications and detail routes. On mobile the household selector sits on a full-width second header row so the active household, member or view name is readable at 390px.
- Dialogs/bottom sheets and the search palette share a modal stack: only the top dialog handles Escape/Tab, Tab is trapped inside, and focus restores to the trigger. The search palette uses combobox/listbox semantics with `aria-activedescendant` and scrolls the active option into view. Action/account menus support Arrow keys, Home/End and Escape; Tab/Shift+Tab close the menu and move to the next/previous tabbable control (not back to the trigger). Route changes move focus to main content and reset scroll; a skip link jumps to main content. Cmd/Ctrl+K is ignored while a modal or action menu is open and toggles the palette closed when it is open.
- Form errors (`role="alert"`) and success notices (`role="status"`) are announced by their live roles; they move focus only when a disabled submit dropped focus to `<body>`, never stealing focus from fields or buttons, and effects key on the string message.
- Create/edit forms (Add asset, Add/Edit loan, Add/Edit policy, Add business, Add snapshot) open in `FormSheet`: a 520px right-side sheet on desktop and a full-height sheet at ≤768px, sharing the modal stack (Escape closes when idle and restores focus to the trigger, Tab stays trapped, background scroll locks). The body scrolls independently above a sticky footer containing Save and Cancel, so Save is visible without scrolling at 1440×900 and 390×844. Validation returns field-keyed errors: `Field error` renders beside the control with `aria-invalid` and `aria-describedby`, a short top summary uses `role="alert"`, the first invalid field receives focus, and server errors still appear at the top. Optional Notes and property registration/brokerage fields start collapsed behind visible **Add notes** / **Add details** toggles while category-required fields stay visible.
- Image upload/gallery: shared camera and picker actions (`CameraUploadActions`) show a **Take photo** button labelled "Take photo with camera" only when `navigator.mediaDevices.enumerateDevices()` reports a `videoinput` (the hidden camera input uses `accept="image/*"` and `capture="environment"`), plus a **Choose photos** button labelled "Choose photos from device" that keeps the existing JPEG/PNG/WebP picker and multiple selection. Selected or captured images are prepared client-side before preview (long edge capped at 2048px with JPEG quality 0.85; HEIC/HEIF is converted to JPEG when the browser can decode it, otherwise rejected with a clear conversion message) and shown in the shared `UploadPreviewSheet` with original/compressed sizes and **Use photo**/**Retake** (camera) or **Upload**/**Cancel** (picker) actions. Visible labels/accessibility names, `aria-label` on preview/delete buttons, `role="progressbar"` with `aria-valuenow` during upload, error/limit messages in `role="alert"`, image preview in the shared `Sheet` modal (Escape/focus restore), responsive thumbnail grid (1440/1280/1024/768/390), and `alt` text from the original filename. Limits/copy come from `GET /api/v1/uploads/config` (defaults 5 images / 5 MB if unavailable) so env overrides are reflected. Never colour-only: unavailable rates show text, not just a missing ₹0. Jewellery with no buy price shows a note that a buy price is needed before recording a sale.
- Edit asset / Edit loan panels: each edit form opens as a focused `#edit` panel with a concise, category-aware introduction instead of a shared multi-category paragraph. **Edit asset** groups fields into **Basic details**, **Ownership**, a category-specific value section (Property cost & valuation / Deposit terms & value / Metal holding & valuation / Jewellery details & valuation / Value & dates / Ledger-backed value) and **Notes**, with live calculation previews in a subtle callout. Sold assets show only metadata fields (name, acquired date, ownership, notes) with locked-value guidance. **Edit loan** opens in `FormSheet` with **Loan identity** (including gold collateral) and **Loan terms**; when terms are locked after payments/closure, a clear note appears up front and the terms section is hidden. **Save changes** / **Cancel** live in the sticky sheet footer; Cancel/Save return to the overview with a notice. Forms stack to one column at 390px with no horizontal overflow.
- Shared entity page template (`components/EntityPage.tsx`): loan and asset detail pages use one breadcrumb row above the title, a compact summary strip, ARIA tabs (`role="tablist"` / `role="tab"` / `role="tabpanel"` with `aria-selected`, roving tab index and Left/Right/Home/End keys) and one primary header action plus a **More actions** `ActionMenu`. The breadcrumb row is repeated on list pages through `PageHead`, so list and detail titles share the same vertical position. Destructive actions (Delete loan, Archive) live in the menu with `is-danger` styling as the last item, and keep their confirmation panels.
- Asset detail (`/assets/:id`): the summary strip keeps current value, gain/accrual/status note, category, invested, XIRR, value date, status and ownership with **Edit ownership**. Tabs are **Overview** (compact action list for category-specific panels: Property rate, Update valuation, Purchases, Deposit summary, Record sale), **Statement** for investment accounts (Statement, Units & NAV, By family member, Monthly investment), **Documents** (media and documents) and **Details** (additional reference fields and notes). The header **Edit asset** primary opens the `#edit` panel; **Record sale** and **Archive** (danger last) sit in **More actions**, and Restore appears there for archived assets. Sold/archived assets expose only Overview, Documents and Details, and **Edit asset**. Old hash URLs (`#property-rate`, `#valuation`, `#purchases`, `#deposit`, `#sale`, `#investment-statement`, `#units-nav`, `#members`, `#monthly-plan`, `#media`, `#documents`, `#details`, `#edit`) still open the matching tab or panel.
- Loan detail (`/loans/:id`): the compact summary strip shows remaining total, outstanding principal, loan type, monthly EMI, interest rate, tenure, owner and status. Tabs are **Overview** (Loan details), **Schedule** (Payment schedule), **Payments** (Record payment form plus payment history) and **Documents**. Active loans show **Record payment** as the single header primary action; **Edit loan**, **Prepayment**, **Close loan**, **Documents** and **Delete loan** (danger last) live in **More actions**. Record payment opens the Payments tab record form in one click, and old hashes (`#schedule`, `#payments`, `#documents`, `#record-payment`, `#prepayment`, `#close`, `#edit`, `#details`) still open the matching tab or sheet. Prepayment, Close loan and Edit loan use sheets; delete and close keep their confirmation flows. Both detail pages stack cleanly on mobile with no horizontal overflow.
- Settings (`/settings` and `/settings#<section>`): desktop (>=1024px) shows a concise signed-in profile card with a details row beneath it (access role and household ID) above a two-column layout. The left sub-navigation groups links into **Household data** (Family members, Custom views, Monthly income, Metal rates, Import & export), **Account & security** (Household details, Members & access, Sessions, Change password, Agent access) and an **App** group with **App updates** always visible plus an **Install app** section when installable. The active section renders in the right panel; sub-nav links expose `aria-current="page"`, selecting a section updates `/settings#<id>` and moves focus to the panel heading, and `/settings` without a hash opens **Household details** by default. Hash deep links (for example `/settings#views`, `/settings#members`, `/settings#import-export`, `/settings#agent`) open that section directly. Below 1024px the same groups (including **App updates** and the conditional **Install app** section) render as a searchable accordion with a **Search settings** input that filters by label, summary, action and group; opening a section updates the hash, expands only that section and moves focus to its heading, selecting the open section again collapses it and returns to `/settings`, and deep links (including cold loads) expand, scroll to and focus the right section. **App updates** shows the compiled client version (`__APP_VERSION__`), a **Check for updates** button with loading state, the server version after checking (`GET /api/v1/version`), clear up-to-date/update-available/error-with-retry live states (`role="status"` and `role="alert"`), and **Update now**/**Reload** actions that either send `SKIP_WAITING` to a waiting service worker and reload once or reload the page for a newer server SPA version. It detects an existing waiting worker on mount and explains that self-hosted/Docker server image updates run on the host with `docker compose pull && docker compose up -d`; the browser cannot update its own container. All existing settings functionality is unchanged and the layout stacks cleanly at 390px with no horizontal overflow.
- Import & export workspace (Settings → **Import & export**): three tabs (`role="tablist"`, arrow/Home/End keyboard navigation) keep each task focused. **Backup** shows two side-by-side export choice cards with includes/not-included lists: **Full backup (with images & documents)** (complete archive, configured limits, orphan-upload warning, **Download full backup** preflight via `GET /api/v1/backup/full/status` then direct same-origin hidden-iframe download so the ZIP streams to disk without JS Blob memory buffering; server sends `X-Frame-Options: SAMEORIGIN` and production CSP `frame-ancestors 'self'` only on `/api/v1/backup/full` so post-preflight JSON/plain-text errors load in the iframe and surface as `role="alert"` notices) and **JSON backup (no media)** (lightweight ledger export with metadata only). **Restore** shows separate **Restore full backup (ZIP)** and **Import JSON backup (no media)** cards: full restore keeps the amber destructive warning, `REPLACE` + current-password confirmation, hidden file input with visible picker label, percentage upload progress (`aria-valuenow` → "Validating archive and restoring…"), inline field focus/`aria-invalid` errors and post-restore flash notice; JSON restore offers Merge/Replace radios, a replace warning/`replace` confirmation and reloads with a summary notice. **CSV tools** separates CSV export (module select + Download CSV) from CSV import (module/template, file picker, Preview CSV, row-level warnings/errors and Import N rows) without crowding backups. Non-owners see an explanatory note. Errors/success notices use `ErrorNote`/`Notice` live regions and the page works at 1440/1280/1024/768/390px with no horizontal overflow.
- Document attachments: reusable `DocumentsPanel` on Asset detail, Loan detail and the Insurance policy **Documents** sheet/actions menu. Shows a visible file-picker label (hidden input, multiple files, accepted types), dynamic limits from `GET /api/v1/documents/config` (defaults 10 documents / 10 MB each / 100 MB batch), remaining count, upload `role="progressbar"` with `aria-valuenow`, `role="alert"` errors and `role="status"` notices, and a semantic document list with type/size/date/uploader metadata. Each row has a labelled Download button (fetch → blob with filename fallback) and Remove opens a compact `ConfirmPanel` (`role="group"`) before removing; Escape or Cancel restores focus to the row Remove trigger, successful removal restores focus to the Documents heading, and stale list responses are ignored when the entity changes. Loading (including Try again retries), retryable error, empty and limit-reached states are explicit. Labels include the original filename; the picker/progress/rows wrap at 1440/1280/1024/768/390 with 40px mobile touch targets and no horizontal overflow. The panel never embeds document content inline and keeps the existing image gallery/panels unchanged.
- Household members & invites (Settings → **Members & access**): owners see a single invite form (email + role select, default Member), a one-time link card after creation (read-only monospace field, Copy link with Copied/fallback error state, “I have saved it” dismiss), a household-users ledger (role/active tags, last sign-in/added metadata, role change, deactivate/reactivate, revoke sessions, “You” marker) and a pending-invites ledger with Revoke invite. Destructive/role actions use the shared `ConfirmPanel` (focus moves to the heading, Escape cancels and restores focus to the trigger, errors in `role="alert"`), busy buttons disable during requests, and success notices are `role="status"`. The last active owner cannot be demoted/deactivated and own deactivation is disabled client-side with a title explanation; backend enforces the same rules. Members see a read-only “Members & access” note with no admin controls, and admin-only sections hide or replace forms/actions (Family members labels read-only, Custom views read-only, Metal rates read-only, Import & export note, Agent access shows only the member's own MCP OAuth grants). After an owner demotes their own account, the auth context refreshes so owner-only UI disappears immediately instead of showing stale controls; self-deactivation is disabled in the UI and rejected by the API. The invite link card follows the same one-time secret pattern as the agent-token card. The section stacks cleanly at 390px (invite grid becomes one column, member rows stack actions under metadata) with 40px+ touch targets and no horizontal overflow.
- **Accept invitation** (`/accept-invite#token=…`): public auth page matching Login/Reset with name, new password and confirm password (policy hint), client validation, loading/error states (weak/mismatch/409 duplicate/invalid-expired link), and auto-login redirect to Dashboard; the one-time token is read from the URL fragment first (never sent to the server/proxy logs), with a legacy `?token=` query fallback only for pre-fix unmerged links, and both are scrubbed from the URL/history via `history.replaceState`; responses send `Referrer-Policy: no-referrer` and `Cache-Control: no-store`, and the page adds a `no-referrer` meta tag.
- Wide tables scroll inside labelled, keyboard-focusable regions. On mobile, inputs/selects/textarea, the search palette field and owner selector use 16px text; key touch targets (icon/topbar buttons, sheet close, pills, settings cards, small buttons, back/card links and `lnk-btn`) are at least 40px, and action-menu items are at least 44px. Inline text links follow their text size.

## Page coverage

1. **Dashboard** - Net worth hero card with the large `formatInrSummary` figure, change
   against the previous month-end snapshot (delta and percentage when available) and a
   compact trend sparkline; **Needs attention** lists the top five household-wide unpaid
   EMIs, insurance premiums and loan/gold-loan maturities due in the next 30 days or
   overdue (deduplicated, overdue first, linking to loan/insurance, with **View all** to
   `/notifications`); four stat cards for Total assets, Total liabilities, Total invested
   and Annualised return (XIRR), where the first three compare with the previous month-end
   snapshot and XIRR shows its weighted-asset coverage hint (or a prompt to add purchase
   dates or contribution history); and a
   shared equal-height row with the interactive high-level asset allocation donut
   (Business, Equity, Real Estate, Debt, Silver / Gold Coins, Jewellery, Cash, Other) with
   hover/focus/touch highlight, focus-visible ring, breakdown tooltip (label, INR amount,
   canonical share %) and an Assets drill-down (Cash and Other map to the Assets Other
   group with "View assets in Other"; Silver / Gold Coins and Jewellery open their own
   filters; legend rows mirror the highlight/tooltip on hover/focus while keeping click
   navigation) and the loan summary. Recent activity lives in the History activity tab
   (`/history?tab=activity`), linked from the page header. Month-end snapshots save
   automatically on the last day of each month at 23:55 IST.
2. **Assets:** summary cards (Total Assets, Total Invested, signed **Total gain / loss**
   and filtered **XIRR**), grouped filter pills (All, Real Estate, Business, Equity, Debt, Silver / Gold
   Coins, Jewellery, Other),
   search, status filter, desktop table and mobile cards. The 4-card grid is 4 columns on
   desktop, 2 columns at ≤768px and 1 column at ≤420px (390px verified no overflow).
   **Total gain / loss** (third card; XIRR is fourth) is `+₹…` green, `−₹…` red or neutral
   `₹0` with a sign/text cue (never colour alone), computed as current value minus invested
   over matching assets with a current value and a known cost. Unavailable live-priced assets
   and available jewellery without a buy price are excluded from gain/loss (matching the row
   `—`), with hints like `Excludes 1 unavailable asset · 1 without a buy price`; the
   no-buy-price item still counts in Total assets and 0 in Total invested. When no
   gain-eligible assets remain the card shows `—` with the exclusion hint. Sold, Archived
   and All statuses show `—` with `Shown for active assets only` instead of a misleading
   sold/archived gain; an empty filter shows `—` with `No matching assets`. The **XIRR** card is **Portfolio XIRR** for All with no search,
   **Filtered XIRR** when searching All, or `<Group> XIRR` (**Real Estate XIRR**,
   **Silver / Gold Coins XIRR**, **Jewellery XIRR**, etc.) for a group pill, scoped by the
   same owner/view filter. Sold/Archived/All statuses show `—` with `XIRR is shown for
   active assets only`; no eligible flows show `—` with a dated-history hint; loading/error
   replace the value with `—` rather than leaving a stale result. Hints/notes use the
   filtered coverage (`Weighted across X of Y assets`), and the asset count stays in the
   PageHead subtitle (`N active assets` / sold / archived / assets shown) and filter pills. **Jewellery** items show metal type,
   quality (dependent on metal: gold 22K/24K/18K, silver 999/925/800, platinum 950/999/900),
   net weight (gms, excluding stones/other materials), optional buy price/purchase date, a
   live computed value/gain preview, and an explicit "Unavailable" state when the metal rate
   is missing (never a silent buy-price fallback). Detail shows a gallery with up to 5
   JPEG/PNG/WebP images (5 MB each), upload progress, preview sheet, delete, and accessible
   labels; edit/add copy explains the live valuation and optional image upload after saving. Gain/Loss is shown in rupees and XIRR as an
   annualised percentage; each asset also shows its high-level class. **FD and RD** assets
   support category-specific Add/Edit forms with a **Calculate from FD/RD terms** toggle:
   deposit amount (or monthly installment for RD), annual rate, start date, tenure months,
   compounding, payout (RD fixed cumulative), read-only computed maturity date, current
   accrued value and maturity value, plus a live preview line (installment progress for RD;
   paid-out interest note for periodic FD). Unchecking the toggle reveals the manual
   invested/current fields (legacy mode); existing manual FD/RD keep manual editing and
   valuations, and Edit can convert between term and manual modes. Switching category away
   from FD/RD preserves the stored deposit terms and manual value (Edit prefills terms and
   recomputes when switching back), matching the API merge/retain behaviour. Asset detail shows a
   **Fixed/Recurring deposit summary** panel with status tag, term progress bar
   (`role="progressbar"`), deposit principal/installment, rate, start/maturity dates, tenure,
   compounding, payout, maturity value, current accrued value, interest earned/paid out, and
   RD installments paid/total committed, while manual legacy deposits omit the panel and keep
   the valuation form. Term deposits value as of today and never show stale warnings. Any
   asset can override its chart class. Allocation classes without a
   dedicated pill (Cash, Other) drill into the **Other** group (`?category=other`), and the
   donut/legend action text says "View assets in Other" for them. Gold and silver coin/bar
   assets use the **Silver / Gold Coins** chart class and filter (`?category=coins`),
   while jewellery uses its own **Jewellery** chart class and filter (`?category=jewellery`)
   by default; `details.asset_class` overrides move an asset into that class's slice/filter.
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
   - Real estate can be valued from **area (sq.ft) × current rate (₹/sq.ft)**. Add/Edit
     forms show a "Current rate (₹ per sq.ft)" field; when a rate is entered the current-value
     field becomes read-only with a live exact (half-up) preview and hint, and validation
     errors use `role="alert"` with busy/disabled submit states. Asset detail shows Area,
     Current rate and Rate valuation in the summary (manual-value legacy assets omit the
     rate rows and keep the Update valuation form), plus a responsive **Property rate**
     panel with current rate, rate date, optional note (≤200), live "Area × rate" preview,
     Update rate button (40px touch target, 16px mobile inputs) and newest-first Rate
     history list (`DD/MM/YYYY`, ₹rate/sq.ft, optional note). Replacing a same-date rate
     entry without a new note preserves its note; clearing the rate in Edit sends an explicit
     clear and returns to manual value while keeping area/cost/history; the date resets to
     today after save; the 500-entry history cap shows an alert rather than silently trimming
     oldest entries. Sold assets show an explanatory metadata-only Edit form: name, owner,
     acquired date and notes remain editable while category/value/property-detail fields are
     hidden and the form PATCHes only allowed metadata. Area-missing properties show guidance
     to add area first. Verified at
     1440px and 390px with no horizontal overflow and axe 0 violations on detail/edit/add
     views.
   - **Stale valuations** show an amber `Valuation stale · N days old · Last valued on
     <date>` badge on the Assets table/mobile cards and asset detail, plus one actionable
     hint on detail, when a known `valuation_on` exceeds `WT_STALE_VALUATION_DAYS`.
   - **Portfolio XIRR** is money-weighted from combined dated cash flows across covered
     assets, not a simple average of each asset’s XIRR. For example, 1L of stocks at 100%
     plus 1cr of real estate at 5% over the same period contributes roughly
     `(1L×100% + 1cr×5%) / 1.01cr ≈ 5.94%`; with different purchase dates, combined cash
     flows weight each investment by both amount and time. The hint shows how many active
     assets are included. On Assets the same combined cash-flow method is applied to the
     selected group/search/status/owner/view scope (`GET /assets/xirr`); All with no search
     is Portfolio XIRR and a group pill is labelled, for example, **Real Estate XIRR** or
     **Silver / Gold Coins XIRR**. XIRR is active-only: Sold/Archived/All show `—` with an
     explicit hint. The signed Total gain/loss card uses matching active assets with a
     current value and known cost (unavailable assets and no-buy-price jewellery excluded,
     non-active `—`).
   - **Asset ownership** is shown on the detail page (each owner's canonical share, or
     `Unassigned (not allocated to a family member)`). **Edit ownership** opens the edit panel
     focused on the ownership editor. Existing single-owner assets keep a one-row Family
     member/Share editor with an Unassigned option; multi-owner assets use Family member/Share
     rows with Add family member, Remove, live total feedback and Make unassigned.
   - **Investment member sub-ledgers** (NPS/EPF/stocks/mutual funds, issue #39): the Investment
     account section adds a **By family member** bordered panel below the household stats/tally.
     Member tabs use `role="tablist"`/`role="tab"` roving tabindex (Left/Right/Up/Down,
     Home/End, Enter/Space/click), show owner + share % and an `Inactive` tag for inactive
     owners; the selected `role="tabpanel"` shows share value, invested cost/contributed, total
     gain/simple return, XIRR with a dated-flow/unavailable caption, a contributed/redeemed/
     realised/remaining-cost tally, and a read-only newest-first member statement table
     (Date, Entry, Amount, Invested, Value after). The copy states that current ownership
     scales every historical entry. Explicit states: **Unassigned** message with no tabs (the
     household ledger above stays unchanged), legacy partial/over-allocated reconciliation
     note, no-entries state, loading and error/retry states; archived assets still show the
     read-only panel. The section uses the existing card/theme tokens, no new UI library, wraps
     tabs and stat strips at 1440/1280/1024/768/390 with no page horizontal overflow (wide
     member tables scroll in a labelled keyboard-focusable region), and updates on reload after
     ownership changes elsewhere.
   - **Units & NAV** (stocks/mutual funds, issue #32): a bordered panel above the member
     sub-ledgers shows the tracked units, NAV per unit and **Latest snapshot value** (`units ×
     NAV`, rounded half-up to paise), or a "Rupee ledger" state with a **Set units & NAV**
     action. The inline form uses a 2-column grid that stacks on mobile (Units, NAV per unit
     (₹), Valuation date, optional Note) with a live exact BigInt preview, inline validation,
     busy/disabled submit, success Notice and cancel. A **Valuation history** table lists
     snapshots newest-first inside a labelled keyboard-focusable `.table-scroll` region; the
     Add asset form for stocks/mutual funds shows optional Units and NAV per unit fields with
     the current value field read-only/calculated and a live preview. If contributions or
     redemptions changed ledger value after the snapshot, the panel explains the difference
     instead of implying the snapshot still equals the ledger value. Archived/sold assets show
     read-only history and a restore hint. Uses existing panel/table/tag/notice tokens and the
     390px stacked layout without a new UI library.
3. **Loans:** Remaining Total as the headline figure with Outstanding Principal beneath it,
   monthly EMI and active-loan summary; active/closed tabs; search and type filter; progress;
   **Last payment / Closed** date column (last payment for active loans, closing date for closed
   loans); **Record payment** dropdown and row actions menu. Loan detail uses the shared entity template: summary
   strip, Overview / Schedule / Payments / Documents tabs, a Record payment primary action and
   a More actions menu for Edit loan, Prepayment, Close loan, Documents and Delete loan.
4. **Insurance:** policy summary, category pills, annualised premium, next-due countdown,
   status pills, renewal reminders and row actions.
5. **Businesses:** business list with capital, invested, profit and XIRR; business detail
   with Overview (capital contributions + monthly profit chart), Transactions, Profit History
   and Members tabs.
6. **Settings** - desktop uses a left grouped sub-navigation list with the active section
   panel on the right; mobile uses a searchable accordion. `/settings` defaults to **Household
   details** and every section is one click away (Household data: family members, custom
   views, monthly income, metal rates, import & export; Account & security: household details,
   members & access, sessions, change password, agent access; App: App updates always visible plus
   Install app when installable). App updates checks client/server versions, reloads for a new
   SPA version or activates a waiting service worker, and explains host-side Docker updates.
   The profile card shows name and email, with access role, household ID and app version in a
   concise details row beneath it. Members &
   access uses a one-time invite-link card + user/pending-invite ledgers for owners and a
   read-only note for members; Import & export uses Backup / Restore / CSV tools tabs with
   full backup + JSON backup choice cards, separate restore cards and CSV tools; Agent access
   groups OAuth grants in client cards and owner-only REST agent tokens in a compact ledger
   with one-time copy panel. 40px inputs/buttons with 42px file-picker rows and clear
   primary/secondary actions.
7. **Public auth:** `/login`, `/register` (copy points invited users to their invite link),
   `/forgot-password`, `/reset-password` and `/accept-invite` share the centered auth-card
   layout with clear validation, invalid/expired states, loading buttons and cross-links.
8. **Mobile**: two-row sticky header (brand and actions, then the full-width household selector),
   5-item bottom navigation (Home, Wealth, + Add, Activity, More), floating add button on list
   pages, stacked cards and bottom-sheet dialogs. + Add opens a sheet with Add asset, Add loan,
   Add policy, Add snapshot and Add business entry points; More opens a sheet with Loans,
   Insurance, Businesses, History, Notifications, Members, Views, Settings, Agent access, Search
   and Sign out. Insurance is reachable from the More sheet rather than a fixed bottom tab.
9. **Notifications:** header bell popover (latest 8 reminders, compact rows, loading/error/empty
   states, link to all) and `/notifications` page listing persisted daily reminder alerts with
   kind labels, due/period countdown, recorded time, amount and links to the loan, policy or
   asset. Empty state points to Dashboard **Needs attention** for live upcoming obligations.

## Loan payment UX

**Record payment** is the primary row action on the Loans page for active loans. It opens the
Record payment sheet with three payment-type pills:

- **EMI due** records the next scheduled EMI using its principal/interest split.
- **Partial / custom** records an amount against the outstanding balance without a payment date.
- **Dated payment** records an amount and the date it was paid.

Each option opens a focused dialog or bottom sheet; history there is read-only. The loan
detail page keeps direct payment, prepayment, close and edit workflows behind one Record payment
primary action and the More actions menu. Record payment is one click from the detail header
or the Payments tab, and the Payments table supports editing or removing any recorded payment or
prepayment on an active loan with the shared inline `ConfirmPanel` confirmation and eligibility messaging.

### Gold loan payments

Gold loans use simple interest on the outstanding principal for the days since the previous
payment (or pledge date), using an actual-days / 365 convention. A payment clears accrued
interest first; only the remainder reduces principal, and subsequent interest is calculated
on the lower principal. Remaining Total = outstanding principal + accrued unpaid interest.

## Asset ownership split editor

Used in the existing asset edit panel on Asset detail and Business detail (same component):

- The **Ownership split** fieldset uses a visible `<legend>` and labelled fields (`Family member` /
  `Share (%)` for a single row; `Family member 1`, `Share 1 (%)`, … for multiple rows) with
  `aria-describedby` pointing at a polite live total status. Rows have a `Remove` button with an
  accessible `Remove family member N` label.
- **Add family member** is enabled only when every current row has a family member selected and
  an unused active member remains; it selects the first unused active member and prefills the remaining percentage
  (blank when the split is already 100%). Removing a row from a two-owner split resets the
  remaining owner to 100%; removing the last owner shows the valid single-row Unassigned state.
- **Live total feedback** is `Total: N% (M% left to allocate)`, `Total: 100% (fully allocated)`
  (positive), or `Total: N% (M% over 100%)` (negative); incomplete/invalid rows show a clear
  instruction. Unassigned rows explain that household net worth includes the asset while member
  views exclude it.
- **Validation and states:** client validation blocks missing owners, duplicate owners,
  shares outside whole-number 1–100 and a total other than 100%, sets `ErrorNote` (`role=alert`)
  and focuses the offending field in validation order (blank owner row, duplicate owner, invalid
  share, then the first share input for a total other than 100%); server 400/422 errors display
  in the same error block while the form stays open with busy/disabled buttons (`Saving…`).
  Success uses the existing notice and refreshes the detail summary. Metadata-only edits send
  no `owner_allocations` payload, avoiding regressions for legacy imported splits.
- **Focus and keyboard:** Edit ownership scrolls the ownership fieldset into view and focuses
  its first select; Cancel returns focus to the header Edit asset button. On mobile (≤640px)
  each row stacks the owner select full-width above share and remove; inputs use 16px text,
  targets stay ≥40px and no horizontal overflow is introduced. Both desktop and 390px edit
  states pass axe WCAG 2.1 AA checks with zero violations.

## Confirmations and copy rules

- In-page destructive and important confirmations use the shared `ConfirmPanel` (business
  transaction removal, ledger entry and payment removal, loan/policy deletion, asset archive,
  close loan, custom view removal, member/agent/session revocation, document row removal and
  monthly investment recording). `ConfirmPanel` focuses its heading on open, cancels on Escape
  unless busy, disables actions while busy and restores focus to the trigger on close. Use the
  default danger styling for irreversible actions; pass `className="panel confirm-panel"` for
  neutral or reversible confirmations. Compact document row confirmations keep the same
  `ConfirmPanel` contract with the `.document-confirm` layout class. Inside a `Sheet`, the
  confirmation consumes Escape (including while busy) so the parent sheet never closes from a
  confirmation keypress.
- `Sheet` is reserved for blocking multi-step flows, focused record forms (Add/Edit sheets,
  Record payment, transaction form, image preview and navigation sheets) and the Credit cards
  close/delete confirmations, not simple inline confirmations elsewhere. Typed
  `REPLACE`/`replace` confirmations and the sale acknowledgement checkbox stay inside their
  blocking form flows. Credit cards close/delete confirmations use the default `Sheet` modal
  variant (centered desktop overlay, mobile bottom sheet) with heading focus, focus trap, busy
  lock and focus restoration instead of an inline `ConfirmPanel` at the page top.
- Dates: `formatShortDate` (`29 Jan 2027`) for tables, cards, due-date labels and reminders;
  `formatDate` (`29/01/2027`) for detail metadata, rate history rows and inline confirmation or
  notice prose; `formatDateTime` for timestamps and the activity timeline; ISO `YYYY-MM-DD`
  only in `<input type="date">` values. Relative due labels all come from `relativeDueLabel`:
  `Overdue by N days`, `Due today`, `Due tomorrow`, `Due in N days`.
  `tests/copyConsistency.test.mjs` rejects `formatDate` in table cells and checks the activity
  timeline uses `formatDateTime`.
- Buttons: use `Add <noun>` for creating household records (Add asset, Add loan, Add policy,
  Add business, Add transaction, Add snapshot, Add family member, Add view, Add ledger entry);
  reserve `Create` for account or access artifacts (Create account, Create invite, Create agent
  token). Use `Save changes` for editing existing records and inline edit forms; use `Save
  <noun>` for section-specific settings controls (Save income, Save metal rates, Save units &
  NAV, Save monthly amount). Use `Remove` for detachable entries, attachments and saved views;
  use `Delete <noun> permanently` only for irreversible records (loan, policy). Use `Archive`
  only for assets. Use `View details` for read-only record links and `Open <panel>` for focused
  working panels.
- Confirmation titles are questions that name the action and object: `Delete <name> permanently?`,
  `Remove view “<name>”?`, `Remove this transaction?`, `Remove this ledger entry?`,
  `Remove this payment?`, `Remove this document?`, `Archive <name>?`, `Close <name>?`,
  `Revoke session for <device>?`, `Revoke agent token “<name>”?`, `Deactivate <email>?` and
  `Revoke invite for <email>?`. Destructive buttons name the outcome (`Delete loan permanently`,
  `Remove transaction`, `Archive asset`).
- Labels: use sentence case; say `Family member` (not Owner) for household people, including
  the ownership editor and forms; show `₹` amounts without exposing `paise` in user-facing
  labels; nav `Home` is the Dashboard tab and Settings sub-nav labels match panel headings.
- Shared helpers for action labels and confirmation titles live in `apps/web/src/copy.ts`;
  `tests/copyConsistency.test.mjs` guards the date, verb and confirmation conventions.

## Writing and data rules

- Sentence case for labels and actions; actions name the outcome.
- Amounts use Indian grouping (`₹1,01,88,573`), with compact forms (`₹1.14 Cr`) on dense
  screens and allocation centres. Summary cards and dashboard figures use whole rupees
  (`formatInrSummary`: round half-up, Indian grouping, no decimals); ledgers, schedules,
  payment rows, loan detail fields and live form previews keep exact paise when non-zero
  (`formatInr` / `formatInrFull`).
- Money values and stat-card labels never clip or wrap mid-number. They use fixed-height
  two-line label rows and may wrap only after Indian group commas (`<wbr>` / `Money`).
- Green means a gain or positive change; red means a loss, negative return, overdue item or
  destructive action. Normal liabilities, outstanding loan balances and remaining totals are
  neutral text (not red). Never use colour as the only signal; include an arrow, sign or label.
- Do not wrap whole sections in shadows or gradients. Only floating layers (menus, dialogs,
  popovers, FAB) use elevation to separate them from the page.

## CSS layers and component primitives

- **Stylesheet boundary:** `apps/web/src/theme.css` is the single source of truth for new styles, design tokens, and responsive rules. `apps/web/src/styles.css` holds only remaining legacy base rules not yet migrated (shrunk from 2,112 to 899 lines via #279 and #288). `tests/designTokens.test.mjs` enforces a `<= 920` line budget on `styles.css` so no new rules land there.
- **Canonical primitives:**
  - `StatCard` (`.stat-card`): Top-aligned (`align-items: flex-start`) so sibling titles, values, and icon boxes share one horizontal baseline regardless of optional hint lines. Hero Net worth card uses centered alignment.
  - `Card` / `Panel` (`.card`, `.panel`): Use `--radius`, `--card-pad-y`, `--card-pad-x`, and `--border` tokens.
  - `Sheet` / `FormPanel`: Side sheet on desktop, full-height sheet on mobile, sticky action footer.
  - `ConfirmPanel`: Single inline confirmation pattern with Escape cancellation and focus restoration (guarded by `tests/copyConsistency.test.mjs`). Credit cards close/delete confirmations use the modal `Sheet` variant instead.
  - `Table` (`.data-table`): Keep `<td>` as `display: table-cell` (never `display: flex` on `.cell-actions`) so row borders stay aligned across all columns.
  - `Tabs` (`.tabs`, pill variant), `EmptyState`, and `Notice` / `ErrorNote`.
- **Icon tone convention:** Neutral metrics and active counts use `blue`; liabilities, outstanding balances, losses, and overdue items use `red`; positive gains, returns, and healthy statuses use `green`.
