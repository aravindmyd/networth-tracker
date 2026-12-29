# Import & export

Wealth Tracker can export your household ledger as a portable JSON backup or as per-module
CSV files, import a JSON backup back into the current household, and preview/import CSV
templates for ledger, history and family-member modules. The same functions are available in
**Settings → Import & export** and through the REST API.

All amounts in exports and CSV import templates are integer **paise** (`invested_paise`,
`amount_paise`, …); dates are ISO `YYYY-MM-DD`; months are `YYYY-MM`. Exports never include
login credentials, password hashes, sessions or agent tokens.

> **Before importing in replace mode:** download a fresh JSON backup or full backup (or run
> `./scripts/backup.sh` for the whole instance). Replace mode deletes the current household
> ledger. If validation fails, nothing is changed.

## Full backup (ledger + images & documents)

The portable **full backup** is a single ZIP archive for one household containing the ledger
JSON plus every uploaded asset image and entity document referenced by that household. Use it
from **Settings → Import & export** (or the REST API) without shell/Docker access when you
want one restorable file that includes binaries. It is distinct from the JSON-only backup
below (metadata only for attachments) and from the host-wide database/uploads scripts
(`scripts/backup.sh` / `restore.sh`), which cover the entire instance, every household,
credentials/sessions/tokens and global metal rates. Full backups are **per household**:
credentials, password hashes, sessions, agent/OAuth tokens, other households and global metal
rates are never exported or changed.

### Endpoints and auth

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/v1/backup/full` | Owner-only cookie-session streamed ZIP download (`Content-Disposition: attachment; filename="wealth-tracker-full-backup-YYYYMMDD-HHMMSS.zip"`; `application/zip`; response header `X-WealthTracker-Omitted-Orphan-Files` reports omitted unreferenced upload count; only path allowed same-origin framing: `X-Frame-Options: SAMEORIGIN` + production CSP `frame-ancestors 'self'` on success and errors) |
| `GET` | `/api/v1/backup/full/config` | Owner-only cookie-session configured archive/depth limits plus `orphan_upload_files` count for the Settings UI |
| `GET` | `/api/v1/backup/full/status` | Owner-only cookie-session preflight (`ready`, `issues`, `orphan_upload_files`) used before direct browser download |
| `POST` | `/api/v1/restore/full` | Owner-only cookie-session + CSRF multipart restore (`file` = `.zip`, `confirmation` = exact `REPLACE`, `password` = current account password) |

All four endpoints require a **cookie session** (`wt_session`) and reject any
`Authorization` header (Bearer agent tokens are not accepted; HTTP 401 `"Session
authentication required"`). They require the `owner` role (HTTP 403 for other roles).
Restore requires the normal double-submit `X-CSRF-Token` header + same-origin `Origin`
check (403 otherwise). **Auth, owner and rate-limit checks run before the request body is
read**: the route declares no `File`/`Form` parameters; it manually parses
`request.form(max_files=1, max_fields=3)` only after the pre-parse rate-limit decision
(consuming one attempt so password guessing is blocked before body read), rejects
non-multipart content types without reading, and closes every uploaded `UploadFile` in
`finally`. The restore route advertises the multipart schema (`file` binary, `confirmation`,
`password`, all required) and 400/401/403/413/415/422/429 responses through `openapi_extra`
without reintroducing FastAPI `File`/`Form` pre-parsing. The request-body middleware still
caps declared/streamed bodies at `WT_FULL_BACKUP_MAX_BYTES + 1 MiB` multipart overhead (413
before the app reads them), and the uploaded ZIP itself must not exceed
`WT_FULL_BACKUP_MAX_BYTES` (413). **Status distinction:** parser-level multipart failures
(malformed multipart body, more than one uploaded file, more than three form fields via
Starlette `MultiPartException`/HTTP/value errors) return sanitized 400 without echoing the
password; semantic field validation after parsing (missing required field, duplicate/unknown
field, a field with the wrong file/text type, overlong confirmation/password) returns
sanitized 422; wrong confirmation/password mismatches return clear 400. Anonymous, non-owner
and rate-limited requests are rejected before any body read.

**Same-origin framing exception:** the download path `/api/v1/backup/full` (every method,
success and error responses including 400/401/403/413/500) consistently receives
`X-Frame-Options: SAMEORIGIN` and, in production, the normal strict CSP with only
`frame-ancestors 'self'` (all other directives preserved). This allows the Settings hidden
same-origin download iframe to load and read same-origin JSON/text error bodies without main-
page navigation. Every other path (including `/api/v1/backup/full/config`,
`/api/v1/backup/full/status`, `/api/v1/restore/full`, SPA and API routes) keeps
`X-Frame-Options: DENY` / `frame-ancestors 'none'`. The outermost security middleware applies
these headers to exception-handler and middleware error responses as well (including a generic
500 for unhandled exceptions).

Destructive restore is **replace-only** and requires:

- `confirmation` exactly equal to `REPLACE` (case-sensitive; HTTP 400 otherwise), and
- the signed-in account's current password re-verified with Argon2id (`verify_password`; HTTP
  400 `"Current password is incorrect"` otherwise).

