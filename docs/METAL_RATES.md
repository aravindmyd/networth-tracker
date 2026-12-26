# Metal rates (gold and silver)

This document describes how live gold/silver rates are fetched, why the previous spot-based
refresh was lower than Indian rates and how to configure the provider.

## 1. Why the old rate was wrong

The previous live refresh used international spot prices (gold-api.com XAU/XAG in USD per troy
ounce) converted with USD/INR (open.er-api.com). That produces a **landed spot** number with no
Indian import duty, GST, local premium or making charges — so it was about 17% below the retail
gold rate in India and about 29% below the silver rate.

Observed on 25 December 2026:

| Rate (₹/gram) | Old spot conversion | GoodReturns Chennai | Difference |
|---|---|---|---|
| Gold 24K (999) | 10,872.69 | 12,726 | +17.0% |
| Gold 22K (916) | 9,969.35 | 11,665 | +17.0% |
| Gold 18K (750) | 8,162.68 | 9,545 | +16.9% |
| Silver 999 | 127.76 | 165 | +29.1% |

Source: `https://www.goodreturns.in/gold-rates/chennai.html` and
`https://www.goodreturns.in/silver-rates/chennai.html` (GoodReturns rates are indicative and
exclude GST, TCS and other levies/making charges; the app applies the per-gram rate as published).

## 2. Provider behaviour

`WT_METAL_PROVIDER` selects the live provider (default **`goodreturns`**):

### `goodreturns` (default)

- Fetches two GoodReturns city pages concurrently. The city is selected with
  `WT_METAL_GOODRETURNS_CITY` (default `chennai`), normalised to a safe slug (trimmed,
  lowercased; whitespace/underscores → hyphens; repeated hyphens collapsed and leading/trailing
  hyphens stripped; only ASCII letters, digits and single hyphens accepted; blank resets to
  `chennai`), which derives both URLs:
  - gold: `https://www.goodreturns.in/gold-rates/{city}.html`
  - silver: `https://www.goodreturns.in/silver-rates/{city}.html`
- Explicit overrides take precedence per metal: `WT_METAL_GOODRETURNS_GOLD_URL` and
  `WT_METAL_GOODRETURNS_SILVER_URL` replace the derived URL for gold or silver only (surrounding
  whitespace is trimmed). Blank override values fall back to the city-derived URL (so e.g.
  overriding gold leaves silver derived from the configured city).