Failed confirmation/password/restore attempts share a dedicated limiter keyed by normalized
client IP + account email, reusing `WT_AUTH_MAX_LOGIN_ATTEMPTS` (default 5) and
`WT_AUTH_LOGIN_WINDOW_SECONDS` (default 300). Exceeding it returns 429 with `Retry-After`; a
successful restore resets the key best-effort. Each download appends
`household.full_backup_downloaded`; a successful restore records
`household.full_restore_completed` (plus the normal `import.completed`) in the restore
transaction; failed restore attempts append a best-effort `household.full_restore_failed`
audit after rollback (ambiguous unconfirmed commits record an "outcome unconfirmed; manual
verification is needed" summary rather than "no changes were saved"). Audit summaries never
include raw bytes, file contents, tokens, passwords or error payloads.

```bash
# Download a full backup
curl -sS -b /tmp/wt.cookies \
  "$BASE/api/v1/backup/full" \
  -o wealth-tracker-full-backup.zip

# Restore it (exact confirmation + current password; CSRF header required for cookies)
curl -sS -b /tmp/wt.cookies -X POST "$BASE/api/v1/restore/full" \
  -H "X-CSRF-Token: $(awk '$6 == "wt_csrf" { print $7 }' /tmp/wt.cookies)" \
  -F "file=@wealth-tracker-full-backup.zip;type=application/zip" \
  -F "confirmation=REPLACE" \
  -F "password=WealthLedger#2026"
```

### Archive format (version 1)

Filename: `wealth-tracker-full-backup-YYYYMMDD-HHMMSS.zip` (UTC timestamp). The ZIP contains
only regular files, no directory/symlink/device entries. All entries are written
`ZIP_STORED` (ratio 1.0) by this server so a downloaded archive always passes restore under
the same `WT_FULL_BACKUP_MAX_COMPRESSION_RATIO` (including `1`), while uploaded third-party
archives still face compression-ratio limits:

| Entry | Contents |
|---|---|
| `manifest.json` | Format `wealthtracker.full_backup`, `version: 1`, `created_at` UTC timestamp, `backup` ref (`path: "backup.json"`, format `wealthtracker.export`, version `1`, size, SHA-256), `entries` (every non-manifest file with path, kind `backup`/`asset_image`/`entity_document`, byte size, lowercase SHA-256), `media` mappings and optional `warnings` (e.g. count-only unreferenced upload omission; no filenames/paths) |
| `backup.json` | Existing versioned household JSON export (same `format: "wealthtracker.export"`, `version: 1` shape as `GET /api/v1/export`, including goals, expense categories/expenses and credit cards/bills; attachment metadata only, never binaries or encrypted card statement passwords). Capped at `WT_IMPORT_MAX_BYTES` (default 10 MiB) on build/restore |
| `uploads/<32-hex>.<jpg\|png\|webp>` | Asset image binary referenced by this household (original stored UUID filename) |
| `uploads/documents/<32-hex>.<pdf\|jpg\|png\|webp\|txt>` | Entity document binary referenced by an asset, loan or insurance policy of this household |

`manifest.media` deterministically maps each archived binary to its metadata in `backup.json`
using array positions in export order (assets/loans/policies ordered by id, images by
`sort_order`/id, documents by `created_at`/id):

```json
{
  "format": "wealthtracker.full_backup",
  "version": 1,
  "created_at": "2026-12-27T02:00:00Z",
  "backup": {
    "path": "backup.json",
    "format": "wealthtracker.export",
    "version": 1,
    "size_bytes": 1234,
    "sha256": "…64 lowercase hex…"
  },
  "entries": [
    {"path": "backup.json", "kind": "backup", "size_bytes": 1234, "sha256": "…"},
    {"path": "uploads/<uuid>.png", "kind": "asset_image", "size_bytes": 120, "sha256": "…"},
    {"path": "uploads/documents/<uuid>.pdf", "kind": "entity_document", "size_bytes": 420, "sha256": "…"}
  ],
  "media": [
    {"kind": "asset_image", "path": "uploads/<uuid>.png", "asset_index": 0, "image_index": 0},
    {"kind": "entity_document", "path": "uploads/documents/<uuid>.pdf", "entity_type": "asset", "entity_index": 0, "document_index": 0}
  ],
  "warnings": []
}
```

`manifest.json` is bounded by `min(WT_FULL_BACKUP_MAX_BYTES,
WT_FULL_BACKUP_MAX_UNCOMPRESSED_BYTES, 64 KiB + 1024 bytes × WT_FULL_BACKUP_MAX_FILES)`
(default ~10.3 MiB at 10,000 files; ~66 KiB at the minimum 2 files), checked before reading
it at restore and during build so manifest memory cannot grow independently of the configured
file limit.

`entity_type` is `asset`, `loan` or `insurance_policy`. Every image/document metadata entry in
`backup.json` must have exactly one media mapping and every mapping must point at an existing
export entity + metadata index; missing, extra or duplicate mappings are rejected. JSON/CSV
exports keep their existing metadata-only/skip semantics (JSON import still skips image and
document metadata with `skipped.asset_images`/`skipped.entity_documents`; CSV omits media).
Full backup creation includes only files referenced by the authenticated household's metadata
(other households' files and unreferenced/orphan upload files are excluded and counted as
above); if a referenced stored file is missing, size-mismatched, unreadable or fails content
validation, download fails clearly with 400/415 and does not mutate the ledger or uploads.

### Hard limits and configuration

Limits apply to both download creation and upload restore (all configurable, see
[`CONFIGURATION.md`](CONFIGURATION.md)):

| Setting | Default | Bounds | Enforcement |
|---|---|---|---|
| `WT_FULL_BACKUP_MAX_BYTES` | `536870912` (512 MiB) | 1 KiB–4 GiB | Archive file size (download output and uploaded ZIP); restore body middleware cap is this + 1 MiB multipart overhead; over-limit → 413 |
| `WT_FULL_BACKUP_MAX_UNCOMPRESSED_BYTES` | `1073741824` (1 GiB) | 1 KiB–8 GiB | Sum of declared and actual uncompressed entry bytes (manifest + backup JSON + media); over-limit → 413 |
| `WT_FULL_BACKUP_MAX_FILES` | `10000` | 2–100000 | Total ZIP entries including `manifest.json`/`backup.json`; over-limit → 413 |
| `WT_FULL_BACKUP_MAX_COMPRESSION_RATIO` | `100` | 1–1000 | Maximum uncompressed:compressed ratio per entry and archive-wide (zip-bomb guard); over-limit → 413 |
| `WT_IMPORT_MAX_BYTES` (existing) | `10485760` (10 MiB) | positive integer | Separately caps full backup `backup.json` metadata on build/restore (before loading into memory); over-limit → 413 |
| Manifest cap (derived) | 64 KiB + 1 KiB × max files (clamped by archive/uncompressed caps) | - | Caps `manifest.json` bytes before parsing; over-limit → 413 |

Per-media content/size validation uses the existing upload rules **both when building and
restoring**: images must be JPEG/PNG/WebP magic-validated via `asset_images.validate_image_file`
(disk first-bytes, no full-image buffering) and within `WT_UPLOAD_MAX_IMAGE_BYTES` (default
5 MiB, 413 when too large); documents must be PDF/JPEG/PNG/WebP/safe UTF-8 text validated
incrementally from disk and within `WT_UPLOAD_MAX_DOCUMENT_BYTES` (default 10 MiB; 413 when
too large). Media `content_type` and `size_bytes` in `backup.json` must match the actual
validated file; mismatches are rejected with 400/415. During backup build, missing,
size-mismatched, unreadable or same-size invalid-content stored files fail clearly (400/415)
and never produce a partial download. **Error statuses:** malformed JSON, corrupt/unsafe ZIP
entries, format/version mismatches, checksum/media mismatches and business-rule validation
return 400; manifest/backup JSON *schema* validation failures return 422; over-limit sizes/
counts/ratios/manifest/backup metadata return 413; unsupported media content types/signatures
return 415.

### Safety, validation and atomic rollback

Restore validates the **entire** archive and stages every media file in a private temporary
directory before touching the live database or `WT_UPLOADS_DIR`:

- **ZIP metadata pre-scan before opening `ZipFile`/`infolist()`:** the EOCD (and Zip64 EOCD +
  locator when used) is parsed from a bounded tail read first. A legacy EOCD entry count of
  `0xFFFF` without a Zip64 locator is accepted as a literal **65,535** entries (e.g. Python
  `zipfile` writes 65,535 entries this way) and then enforced against the configured file-count
  and central-directory bounds; `cd_size`/`cd_offset` `0xFFFFFFFF` sentinels still require
  Zip64 metadata. Declared entry count above `WT_FULL_BACKUP_MAX_FILES`, inconsistent/
  out-of-bounds central-directory size/offset, a central directory larger than the configured
  entry-bound metadata allowance (`64 KiB + 2048 bytes × entries`), multi-disk archives, or
  sentinel/truncated Zip64 metadata are rejected (413/400) **without materializing millions of
  `ZipInfo` objects**. **Before constructing `ZipFile`**, the central-directory bytes
  (`cd_offset..cd_offset+cd_size`) are stream-scanned: every central-directory header
  signature/length and record bound is validated, actual record count is counted, archives
  whose actual records exceed the EOCD-declared count or `WT_FULL_BACKUP_MAX_FILES` are
  rejected (even when a high configured max allows the declared count), and malformed/
  truncated/trailing bytes are rejected, all without constructing `ZipInfo` objects. Valid
  Zip/Zip64 archives pass the scan; after opening, the actual infolist count must match.
- ZIP structure: rejects corrupt archives, encrypted entries, unsupported compression,
  non-regular entries (directories, symlinks, devices), duplicate names, empty archives,
  path traversal (`..`), leading `/`, backslashes, drive/colon paths, control characters,
  dot/reserved entries and unexpected files; **zip-slip/zip-bomb safe** (limits above; never
  extracts by untrusted path; staged files get sequential internal names). Restore errors
  name offending manifest/missing/unexpected paths, duplicate/reserved entry paths and
  extra/orphan media paths.
- Manifest/entries/checksums: manifest must be valid JSON within the derived manifest cap with
  format/version 1; JSON parsing pre-scans nesting depth iteratively (max 64) and catches
  `RecursionError` so deeply nested JSON returns a clear 400 instead of a 500/stack crash.
  **The same max-64 nesting limit is enforced on the stored household ledger JSON at backup
  build and preflight** (failing clearly/preflight issue with 400 before producing an archive)
  so every archive created by this server can be restored; normal shallow archives round-trip.
  Backup/file entries must match the exact ZIP member set (no extra/missing/duplicate
  entries), declared sizes and SHA-256 checksums are verified while streaming/decompressing
  each entry with actual-byte caps, and `backup.json` (header-checked and read only up to
  `WT_IMPORT_MAX_BYTES`) must be a valid `ExportPayload` with format/version 1 passing the
  same validation as JSON import.
- Media: every metadata entry in `backup.json` must have exactly one matching media file with
  consistent size/content type; image/document bytes are validated with the existing upload
  validators (magic bytes, declared/MIME match, size, safe plain text, allowlists); missing or
  orphan media and mismatched indices are rejected clearly.
- Replace semantics: restores household settings, owners, custom views, assets/loans/policies,
  credit cards/bills/splits, goals, expense categories/expenses and all history, income,
  snapshots and activity summaries (JSON replace semantics); login users, sessions, agent
  tokens, OAuth grants and global metal rates are untouched and other households'
  ledgers/files are untouched. All existing card bill splits, bills and cards are deleted
  before assets; the only exception is an older backup that omits the `credit_cards` field,
  where existing cards actually referenced by that legacy backup's expenses are retained so
  legacy expense links still resolve (unreferenced cards and every old bill/split are still
  deleted). Credit card statement passwords are never included in the
  archive. Image/document metadata rows are recreated with new
  ids (preserving original name, content type, size, sort order, uploader and created time) and
  stored under new random UUID filenames; the UI shows them after reload.
- **Threading/DB transaction boundary:** ZIP pre-scan/extraction, media validation and hashing,
  backup ZIP writing, orphan directory scanning, and media installation/cleanup run in worker
  threads via `anyio.to_thread.run_sync(..., abandon_on_cancel=False)` without ever touching
  the async DB session; async DB reads/writes stay on the event loop. Auth and metadata read
  transactions are explicitly ended (`session.rollback()`) after capturing needed primitives
  (household id, actor, email, password hash) and before body parsing/spooling or offloaded
  ZIP/media work, so no pooled DB connection is held idle-in-transaction during CPU/disk work
  and no ORM attribute is lazily accessed after rollback. Build/preflight/orphan reference
  reads happen on the event loop, then release the transaction before their worker; restore
  validates/stages and installs validated new files **before starting a fresh DB transaction**
  for replace/audit rows (never installing media inside the transaction), and old household
  file deletion happens after the confirmed commit. Concurrent backups/restores share the
  worker thread pool (anyio default ~40) and disk/CPU; SQLite serializes writes and PostgreSQL
  row locks serialize imports per household, but large media copies/hashes can occupy a worker
  and disk I/O for the duration.
- **Atomicity and conservative ambiguous commit/cancellation:** new media files are installed
  with `O_EXCL`/private `0600` permissions before the DB transaction commits. Pre-commit
  validation or file-install failures roll back the transaction, unlink newly installed files
  and leave old household rows/files intact (old files are deleted only after a confirmed
  commit). **Any `commit()` exception is treated as ambiguous**: this includes real DBAPI/
  dialect commit failures after the server processed COMMIT (where SQLAlchemy may still report
  an active transaction), lost acknowledgements, connection errors, rollback failures and
  probe errors; session transaction state is never used as proof of rollback. A fresh DB
  session probes for the new `household.full_restore_completed` row/restored media rows up to
  4 times with a short bounded wait: if committed is positively observed (even on a later
  probe), newly installed files are preserved and the restore succeeds; if the probe never
  positively confirms committed (including when probes report no rows), newly installed files
  are **preserved for reconciliation** (orphan cleanup can remove them later), the response is
  a clear 400, and the failed audit summary says the outcome is unconfirmed/manual verification
  is needed (never "no changes were saved"), avoiding rows pointing to missing files. Cleanup
  of pre-commit failures still runs even if rollback raises. Cancellation/`BaseException`
  during commit/install preserves an already-committed result and cleans temporary/staging
  files; cancellation during upload spooling or archive preparation removes temp upload/
  staging files. Restore is replace-only; there is no merge mode.
- **Orphan live uploads:** files matching this app's UUID image/document naming conventions
  that are not referenced by any household metadata are counted globally (other households'
  referenced files are not orphans); the configured uploads base is resolved like upload
  services so `WT_UPLOADS_DIR` itself being a symlink works while counts never expose paths/
  filenames. They are omitted from archives; build records a count-only manifest warning (no
  paths/filenames), sets `X-WealthTracker-Omitted-Orphan-Files` on download, and surfaces
  `orphan_upload_files` via config/status for the UI warning. `cleanup-uploads` can remove
  them.
- Response: `ImportResult` with `mode: "replace"`, `household_updated: true`, counts in
  `imported` (including `credit_cards`/`credit_card_bills`/`credit_card_bill_splits` and
  `asset_images`/`entity_documents`), and a `"Full backup restored: ..."` message listing the
  restored counts (same summary fields as JSON import plus images/documents).

## JSON export

> **Uploaded images and documents:** JSON backups include attachment **metadata only**:
> asset images under each asset's `images` array (original name, content type, size, sort
> order, created time) and entity documents under each asset's, loan's and insurance
> policy's `documents` array (original name, content type, size, optional `uploaded_by`,
> created time), never the binary files. Use the **full backup** above for one ZIP including
> binaries, or back up `WT_UPLOADS_DIR` separately (images at the root, documents under
> `documents/`; Docker Compose volume `wealthtracker_uploads` at `/data/uploads`;
> `scripts/backup.sh` writes `backups/wealthtracker-uploads-<stamp>.tar.gz` including
> `documents/` alongside the SQL dump; `scripts/restore.sh` restores it automatically when
> present or when passed as the second argument; restore validates the archive before
> touching Postgres and swaps through a staging directory with rollback, so a corrupt/tar-slip
> archive leaves current uploads untouched). JSON import validates `images` and `documents`
> metadata then **skips** them (counted in `skipped.asset_images` and
> `skipped.entity_documents`) because binaries are not in the JSON; existing attachments on
> merge are untouched, and replace import deletes the household's old image/document rows and
> stored files after the import transaction commits (so uploads must be restored from the
> uploads archive or a full backup). CSV exports do not include images or documents.

> **App uploads:** browser uploads from asset photos and entity documents keep the server limits and accepted types above. Before upload, the web app resizes photos to a 2048px long edge (JPEG quality 0.85), shows original and resized sizes in the preview, and attempts to convert HEIC/HEIF photos to JPEG in the browser. When HEIC decoding is unavailable it rejects them with a clear message asking for JPEG export or the Most Compatible camera setting; the server still accepts only JPEG/PNG/WebP images and PDF/JPEG/PNG/WebP/plain-text documents.


`GET /api/v1/export` returns a downloadable, versioned JSON document with
`Content-Disposition: attachment; filename="wealth-tracker-backup-YYYYMMDD-HHMMSS.json"`.

Top-level shape (`format: "wealthtracker.export"`, `version: 1`):

| Field | Contents |
|---|---|
| `household` | `name`, `timezone`, `financial_year_start_month` |
| `owners` | Family members (`name`, `active`) |
| `custom_views` | Saved views (`name`, `members`) |
| `assets` | Assets, each with nested `images`, `documents` (metadata only), `valuations`, `disposals`, `business_transactions` and `investment_transactions` (gold/silver purchase lots live in `details.metal_purchases`; real-estate area/rate/rate-history live in `details.area_sqft`/`details.rate_paise_per_sqft`/`details.rate_history`; FD/RD deposit terms live in `details` and export uses the effective accrued `current_value_paise`/`invested_paise` as of export; sold rate-driven and sold term-deposit assets export with `current_value_paise: 0` and restore as 0; stocks/mutual funds with units tracking export canonical `units`/`nav_paise` and each `investment_transactions` row carries optional `units`/`nav_paise` snapshots; omitted from older backups) |
| `loans` | Loans, each with nested `schedule` items, `payments` and `documents` (metadata only) |
| `insurance_policies` | Policies, each with nested `premiums` and `documents` (metadata only) |
| `income` | Monthly take-home records (`month`, `owner`, `take_home_paise`) |
| `snapshots` | Monthly net-worth snapshots (`month`, `source`, balances, `locked`, `note`) |
| `goals` | Financial goals (`name`, `target_amount_paise`, `target_date`, `owner`, `status`, `notes`, `sort_order`) with nested `links` (`link_type`, portable `asset_index`, `category`, `allocation_pct`) |
| `expense_categories` | Expense categories (`name`, `bucket`, `color`, `monthly_budget_paise`, `sort_order`) |
| `expenses` | Expenses (`on`, `label`, `amount_paise`, category name, `owner`, `payment_method`, portable `asset_index` and `credit_card_index` plus descriptive card name/issuer/last4, `note`, `source`, `external_ref`) |
| `credit_cards` | Credit cards (`name`, `issuer`, `last4`, `owner`, `credit_limit_paise`, `statement_day`, `due_day`, `annual_fee_paise`, `fee_waiver_spend_paise`, `fee_renewal_month`, `notes`, `status`, optional `closed_on` date); encrypted/plaintext statement passwords are never exported |
| `credit_card_bills` | Monthly credit card bills (`credit_card_index`, `billing_month`, statement/due dates, statement/paid amounts, `paid_on`, `paid_via_app`, portable `paid_from_asset_index`, `status`, `note`) with nested `splits` (`member_label`, `amount_paise`, `reimbursed`, `note`) |
| `activity` | Reduced activity trail (`occurred_at`, `actor`, `source`, `action`, `summary`); entity references and `before_json`/`after_json` are not exported |
| `exported_at` | UTC timestamp of the export |
| `format` / `version` | Required file format identifier (`wealthtracker.export`) and schema version (`1`) |

Global metal rates are **not** part of a household export or import (they are an instance-wide
setting captured by database backups via `scripts/backup.sh`). Existing stored values are
exported as-is even if legacy data contains values that new imports reject (for example a
negative paise amount); export never silently drops allocations or crashes on such rows.
`assets.owner_allocations` is exported as stored and JSON import intentionally validates only
finite numbers 0–100 per entry, accepting any numeric split (integers or fractional decimals,
including zero/partial allocations) from older or new backups and preserving it unchanged. This
is a deliberate import bypass, not limited to legacy data; editing such an asset through
`PATCH /assets/{id}`, the dedicated `/assets/{id}/owners` endpoints, the UI or CSV `assets`
import enforces the stricter positive whole-number integer split totaling 100 (or `{}`
Unassigned), and fractional legacy values are rejected 422 by the strict API/CSV integer schema.

Example:

```bash
curl -sS -b /tmp/wt.cookies \
  "https://localhost:8443/api/v1/export" \
  -o wealth-tracker-backup.json
```

## CSV exports