- Parses the gold page intro sentence ("₹12,726 per gram for 24 karat gold…, ₹11,665 for 22
  karat…, ₹9,545 for 18 karat…"). If the intro is missing/partial it falls back to the first data
  row of the "Today Gold Price Per Gram" table. If 22K/18K are still missing they are derived
  from 24K using 916/999 and 750/999. Gold 24K is stored as `gold24k_per_gram`, 22K as
  `gold22k_per_gram`, 18K as `gold18k_per_gram` (directly reported values, not derived, when
  present).
- Parses silver from the intro ("₹165 per gram and ₹1,65,000 per kilogram"), falling back to the
  per-kilogram value ÷ 1000 or the "Today Silver Price Per Gram/Kg" table first row. Stored as
  `silver999_per_gram`; 925 sterling is derived at valuation time as 999 × 925/999.
- Stored `MetalRate.source` follows the gold URL: standard GoodReturns hosts are labelled
  `goodreturns.in <City>` (e.g. `WT_METAL_GOODRETURNS_CITY=mumbai` or
  `.../gold-rates/mumbai.html` → `goodreturns.in Mumbai`, `new-delhi` → `goodreturns.in New
  Delhi`), while a non-GoodReturns gold URL override uses its hostname (e.g.
  `https://rates.example.test/...` → `rates.example.test`). Silver-only URL overrides do not
  change the label. The Settings screen shows the latest stored source.
- Uses a 20 s timeout, follows redirects and sends `User-Agent: WealthTracker/0.1` (the site
  returns 200 for this). Non-200 or unparseable pages raise, which the refresh endpoint returns
  as 502 with a clear message; the scheduler logs the failure and the **last known rate is kept**
  (it does not silently fall back to spot).

**Upgrade note for existing `.env` files:** deployments created from the previous
`.env.example` (including copies made by `scripts/bootstrap.sh`) may still pin both URLs to
Chennai:
`WT_METAL_GOODRETURNS_GOLD_URL=https://www.goodreturns.in/gold-rates/chennai.html` and
`WT_METAL_GOODRETURNS_SILVER_URL=https://www.goodreturns.in/silver-rates/chennai.html`.
Explicit URL overrides win over `WT_METAL_GOODRETURNS_CITY`, so setting the city alone keeps
fetching Chennai. Delete or blank both legacy URL lines, restart the app, click **Refresh live
rates now**, and check the `Source:` label in Settings shows the intended city (for example
`goodreturns.in Mumbai`). New installs from the updated `.env.example` and
`scripts/bootstrap.sh` do not pin Chennai URLs; `install.sh` does not write metal URL settings.

### `spot` (optional)

Set `WT_METAL_PROVIDER=spot` to use the old international spot conversion:
`WT_METAL_RATE_GOLD_URL` (default `https://api.gold-api.com/price/XAU`),
`WT_METAL_RATE_SILVER_URL` (`.../XAG`), `WT_METAL_RATE_FX_URL`
(`https://open.er-api.com/v6/latest/USD`). Source label `gold-api.com spot × USD/INR`.
Useful only for testing/comparison; it excludes Indian duty.

Any other provider value raises `unknown metal rate provider`.

## 3. Refresh triggers and revaluation (unchanged)

- Daily APScheduler job `daily_metal_rate_refresh` at `WT_METAL_RATE_REFRESH_HOUR:00`
  (default 10:00 Asia/Kolkata), started in the FastAPI lifespan unless
  `WT_METAL_SCHEDULER_ENABLED=false` (the master switch also pauses month-end snapshots,
  daily 08:00 IST reminders and 09:00 IST recurring monthly investments).
- `POST /api/v1/metal-rates/refresh` and the Settings button **Refresh live rates now** run the
  same flow immediately.
- Each refresh stores a new `metal_rates` row (`override=false`, source as above) and recomputes
  all active gold/silver assets with `details.grams` and `details.purity` (see LLD §6.8). Manual
  overrides (`PUT /metal-rates/override`) still create an override row and revalue immediately.
- Existing stored rates from the old spot provider remain until the next refresh; click
  **Refresh live rates now** after upgrading or wait for the 10:00 IST job. Business and
  investment-account ledgers are unaffected.

## 4. Files and tests

- `src/wealthtracker/config.py` — `metal_provider`, `metal_goodreturns_city` (slug
  validation/normalisation), `metal_goodreturns_gold_url` / `metal_goodreturns_silver_url`
  (explicit overrides, default derived from the city), plus the spot URLs.
- `src/wealthtracker/services/metal_rates.py` — `parse_goodreturns_gold_html`,
  `parse_goodreturns_silver_html`, `_fetch_goodreturns`, `_fetch_spot`, `fetch_live_rates`,
  `rate_source`; `refresh_metal_rates` stores `source=rate_source(settings)`.
- `.env.example` documents the new variables.
- `tests/integration/test_metals_service.py` — GoodReturns intro parsing (HTML entity ₹), table
  fallback, silver per-kg fallback/table fallback, derived 22K/18K when absent, unparseable page
  errors, isolated env handling, city validation/normalisation and URL derivation, blank and
  whitespace override handling, invalid city via env, explicit/legacy URL override precedence,
  source labels (goodreturns default/Chennai, configured city, custom GoodReturns URL, custom
  host, silver-only override, spot), unknown provider rejection, refresh + revalue with fake
  fetcher (including configured-city source), daily 10:00 IST job.
- Live verification on 25 Dec 2026:
  `fetch_live_rates(Settings())` returned `gold24k_per_gram=12726.00`,
  `gold22k_per_gram=11665.00`, `gold18k_per_gram=9545.00`, `silver999_per_gram=165.00`,
  `source="goodreturns.in Chennai"` — matching the GoodReturns Chennai pages.

## 5. Known limits

- Scraping depends on GoodReturns page structure; if they change markup the refresh fails and
  keeps the last rate until the parser is updated or a manual override is saved.
- City is selected by `WT_METAL_GOODRETURNS_CITY` (defaults Chennai) or explicit gold/silver
  URL overrides; legacy `.env` files that pin the old Chennai URLs must blank/delete them first
  (see the upgrade note above). There is no markup/duty calculator; retail rates are used
  directly. Manual override remains available for jeweller-specific rates including making
  charges/GST.
- GoodReturns publishes a single silver rate (treated as 999 fine); 925 sterling derives from it.