The `assets` CSV includes jewellery rows naturally: `category=jewellery` with
`details` JSON carrying `metal_type`/`quality`/`weight_gms` (weight is normalized to a
canonical decimal string); `invested_paise` is the optional buy price and `acquired_on` the
purchase date. Importing assets CSV runs the same jewellery validation and live valuation as
the API (missing rates produce an unavailable item, not a guessed value). FD/RD rows carry
their deposit terms in `details` (`principal_paise` or `monthly_installment_paise`,
`annual_rate_pct`, `start_on`, `tenure_months`/`maturity_on`, optional
`compounding_frequency`/`payout_frequency`); CSV export writes effective accrued
`current_value_paise` and `invested_paise` as of export, and CSV import creates through the
asset service (valid deposit terms; `current_value_paise` blank/`0` or matching the computed
value; row/column errors for invalid terms or divergent value). Legacy manual FD/RD rows
without term keys round-trip as manual values. Stocks/mutual funds with `units`/`nav_paise`
export canonical decimal cells (`units` up to 6 decimals, `nav_paise` paise-per-unit up to 4
decimals); CSV export includes these columns blank for legacy/other categories, and CSV import
takes the same optional columns through the asset service (computed value and snapshot
history; old CSV files omitting them stay importable).


`GET /api/v1/export/{module}.csv` returns a UTF-8 CSV with a header row. Nested values
(`owner_allocations`, `details`, `collateral`, `due_rule`, `members`, `splits`) are compact JSON
strings. Text cells beginning with `=`, `+`, `-`, `@`, tab or carriage return are prefixed with
`'` to prevent spreadsheet formula injection. Credit card exports never include statement
password columns, encrypted values or plaintext secrets.

These exports are for spreadsheet analysis and manual backup; they include read-only `id`
and derived/snapshot columns and are not the same layout as the CSV import templates below.

| Module | Columns |
|---|---|
| `assets` | `id, category, name, status, acquired_on, valuation_on, invested_paise, current_value_paise, monthly_investment_paise, units, nav_paise, owner_allocations, notes, details` (`details` carries real-estate `area_sqft`, `rate_paise_per_sqft`, `rate_history`, cost fields and FD/RD deposit terms as JSON; FD/RD `current_value_paise`/`invested_paise` are effective accrued values as of export; `units`/`nav_paise` are canonical decimal strings for stocks/mutual funds, blank otherwise) |
| `valuations` | `id, asset_id, asset_name, on, value_paise, source, note` |
| `loans` | `id, type, name, lender, owner, principal_paise, annual_rate_pct, tenure_months, emi_paise, first_due_on, start_on, maturity_on, opening_paid_instalments, outstanding_principal_paise, remaining_total_paise, status, closed_on, closure_type, collateral` |
| `loan_payments` | `id, loan_id, loan_name, on, amount_paise, principal_paise, interest_paise, fees_paise, mode, note, is_prepayment` |
| `insurance` | `id, category, name, owner, insurer, policy_no, covered, sum_insured_paise, premium_paise, frequency, next_due_on, status, due_rule` |
| `premiums` | `id, policy_id, policy_name, on, amount_paise, period_covered, note` |
| `income` | `id, month, owner, take_home_paise` |
| `expenses` | `id, on, label, amount_paise, category_id, category_name, owner, payment_method, asset_id, asset_name, credit_card_id, credit_card_name, note, source, external_ref` (derived names are blank when the reference is absent or outside the household) |
| `credit_cards` | `id, name, issuer, last4, owner, credit_limit_paise, statement_day, due_day, annual_fee_paise, fee_waiver_spend_paise, fee_renewal_month, notes, status, closed_on` (no statement password or encrypted secret column) |
| `credit_card_bills` | `id, credit_card_id, credit_card_name, billing_month, statement_date, due_date, statement_amount_paise, paid_amount_paise, paid_on, paid_via_app, paid_from_asset_id, paid_from_asset_name, status, note, own_pocket_paise, splits` (`splits` is JSON with `member_label`, `amount_paise`, `reimbursed`, `note`) |
| `business_transactions` | `id, asset_id, asset_name, kind, owner, on, amount_paise, reinvested_paise, note` |
| `investment_transactions` | `id, asset_id, asset_name, kind, on, amount_paise, units, nav_paise, note` (`units`/`nav_paise` are snapshot values for stocks/MF `value_update` rows, blank otherwise) |
| `snapshots` | `id, month, source, assets_paise, liabilities_paise, net_worth_paise, invested_paise, note, locked` |
| `owners` | `id, name, active` |
| `custom_views` | `id, name, members` |
| `goals` | `id, name, target_amount_paise, target_date, owner, status, notes, sort_order, links` (`links` is a JSON array of portable link objects with `link_type`, `asset_id`, `asset_name`, `category` and `allocation_pct`; `asset_name` is the canonical household asset name and `asset_id` the local analysis id) |

Example:

```bash
curl -sS -b /tmp/wt.cookies \
  "https://localhost:8443/api/v1/export/assets.csv" \
  -o assets.csv
```

An unknown module returns `404`.

## CSV import

CSV import supports sixteen modules: `assets`, `valuations`, `loans`, `loan_payments`,
`insurance`, `premiums`, `income`, `owners`, `expenses`, `credit_cards`,
`credit_card_bills`, `goals`, `business_transactions`, `investment_transactions`,
`snapshots` and `custom_views`. Each module offers a downloadable headers-only template whose
column names follow the REST schemas and CSV export naming. The workflow is **download
template → fill rows → preview (`dry_run=true`) → confirm import (`dry_run=false`)**.

### Endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/v1/import/{module}/template.csv` | Download a fully quoted, headers-only CSV template |
| `POST` | `/api/v1/import/{module}.csv?dry_run=true\|false` | Validate/preview (default `dry_run=true`) or atomically import a CSV |

Both require the normal authenticated session cookie. The `POST` also requires the
`X-CSRF-Token` header and an allowed `Origin` when sent by a browser, exactly like the JSON
import. Unknown modules return `404`. The CSV import endpoints do not replace or alter the
existing JSON import or CSV exports.

### Templates and columns

Templates contain only the header row (all cells quoted) so they cannot accidentally import
example data.

| Module | Template columns (required in **bold**) | Notes |
|---|---|---|
| `assets` | **category**, **name**, `owner_allocations`, `acquired_on`, `invested_paise`, `current_value_paise`, `monthly_investment_paise`, `units`, `nav_paise`, `valuation_on`, `notes`, `details` | `category` is one of `business`, `real_estate`, `nps`, `epf`, `fd`, `rd`, `gold`, `silver`, `stocks`, `mutual_funds`, `bank`, `cash`, `other`. `owner_allocations` is a JSON object of owner name → non-boolean integer percentage: blank/`{}` means Unassigned; a non-empty split must reference existing household members (active or inactive; canonicalized with Unicode casefold; ambiguous legacy matches rejected), have no duplicate owners (canonical or raw duplicates), at most 100 entries, positive whole-number shares 1–100 and total exactly 100; `details` is a JSON object. For `stocks`/`mutual_funds`, optional `units` (positive plain decimal ≤1e12, ≤6 decimals) and `nav_paise` (positive Decimal paise per unit ≤1e14, ≤4 decimals) must be supplied together or both blank; `current_value_paise` is computed as `round_half_up(units × nav_paise)` so it may be blank/`0` or must match, and the opening value update records the units/NAV snapshot. For `real_estate`, `details` may include `area_sqft` (>0, finite, ≤10,000,000, max 6 decimals), `rate_paise_per_sqft` (positive integer paise, requires area) and optional `rate_history` (≤500 unique non-future dated entries; input order is flexible and the server sorts ascending; notes ≤200 chars). When area and rate are present the current value is computed as `round_half_up(area × rate)`, so `current_value_paise` may be blank/`0` or must equal the computed value; legacy/manual real estate without a rate keeps the supplied `current_value_paise`. For `fd`/`rd`, `details` may include `principal_paise` (FD) or `monthly_installment_paise` (RD) > 0 ≤9×10^15, `annual_rate_pct` 0–100 (≤4 decimals, plain decimal strings only), `start_on` (not future and within a supported calendar range so maturity/tenure does not overflow year 9999), `tenure_months` 1–600 or matching `maturity_on`, `compounding_frequency` (`simple`/`annual`/`half_yearly`/`quarterly` default/`monthly`) and `payout_frequency` (`cumulative` default; `periodic` FD requires simple compounding; RD only cumulative); current value is computed as of import date so `current_value_paise` may be blank/`0` or must equal the computed value, and legacy manual FD/RD without term keys keep manual values. CSV assets are validated by the asset service (strict area/rate/deposit checks always apply; duplicate/future rate dates, >500 explicit entries or automatic appends beyond 500, and divergent current values are row errors). Imported assets start `active`. Old CSV files without `units`/`nav_paise` columns remain valid and import as legacy rupee-only assets. |
| `valuations` | **asset_name**, **value_paise**, `on`, `source`, `note` | `asset_name` must uniquely match an **active** asset in the current household (sold/archived assets are rejected). `on` defaults to today; `source` defaults to `manual` (max 20); `note` is max 500. Every row appends valuation history; the asset's current value and valuation date are updated only when it has no date or the row date is on/after the stored `valuation_on` (same-date rows use last-write order in the file). Older/backdated rows therefore never roll back a newer value/date. Business and investment-ledger assets reject valuations (use their ledgers instead). |
| `loans` | **name**, **principal_paise**, `type`, `lender`, `owner`, `annual_rate_pct`, `tenure_months`, `emi_paise`, `first_due_on`, `start_on`, `maturity_on`, `opening_paid_instalments`, `collateral` | `type` is one of `personal`, `shop`, `gold`, `other` (default `personal`). `annual_rate_pct` is a percentage (default `0`). `collateral` is a JSON object. The normal loan service generates the schedule; imported loans start `active`. |
| `loan_payments` | **loan_name**, **amount_paise**, `on`, `principal_paise`, `interest_paise`, `fees_paise`, `mode`, `note`, `is_prepayment` | `loan_name` must uniquely match an **active** loan in the current household. `amount_paise` must be positive; `on` defaults to today and cannot be in the future. Rows for the same loan within the CSV file must have non-decreasing dates (and cannot precede the latest recorded payment date), so out-of-order rows are rejected instead of consuming/recasting instalments in file order. Supply `principal_paise` and `interest_paise` together, or leave both blank to let the loan service calculate the split; their sum must equal `amount_paise` when provided (explicit splits are marked `split_explicit` so later edits preserve them). **CSV exports always include the split columns, so re-importing an exported `loan_payments` CSV supplies splits for every regular row and imports all regular rows as explicit**; leave split columns blank to keep auto-derived replay. `fees_paise` defaults to `0`; `mode` is max 40 and `note` max 500. `is_prepayment` is `true`/`false` (default `false`); prepayments go through the prepayment service; regular-loan prepayments cannot exceed outstanding principal (regular-loan `principal_paise` must equal `amount_paise`, `interest_paise` must be `0`, fees must be blank/`0`, and `mode` is `reduce_tenure` default or `reduce_emi`; gold-loan prepayments clear accrued interest first). Rows update loan balances and regular prepayments recast the schedule. |
| `insurance` | **name**, `category`, `owner`, `insurer`, `policy_no`, `covered`, `sum_insured_paise`, `premium_paise`, `frequency`, `due_rule`, `next_due_on` | `category`: `life`, `health`, `vehicle`, `other` (default `life`). `frequency`: `monthly`, `quarterly`, `half_yearly`, `semi_annual`, `annual`, `yearly` (default `annual`). `due_rule` is a JSON object. Imported policies start `active`. |
| `premiums` | **policy_name**, **amount_paise**, `on`, `period_covered`, `note` | `policy_name` must uniquely match an **active** policy in the current household (cancelled/lapsed/matured policies reject premiums). `amount_paise` must be positive; `on` defaults to today and cannot be in the future; rows for the same policy within the CSV file must have non-decreasing dates. `period_covered` is max 120 and `note` max 500. Historical/backdated rows (`on < next_due_on` and `on < today`) append history without advancing `next_due_on`; current/early-today or overdue payments (`on >= next_due_on` or `on == today`) advance it like the REST endpoint. |
| `income` | **month**, **take_home_paise**, `owner` | `month` is `YYYY-MM`; `owner` is blank for the unassigned bucket or a family member name. |
| `owners` | **name**, `active` | `name` is required (max 80) and must be unique within the household (case-insensitive, including inactive owners); `active` is `true`/`false` (default `true`). Appends new family members; existing or in-file duplicate names are row errors. |
| `expenses` | **on**, **label**, **amount_paise**, `category`, `owner`, `payment_method`, `asset_name`, `credit_card_name`, `note`, `external_ref` | `label` max 200, `amount_paise` positive integer paise; `payment_method` is `upi`, `bank`, `cash`, `credit_card`, `debit_card` or `other` (default `upi`). `category` must uniquely match an existing expense category in the household (loan-bucket categories remain accepted for historical rows), `owner` must be an existing family member or blank, and optional `asset_name`/`credit_card_name` must uniquely match records in the household. Blank `external_ref` rows derive a stable per-content dedupe key while explicit refs must be unique in the file; re-importing the same linked or unlinked row skips duplicates with a warning. |
| `credit_cards` | **name**, **due_day**, `issuer`, `last4`, `owner`, `credit_limit_paise`, `statement_day`, `annual_fee_paise`, `fee_waiver_spend_paise`, `fee_renewal_month`, `notes`, `status`, `closed_on` | `name` max 120 and must be unique in the household (case-insensitive); `due_day` 1–31, optional `statement_day` 1–31, `last4` exactly 4 digits, `fee_renewal_month` 1–12, `status` `active` or `closed` (default `active`), `owner` must already exist, and `closed_on` is an optional ISO date allowed only when `status` is `closed` (a closed row without it gets the business date). Each row adds a new card without a statement password; statement passwords are never imported from CSV. |
| `credit_card_bills` | **card_name**, **billing_month**, **statement_amount_paise**, `statement_date`, `due_date`, `paid_amount_paise`, `paid_on`, `paid_via_app`, `note` | `card_name` must uniquely match an existing card in the household, `billing_month` is `YYYY-MM`, and `statement_amount_paise` is non-negative integer paise; `paid_amount_paise` defaults to `0`, `due_date` defaults from the card billing cycle, and status derives from paid vs statement amount. Each card can have one bill per month; an existing bill is a row error rather than overwritten. CSV bills do not import splits or `paid_from_asset` links; use JSON backup/restore for full bill fidelity. |
| `goals` | **name**, **target_amount_paise**, `target_date`, `owner`, `status`, `notes`, `sort_order`, `links` | `name` is trimmed (max 120) and `target_amount_paise` must be positive integer paise; `target_date` is an optional ISO date, `owner` is optional and must already exist in the household, `status` is one of `active`, `achieved`, `paused`, `archived` (default `active`), `notes` max 500, and `sort_order` defaults `0`. `links` is a JSON array (max 100 entries) of objects `{link_type, asset_name, asset_id, category, allocation_pct}` (`link_type` may be omitted when it can be inferred from `asset_name`/`asset_id` vs `category`). Asset links require `asset_name` (unique case-insensitive household asset, active/sold/archived all allowed) or fallback `asset_id` within the household; when both are present `asset_name` is authoritative (the exported `asset_id` is an analysis aid) and stale/cross-household ids are ignored. Category links require a valid asset category and cannot carry asset fields. `allocation_pct` defaults `100` and must be integer 1–100; duplicate targets within one goal are row errors. Links are validated by the goals service, including the active-goal explicit asset allocation sum <=100% overlap guard. Existing household goals with the same case-insensitive name are updated in place: all fields (including name casing) are overwritten and the link set is fully replaced (blank `links` clears all links), with a preview/commit warning; duplicate goal names within the file are row errors, and ambiguous legacy duplicate existing names are rejected. Imported goals use the same input rules as `POST/PATCH /goals`; updates do not emit individual `goal.updated` activity events (one `import.completed` event is written). |
| `business_transactions` | **asset_name**, **kind**, **amount_paise**, `owner`, `on`, `reinvested_paise`, `note` | `asset_name` must uniquely match an active `business` asset in the current household (unknown, cross-household, non-business, inactive or ambiguous duplicate names are row errors). `kind` is `investment`, `profit` or `capital_withdrawal`; `amount_paise` is positive integer paise; `owner` is blank (Unassigned) or an existing household member; `on` defaults to today and cannot be in the future; `reinvested_paise` defaults `0`, is only allowed for `profit`, and cannot exceed `amount_paise`; `note` max 500. Rows append ledger entries in file order through the business ledger service, enforce non-negative member capital balances and re-sync the business asset's derived invested/capital value. There is no duplicate guard (re-importing appends duplicates). |
| `investment_transactions` | **asset_name**, **kind**, **amount_paise**, `on`, `units`, `nav_paise`, `note` | `asset_name` must uniquely match an active NPS, EPF, stocks or mutual funds asset in the current household (unknown, cross-household, non-investment, inactive or ambiguous duplicate names are row errors). `kind` is `investment`, `redemption` or `value_update`; `on` defaults to today and cannot be in the future; `amount_paise` must be positive for investment/redemption and non-negative for value_update; `note` max 500. `units`/`nav_paise` are optional together (`positive decimal`, 6/4 decimal places) only for stocks/mutual funds `value_update` rows; their `round_half_up(units × nav_paise)` must equal `amount_paise`, and units/NAV on other kinds or NPS/EPF are row errors. Rows append entries through the investment ledger service: replay validates redemptions against available value, manual `value_update` is rejected while units/NAV tracking is active, and units/NAV value updates enforce chronological valuation-date rules. There is no duplicate guard (re-importing appends duplicates). |
| `snapshots` | **month**, **assets_paise**, **liabilities_paise**, `source`, `net_worth_paise`, `invested_paise`, `note`, `locked` | `month` is `YYYY-MM`, `assets_paise` and `liabilities_paise` are non-negative integer paise; `source` max 20 defaults `manual`; `net_worth_paise` when blank is derived as `assets_paise - liabilities_paise` and when supplied must equal that difference (negative net worth is allowed); `invested_paise` defaults `0`; `note` max 500; `locked` accepts `true`/`false` (default `false`). Snapshots upsert by month like JSON merge: duplicate months within the file are row errors; an existing `locked` month is skipped with a warning and never overwritten; an existing unlocked month is updated in place (including its `locked` flag) with a warning; new months are inserted. |
| `custom_views` | **name**, **members** | `name` is trimmed, max 80, and unique per household case-insensitively; `members` is a JSON array (max 100 entries) of existing household family member names (strings; blank entries ignored, canonical names resolved and deduplicated, at least one required after resolution). New views are created through the views service. Existing household views with the same case-insensitive name are skipped with a warning (members are not changed); duplicate view names within the file are row errors. |

Optional columns may be omitted from the uploaded header; required columns must be present.
Every header must be a known column of that module; unknown, duplicate or empty header names
are rejected. Column order is flexible. Owner/owner-allocation names must match an existing
family member in the household (case-insensitive; canonical spelling is stored). CSV import
does not create family members through `assets`/`loans`/`insurance`/`income`/`expenses`/
`credit_cards`; use the `owners` module, Settings → Family members or JSON import.

History modules (`valuations`, `loan_payments`, `premiums`) reference an existing parent by
the exported name columns (`asset_name`, `loan_name`, `policy_name`). Matching is
case-insensitive within the current household only; parent assets, loans and policies must be
active. Unknown, cross-household, inactive, closed or ambiguous duplicate parent names are
reported as row errors on that column; parent records are never created by a history import.
Expenses likewise resolve optional `asset_name` and `credit_card_name` by unique household
name, and credit card bills resolve `card_name`; unknown, cross-household or ambiguous names
are row errors on those columns. Names inside the same household should be unique when
importing linked rows.

Goals CSV uses a single `links` JSON column (not a separate module) so each goal row is
self-contained for analysis and import; exported links include both the local `asset_id` and
portable `asset_name`, plus `category` and `allocation_pct`. Business and investment ledger
imports require a parent asset to already exist and never create assets; investment cost
basis/current value and business invested/capital values are recalculated by their services.
Snapshot and custom-view imports read their JSON/balance conventions as documented above.

### Request format and examples

Send the raw CSV text as the request body with `Content-Type: text/csv; charset=utf-8`.
JSON/multipart bodies are not used. `dry_run` defaults to `true` for safety; pass
`dry_run=false` only to commit.

```bash
# Download a template
curl -sS -b /tmp/wt.cookies \
  "https://localhost:8443/api/v1/import/assets/template.csv" \
  -o assets-template.csv

# Preview (dry-run): validates everything, writes nothing
curl -sS -b /tmp/wt.cookies -X POST \
  "https://localhost:8443/api/v1/import/assets.csv?dry_run=true" \
  -H "Content-Type: text/csv; charset=utf-8" \
  -H "X-CSRF-Token: $(awk '$6 == "wt_csrf" { print $7 }' /tmp/wt.cookies)" \
  --data-binary @assets.csv

# Commit: all rows succeed or none are saved
curl -sS -b /tmp/wt.cookies -X POST \
  "https://localhost:8443/api/v1/import/assets.csv?dry_run=false" \
  -H "Content-Type: text/csv; charset=utf-8" \
  -H "X-CSRF-Token: $(awk '$6 == "wt_csrf" { print $7 }' /tmp/wt.cookies)" \
  --data-binary @assets.csv
```

Example `assets.csv` (quoted fields support commas and newlines; JSON cells are quoted):

```csv
"category","name","owner_allocations","acquired_on","invested_paise","current_value_paise","monthly_investment_paise","units","nav_paise","valuation_on","notes","details"
"real_estate","Family flat","{""Alex"": 100}","2020-04-01","500000000","650000000","0","","","2026-01-01","Near park, 2BHK","{""area_sqft"": 1200}"
"real_estate","Rental flat","{""Alex"": 100}","2021-06-01","400000000","500000000","0","","","2026-01-01","","{""area_sqft"": 1000, ""rate_paise_per_sqft"": 500000}"
"stocks","Index fund","{""Alex"": 60, ""Sam"": 40}","2024-01-10","10000000","12000000","500000","10.5","10000","2026-06-30","","{}"
```

Example `income.csv`:

```csv
"month","owner","take_home_paise"
"2026-12","Alex","15000000"
"2026-12","","2500000"
```

### Response and preview semantics

`dry_run=true` performs the same parsing, schema checks and service/domain validation as a
commit inside a savepoint that is always rolled back. It writes no ledger rows, creates no
owners/activity, and never emits `import.completed`. A parseable CSV returns HTTP `200` with
`valid: true` or `valid: false` plus row errors; file-level problems (empty/invalid/oversized
CSV, bad headers, malformed quotes, too many rows/columns) return `400`/`413`.

Each issue has `row` (header is row `1`; non-blank data rows follow as `2`, `3`, …),
`column` (the offending column name), and `message`. For row-shape errors such as a short or
trailing row, `column` is `null` because the error applies to the whole row.

`dry_run=false` requires all rows to validate; any row error rolls back the entire import and
returns `400` with the first errors (including row number and column) in `detail`. On success
all rows are committed in one transaction, and one `import.completed` activity event is
written with `module`, row count, counts by record type and warning count (no file contents or
secrets). Count keys are `assets`, `valuations`, `loans`, `loan_payments`,
`insurance_policies`, `premium_payments`, `income_records`, `owners`, `expenses`,
`credit_cards`, `credit_card_bills`, `goals`, `business_transactions`,
`investment_transactions`, `snapshots` and `custom_views`. Skipped rows (locked snapshots,
existing custom views and deduped expenses) are not counted as imported and are reported as
warnings.

Example response (`dry_run=true` with one bad row):

```json
{
  "module": "assets",
  "dry_run": true,
  "valid": false,
  "total_rows": 2,
  "valid_rows": 1,
  "invalid_rows": 1,
  "counts": {"assets": 1},
  "warnings": [],
  "errors": [
    {
      "row": 3,
      "column": "invested_paise",
      "message": "cannot be negative"
    }
  ],
  "message": "Preview found 1 error(s) across 1 row(s). Fix the CSV and preview again."
}
```

### Parsing, validation and limits

- Encoding: UTF-8 with optional BOM (CRLF or LF line endings). Invalid UTF-8 and NUL/binary
  content are rejected. The UI uploads the selected file's raw bytes so the server can
  enforce this strictly.
- CSV structure: strict quoting (unterminated quotes or junk after a closing quote return
  `400`); blank lines anywhere (including before the header) are ignored; short or trailing
  rows are reported as row errors with `column: null` (expected column count must match the
  header). Rows are numbered with the header as row `1` and non-blank data rows as `2`, `3`, …
  Skipped blank rows do not consume a row number. More than 64 fields in a single record is
  rejected with `400`.
- Headers: duplicate, empty or unknown columns are rejected with `400`; missing required
  columns are rejected with `400`. Extra example/notes columns are never silently ignored.
  Echoed header/error values are truncated and error lists are bounded.
- Values: ASCII digits only for integers, dates, months and percentages (Unicode digits are
  rejected); integer paise only for money columns (no decimals or currency symbols),
  non-negative and within signed 64-bit range where stored in BIGINT columns; dates
  `YYYY-MM-DD`; months `YYYY-MM`; percentages like `10.5` (0–1000, up to 8 decimals); JSON
  object cells (`owner_allocations`, `details`, `collateral`, `due_rule`) must parse to
  objects with finite numbers and nesting depth ≤ 32. `owner_allocations` values must be
  non-boolean integers 1–100 (no floats or strings) with positive shares totaling exactly 100
  when non-empty (`{}`/blank = Unassigned; existing household owners only, no duplicate names,
  max 100 entries). Enum fields use the explicit lowercase
  values listed above. Text lengths follow the database/API limits.
- Domain rules: rows are created through the existing asset, valuation, loan, payment/
  prepayment, insurance, premium, income, owner, expense and credit-card services, so
  future-dated opening investments, monthly-investment categories, loan schedule/EMI/gold-loan
  rules, owner existence, income month rules, valuation eligibility (active assets only;
  out-of-order history preserved), active-loan payment rules (dates <= business day, no
  future/out-of-order payments, prepayments capped at outstanding principal), gold-loan
  interest allocation, regular-loan prepayment recast, active-policy premium rules (dates <=
  business day, historical rows do not advance `next_due_on`), expense category/owner/asset/
  card linkage and positive amounts, credit card unique name/owner/status/day/last4 rules,
  bill month/amount/card rules and single bill per card-month, real-estate
  area/rate/rate-history validation and rate-driven computed-vs-supplied current-value
  consistency are enforced, and owner name uniqueness is enforced. Goals rows run through the
  goals service (owner existence, valid asset/category links, duplicate link rejection and the
  active-goal 100% asset allocation overlap guard). Business transaction rows run through the
  business ledger service (active business asset, valid kind, positive amount, profit
  reinvested bounds, non-negative member capital balances) and investment transaction rows run
  through the investment ledger service (active investment asset, kind/date/amount and
  redemption replay rules, units/NAV value-update rules). Snapshot balance equality, locked
  month preservation and custom-view owner/member validation are enforced. Rejected rows
  never partially create records. `tenure_months` is capped at 1,200 (100
  years) and total remaining CSV loan schedule rows are budgeted at 50,000 to avoid unbounded
  schedule generation in preview (gold/bullet loans and instalments already paid via
  `opening_paid_instalments` do not consume the budget). `amount_paise` in `loan_payments`
  and `premiums` must be positive; `active` and `is_prepayment` accept only `true`/`false`.
- Duplicate handling: `assets`, `loans`, `insurance`, `valuations`, `loan_payments`,
  `premiums`, `credit_cards`, `owners`, `business_transactions` and
  `investment_transactions` append a new record for every valid row (owner names, credit card
  names and business/investment parent asset references are unique in practice, so existing
  duplicate owner/card names and duplicate in-file names are row errors instead). Assets,
  loans, insurance policies, credit cards, valuations, payments, premiums and ledger
  transactions have no general duplicate guard, so importing the same CSV twice duplicates
  those records (re-importing payments applies balance/schedule side effects again, and
  premiums duplicate history (historical rows still do not advance `next_due_on`), so preview
  first). `credit_card_bills` rejects a second bill for the same card and `billing_month`
  instead of overwriting it. `expenses` use stable `external_ref` or content dedupe keys:
  repeated rows are skipped with preview warnings and never duplicated, while duplicate
  explicit `external_ref` values within the same file are row errors. `income` upserts by
  `(month, owner)` like the income API: existing rows are updated and reported as preview
  warnings; duplicate `(month, owner)` keys within the same file are row errors. `goals`
  upsert by case-insensitive name, overwrite all goal fields and replace the full link set
  (warnings for updates; duplicate names within the file are row errors). `snapshots` upsert
  by `month`: unlocked months update with a warning, locked months are skipped with a warning
  and preserved, and duplicate months within the file are row errors. `custom_views` skip
  existing case-insensitive view names with a warning (no member update) and reject duplicate
  names within the file. Imported assets/loans/policies always start `active`; schedules,
  card bill splits/payment-from links, file attachments and per-row audit events are not
  imported via CSV (use JSON import for full-fidelity restore).
- Limits: request body ≤ `WT_IMPORT_MAX_BYTES` (default 10 MiB; `413` before parsing), at
  most 5,000 data rows per CSV file (`400`), at most 64 fields per record (`400`), and the loan
  schedule budget above. Row-level errors are returned for every bad row in preview; commit
  error summaries list the first 8 errors with truncated messages.

### Not yet implemented

The original Excel-spreadsheet importer (sheet-specific mapping) remains planned; see
[`LLD.md`](LLD.md#15-build-status--roadmap). Loan schedules are generated or recast by the loan
service rather than imported directly, and credit card bill splits / `paid_from_asset` links
are only restored through JSON/full backup. Use JSON import for full-fidelity restore of all
history (including goal link indexes, snapshot/ledger fidelity and card splits), and CSV
exports/imports for spreadsheet workflows.

## JSON import

Jewellery assets are validated (metal/quality combination, weight > 0, non-negative buy
price, non-future purchase date, notes length) and their live value/valuation date are
recomputed from the latest stored metal rate on import; sold jewellery is **not** revalued and
stays at value 0 with no valuation date. FD/RD assets with term keys are validated/normalized
and active/archived values are recomputed from the terms as of the import date (so a day-old
backup's accrued value updates without blocking restore; stored invested/acquired start are
derived); sold term deposits must have `current_value_paise = 0` and stay at 0 with summary
status sold; legacy manual FD/RD rows without term keys keep their supplied manual values and
details. Invalid `images` or `documents` metadata (unsupported content type, empty/bad name or
size) is rejected, valid metadata is skipped with `skipped.asset_images`/`skipped.entity_documents`
as described above. Older backups without the `documents` field import normally (empty).
Stocks/mutual-fund JSON and full-backup restores preserve both the latest units/NAV snapshot
and ledger-derived current/invested values; when contributions, redemptions or monthly-plan
entries occurred after the last snapshot those values legitimately differ, and the restore
replays/validates the ledger rather than forcing snapshot value equality.


`POST /api/v1/import` accepts a JSON export document as the request body. It requires the
normal authenticated session cookie **and** the `X-CSRF-Token` header, like every other unsafe
REST call. The request body is capped by `WT_IMPORT_MAX_BYTES` (default 10 MiB); larger bodies
return HTTP `413`.

Query parameters:

| Parameter | Values | Default | Notes |
|---|---|---|---|
| `mode` | `merge` or `replace` | `merge` | Merge is additive; replace is a destructive full restore |
| `confirm` | `replace` | - | Required only for `mode=replace`; omitted/mismatched returns `400` |

```bash
# Safe additive import (default)
curl -sS -b /tmp/wt.cookies -X POST \
  "https://localhost:8443/api/v1/import?mode=merge" \
  -H 'Content-Type: application/json' \
  -H "X-CSRF-Token: $(awk '$6 == "wt_csrf" { print $7 }' /tmp/wt.cookies)" \
  --data-binary @wealth-tracker-backup.json

# Destructive full restore
curl -sS -b /tmp/wt.cookies -X POST \
  "https://localhost:8443/api/v1/import?mode=replace&confirm=replace" \
  -H 'Content-Type: application/json' \
  -H "X-CSRF-Token: $(awk '$6 == "wt_csrf" { print $7 }' /tmp/wt.cookies)" \
  --data-binary @wealth-tracker-backup.json
```

Loan export records include optional `base_tenure_months`/`base_emi_paise`, each payment
includes optional `recast_snapshot` and `split_explicit`, so restored regular-loan
prepayments remain editable/reversible and manual splits stay explicit. Import validates base
terms (positive base tenure/EMI for scheduled non-gold loans; `tenure_months` and base tenure
≤1200 months) and recast snapshot shape/version/schedule lines. Older backups without those
fields still import; missing base fields fall back to current tenure/EMI, and older backups
missing `split_explicit` infer flags from stored splits by replaying auto-split rules for
non-gold no-prepayment loans (historical custom splits become explicit and survive later
replay; auto rows remain auto; prepayment-loan regular rows are conservatively marked
explicit; gold ignores the marker). Prepayments without snapshots restore as legacy
(non-reversible) history.

### Merge vs replace

| Data | Merge (default) | Replace |
|---|---|---|
| Household settings | Kept unchanged | Overwritten from `household` |
| Owners | Reused by case-insensitive name; missing names added | Replaced with imported owners |
| Custom views | Existing view name skipped; new views added | Replaced with imported views |
| Assets, loans, insurance policies and their history | Appended as new records (importing the same file twice duplicates them) | Current rows deleted, then imported rows restored |
| Credit cards and credit card bills | Appended as new records (bills and splits belong to the newly imported cards) | All current card bill splits/bills/cards deleted before assets, then imported rows restored. For legacy backups omitting `credit_cards`, only existing cards actually referenced by the backup's expenses are retained; unreferenced cards and all old bills/splits are deleted |
| Goals | Upserted by case-insensitive goal name; links replaced | Replaced |
| Expense categories and expenses | Existing categories reused by name; duplicate expense `external_ref` rows skipped | Replaced (existing rows deleted before assets/categories are recreated) |
| Income | Upserted by `(month, owner)` | Replaced |
| Snapshots | Updated by month; existing locked snapshots are skipped | Replaced |
| Activity | Existing history kept; adds `import.completed` | Existing activity replaced by exported activity summaries, then adds `import.completed` |
| Global metal rates | Never touched | Never touched |
| Login users, sessions, agent tokens | Never touched | Never touched |

Referenced owner names that are missing from the `owners` list are created automatically
(active) so imports from older data still work. Importing into `replace` while validation
fails leaves the existing ledger untouched. Imports commit in one transaction; if the DB
commit itself raises or its acknowledgement is ambiguous, normal JSON import returns a generic
400 `Import completion could not be confirmed; verify data before retrying` (never full-
backup/file/reconciliation wording) and callers should verify data before retrying. Full
backup restore keeps its own unconfirmed-outcome response/audit and preserved-file
reconciliation described above.

Response example:

```json
{
  "mode": "merge",
  "household_updated": false,
  "imported": {
    "assets": 5,
    "loans": 1,
    "insurance_policies": 1,
    "credit_cards": 1,
    "credit_card_bills": 2,
    "credit_card_bill_splits": 2,
    "expenses": 1,
    "income_records": 1,
    "snapshots": 1
  },
  "skipped": {"custom_views": 1, "owners": 2},
  "message": "Merge import complete: 5 assets, 1 loans, 1 policies, 1 credit cards, 2 credit card bills, 2 bill splits, 1 income records, 1 snapshots, 0 goals, 0 goal links, 0 expense categories, 1 expenses, 0 owners, 0 custom views, 0 loan schedule items, 0 loan payments, 0 premiums."
}
```

`message` is a human-readable single-line summary of restored counts. Core entity counts
(assets, loans, policies, credit cards, credit card bills, bill splits, income records,
snapshots, goals, goal links, expense categories, expenses, owners, custom views, loan
schedule items, loan payments and premiums) are always listed, with `0` when nothing of
that kind was imported. Nonzero history counts (valuations, disposals, business/investment
transactions and activity events) are appended when present, and full backup restore also
appends images and documents. The `imported` dictionary keys are unchanged.

### Validation and safety

- The document must have `format: "wealthtracker.export"` and `version: 1`. Unknown
  format/version returns `400`.
- The full document is validated before any writes (missing metadata/unknown fields or wrong
  JSON shapes return `422`; business-rule problems return `400`). Required metadata is
  `format: "wealthtracker.export"` and `version: 1`.
- Validation includes:
  - non-negative paise amounts and rates within 0–1000% p.a.; `quantity_sold` non-negative;
  - known asset categories, loan types/statuses, policy categories/frequencies/statuses,
    transaction kinds, and a valid IANA `household.timezone`;
  - real-estate `details` carrying `rate_paise_per_sqft` or `rate_history` is validated and
    normalized: finite positive `area_sqft` ≤10,000,000 with ≤6 decimals, positive integer
    `rate_paise_per_sqft` ≤1,000,000,000 requiring an area, computed value ≤9e15 paise,
    optional `rate_history` ≤500 unique non-future ISO dates with notes ≤200 chars (input
    order is flexible; the server sorts ascending). When area + rate drive a value, active
    and archived assets require `current_value_paise == round_half_up(area × rate)`, while
    **sold** rate-driven assets require `current_value_paise == 0` and import preserves 0
    (does not override from details). Older backups with no rate/rate-history fields import
    unchanged with raw legacy details (including legacy-invalid/over-precision/zero
    `area_sqft`) and manual values; CSV input always goes through the asset service and is
    strictly validated;
  - business transactions only on business assets, investment transactions only on
    NPS/EPF/stocks/mutual-funds assets, no valuations/disposals on business or
    investment-ledger assets, monthly investment only on investment accounts;
  - stocks/mutual-fund `units`/`nav_paise` pairs (positive, bounded, ≤6/≤4 decimals) are
    validated with exact 60-digit Decimal arithmetic; investment-transaction snapshot fields
    are allowed only on stocks/MF `value_update` rows, must equal `round_half_up(units ×
    nav_paise)` and the row's `amount_paise`; the latest `value_update` snapshot must match
    the asset-level snapshot (both null for legacy assets), so old backups without fields
    import unchanged;
  - every investment-ledger category replays its `investment_transactions` through
    `domain.investments.replay` in chronological `(on, payload order)`; asset
    `invested_paise`/`current_value_paise` must equal the replayed cost basis/value, which
    may differ from the latest units×NAV snapshot after post-snapshot contributions,
    redemptions or monthly-plan entries; un-replayable histories (e.g. over-redemption) and
    tampered asset totals are rejected before any writes;
  - `reinvested_paise ≤ amount_paise` for profit entries and zero for other business kinds;
  - positive amounts for investment/redemption ledger entries;
  - unique schedule item numbers per loan, unique snapshot months, unique income keys per
    `(month, owner)`, unique owner/view names (case-insensitive), unique credit card bills per
    `(credit_card_index, billing_month)`;
  - credit card fields: non-blank name ≤120, optional issuer ≤80, exactly four ASCII digits
    for `last4`, owner ≤80, non-negative credit limit/fee/waiver values, `statement_day` and
    `due_day` 1–31, `fee_renewal_month` 1–12, status `active`/`closed`, optional `closed_on`
    date allowed only on closed cards (older backups without it remain importable); any
    `statement_password_enc`/plaintext password field is rejected by the strict schema and
    never exported or imported;
  - credit card bills: `credit_card_index` must reference `credit_cards`, `billing_month`
    `YYYY-MM`, non-negative statement/paid amounts, status `unpaid`/`partial`/`paid`,
    `paid_from_asset_index` (optional) must reference a `bank` or `cash` asset, split
    `member_label` non-blank ≤80 and `amount_paise` positive with the split total not exceeding
    the statement amount (≤100 splits per bill);
  - expenses may reference a card by portable `credit_card_index` (preferred) and/or the
    descriptive `credit_card_name`/issuer/last4 fields; older backups without
    `credit_cards`/`credit_card_bills` or without `credit_card_index` import normally. In
    merge mode legacy name references resolve against existing household cards first (then
    cards carried in the backup); in replace mode new backups resolve against imported cards,
    while older backups that omit `credit_cards` delete all existing bills/splits and all
    unreferenced cards, retaining only existing cards actually referenced by legacy backup
    expenses so those expense links still resolve;
  - closed loans require `closed_on`; owner/view/asset/loan/policy/card names must be
    non-blank and within database column lengths.
- Auth, sessions, password hashes, agent tokens and global metal rates are never imported or
  deleted. Concurrent imports for the same household are serialized with a row lock on
  PostgreSQL (SQLite serializes writes at the database level).
- Size limits: request body ≤ 10 MiB (`WT_IMPORT_MAX_BYTES`), total imported rows ≤ 100,000
  (including distinct referenced owner names and bill splits), and per-list caps (owners/views
  1,000; assets 20,000; loans 10,000; insurance policies 10,000; credit cards 1,000; income
  20,000; snapshots 5,000; goals 1,000; expense categories 500; expenses/credit card bills
  50,000; activity 50,000; per-asset owner allocations 100, images 50, documents 100, valuations
  10,000, disposals 2,000, ledger entries 50,000; per-loan schedule 5,000, payments 50,000,
  documents 100; per-policy premiums 50,000, documents 100; per-credit-card-bill splits 100).
- An `import.completed` audit event is written with the merged/replaced counts. Activity
  imported in replace mode contains only the summary fields listed above (entity references
  and diff payloads are not restored).

## In the UI

**Settings → Import & export** is organized into three focused tabs so common actions are not
buried in one long page:

- **Backup:** two side-by-side export choices explain exactly what is included. **Full backup
  (with images & documents)** shows the configured hard-limit explanation and an orphan-upload
  warning (count only) from `GET /api/v1/backup/full/config`. **Download full backup** first
  calls `GET /api/v1/backup/full/status` (preflight checks stored files/content/limits); if
  ready it triggers a direct same-origin download targeted at a hidden iframe so the browser
  streams the ZIP to disk without a JS Blob/full-memory buffer and a post-preflight error
  response loads in the iframe instead of navigating the main page. The server's download-path
  framing exception (`X-Frame-Options: SAMEORIGIN`; production CSP `frame-ancestors 'self'` on
  `/api/v1/backup/full` success and error responses only) lets the same-origin iframe load and
  read JSON `detail`/plain-text error bodies into a clear `role="alert"` error notice; on
  success the UI shows a "download started" notice (including omitted orphan count when >0).
  Preflight failures show clear errors without starting a download. **JSON backup (no media)**
  downloads the compact ledger JSON (attachment metadata only). The owner-only controls are
  disabled for non-owners with an explanatory note.
- **Restore:** two separate restore cards. **Restore full backup (ZIP)** selects a `.zip`,
  shows a destructive-replace warning, requires typing exact `REPLACE` and the current account
  password, uploads with progress, shows validation/server errors and reloads household data
  with a summary notice on success. **Import JSON backup (no media)** chooses a `.json` backup
  and picks **Merge** or **Replace**; replace shows a warning and requires typing `replace`.
  JSON import restores ledger data only; binary images/documents are not restored. On success
  the page reloads and shows a summary notice.
- **CSV tools:** **Export CSV** lists all 16 supported export modules (including goals,
  expenses, credit cards and credit card bills in addition to ledger/history/reference
  modules) and downloads the chosen CSV. **Import CSV** supports all 16 supported modules
  (assets, valuations, loans, loan payments, insurance, premiums, income, owners, expenses,
  credit cards, credit card bills, goals, business transactions, investment transactions,
  monthly snapshots and custom views): choose a module, download its template, select a `.csv` file,
  review the auto-matched column mapping, click **Preview CSV** to run the dry-run, review row
  counts, warnings and row-level errors, then click **Import N rows** to commit. The form
  resets after a successful import and shows busy, error and success feedback.

The tab list uses standard keyboard Left/Right/Home/End navigation and the active panel is
associated with its tab. Works at 1440/1280/1024/768/390px with accessible labels, hints, focus
movement to invalid fields and no horizontal overflow.
