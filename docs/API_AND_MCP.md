# API & MCP guide

Wealth Tracker exposes a JSON REST API under `/api/v1` and an MCP server at `/mcp/`.
Interactive OpenAPI documentation is generated at `/docs` (ReDoc at `/redoc`). The full
endpoint and MCP tool catalogue lives in [`LLD.md`](LLD.md#7-rest-api-apiv1).

## REST API basics

- **Base URL:** `https://<your-host>/api/v1` (dev: `http://localhost:8000/api/v1`).
- **Content type:** JSON for normal endpoints; CSV import endpoints take raw CSV with
  `Content-Type: text/csv; charset=utf-8`. Money is integer **paise**; dates are ISO
  `YYYY-MM-DD`; months are `YYYY-MM`.
- **Public version endpoint:** `GET /api/v1/version` (`?refresh=1` bypasses TTL cache) returns `VersionOut` with running `version` plus optional latest-release check metadata (`latest_version`, `release_url`, `update_available`, `release_check_status`, `release_check_error`, `checked_at`)
  without authentication (still `Cache-Control: no-store` and normal security/request-id
  headers). The Settings **App updates** section uses it for the in-app update check; it never
  updates the server container. See [CLIENT_UPDATES.md](CLIENT_UPDATES.md).
- **Auth:** browser session cookie `wt_session` (`HttpOnly`) set by register/login (and
  invite acceptance; invite links use the URL fragment `/accept-invite#token=…` so the token
  is never sent in HTTP requests or proxy access logs). Every unsafe request (`POST`, `PUT`, `PATCH`, `DELETE`) from a
  cookie-authenticated client must also send `X-CSRF-Token` equal to the readable `wt_csrf`
  cookie. Login, register, `POST /api/v1/auth/accept-invite` and the public password-reset
  request/confirm endpoints do not require a CSRF token (but still reject cross-site
  `Origin` headers). Domain `/api/v1` endpoints also accept a scoped **REST agent token** as
  `Authorization: Bearer wt_agent_...`; see [REST agent tokens](#rest-agent-tokens).
- **Roles:** every user has role `owner` or `member` in one household. Members share the
  household ledger and day-to-day financial endpoints and manage their own password,
  sessions and MCP OAuth grants; owners additionally manage household settings, family-member
  labels, custom views, metal-rate overrides/refresh, REST agent tokens, JSON/CSV exports
  and imports (CSV templates remain available to members), and users/invites. Member
  requests to owner-only routes return 403; bearer agent tokens remain valid on domain
  endpoints but are rejected (401) on cookie-only admin routes such as users/invites,
  agent-token management and export/import. See [Household members, roles and
  invites](#household-members-roles-and-invites).
- **Errors:** REST non-2xx responses use the structured envelope below (request ID in both
  `X-Request-ID` and `error.request_id`; 400/401/403/404/409/413/415/422/429/500 and related
  statuses are mapped consistently). A deprecated top-level `detail` field remains for 0.1.x
  backwards compatibility. Validation 422 details contain only `type`, `loc`, `msg`
  (`input`/`ctx` stripped so passwords/tokens are never echoed). See
  [Error envelope, request IDs and mappings](#error-envelope-request-ids-and-mappings).
- **Tenant isolation:** the household is derived from the signed-in user; IDs from another
  household return 404.
- **REST API** accepts session cookies + CSRF (browser/UI) or scoped hashed REST agent tokens
  (`Authorization: Bearer wt_agent_...`) on domain endpoints. Cookie-only routes
  (auth/sessions, OAuth consent/token management, agent-token management, export/import
  including full backup/restore, household users/invites) reject bearer headers; owner-only
  routes among them also require an owner session (members get 403). MCP at `/mcp/` accepts OAuth 2.1 access tokens (plus the interim static
  `WT_MCP_AUTH_TOKEN` fallback documented below); agent tokens are not valid at `/mcp/`.

### Error envelope, request IDs and mappings

Every HTTP response (REST, OAuth, MCP, health, static/SPA, downloads and redirects) carries an
`X-Request-ID` header. The server accepts an incoming `X-Request-ID` only when it is a single
header value of 1–128 characters from `[A-Za-z0-9._:-]` (surrounding whitespace trimmed);
missing, duplicate or unsafe values are replaced with a fresh `req_<32 hex>` ID. Request IDs are
correlation-only (never used for authentication/authorization) and are attached to server log
records. Malicious/oversized IDs are never reflected. Request-ID ownership lives in
`request_context.py` (one ContextVar, one middleware/header injection); `errors.py` repeats
the same id in REST `error.request_id` and #47 access/error logs share it. Cross-module tests
(`tests/integration/test_request_id_correlation.py`) assert
`error.request_id == X-Request-ID == access-log request_id` across REST/OAuth/MCP/health and
middleware/error paths.

REST errors under `/api/v1` use this JSON envelope (including errors from middleware,
exception handlers and body/rate-limit guards):

```json
{
  "error": {
    "code": "validation_error",
    "message": "Request validation failed",
    "details": [
      {"type": "string_too_short", "loc": ["body", "new_password"], "msg": "String should have at least 12 characters"}
    ],
    "request_id": "req_4f8b7c1d2e3f4a5b6c7d8e9f0a1b2c3d"
  },
  "detail": [
    {"type": "string_too_short", "loc": ["body", "new_password"], "msg": "String should have at least 12 characters"}
  ]
}
```

- `error.code` is a stable machine-readable code; `error.message` is a client-safe message;
  `error.details` is `null` unless structured details apply (sanitized validation issues for
  422); `error.request_id` equals the `X-Request-ID` header.
- `detail` is the deprecated 0.1.x compatibility field (same string or sanitized validation
  list as before). New clients should read `error.message`/`error.details`; the bundled SPA
  reads the envelope first and falls back to `detail`, OAuth string errors and HTML/network
  fallbacks.
- **5xx responses never expose internals:** every status `>= 500` (500 `internal_error`,
  502 `bad_gateway`, 503 `service_unavailable`, etc.) returns the fixed message
  `"Internal server error"` (and legacy `detail: "Internal server error"`),
  `details: null` and the request ID; exception/domain detail, tracebacks, SQL, request
  bodies and secrets are never sent to clients. Server-side error logging records
  `request_id`, `status`, `code`, percent-encoded `path` (no query string, control chars /
  spaces / U+2028 / U+2029 escaped, length capped at 256), `method` and, for 5xx, the
  exception class and stack frame locations only, never request bodies, query strings,
  tokens, passwords or exception text.
- **422 sanitization:** every validation error detail is reduced to `type`, `loc`, `msg`
  (never `input`, `ctx`, `url` or submitted secret values).

| HTTP | `error.code` | Typical use |
|---|---|---|
| 400 | `domain_error` | Service/domain rule violation (`DomainError`, upload/backup validation, invalid reset/invite token) |
| 400 | `bad_request` | Route-level `HTTPException` validation such as mutually exclusive `owner`/`view_id` |
| 401 | `unauthorized` | Missing/expired session, invalid login or REST agent token (preserves `WWW-Authenticate` where applicable) |
| 403 | `forbidden` | CSRF/Origin rejection, owner-only route, insufficient agent-token scope (preserves `WWW-Authenticate`) |
| 404 | `not_found` | Missing resource, cross-household ID, unknown import/export module |
| 405 | `method_not_allowed` | Unsupported HTTP method |
| 409 | `conflict` | Registration closed, duplicate pending invite/existing account or other state conflict |
| 413 | `payload_too_large` | Body, upload, import or full-backup limit exceeded |
| 415 | `unsupported_media_type` | Wrong CSV `Content-Type`, unsupported uploaded/stored media type |
| 422 | `validation_error` | Pydantic/FastAPI request validation or semantic full-restore/backup schema error |
| 429 | `rate_limited` | Login/reset/API rate limit (with `Retry-After`) |
| 500 | `internal_error` | Unhandled exception; generic message + request ID only |
| 502 | `bad_gateway` | Upstream metal-rate provider failure (generic message only) |
| 503 | `service_unavailable` | Shared rate-limit store unavailable (generic message, fail closed with `Retry-After: 1`) |

Other 4xx statuses use a standard snake_case code (`not_acceptable`, `request_timeout`,
`gone`, `uri_too_long`, etc.); unknown statuses fall back to `http_error` (4xx) or
`server_error` (5xx). Domain/upload/full-backup exceptions carrying a `status_code` map by
that status (for example upload too large → 413 `payload_too_large`, unsupported image type →
415 `unsupported_media_type`, full-backup limit → 413 `payload_too_large`).

**Path-aware protocol and non-REST responses are never wrapped in the REST envelope.** The
error shape is selected from the normalized request path for middleware, body caps, CSRF,
rate limits, validation and exception handlers alike:

- **REST surface:** `/api/v1` and everything beneath it except `/api/v1/oauth/consent`
  (and its subpaths/trailing slash). All REST operations in OpenAPI include a `default`
  response referencing `ErrorEnvelopeOut`.
- **OAuth surface:** `/oauth`, `/oauth/*`, `/.well-known/oauth-*`,
  `/.well-known/openid-configuration`, and the entire `/api/v1/oauth/consent` flow
  (including trailing slash/subpaths). Every OAuth error (route handlers, body cap, CSRF/
  Origin, auth dependencies, validation, pre-auth and route rate limits, 404/405 and
  unhandled 5xx) returns `{"error": "...", "error_description": "..."}` (or an error
  redirect query for `/oauth/authorize`) with `Cache-Control: no-store` and preserved
  headers such as `Allow`/`Retry-After`/`WWW-Authenticate`; it never returns the REST
  envelope. Generic OAuth status mapping: 400/403/405/413/415/422 `invalid_request`, 401
  `unauthorized`, 404 `not_found`, 429 and 503 `temporarily_unavailable` (503 takes
  precedence over the generic 5xx `server_error` code mapping), other 5xx `server_error`
  with fixed description `"Internal server error"`. Route-specific OAuth codes
  (`invalid_client`, `invalid_grant`, `invalid_scope`, `invalid_target`,
  `access_denied`, ...) are preserved. `/api/v1/oauth/tokens` management endpoints are REST
  and use the REST envelope. Unknown non-SPA `/oauth/*` paths return a JSON OAuth 404 (the
  SPA fallback serves only `/oauth/consent`).
- **MCP surface:** `/mcp`, `/mcp/*` keep JSON-RPC/tool errors, auth-wrapper responses,
  `WWW-Authenticate` challenges and legacy `{"detail": "..."}` middleware/auth/body/rate-
  limit/404/405/500 shapes; no REST envelope is injected into MCP payloads. Pre-auth 429
  returns `{"detail":"Too many requests. Try again later."}` with `Retry-After`, pre-auth
  503 returns `{"detail":"Internal server error"}` with `Retry-After: 1`, and every response
  still carries `X-Request-ID`/`Cache-Control: no-store` as applicable.
- **Health** (`/health`) keeps its `{status, app, environment}` shape (including the
  `status: "unavailable"` 503 body + `Retry-After: 1`), and still carries `X-Request-ID`;
  other non-API middleware errors use legacy `{"detail": "..."}` rather than wrapping the
  REST envelope.
- **Static/SPA/HTML, CSV, ZIP and streaming/file downloads** keep their native response
  bodies on success; errors generated before a stream/file response are normal REST
  envelope/HTTP errors. Full backup/restore errors use the REST envelope (the iframe download
  page reads `error.message` and its `detail` fallback).

### OpenAPI schema and generated TypeScript contracts

FastAPI serves the live OpenAPI document at `GET /openapi.json` (interactive docs at `/docs`,
ReDoc at `/redoc`). The repository commits a deterministic snapshot at
`apps/web/openapi.json` and generates the TypeScript data contracts used by the SPA at
`apps/web/src/generated/api.ts` (annotated auto-generated; do not edit by hand).

- **Generation:** `scripts/export_openapi.py` imports `wealthtracker.main:app` directly in an
  isolated temp working directory with `WT_*` environment variables removed and bytecode
  writes disabled, then writes `app.openapi()` as canonical JSON (`indent=2`, sorted keys,
  trailing LF newline; reads use `newline=""` and writes `newline="\n"` so CRLF drift is
  detected). No uvicorn server, database, Redis, or other runtime service is needed.
  `apps/web/scripts/generate-api.mjs` then runs `swagger-typescript-api` 13.15.0
  programmatically with data contracts only (no HTTP client or route namespaces), union
  enums, and sorted types. Fixed inputs/options make generation deterministic; the generator
  has no `peerDependencies` and pins `typescript` `^6.0.3` as a nested runtime dependency
  while the app uses TypeScript 7.1.2.
- **Commands (repo root or `apps/web`):**

  ```sh
  # repo root
  npm --prefix apps/web run generate:api     # write snapshot + generated TS
  npm --prefix apps/web run check:api        # snapshot vs FastAPI app + generated TS vs snapshot
  npm --prefix apps/web run check:api:types  # generated TS vs committed snapshot only (Node-only)
  npm --prefix apps/web run test:api         # snapshot/contract/alias guard tests (Node)
  uv run python scripts/export_openapi.py --check  # snapshot-only check

  # inside apps/web
  npm run generate:api
  npm run check:api
  npm run check:api:types
  npm run test:api
  ```

  `generate:api` and `check:api` select Python via `WT_PYTHON`, then `.venv/bin/python`, then
  `python3`; they require the backend dependencies for importing FastAPI.
  `check:api:types` needs only Node/npm. CI runs the Python snapshot check (and the pytest
  snapshot test in `tests/unit/test_openapi_schema.py`) in the backend job, and
  `npm run check:api:types` plus `npm run test:api` in the frontend job, so a backend schema
  change that is not reflected in the committed snapshot fails CI, and a stale or manually
  edited generated TypeScript file fails CI even when the snapshot is current.
- **Frontend usage:** `apps/web/src/api.ts` remains the runtime request wrapper: fetch with
  `credentials: 'include'`, `X-CSRF-Token` from `wt_csrf`, 401 session handling, error
  extraction, file downloads and XHR uploads are unchanged. Its exported API types are now
  aliases to generated contracts (responses wrapped with `RequiredFields` because FastAPI marks
  defaulted fields optional in OpenAPI even though responses include them; a few nested
  contracts such as `DepositSummary`, transactions, summaries and CSV issues are overridden
  with the corresponding stricter aliases while still keyed to generated fields; strict
  request aliases likewise restore required `PolicyCategory` and optional
  `PolicyCategory`/`PremiumFrequency` updates without null, and narrow `details`/`collateral`
  dictionaries to `Record<string, unknown>`). `apps/web/tests/types/apiContract.ts` is
  included by `tsconfig.json` and rejects bad/missing policy enums, `any` dictionary values
  and missing required full-backup config/status fields (`FullBackupConfig` /
  `FullBackupStatus` aliases of generated `FullBackupConfigOut` / `FullBackupStatusOut`) at
  compile time. Explicit
  types remain only where the backend does not publish a Pydantic schema (the dict/list-returning
  OAuth token and consent-details responses: `OAuthToken`, `OAuthConsentScopeDetail`,
  `OAuthConsentDetails`) and for UI-only unions/filters (`DocumentEntityKind`,
  `LoanStatusFilter`, `PolicyCategory`, `PremiumFrequency`, `PrepaymentMode`).
- **Error contract:** all REST operations carry a `default` response referencing
  `ErrorEnvelopeOut`; `ErrorInfoOut.details` is typed as
  `list[ValidationIssueOut] | dict[str, Any] | null` (no bare `any`) and `ValidationIssueOut`
  defines `type`, `loc` (`string | integer` components) and `msg`. OAuth operations are not
  assigned the REST envelope response.
- **Divergence caught at compile time:** a generated field/type rename or removal breaks
  `npm run typecheck`/`npm run build` where `api.ts` aliases the generated contract; the
  Python snapshot test catches backend schema edits that were never exported. The generated
  TypeScript is erased at build time, so no runtime behavior changes. Limitations: wrapper
  path/method strings are not compile-time checked against OpenAPI operations, and the
  dict-returning OAuth response shapes above are not represented in `components.schemas`.

### First-run registration

Registration is open only while no user exists; afterwards it returns 409. Passwords must be
8–20 characters, have at least 5 distinct characters, not be common, and not contain your
name or email local part.

```sh
BASE=http://localhost:8000          # use https://your-host in production
curl -sS -c /tmp/wt.cookies -X POST "$BASE/api/v1/auth/register" \
  -H 'Content-Type: application/json' \
  -d '{
    "household_name": "Our household",
    "name": "Asha",
    "email": "you@example.com",
    "password": "WealthLedger#2026"
  }'
```

The response sets two cookies:

- `wt_session`: `HttpOnly`, `Secure` in production, `SameSite=Lax`;
- `wt_csrf`: readable by JavaScript, used for the double-submit header.

### Sign in, read state and make a write

```sh
# Sign in (also accepts an Origin header from the same site; cross-site origins are rejected)
curl -sS -c /tmp/wt.cookies -X POST "$BASE/api/v1/auth/login" \
  -H 'Content-Type: application/json' \
  -d '{"email": "you@example.com", "password": "WealthLedger#2026"}'

# Read the CSRF token from the cookie jar (or from GET /api/v1/auth/me -> "csrf_token")
CSRF=$(awk '$6 == "wt_csrf" { print $7 }' /tmp/wt.cookies)

# Who am I?
curl -sS -b /tmp/wt.cookies "$BASE/api/v1/auth/me"

# Create an asset (net worth is derived from assets, loans, valuations and ledgers)
curl -sS -b /tmp/wt.cookies -X POST "$BASE/api/v1/assets" \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" \
  -d '{
    "category": "real_estate",
    "name": "Family flat",
    "invested_paise": 500000000,
    "current_value_paise": 650000000,
    "acquired_on": "2020-04-01",
    "owner_allocations": {"Asha": 100}
  }'

# Jewellery asset (category jewellery): value is computed from live rates, never manual.
# details: metal_type gold|silver|platinum, quality 22K/24K/18K or 999/925/800 or 950/999/900,
# weight_gms (net precious-metal weight, >0). invested_paise = optional buy price.
curl -sS -b /tmp/wt.cookies -X POST "$BASE/api/v1/assets" \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" \
  -d '{"category":"jewellery","name":"Wedding chain","invested_paise":5000000,
       "acquired_on":"2024-02-15","details":{"metal_type":"gold","quality":"22K","weight_gms":10}}'
# Response includes current_value_paise, current_value_available, valuation_message and
# valuation_on (rate date). If the metal rate is missing: current_value_available=false,
# valuation_message explains, current_value_paise=0 and the item is excluded from net worth.

# Net worth summary
curl -sS -b /tmp/wt.cookies "$BASE/api/v1/networth"
```

### Jewellery, metal rates and asset images

- `jewellery` is a normal Assets category in `GET/POST/PATCH /api/v1/assets` with
  `owner_allocations`, `status` archive/restore, audit events, net-worth/category lines,
  allocation class (defaults to Jewellery; override via `details.asset_class`; gold/silver assets default to Silver / Gold Coins) and
  snapshots. `details.weight_gms` accepts decimal strings/numbers and is stored/returned as a
  canonical decimal string (e.g. `"1.111"`). Partial `details` PATCHes merge incoming keys over
  existing details so omitted `metal_type`/`quality`/`asset_class` are preserved; send
  `{"details":{"asset_class":null}}` to clear the chart override. Archive→restore always
  recomputes the live value from the latest rate (or marks it unavailable if the rate is now
  missing). Invalid metal/quality combinations, weight ≤ 0, negative buy price, future
  purchase dates, notes > 1000 chars, non-empty `current_value_paise` on create/PATCH,
  `valuation_on` on PATCH and `POST /assets/{id}/valuations` are rejected with HTTP 400.
  Disposing jewellery with no buy price is rejected with HTTP 400 (`DomainError`), because
  realised gain would be misleading; owner/custom-view filtered lists include the same
  `current_value_available` / `valuation_message` fields as the full list while aggregates
  exclude unavailable items.
- `GET /api/v1/metal-rates/latest`, `PUT /api/v1/metal-rates/override` and
  `POST /api/v1/metal-rates/refresh` include nullable `platinum999_per_gram`; override accepts
  the same key. Every supplied override value must be a finite positive decimal (rupees/gram)
  with at most 2 decimal places; blank/invalid/non-positive/over-precision values return 400
  without saving a new rate. Silver 925/800 and platinum 950/900 are derived from the 999
  rates. Refresh revalues active gold/silver/jewellery; a missing or ambiguous/invalid
  platinum source clears platinum jewellery to the unavailable state instead of guessing a
  value. `GET /api/v1/uploads/config` returns `upload_max_images_per_asset` and
  `upload_max_image_bytes` for client validation.
- Asset images are household-scoped and work with cookie + CSRF or REST bearer tokens
  (`wealth:read` for GET, `wealth:write` for POST/DELETE). Limits default 5 images per asset
  and 5 MiB each (`WT_UPLOAD_MAX_IMAGES_PER_ASSET`, `WT_UPLOAD_MAX_IMAGE_BYTES`); JPEG, PNG
  and WebP are validated by magic bytes (SVG/HTML rejected). Errors: 400 invalid/count,
  413 too large, 415 unsupported type, 404 unknown asset/image/cross-household; success
  responses: list returns metadata (`url` points at the content endpoint), upload returns
  metadata list, delete returns `{"status":"removed"}`. Content responses use stored type,
  `X-Content-Type-Options: nosniff`, `Content-Disposition: inline` and private/no-store
  caching. `Content-Disposition`/path traversal/XSS are prevented via UUID storage names and
  extension/content validation.

```sh
# Upload one or more images (files is repeatable; file is also accepted once)
curl -sS -b /tmp/wt.cookies -X POST "$BASE/api/v1/assets/12/images" \
  -H "X-CSRF-Token: $CSRF" -F "files=@ring-front.jpg;type=image/jpeg" \
  -F "files=@ring-back.png;type=image/png"
# List metadata, fetch content, delete one
curl -sS -b /tmp/wt.cookies "$BASE/api/v1/assets/12/images"
curl -sS -b /tmp/wt.cookies "$BASE/api/v1/assets/12/images/34/content" -o ring.jpg
curl -sS -b /tmp/wt.cookies -X DELETE -H "X-CSRF-Token: $CSRF" \
  "$BASE/api/v1/assets/12/images/34"
```

```sh
# Manual metal rate override including platinum 999 (per gram INR)
curl -sS -b /tmp/wt.cookies -X PUT "$BASE/api/v1/metal-rates/override" \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" \
  -d '{"gold24k_per_gram":"10000","gold22k_per_gram":"9160",
       "gold18k_per_gram":"7500","silver999_per_gram":"999","platinum999_per_gram":"2700"}'
```

### Document attachments (assets, loans, insurance)

- Every asset, loan and insurance policy can have private document attachments (PDF, JPEG,
  PNG, WebP or non-empty UTF-8 plain text without active markup/control characters) stored
  under `WT_UPLOADS_DIR/documents/` with metadata in `entity_documents` (DB CHECK constraints
  allowlist content types and require positive size). Limits default to 10 documents per
  entity, 10 MiB per file and a 100 MiB aggregate batch (1 KiB–256 MiB max)
  (`WT_UPLOAD_MAX_DOCUMENTS_PER_ENTITY`, `WT_UPLOAD_MAX_DOCUMENT_BYTES`,
  `WT_UPLOAD_MAX_DOCUMENT_BATCH_BYTES`); `GET /api/v1/documents/config` returns all three for
  the UI. Files stream to private staging and validate incrementally before final copy;
  request bodies are capped at `min(max_documents × max_document_bytes, batch_bytes) + 1 MiB`
  (413 before parsing); oversized files/batches return 413, unsupported/active types
  (SVG/HTML/JS/archives/executables) return 415, invalid content/declared MIME mismatches,
  empty files or over-limit batches return 400.
- `GET/POST /api/v1/assets/{id}/documents`, `GET/POST /api/v1/loans/{id}/documents` and
  `GET/POST /api/v1/insurance-policies/{id}/documents` list metadata (`id`, `original_name`,
  `content_type`, `size_bytes`, `uploaded_by`, `created_at`, `url`) and upload one or more
  multipart `files` (or `file`). `GET .../documents/{document_id}/content` serves the file
  with stored `Content-Type`, `X-Content-Type-Options: nosniff`,
  `Content-Disposition: attachment` and private/no-store caching.
  `DELETE .../documents/{document_id}` deletes metadata + the stored file and returns
  `{"status":"removed"}`.
- Assets can be attached/read whether active, archived or sold; closed loans still accept
  documents. Permanently deleting a loan or policy (or a replace import) removes its
  documents and stored files; deleted/missing entities return 404. Cross-household and
  cross-entity IDs return 404. Cookie writes require CSRF; REST bearer tokens work with
  `wealth:read` for GET/list/download and `wealth:write` for POST/DELETE. Uploads are audited
  as `document.uploaded` and deletes as `document.removed`. JSON backups include document
  metadata only under each entity's `documents` array (import skips it with
  `skipped.entity_documents`; CSV exports omit it); use the portable full backup ZIP
  (`GET /api/v1/backup/full` / `POST /api/v1/restore/full`) to include binaries for one
  household, or back up the uploads volume at host level.

```sh
# Upload documents (files is repeatable; file is also accepted once)
curl -sS -b /tmp/wt.cookies -X POST "$BASE/api/v1/assets/12/documents" \
  -H "X-CSRF-Token: $CSRF" -F "files=@sale-deed.pdf;type=application/pdf" \
  -F "files=@notes.txt;type=text/plain"
# List metadata, download (attachment), delete
curl -sS -b /tmp/wt.cookies "$BASE/api/v1/assets/12/documents"
curl -sS -b /tmp/wt.cookies "$BASE/api/v1/assets/12/documents/34/content" -o sale-deed.pdf
curl -sS -b /tmp/wt.cookies -X DELETE -H "X-CSRF-Token: $CSRF" \
  "$BASE/api/v1/assets/12/documents/34"
# Same routes under /loans/{id}/documents and /insurance-policies/{id}/documents
```

### Filtered asset XIRR

`GET /api/v1/assets/xirr` returns the money-weighted XIRR summary for the Assets page's
current filter scope. It reuses the same combined dated-cash-flow logic as household
Portfolio XIRR (business and investment ledgers, metal purchase lots, dated assets, owner
share scaling, current value as terminal flow, 30-day minimum, ACT/365), but only over the
filtered assets:

```sh
# Group pill, search box, status and owner/view scope all combine
curl -sS -b /tmp/wt.cookies \
  "$BASE/api/v1/assets/xirr?status=active&group=coins&search=silver&owner=Asha"
curl -sS -b /tmp/wt.cookies \
  "$BASE/api/v1/assets/xirr?status=active&group=all&view_id=2"
```

Query parameters and response:

- `status`: `active` (default), `sold`, `archived`, `all`.
- `group`: `all` (default), `real_estate`, `business`, `equity`, `debt`, `coins`
  (Silver / Gold Coins), `jewellery`, `other`. Mapping mirrors the SPA: valid
  `details.asset_class` overrides move an asset to that class's group (`gold` → `coins`,
  `jewellery` → `jewellery`, business/equity/real_estate/debt direct, `cash`/`other` →
  `other`); invalid overrides are ignored and fall back to the category default (`gold`/
  `silver` → coins, `jewellery` → jewellery, `stocks`/`mutual_funds` → equity, `nps`/`epf`/
  `fd`/`rd` → debt, `bank`/`cash`/other → other). An invalid `group` or `status` returns 422.
- `search` (optional): trimmed, case-insensitive substring over the same space-joined text
  the Assets page searches: asset name, category label (e.g. `Real estate`), class label
  with valid override (e.g. `Silver / Gold Coins`), `owner_allocations` owner names, and
  asset status label (`Active`, `Sold`, `Archived`).
- `owner` or `view_id` (mutually exclusive; both → 400): applies the same visibility and
  share scaling as `GET /assets` (`owner` excludes unassigned assets and assets without the
  member's share/capital; business flows/capital are limited to selected members; custom
  views combine members). Owner keys are normalized like the list: whitespace-only `owner`
  is treated as no owner filter and padded names are trimmed. GET works with a `wealth:read`
  REST bearer token; a write-only (`wealth:write`) token gets 403 `insufficient_scope`. Counts match the Assets list for the same scope; the default
  `status=active&group=all` with no search matches `/api/v1/networth` `portfolio_xirr_pct`.

Response `200`:

```json
{
  "xirr_pct": "14.9%",
  "xirr_asset_count": 2,
  "asset_count": 3,
  "status": "active",
  "group": "real_estate",
  "xirr_applicable": true
}
```

- `asset_count` is the number of visible assets in the filtered scope (including assets
  without dated flows); `xirr_asset_count` is how many contributed dated cash flows;
  `xirr_pct` is `null` when there are no eligible flows (or less than 30 days of dated
  history), with the same semantics as Portfolio XIRR.
- **Status policy:** XIRR is active-assets only. For `sold`, `archived` and `all` statuses,
  the endpoint returns `xirr_pct: null`, `xirr_asset_count: 0`,
  `xirr_applicable: false` and the filtered `asset_count` (matching `GET /assets` rows for
  that status); the SPA shows `—` with the hint `XIRR is shown for active assets only`.
- The SPA Assets summary's third card is signed **Total gain / loss** (XIRR is the fourth),
  computed client-side from the same filtered rows: `Σ(current_value_paise − invested_paise)`
  over assets with `current_value_available` and a known cost. Unavailable live-priced assets
  and available jewellery with `invested_paise <= 0` (matching the table/detail `—`) are
  excluded from gain; a no-buy-price jewellery item still counts in Total assets and 0 in
  Total invested, so gain equals Total assets − Total invested only when none are present.
  Hints report `Excludes N unavailable asset(s)` and/or `Excludes N without a buy price`; the
  card shows `—` when no gain-eligible assets remain and `—` with `Shown for active assets
  only` for sold/archived/all statuses. This card is not returned by this endpoint.

### Real estate rate valuation

Real estate can instead be valued from `details.area_sqft` and `details.rate_paise_per_sqft`
(positive integer paise per sq.ft; both supplied together):

```sh
curl -sS -b /tmp/wt.cookies -X POST "$BASE/api/v1/assets" \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" \
  -d '{
    "category": "real_estate",
    "name": "Lakeview flat",
    "invested_paise": 520000000,
    "acquired_on": "2020-04-01",
    "details": {
      "area_sqft": 1200,
      "rate_paise_per_sqft": 500000,
      "base_price_paise": 500000000,
      "registration_paise": 15000000,
      "brokerage_paise": 5000000
    }
  }'
# -> current_value_paise is calculated as 600000000 (1200 × 500000 paise/sq.ft)
```

When both area and rate are present, `current_value_paise = round_half_up(area × rate)` is
authoritative: leave `current_value_paise` omitted/`0` (or exactly equal) on create/update;
a divergent manual value returns `400` and manual `POST /api/v1/assets/{id}/valuations` is
rejected while rate-driven (legacy or no-rate assets keep manual values and valuations).
Real-estate `PATCH /api/v1/assets/{id}` `details` **merges** supplied keys into stored
details, so `{"details":{"area_sqft":1300}}` keeps the existing rate/cost fields and
recomputes with the stored rate; send `null` to clear a key (for example
`{"details":{"rate_paise_per_sqft":null},"current_value_paise":900000000}` returns to manual
mode while retaining rate history). Future `valuation_on` is rejected (`400`) for rate-driven
create/update; legacy no-rate assets keep the existing future-date behaviour. Changing the
rate or explicit valuation date updates `valuation_on`, adds/replaces the dated
`details.rate_history` entry (same-date replacement preserves an existing note unless a new
note is supplied), appends an `asset_valuations` row with `source="rate"`, and audits
`asset.updated` plus `asset.valued`; this applies to active **and archived** assets. Sold
rate-driven assets keep `current_value_paise = 0`: PATCHes containing `details`,
`current_value_paise` or `valuation_on` keys return `400` (even explicit `null`), while
metadata-only edits (name, owner, acquired date, notes) remain allowed via API and the SPA
sold Edit form. Switching a category into `real_estate` with no incoming `details`
re-validates stored details (malformed stored rate fields return `400`), rejects a stored
future `valuation_on` for rate-driven results, and otherwise recomputes from stored details
and rejects a divergent manual value. Validation bounds: area finite >0 ≤10,000,000 sq.ft (≤6 decimals),
rate positive integer paise 1–1,000,000,000, rate requires area, computed value ≤9e15 paise,
and `details.rate_history` ≤500 unique non-future ISO dates with notes ≤200 chars; input
order is flexible (the server sorts ascending), duplicates/future dates are rejected, and
both explicit >500-entry payloads and automatic appends beyond 500 return `400`. Removing
the rate via `details` returns the asset to manual valuation while retaining history. JSON
export/import preserves sold rate-driven properties with `current_value_paise = 0`; rate-
carrying real-estate details and computed values are validated (sold must have 0), while
older backups with no rate/rate-history fields preserve raw legacy details and manual
values. CSV export/import/templates carry `details.rate_paise_per_sqft` and
`details.rate_history`; CSV rows go through the asset service and always get strict
validation. The SPA Add/Edit forms and Asset detail Property rate panel expose the same
inputs, computed value preview, validation, same-date note preservation and newest-first
rate history.


### FD and RD term deposits

Fixed deposits (`category: "fd"`) and recurring deposits (`category: "rd"`) support
server-computed maturity and accrued values from optional `details` terms (no schema migration):

```sh
# Cumulative FD: principal, annual rate, start date, tenure months, optional frequencies
curl -sS -b /tmp/wt.cookies -X POST "$BASE/api/v1/assets" \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" \
  -d '{
    "category": "fd",
    "name": "SBI FD",
    "details": {
      "principal_paise": 10000000,
      "annual_rate_pct": "7.25",
      "start_on": "2026-01-01",
      "tenure_months": 12,
      "compounding_frequency": "quarterly",
      "payout_frequency": "cumulative"
    }
  }'
# -> current_value_paise/invested_paise are server-calculated as of business today;
#    deposit_summary carries maturity_on, maturity_value_paise, accrued interest, progress/status.

# RD: monthly installment; first installment due on start_on, standard quarterly compounding
curl -sS -b /tmp/wt.cookies -X POST "$BASE/api/v1/assets" \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" \
  -d '{
    "category": "rd",
    "name": "Post Office RD",
    "details": {
      "monthly_installment_paise": 500000,
      "annual_rate_pct": "7",
      "start_on": "2026-06-01",
      "tenure_months": 12
    }
  }'
```

- **Details fields**: `principal_paise` (FD) or `monthly_installment_paise` (RD) positive integer
  paise (≤9×10^15); `annual_rate_pct` 0–100 with up to 4 decimals (canonical string returned);
  `start_on` ISO date not in the future; `tenure_months` 1–600 and derived `maturity_on` via
  calendar month-end clamping (`add_months`), or `maturity_on` supplied if it matches a
  whole-month offset from `start_on`; `compounding_frequency`
  `simple|annual|half_yearly|quarterly` (default) `|monthly`; `payout_frequency`
  `cumulative` (default) or `periodic` (non-cumulative FD only, requires simple compounding;
  RD must be cumulative). Other details keys are preserved. Omit all term keys for legacy
  manual mode.
- **Formulas** (ACT/365, Decimal half-up paise, capped at maturity after maturity):
  FD cumulative/simple `maturity = principal × factor(days(start,maturity))`,
  `current = min(principal × factor(days(start,today)), maturity)` where compound factor =
  `(1 + r/(100×n))^(n×days/365)` and simple = `1 + r/100 × days/365`. Periodic payout FD
  keeps `current = maturity payout = principal` (paid-out interest excluded) and reports
  `total_interest_paise` (simple interest over term). RD `maturity = Σ installment ×
  factor(days(due,maturity))`, `current = Σ_paid installment × factor(days(due,today))`
  capped at maturity; `installments_paid` counts due dates ≤ today (first on start date);
  `invested_paise = installments_paid × installment`, `total_committed_paise = installment ×
  tenure_months`; RD `progress_pct` = elapsed/total days.
- **Server-authoritative output**: `current_value_paise` omitted/`0` or exact computed value
  accepted on create/update; a divergent manual value returns `400`; `invested_paise` and
  `acquired_on` (mirroring `start_on`) are derived server-side; `valuation_on` is `null` (the
  asset values as of today and never appears stale). `AssetOut.deposit_summary` is returned on
  detail/create/update and lists (scaled to member share in owner/custom-view rows for
  non-business assets); `current_value_paise`, `invested_paise`, net worth, snapshots, XIRR
  (including archived deposits), disposal cost basis and JSON/CSV exports all use the
  effective accrued values computed on read (no GET side effects; create/update persist
  refreshed values). Manual `POST /assets/{id}/valuations` is rejected for term deposits, and
  term-driven FD/RD are excluded from monthly valuation/stale reminders (legacy manual FD/RD
  still receive them; persisted valuation reminders resolve when an asset becomes term-driven).
- **Update/legacy rules**: `PATCH details` merges supplied keys and explicit `null` clears
  them (switching FD↔RD auto-drops the other amount key; changing start/tenure recomputes
  maturity); partial clearing that leaves incomplete terms returns `400`; clearing all term
  keys returns to manual FD/RD mode and freezes today's effective accrued current/invested
  values unless the caller supplies explicit manual replacements (`valuation_on=today`).
  Far-future start/tenure calendar overflow returns `400` (never 500) on create/PATCH/JSON/
  CSV import; valid years 0001–0099 are accepted. Category switches into `fd`/`rd` validate
  stored details (malformed terms `400`) and recompute, rejecting divergent manual values;
  switching out retains terms/manual value (the Edit UI preserves them too). Archived edits
  recompute accrued values; sold term deposits keep `current_value_paise=0`, summary
  `status="sold"`, reject `details`/`current_value_paise`/`valuation_on` PATCH keys
  (including explicit `null`) and reject category changes while metadata edits remain
  allowed; RD disposal cost basis uses effective invested as of the disposal `on` date.
  Legacy FD/RD without terms keep manual values, `deposit_summary=null` and manual
  valuations unchanged. JSON import validates/normalizes terms, recomputes active/archived
  values (so older backups with stale values restore at today's accrual), requires 0 for sold
  term deposits, and preserves legacy manual rows; CSV import uses the asset service (row/
  column errors for invalid `details` or divergent `current_value_paise`). MCP `get_asset`/
  `list_assets` include effective values and `deposit_summary`; `list_assets` sorts by
  effective current value.

### Stocks & mutual funds: units + NAV (issue #32, migration `c8f2a6d4e1b9`)

Stocks and mutual funds can optionally be tracked by **units** and **NAV per unit** instead of
only rupee ledger amounts. `assets.units` (`Numeric(20,6)`) and `assets.nav_paise`
(`Numeric(20,4)`, Decimal paise per unit) are exposed on `AssetOut` as canonical decimal strings
(`units`, `nav_paise`; `null` for legacy/other assets). Both fields must be supplied together
and are accepted only for `category` `stocks` or `mutual_funds`; existing assets keep NULL
(legacy rupee-only ledger) and are never rewritten by the migration.

- **Value:** `current_value_paise = round_half_up(units × nav_paise)` using Decimal half-up
  rounding in an explicit 60-digit context (exact across the full bounds), stored exactly as
  canonical decimal text on SQLite / `NUMERIC(20,6)/(20,4)` on PostgreSQL. Validation:
  positive finite plain decimals, `units` ≤ 1e12 with ≤6 decimals, `nav_paise` ≤ 1e14 paise
  with ≤4 decimals, computed value ≥1 paisa and within int64/BigInteger paise. On
  `POST /assets`, if `current_value_paise` is also supplied it must be blank/0 or exactly
  match the computed value (otherwise 400 with the expected paise).
- **Create:** pass `"units":"10.5","nav_paise":"10000"` with `category:"stocks"`. The response
  includes the computed value and strings; the opening ledger contains the opening
  `investment` (when `invested_paise > 0`) plus an opening `value_update` snapshot carrying
  `units`/`nav_paise` (even when the computed value equals the opening contribution).
- **Read:** `GET /api/v1/assets/{id}` returns `units`/`nav_paise` (latest snapshot) and
  `GET /api/v1/assets/{id}/investment` includes aggregate `units`/`nav_paise`, plus `units`/
  `nav_paise` on each statement row (non-null for units-based `value_update` rows). Member
  sub-ledger transaction rows carry the same snapshot fields.
- **Update (history + audit):** `POST /api/v1/assets/{id}/units-nav` with
  `{"units":"12","nav_paise":"12550.5","on":"2026-02-01","note":"Monthly NAV"}` on an active
  stocks/MF asset appends a `value_update` ledger entry (`amount_paise = computed value`,
  snapshot columns set), replays/validates the whole ledger (later redemptions cannot exceed
  the new value), re-syncs `invested_paise`/`current_value_paise`/`valuation_on`, and returns
  the presented `AssetOut`. `on` defaults to today, cannot be future, and cannot precede the
  latest existing `value_update`. Audit action: `asset.units_nav_updated` with
  `before_json`/`after_json` (`units`, `nav_paise`, `current_value_paise`, `valuation_on`,
  `transaction_id`, `units_value_paise`), actor/source attribution for bearer agents
  (`source="agent"`, token name actor). Returns 400 for non-stocks/MF (`units and NAV tracking
  is only available for stocks and mutual funds`), archived/sold assets, invalid values/dates,
  or replay failures; cross-household assets 404.
- **History:** `GET /api/v1/assets/{id}/units-nav` returns newest-first snapshots
  `{id, on, units, nav_paise, value_paise, note}` from the ledger (`value_update` rows with
  snapshots); non-stocks/MF 400, cross-household 404, cookie `wealth:read` or bearer
  `wealth:read`.
- **Ledger compatibility:** contributions/redemptions/XIRR/monthly investments continue
  unchanged; a units/NAV entry is a valuation (not a cash flow). Between snapshots a
  contribution or redemption adjusts ledger value/cost normally, so the latest snapshot value
  can differ from current ledger value until the next units/NAV update (UI labels it "Latest
  snapshot value" and explains the difference). While units tracking is active, manual
  `value_update` entries (POST/PATCH) are rejected with guidance to update units/NAV; units
  snapshot rows cannot be edited, but deleting the latest snapshot rolls asset `units`/
  `nav_paise` back to the previous snapshot or legacy ledger. Generic `PATCH /assets/{id}`
  rejects `units`/`nav_paise` (use `/units-nav`), and `POST /assets/{id}/valuations` /
  `/disposals` remain rejected for investment-ledger categories.
- **Export/import/CSV:** JSON exports include asset `units`/`nav_paise` and per-transaction
  snapshot fields. JSON/full-backup import validates pair/category/precision, transaction
  snapshot amounts, and that the latest `value_update` matches the asset snapshot; it also
  replays every investment ledger (`domain.investments.replay`, chronological date + payload
  order) and requires `invested_paise`/`current_value_paise` to equal the replayed cost
  basis/value. Ledger value may legitimately differ from the latest units×NAV snapshot after
  post-snapshot contributions, redemptions or monthly-plan entries; tampered totals or
  un-replayable ledgers (e.g. over-redemption) are rejected before any writes. Older backups
  and CSV files lacking the new fields import as legacy rupee-only assets. CSV exports add
  `units`,`nav_paise` to `assets` and `investment_transactions`; the `assets` import template
  adds optional `units`,`nav_paise` columns (template `assets` row/columns below). MCP
  `get_asset`/`list_assets`/`create_asset` include units fields and the write tool
  `record_units_nav` records the same snapshot/audit path (cross-household not found, domain
  validation/replay failures returned as MCP tool errors).

```bash
# Create a stock tracked by units + NAV
curl -sS -b /tmp/wt.cookies -X POST "$BASE/api/v1/assets" \
  -H "X-CSRF-Token: $(awk '$6 == "wt_csrf" { print $7 }' /tmp/wt.cookies)" \
  -H "Content-Type: application/json" \
  -d '{"category":"stocks","name":"Index ETF","invested_paise":100000,"acquired_on":"2026-01-10","units":"10.5","nav_paise":"10000"}'

# Record a new valuation from 12 units at 12550.5 paise/unit
curl -sS -b /tmp/wt.cookies -X POST "$BASE/api/v1/assets/1/units-nav" \
  -H "X-CSRF-Token: $(awk '$6 == "wt_csrf" { print $7 }' /tmp/wt.cookies)" \
  -H "Content-Type: application/json" \
  -d '{"units":"12","nav_paise":"12550.5","on":"2026-02-01","note":"Monthly NAV"}'

# Valuation snapshot history (newest first)
curl -sS -b /tmp/wt.cookies "$BASE/api/v1/assets/1/units-nav"
```

More endpoint contracts and examples (business/investment ledgers, loans, insurance, income,
metal rates) are documented in [`LLD.md`](LLD.md) and the feature guides linked from
[`docs/README.md`](README.md).
 (feat: units and NAV tracking for stocks and mutual funds (#32))

### Editing an asset's owner split

Existing assets can have their ownership percentages corrected after creation. Use either the
existing asset PATCH (combined with other edits) or the dedicated endpoints; all return the
presented `AssetOut` including canonical `owner_allocations`.

```sh
# Read the current asset record including owner_allocations
curl -sS -b /tmp/wt.cookies "$BASE/api/v1/assets/1/owners"

# Replace the split via the dedicated endpoint (wrapper or direct owner-name mapping accepted)
curl -sS -b /tmp/wt.cookies -X PATCH "$BASE/api/v1/assets/1/owners" \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" \
  -d '{"owner_allocations": {"Asha": 60, "Priya": 40}}'

# Or alongside other edits on the existing asset PATCH
curl -sS -b /tmp/wt.cookies -X PATCH "$BASE/api/v1/assets/1" \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" \
  -d '{"name": "Family flat", "owner_allocations": {"Asha": 30, "Priya": 70}}'

# Intentional clear to Unassigned (household totals still include it; member views exclude it)
curl -sS -b /tmp/wt.cookies -X PATCH "$BASE/api/v1/assets/1/owners" \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" \
  -d '{"owner_allocations": {}}'
```

- **Share representation:** whole-number integer percentages (stored in `assets.owner_allocations`
  as `{ "Owner": pct }`), max 100 owners, each 1–100, non-empty splits must total exactly 100.
  Floats, strings, booleans and fractions are rejected with 422 (strict integer validation);
  zero, negative, >100, duplicate (case/whitespace-insensitive) owners, blank/over-long names,
  unknown or cross-household owners and wrong totals return 400 `{"detail": "..."}`.
- **Owner eligibility:** names resolve to existing household family members using ordered
  Unicode case-insensitive matching (Python `casefold`) and are stored with canonical spelling
  (trimmed). Existing household owners may be active or inactive on create/update, consistent with
  ledger/CSV owner resolution; the UI restricts new owner-row selections to active members and
  preserves an already-used inactive owner. Legacy ambiguous casefold-duplicate owner names
  (e.g. two rows matching the same name) are rejected with 400 rather than chosen by DB order.
- **Unassigned vs invalid:** `{}` is a valid explicit Unassigned state (no partial clearing);
  any other invalid update leaves the stored split, net worth and audit trail unchanged. `null`
  for `owner_allocations` on the combined asset PATCH means "leave unchanged".
- **Defined conversions:** single ↔ multi-owner and → `{}` Unassigned all work; archived and sold
  assets can still have ownership metadata edited like other asset fields (they remain excluded
  from active net worth; sold cannot be restored). Business `owner_allocations` is metadata only
  and does not redistribute ledger capital; loans and insurance policies have no split percentages.
- **Immediate effects:** household total value is unchanged by a pure reallocation, while
  `GET /networth?owner=` / `?view_id=`, `GET /assets?owner=` / `?view_id=` and custom views
  recompute on read immediately. Historical monthly snapshots are not rewritten (household-level
  snapshots remain as recorded).
- **Audit/auth:** changes write `asset.owners_updated` with `before_json`/`after_json`
  `owner_allocations`, the summary `"<asset> ownership updated to ... (was ...)"`, and actor/source
  (`web` for cookie sessions; `source="agent"` with the agent token name for bearer calls).
  Ownership-only changed asset PATCH writes that event instead of generic `asset.updated`;
  metadata-only PATCH writes `asset.updated`; combined edits write both; ownership-only
  no-op/empty PATCH writes none. Update paths lock the asset row on PostgreSQL
  (`SELECT ... FOR UPDATE`; SQLite single-writer ignores it) so concurrent edits serialize and
  audit before/after stays current (SQLite last-writer-wins). CSRF applies to cookie PATCHes;
  bearer tokens need `wealth:write` for PATCH and `wealth:read` for GET (403
  `insufficient_scope` otherwise); cross-household IDs return 404.
- **JSON backup privacy:** portable backups redact only exact household login-email activity actors (case-insensitive/trimmed match against that household's user emails); token/agent names containing `@` and other households' email actors stay, alongside existing exclusion of users, sessions and credential hashes.
- **CSV and JSON:** the CSV `assets` import template keeps its `owner_allocations` JSON object
  column and applies the same rules (whole-number positive shares totaling 100 when non-empty;
  `{}`/blank = Unassigned; existing active or inactive household owners canonicalized; duplicate
  canonical names rejected per row). JSON backup import intentionally retains a broader rule:
  it accepts any finite numeric shares 0–100 per entry and preserves stored allocations as-is
  (including zero/partial/fractional values), so it can introduce such allocations from either
  legacy or new backups; use the API, dedicated `/owners` endpoint, CSV import or UI when strict
  positive whole-number 100% validation is required.

### Sessions and password change

```sh
# List sessions for the current device/user
curl -sS -b /tmp/wt.cookies "$BASE/api/v1/auth/sessions"

# Revoke one session by id
curl -sS -b /tmp/wt.cookies -X DELETE "$BASE/api/v1/auth/sessions/123" \
  -H "X-CSRF-Token: $CSRF"

# Change password (revokes other sessions + OAuth/MCP tokens/pending codes; keeps this device signed in)
curl -sS -b /tmp/wt.cookies -X POST "$BASE/api/v1/auth/password" \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" \
  -d '{"current_password": "WealthLedger#2026", "new_password": "NewWealthLedger#2026"}'
```

The Settings page also has a Change password form. Both require the current password.

### Password reset (forgot password)

Self-service reset uses the configured Resend-compatible email delivery. Request a link by
email; the response status/body are always the same generic success for known, unknown and
inactive emails (no account-status enumeration). For a known active account with usable
delivery, the hashed token + pending audit event are committed before responding, and the
email provider call + audit status update run in a background task after the response, so
the request does not block on or reveal provider latency (response timing is not claimed to
be perfectly equalized because the active path has a small DB write). The link points to
the SPA `/reset-password?token=…` with a single-use token that expires after
`WT_PASSWORD_RESET_TTL_MIN` (default 30 minutes).

```sh
# Request a reset link (rate-limited per client IP + email)
curl -sS -X POST "$BASE/api/v1/auth/password-reset/request" \
  -H 'Content-Type: application/json' \
  -d '{"email": "you@example.com"}'
# -> 200 {"status":"ok","message":"If an account exists for that email, a password reset link has been sent."}

# Confirm with the token from the email and a policy-compliant new password
curl -sS -X POST "$BASE/api/v1/auth/password-reset/confirm" \
  -H 'Content-Type: application/json' \
  -d '{"token": "<token from email link>", "new_password": "NewWealthLedger#2026"}'
# -> 200 {"status":"ok","message":"Your password has been reset. Sign in with your new password."}
```

- The new password follows the normal 8–20 character policy (common-password, name and
  email-local-part checks); policy errors do not consume the token.
- Unknown, expired, used or revoked tokens all return the same 400
  `"This password reset link is invalid or has expired."`.
- Request locks the user row by email and confirmation locks the user row then token row
  (rechecking active/used/revoked/expiry) alongside deactivation/revoke-sessions/password
  change, serializing credential reset with revocation on PostgreSQL (SQLite serializes
  writes). Confirmation consumes the token once, revokes every active session for the user
  (all devices must sign in again), revokes all of the user's unrevoked OAuth/MCP access and
  refresh tokens, deletes pending OAuth authorization codes, invalidates the user's other
  unused reset tokens and clears auth cookies. Existing legacy short passwords still work
  for sign-in until reset.
- If `WT_EMAIL_API_KEY` is blank or there is no trusted reset base origin (configured
  `WT_PUBLIC_BASE_URL`, or a loopback-only development fallback: `localhost`, `127.0.0.1`
  or `::1` with a valid port), no email is sent, **no token is created**, and the request
  still returns the generic success. The `auth.password_reset_requested` audit event records
  only safe `email_status`/`email_detail`/error codes (never the token, email body or
  recipient/actor email); delivery may remain `pending` if the process crashes before the
  background task updates it.
- The two reset endpoints are CSRF-token exempt like login/register but still enforce the
  `Origin` allowlist; confirm attempts are rate-limited per client IP (429 + `Retry-After`).
  Validation 422 responses never echo submitted secrets (`input`/`ctx` are stripped).
- SPA pages: `/forgot-password` (request form + generic success state) and `/reset-password`
  (new password + confirmation, policy guidance, success link to sign in, invalid/expired
  state). The reset page captures the token into state and immediately removes it from the
  URL/history (`history.replaceState`) before submit/error/success; `/reset-password`
  responses use `Referrer-Policy: no-referrer`. `next` is preserved through Login → Forgot
  password → back to sign in with the existing same-origin `safeNextPath` validation.

### Household members, roles and invites

Owners can invite additional family members into the same household so each person has their
own login and session. Invite tokens are single-use, short-lived (`WT_INVITE_TTL_HOURS`,
default 168 hours) and stored only as SHA-256 hashes. Because home-lab installs may not have
email configured, the create response includes a one-time `accept_path`/`accept_url` for the
owner to copy; when `WT_EMAIL_API_KEY` is configured the same link is also emailed. Plaintext
tokens and passwords are never logged, persisted or written to audit rows. See
[`SECURITY.md`](SECURITY.md#household-invites-roles-and-member-administration) for the token,
CSRF/Origin and revocation details.

**Permission matrix (session cookies; bearer tokens continue on domain endpoints):**

| Capability | Owner | Member |
|---|---|---|
| Shared household ledger + day-to-day financial modules (net worth, assets/valuations, loans/payments/prepayments, insurance/premiums, income, business/investment ledgers, documents/images, history/activity/notifications/upcoming) | Yes | Yes |
| Own password, sessions, MCP OAuth consent/grants; read CSV import templates | Yes | Yes |
| `GET /household`, `GET /owners`, `GET /views`, `GET /metal-rates/latest` | Yes | Yes |
| `PATCH /household`; `POST/PATCH /owners`; `POST/PATCH/DELETE /views`; `PUT /metal-rates/override`; `POST /metal-rates/refresh` | Yes | 403 |
| REST agent token management (`/agent-tokens`) | Yes | 403 |
| JSON/CSV exports and imports (`/export*`, `POST /import*`) | Yes | 403 |
| Household users & invites (`/household/users*`, `/household/invites*`) | Yes | 403 |

All admin routes below require an owner session cookie + `X-CSRF-Token` (bearer rejected 401).

```sh
# Owner creates an invite (role defaults to member; allowed: member or owner)
curl -sS -b /tmp/wt.cookies -X POST "$BASE/api/v1/household/invites" \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" \
  -d '{"email": "member@example.com", "role": "member"}'
# -> 200 includes:
#   {"id": 1, "email": "member@example.com", "role": "member", "status": "pending",
#    "expires_at": "...", "accept_path": "/accept-invite#token=...",
#    "accept_url": "https://your-host/accept-invite#token=...",
#    "email_status": "sent|skipped|failed", "email_detail": null}
# The token is in the URL fragment (never sent to the server/access logs); the accept page
# reads it client-side (fragment preferred; legacy ?token= fallback only for pre-fix links)
# and scrubs both fragment/query tokens from the URL.
# Duplicate pending invite OR existing account email (any household) -> uniform 409 detail.
# Invalid email -> 400; invalid role -> 422. Invite creation locks the household row.

# List pending invites and revoke one (conditional pending-only UPDATE; an already-accepted
# invite returns 400 and cannot also be marked revoked; repeated pending revoke is idempotent)
curl -sS -b /tmp/wt.cookies "$BASE/api/v1/household/invites"
curl -sS -b /tmp/wt.cookies -X DELETE "$BASE/api/v1/household/invites/1" \
  -H "X-CSRF-Token: $CSRF"

# Invitee accepts the link on a new browser/client (public; Origin-checked; CSRF-exempt;
# rate-limited per IP). The response sets normal wt_session/wt_csrf cookies (auto-login).
curl -sS -c /tmp/member.cookies -X POST "$BASE/api/v1/auth/accept-invite" \
  -H 'Content-Type: application/json' \
  -d '{"token": "<token from accept_path>", "name": "Priya", "password": "LedgerVault#2026"}'

# The new user has their own login/session and shares the household ledger.
curl -sS -b /tmp/member.cookies "$BASE/api/v1/networth"
# Weak/invalid passwords return 400 without consuming the invite; policy 422s never echo
# the password/token. Unknown/expired/revoked/already-used tokens all return the same 400
# "This invite link is invalid or has expired." An account created before acceptance returns
# 409 without consuming the invite.

# Owner lists users, changes role, deactivates/reactivates, or revokes all sessions
curl -sS -b /tmp/wt.cookies "$BASE/api/v1/household/users"
curl -sS -b /tmp/wt.cookies -X PATCH "$BASE/api/v1/household/users/2" \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" \
  -d '{"role": "owner"}'
curl -sS -b /tmp/wt.cookies -X PATCH "$BASE/api/v1/household/users/2" \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" \
  -d '{"active": false}'
curl -sS -b /tmp/wt.cookies -X POST \
  "$BASE/api/v1/household/users/2/revoke-sessions" \
  -H "X-CSRF-Token: $CSRF"
# Deactivation immediately signs the user out on every device and revokes their OAuth
# tokens/pending codes, pending password-reset tokens and REST agent tokens they created;
# reactivation lets them log in again. Demoting an owner to member revokes REST agent tokens
# they created. Demoting/deactivating the last active owner returns 400, and an owner cannot
# deactivate their own account (400). revoke-sessions also revokes pending reset tokens and
# returns password_reset_tokens_revoked. Owner-set mutations lock the household row and
# credential revocation/issuance lock the user row on PostgreSQL (SQLite serializes writes).
# Cross-household user/invite IDs return 404.

### REST agent tokens

Owners can create scoped bearer tokens for scripts and CLI/HTTP agents. Management is
cookie + CSRF + owner-role protected (`GET/POST /api/v1/agent-tokens`, `DELETE
/api/v1/agent-tokens/{id}`; members get 403 and bearer headers 401) and lives in **Settings →
Agent access**. Members can still review/revoke their own MCP OAuth grants. Tokens are bound to the signed-in user's household,
stored only as SHA-256 hashes with a nullable `created_by_user_id` creator FK (migration
`f4b1c9d2e7a3`; `expires_at` expiry added by migration `e5b8c2a1f4d7`; legacy rows backfilled to an active owner where possible, NULL-creator legacy
tokens remain valid), and the plaintext `token` is returned **once** from the create call
(never from list or later responses). Deactivation/demotion revokes tokens created by that
owner and bearer auth rejects tokens whose recorded creator is inactive or no longer an
owner.

```sh
# Create a token (defaults to read-only wealth:read if scopes is omitted)
curl -sS -b /tmp/wt.cookies -X POST "$BASE/api/v1/agent-tokens" \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" \
  -d '{"name": "Claude REST", "scopes": ["wealth:read", "wealth:write"]}'

# Response (HTTP 200): {"id": 1, "name": "Claude REST", "scopes": [...],
#   "last_used_at": null, "revoked": false, "active": true,
#   "token": "wt_agent_...", "token_type": "Bearer"} (copy token now).

# List (never returns hashes/plaintext)
curl -sS -b /tmp/wt.cookies "$BASE/api/v1/agent-tokens"

# Use it on domain endpoints; no cookie or CSRF header is needed
AGENT_TOKEN=wt_agent_...
curl -sS -H "Authorization: Bearer $AGENT_TOKEN" "$BASE/api/v1/networth"
curl -sS -H "Authorization: Bearer $AGENT_TOKEN" -X POST "$BASE/api/v1/assets" \
  -H 'Content-Type: application/json' \
  -d '{"category": "cash", "name": "Agent cash", "invested_paise": 100000}'

# Revoke (cookie + CSRF); the token is soft-revoked and immediately returns 401
curl -sS -b /tmp/wt.cookies -X DELETE "$BASE/api/v1/agent-tokens/1" \
  -H "X-CSRF-Token: $CSRF"
```

- **Request:** `name` (trimmed, 1–120 chars, no control characters) and optional `scopes`
  (list of fixed REST scopes `wealth:read` / `wealth:write`, or a space-separated string;
  `scope` string alias also accepted). Scopes are trimmed and deduped; unsupported values or
  an empty explicit list return `400`. Omitted scopes default to least-privilege
  `wealth:read`. REST agent scopes are fixed to these two values; MCP OAuth scopes remain
  configurable via `WT_MCP_READ_SCOPE`/`WT_MCP_WRITE_SCOPE`.
- **Scopes:** safe methods (`GET`/`HEAD`/`OPTIONS`) require `wealth:read`; unsafe methods
  (`POST`/`PUT`/`PATCH`/`DELETE`) require `wealth:write`. Write-only tokens cannot read and
  read-only tokens cannot write. Missing scope returns `403 {"detail": "Insufficient scope: ..."}`
  with `WWW-Authenticate: Bearer error="insufficient_scope", scope="<required>"`.
- **Auth errors and lifecycle:** malformed/missing/duplicate `Authorization` headers or
  non-Bearer schemes return `401` with `WWW-Authenticate: Bearer error="invalid_request"`.
  Non-ASCII, oversized, wrong-prefix, unknown or revoked tokens return `401` with
  `WWW-Authenticate: Bearer error="invalid_token"` (candidate format/prefix is rejected before
  the DB hash lookup). Successful bearer authentication updates `last_used_at` atomically
  only after authentication and scope pass; 401/403 responses leave `last_used_at` unchanged.
  When an `Authorization` header is present it selects bearer auth and the session cookie is
  ignored (no fallback); invalid bearer fails even if a valid cookie was sent. Bearer calls
  are CSRF-exempt because they do not use ambient cookie auth, but unsafe requests with an
  `Origin` header still pass the same Origin allowlist. Cookie requests keep the existing
  CSRF requirement.
- **Tenant isolation and audit:** the token's `household_id` is authoritative; request bodies
  cannot override it and cross-household IDs resolve as `404`. Bearer writes record activity
  with `source="agent"` and the token name as actor. Management create/revoke records
  `agent.token_created` / `agent.token_revoked` audit events with the user's email as actor;
  no plaintext or hash is logged or audited.
- **Boundaries:** agent tokens cannot call auth/session routes, OAuth consent or token
  management, agent-token management, household users/invites, or JSON/CSV import/export;
  those stay cookie-only and reject bearer headers. Owner-only admin routes also reject
  member sessions with 403. Domain financial endpoints remain available to scoped bearer
  tokens and both owner/member cookie sessions. MCP `/mcp/` keeps OAuth 2.1/static auth and
  does not accept agent tokens.

### Agent access UI (Settings)

**Settings → Agent access** shows the MCP endpoint (`<origin>/mcp/`) and REST base
(`<origin>/api/v1`) plus:

- **MCP OAuth grants** grouped by registered client, with client name/ID, active scopes
  (derived from active tokens; previously granted scopes are labelled separately when no
  tokens are active), each access/refresh token's kind, scopes, created/last-used/expires/
  revoked timestamps and status (Active/Revoked/Expired). Active token counts are shown
  accurately (access + refresh rows are separate tokens); individual tokens or all active
  tokens for a client can be revoked after an inline confirmation, with busy state, inline
  errors and success notices.
- **REST agent tokens** with a name field, read/write scope checkboxes (read defaults on),
  one-time plaintext token reveal with Copy and "I have saved it" dismiss, and a list of
  existing tokens (name, scopes, status, last used) with confirmed revocation. Token creation
  and revocation require the normal cookie + CSRF session.

### Loan payment editing and prepayment reversal

Recorded payments and prepayments on an active loan can be corrected or removed (latest or
earlier) with cookie auth + `X-CSRF-Token`, or with a REST agent bearer token holding
`wealth:write`. Closed loans reject edits and removals.

```sh
# Edit a payment or prepayment: date, amount, mode, note (regular payments also accept
# optional principal_paise + interest_paise together, and fees_paise)
curl -sS -b /tmp/wt.cookies -X PATCH \
  -H "Content-Type: application/json" -H "X-CSRF-Token: $CSRF" \
  -d '{"on": "2026-01-10", "amount_paise": 200000, "mode": "reduce_emi", "note": "Corrected prepayment"}' \
  "$BASE/api/v1/loans/12/payments/34"

# Remove any payment or reverse a prepayment
curl -sS -b /tmp/wt.cookies -X DELETE \
  -H "X-CSRF-Token: $CSRF" \
  "$BASE/api/v1/loans/12/payments/34"

# Prepayment-only aliases (return 400 for regular payments)
curl -sS -b /tmp/wt.cookies -X PATCH ... "$BASE/api/v1/loans/12/prepayments/34"
curl -sS -b /tmp/wt.cookies -X DELETE ... "$BASE/api/v1/loans/12/prepayments/34"
```

`PATCH .../payments/{payment_id}` returns the updated `PaymentOut` (including
`split_explicit`); `DELETE` returns updated `LoanOut` (including `has_legacy_prepayment`) with
recalculated `outstanding_principal_paise`, `remaining_total_paise`, `emi_paise`,
`tenure_months` and `last_payment_on`. Validation: dates cannot be in the future and edits
must remain between neighbouring payment dates (gold also on/after the pledge/start date);
amounts must be positive; `note` is at most 500 chars and `mode` at most 40 chars (422 for
schema overflow on POST/PATCH); regular-loan prepayments cannot exceed the outstanding
principal at that date and must use `mode` `reduce_tenure` or `reduce_emi`; regular non-gold
payments can set `principal_paise` + `interest_paise` together (non-negative, sum equal to
`amount_paise`, principal <= outstanding principal). Explicit splits are marked
`split_explicit=true` and preserved across replay of unrelated edits/deletes when still
valid; setting a split via PATCH marks it explicit, while changing an explicit payment's
amount without a new split clears the marker and derives a fresh schedule split. Gold-loan
allocations are always recalculated from accrued simple interest; prepayments reject direct
split/fee edits. Regular loans replay remaining history from base terms (creation/zero-
payment term edits) and every regular prepayment keeps a pre-recast `recast_snapshot`;
reversing or editing a prepayment rebuilds the pre-recast/recast schedule, EMI, tenure,
balances and later payment allocations deterministically. Gold-loan payments replay accrued
interest from the pledge date; bullet-loan prepayments replay principal. Audit events:
`loan.payment_updated` for edits, `loan.payment_removed` for any deletion, and
`loan.prepayment_reversed` additionally when a prepayment is reversed. Removing all payments
unlocks term editing again. Legacy non-gold prepayments without a stored snapshot return
HTTP 400 (`DomainError`) for edits/older removal/reversal while latest regular removal keeps
the fallback; `PATCH /loans/{id}` now returns the presented `LoanOut` so
`has_legacy_prepayment` matches GET/list. Loan create/update enforce a shared
`tenure_months` 0–1200 cap (422/schema, 400 for direct service/import), matching CSV/JSON
import limits. In the UI, open loan detail → **Payments** → **Edit** or **Remove** on any
row; Edit opens an inline panel, Remove asks for confirmation (gold copy mentions accrued
interest/balance, not recast), and both show busy/error/notice states with focus restored to
the edited row trigger or removal notice. Closed and legacy-locked rows show eligibility
notes/disabled controls. JSON export/import validates base terms and snapshot structure.

### Expense categories and monthly budgets

Categories are household-scoped. `GET /api/v1/expense-categories` is read-only and never
re-seeds deleted defaults; default categories are created only at registration or by the
backfill migration. `POST /api/v1/expense-categories` creates a category with a trimmed name
(1-80 characters, unique case-insensitively per household), `bucket` (`needs`, `wants`,
`loan`, `investment`, or `excluded`), optional `color`, optional non-negative integer
`monthly_budget_paise` (up to signed 64-bit max), and optional `sort_order`. When
`sort_order` is omitted on create, the new category is appended after existing categories
using `max(sort_order) + 10`; an explicit `sort_order` (including `0`) and imported backup
values are preserved verbatim. Lists order by `sort_order`, then case-insensitive name.
`PATCH /api/v1/expense-categories/{id}` partially updates the same fields: omitted fields stay
unchanged, `monthly_budget_paise: null` clears the budget, and explicit null for required
fields is rejected. A case-only rename is allowed; colliding with another category's name in
any case returns 409. A category referenced by expenses cannot be changed to the `loan`
bucket (400).

`DELETE /api/v1/expense-categories/{id}` deletes an unused category and returns
`{"status":"removed"}` with audit event `expense_category.deleted`. If any household expense
references it, the API returns 409 Conflict with a message such as
`Expense category 'Dining' is used by 2 expenses; reassign or delete those expenses first`
and leaves the category intact. Cross-household or missing IDs return 404.

```sh
# Rename, set a monthly budget, then clear it
curl -sS -b /tmp/wt.cookies -X PATCH "$BASE/api/v1/expense-categories/12" \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" \
  -d '{"name":"Dining Out","monthly_budget_paise":500000}'
curl -sS -b /tmp/wt.cookies -X PATCH "$BASE/api/v1/expense-categories/12" \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" \
  -d '{"monthly_budget_paise":null}'

# Delete an unused category (used categories return 409)
curl -sS -b /tmp/wt.cookies -X DELETE "$BASE/api/v1/expense-categories/12" \
  -H "X-CSRF-Token: $CSRF"
```

In the web app, Settings > Expense categories supports inline rename, budget create/edit/clear
in rupees for Needs and Wants categories, and delete confirmation. Budgets stored on excluded
buckets (`loan`, `investment`, `excluded`) are preserved through API/import and bucket changes
but marked as ignored in Settings (with an explicit clear action) because those buckets are not
counted in Spent. The Expenses Reports tab shows a Category budgets panel for the selected
month: spent/budget, percent used, remaining or over-budget state, uncategorized and unbudgeted
spending notes, an excluded-budget note when relevant, and a link to
`/settings#expense-categories`. `All time` explains that budgets are monthly instead of showing
misleading progress.

### CSV templates and import

Download a quoted, headers-only template for `assets`, `valuations`, `loans`, `loan_payments`,
`insurance`, `premiums`, `income`, `owners`, `expenses`, `credit_cards`,
`credit_card_bills`, `goals`, `business_transactions`, `investment_transactions`,
`snapshots` or `custom_views`, then preview (`dry_run=true`, the default) and commit
(`dry_run=false`):

```sh
# Template download
curl -sS -b /tmp/wt.cookies \
  "$BASE/api/v1/import/assets/template.csv" -o assets-template.csv

# Preview: validates rows and reports counts/errors without writing anything
curl -sS -b /tmp/wt.cookies -X POST \
  "$BASE/api/v1/import/assets.csv?dry_run=true" \
  -H 'Content-Type: text/csv; charset=utf-8' -H "X-CSRF-Token: $CSRF" \
  --data-binary @assets.csv

# Commit atomically (all rows or none)
curl -sS -b /tmp/wt.cookies -X POST \
  "$BASE/api/v1/import/assets.csv?dry_run=false" \
  -H 'Content-Type: text/csv; charset=utf-8' -H "X-CSRF-Token: $CSRF" \
  --data-binary @assets.csv
```

Unknown modules return `404`, wrong content types return `415`, malformed headers/CSV return
`400`, and oversized bodies return `413` (`WT_IMPORT_MAX_BYTES`). Preview returns `200` with
`valid`, `counts`, `warnings` and per-row `errors` (`row`, `column`, `message`); commit writes
rows plus one `import.completed` audit event. History modules (`valuations`, `loan_payments`,
`premiums`) reference an existing parent by unique household name in `asset_name`, `loan_name`
or `policy_name`; parents must be active, and unknown, cross-household, inactive or ambiguous
duplicate names return row/column errors. Expenses resolve optional `asset_name` and
`credit_card_name` by unique household name with content/external_ref dedupe, and credit card
bills resolve `card_name` and reject duplicate card-month bills; CSV card imports never
include statement passwords (bill splits/`paid_from` links remain JSON-only). Payment/prepayment/premium dates cannot be in the
future, and rows for the same parent within the CSV file must be non-decreasing.
`goals` carry a JSON `links` column (asset links resolve by case-insensitive unique household
`asset_name` with `asset_id` as optional analysis/fallback; category links validate asset
categories; `allocation_pct` 1–100; active-goal asset overlap sum ≤100%), upsert by
case-insensitive name with full field overwrite and link replacement (warnings), and reject
duplicate names within the file. `business_transactions` and `investment_transactions` resolve
a unique active household `asset_name` of the matching category and append ledger entries
through the existing services (business non-negative member capital and reinvested-profit
bounds; investment redemption replay; optional paired `units`/`nav_paise` only for stocks/MF
`value_update` rows with `round_half_up(units × nav_paise) == amount_paise`). `snapshots`
upsert by `month` (duplicate months in the file are row errors; locked existing months are
skipped with a warning; `net_worth_paise` is derived from assets minus liabilities when blank
and must match when supplied). `custom_views` validate `name` and JSON-array `members`
(existing household owners, canonicalized/deduplicated, at least one), skip existing
case-insensitive names with a warning, and reject duplicate names within the file. Commit
writes one `import.completed` audit event; row errors include `row`/`column`/`message`.
Full column tables, formats, limits and examples are in
[`IMPORT_EXPORT.md`](IMPORT_EXPORT.md#csv-import).

JSON exports/imports and the full-backup `backup.json` also carry `goals`,
`expense_categories`/`expenses` (portable asset/card references) and `credit_cards`/
`credit_card_bills` (portable card/asset indexes, split labels/amounts/reimbursed flags and
notes, plus optional `closed_on` on cards; encrypted/plaintext statement passwords are never exported). Replace mode deletes
expense and card bill split/bill/card rows in FK-safe order before assets; older backups
missing these top-level fields remain importable, and legacy replace keeps only existing
cards actually referenced by legacy expenses (all old bills/splits and unreferenced cards are
still deleted). CSV exports additionally cover `goals` (JSON `links` with `asset_id`,
`asset_name`, `category` and `allocation_pct`), `expenses`, `credit_cards` and
`credit_card_bills` with derived household names, `own_pocket_paise` and JSON `splits`
(never statement password columns).

Normal JSON import (`POST /api/v1/import`, merge/replace) remains cookie + CSRF only; its
`ImportResult.message` summarizes restored counts including credit cards/bills, bill splits,
goals, expenses, owners, custom views, loan history and premiums. If its database commit
raises/acknowledgement is ambiguous it returns generic 400 `Import completion could not be
confirmed; verify data before retrying` without full-backup/file wording.

### Full household backup and restore (images + documents)

Portable, per-household full backups combine the ledger JSON with every uploaded asset image
and entity document referenced by the household. They are separate from JSON-only export/import
(attachment metadata only) and from host-level `scripts/backup.sh` / `restore.sh` (whole
instance, all households, credentials and global metal rates).

| Method | Path | Auth | Purpose |
|---|---|---|---|
| `GET` | `/api/v1/backup/full/config` | cookie session + `owner` | Configured `full_backup_max_bytes`, `full_backup_max_uncompressed_bytes`, `full_backup_max_files`, `full_backup_max_compression_ratio` and global `orphan_upload_files` count for the Settings UI |
| `GET` | `/api/v1/backup/full/status` | cookie session + `owner` | Preflight `{ready, issues[], orphan_upload_files}` used before the UI's direct download link |
| `GET` | `/api/v1/backup/full` | cookie session + `owner` | Stream `application/zip` attachment `wealth-tracker-full-backup-YYYYMMDD-HHMMSS.zip`; response header `X-WealthTracker-Omitted-Orphan-Files`; only path allowed same-origin framing (`X-Frame-Options: SAMEORIGIN` + production CSP `frame-ancestors 'self'` on success and errors); audit `household.full_backup_downloaded` |
| `POST` | `/api/v1/restore/full` | cookie session + CSRF + `owner` | Multipart `file` (.zip), `confirmation` (exact `REPLACE`), `password` (current account password; documented via `openapi_extra` multipart schema + error responses); atomic replace restore with no open DB transaction during worker work; audit `household.full_restore_completed` / best-effort `household.full_restore_failed` (outcome-unconfirmed summary when commit probe cannot confirm) |

- Any `Authorization` header (including REST agent Bearer tokens) is rejected with 401 on
  these sensitive routes; non-owner users get 403. Restore also requires the double-submit
  `X-CSRF-Token` + allowed `Origin` (403) and re-verifies the current password with Argon2id.
  Failed restore attempts share a limiter keyed by client IP + account email using
  `WT_AUTH_MAX_LOGIN_ATTEMPTS` / `WT_AUTH_LOGIN_WINDOW_SECONDS` (429 + `Retry-After`); success
  resets the key best-effort.
- **Same-origin framing exception:** every method/status response on `/api/v1/backup/full`
  (success and 400/401/403/413/500 errors alike) carries `X-Frame-Options: SAMEORIGIN` and,
  in production, the strict CSP with `frame-ancestors 'self'` while all other directives are
  preserved. This allows the Settings hidden same-origin download iframe to load and read
  JSON/text error bodies. Sibling `/config` and `/status`, `/restore/full`, and every other
  path remain `X-Frame-Options: DENY` / `frame-ancestors 'none'`; the outermost security
  middleware applies these headers to exception-handler/middleware errors including generic
  500s.
- **Auth before body read:** `POST /restore/full` takes no FastAPI `File`/`Form` parameters.
  Auth, owner and the pre-parse rate-limit decision run before any body read (blocked/401/403
  requests never consume the body); only then is `request.form(max_files=1, max_fields=3)`
  called manually and uploads closed in `finally`. Non-multipart content types and
  parser-level multipart errors (malformed body, more than one file or more than three fields)
  return sanitized 400; semantic field errors (duplicate/unknown/missing/wrong-type/overlong
  fields) return sanitized 422; wrong confirmation/password returns 400 and consumes a limiter
  attempt; passwords are never echoed. The route exposes an `openapi_extra`
  `multipart/form-data` request schema requiring binary `file` plus `confirmation` and
  `password`, and documents 400/401/403/413/415/422/429 responses.
- Archive v1 contains `manifest.json` (`format: "wealthtracker.full_backup"`, `version: 1`,
  `created_at`, backup ref, entry paths/kinds/sizes/SHA-256, `media` mappings to
  `backup.json` asset/loan/policy/image/document indices and optional count-only `warnings`),
  `backup.json` (existing `wealthtracker.export` v1 JSON including goals, expenses and
  credit cards/bills without statement passwords, metadata-only inside JSON) and
  `uploads/<uuid>.<ext>` / `uploads/documents/<uuid>.<ext>` binaries; all entries are stored
  (`ZIP_STORED`, compression ratio 1) so low configured ratio limits still round-trip.
  Credentials, password hashes, sessions, agent/OAuth tokens, other households and global
  metal rates are excluded. Unreferenced live UUID upload files are omitted and reported by
  global count only (config/status/manifest warning/download header), never by path/content.
- Limits: archive bytes `WT_FULL_BACKUP_MAX_BYTES` (default 512 MiB; restore body middleware
  cap adds 1 MiB multipart overhead), total uncompressed bytes
  `WT_FULL_BACKUP_MAX_UNCOMPRESSED_BYTES` (default 1 GiB), file count
  `WT_FULL_BACKUP_MAX_FILES` (default 10,000), compression ratio
  `WT_FULL_BACKUP_MAX_COMPRESSION_RATIO` (default 100:1). Additionally `backup.json` metadata
  is capped by `WT_IMPORT_MAX_BYTES` (default 10 MiB) and `manifest.json` by
  `min(archive/uncompressed limits, 64 KiB + 1 KiB × max files)`. Over-limit → 413 (including
  EOCD/Zip64 declared entry-count and central-directory pre-scan before `ZipFile`/`infolist`;
  a literal EOCD `0xFFFF` = 65,535 entries without Zip64 locator is accepted and checked
  against configured limits, and central directory is capped at `64 KiB + 2048 bytes ×
  entries`). Before constructing `ZipFile`, central-directory bytes are stream-scanned
  header-by-header (signature/lengths/bounds validated, actual record count compared against
  declared count and `WT_FULL_BACKUP_MAX_FILES`); actual records beyond a lower declared count
  (even under a high configured max), malformed/truncated/trailing bytes are rejected without
  materializing `ZipInfo`; valid Zip/Zip64 archives pass. Corrupt/unsafe zip entries (traversal/absolute/drive/backslash/reserved/
  duplicate/directory/symlink/device/encrypted/unsupported compression) and missing/extra/
  wrong media mappings, path-named errors, checksum/size/business-validation failures → 400;
  unsupported media content → 415; manifest/backup JSON schema failures → 422; deeply nested
  JSON returns a clear 400 via an iterative depth pre-scan/`RecursionError` handling (no 500),
  and the same max-64 nesting limit is enforced on build/preflight so server-created archives
  always restore. Orphan upload counting resolves a symlinked `WT_UPLOADS_DIR` base and never
  exposes paths.
- **Atomic replace + concurrency:** restore is replace-only (no merge). Auth/metadata read
  transactions are ended (captured primitives only; no post-rollback ORM lazy access) before
  body spooling or worker work, so no pooled DB connection is held idle-in-transaction during
  ZIP/media work; a fresh transaction is used only for restore/audit DB work after staging and
  file installation. Filesystem/zip validation, extraction, media content checks/hashing and
  install run in worker threads via `anyio.to_thread.run_sync` (never passing the async DB
  session); DB operations remain async on the event loop. The entire archive is validated/
  staged in a private temp directory and validated new files are installed with `O_EXCL`/`0600`
  before the replace DB transaction starts (`import_payload` requires the media plan installed
  and never installs media inside its transaction). Any validation/install/definite commit
  failure rolls back the transaction, removes only newly installed files and leaves old
  household rows/files and other households intact; old files are deleted only after a
  confirmed commit. **Any commit() exception is ambiguous** (including real DBAPI commit
  failures after the server committed, where SQLAlchemy may still report an active
  transaction, lost acknowledgements, rollback failures and probe errors); session transaction
  state is never treated as proof of rollback. A fresh-session probe retries several times
  with a short bounded wait: positive committed observation (including late-visible commit) →
  keep files and succeed; if never positively confirmed (even if probes report no rows) →
  preserve new files for reconciliation, clear 400 and failed audit summary "outcome
  unconfirmed; manual verification is needed" (never "no changes were saved"). Normal non-full
  JSON imports whose commit raises return generic 400 `Import completion could not be
  confirmed; verify data before retrying` without full-backup/file wording. Cancellation
  cleans spooled uploads/staging/uncommitted or newly installed files, preserving an
  already-committed result. Concurrent backups/restores contend for the worker thread pool and
  disk/CPU; SQLite/Postgres write serialization still applies. Returns `ImportResult`
  (`mode: "replace"`, counts include `credit_cards`/`credit_card_bills`/
  `credit_card_bill_splits` and `asset_images`/`entity_documents`, message
  `Full backup restored: ...` with restored counts including credit cards/bills, bill splits
  and image/document totals).

```sh
# Download
curl -sS -b /tmp/wt.cookies "$BASE/api/v1/backup/full" -o full-backup.zip

# Restore (multipart form; exact REPLACE + current password)
curl -sS -b /tmp/wt.cookies -X POST "$BASE/api/v1/restore/full" \
  -H "X-CSRF-Token: $CSRF" \
  -F "file=@full-backup.zip;type=application/zip" \
  -F "confirmation=REPLACE" \
  -F "password=WealthLedger#2026"
```

See [`IMPORT_EXPORT.md`](IMPORT_EXPORT.md#full-backup-ledger--images--documents) for the full
archive format, limits, validation/rollback details and UI workflow.

### CORS, Origin and CSRF rules

The SPA is served same-origin by FastAPI; there is no CORS middleware. Browser requests that
send an `Origin` header must match the Host or be explicitly allowed via
`WT_ALLOWED_ORIGINS` (development already allows `http://localhost:5173`,
`http://127.0.0.1:5173`, and the Vite preview ports 4173). Non-browser clients (curl, scripts)
normally omit `Origin`, so they are governed by the session cookie + CSRF token. MCP clients
use the bearer token described below.

### Login throttling and general API rate limits

After 5 failed sign-in attempts for the same client IP + email within 5 minutes (configurable
via `WT_AUTH_MAX_LOGIN_ATTEMPTS` / `WT_AUTH_LOGIN_WINDOW_SECONDS`), further attempts receive
HTTP **429** with a `Retry-After` header until the window passes. Successful login clears the
counter. Password-reset and OAuth endpoints have their own limits/windows.

All limiter types use the shared Redis-compatible store when `WT_RATE_LIMIT_REDIS_URL` is
set (atomic sliding windows using Redis server `TIME` shared across workers/instances so
worker clock skew cannot affect limits; leave blank for the bounded in-process single-worker
development fallback). Separately, every `/api/v1/*` and `/mcp/*` request (including
dedicated login/reset/OAuth paths and trailing-slash variants) is limited pre-auth by
normalized client IP (IPv4/IPv6), and valid agent/OAuth/static credentials also get a
per-verified-credential bucket after authentication; arbitrary/rotating `Authorization`
headers never select a bucket or bypass the IP limit. Configure
`WT_API_RATE_LIMIT_MAX_REQUESTS` (default 600, max 10,000) per
`WT_API_RATE_LIMIT_WINDOW_SECONDS` (default 60); set the max to `0` to disable this general
limiter completely (IP and verified-token buckets, with no general-limiter store calls;
dedicated route limiters remain active). Exceeding any limit returns 429 +
`Retry-After`; a configured shared store is pinged at startup and by `/health` and `/ready`, and outages fail closed with HTTP 503 (fixed `"Internal server error"` message, `Retry-After: 1`; OAuth/legacy protocol shapes where applicable).

### Upcoming obligations

```sh
# Upcoming EMIs, insurance premiums and loan/gold-loan maturities (default 60 days)
curl -sS -b /tmp/wt.cookies "$BASE/api/v1/upcoming"

# Wider window (days must be an integer from 1 to 365; invalid values return 422)
curl -sS -b /tmp/wt.cookies "$BASE/api/v1/upcoming?days=90"
```

`GET /api/v1/upcoming` is authenticated and scoped to the signed-in household. It is
read-only and returns a JSON array sorted by `(due_date, kind, source_id)` with items shaped
like:

```json
{
  "kind": "emi",
  "title": "Car loan: EMI #4",
  "due_date": "2026-01-25",
  "days_until": 10,
  "overdue": false,
  "amount_paise": 200000,
  "source_type": "loan",
  "source_id": 12,
  "loan_id": 12,
  "policy_id": null
}
```

- `kind` is one of `emi`, `insurance_premium`, `loan_maturity`, `gold_loan_maturity`.
- `days_until` is relative to today's date in the household's timezone (default
  `Asia/Kolkata`); negative values mean overdue (`overdue: true`). Overdue unpaid items are
  included regardless of the future window.
- Active loan EMIs come from remaining unpaid schedule items (recorded EMI payments and
  prepayment recasts are respected; closed loans are excluded). Regular loan maturity is
  derived from the last pending instalment unless `maturity_on` is set; gold-loan maturity
  uses `maturity_on` (legacy/imported gold loans with a NULL `maturity_on` fall back to
  `start_on` + 11 months, and are skipped if both are NULL) and its amount includes accrued
  unpaid interest through today in the household timezone, matching loan detail.
- Active insurance premiums use `next_due_on` (advanced by the policy frequency when a
  premium is recorded); policies without a next due date or with non-active status are
  excluded.
- `amount_paise` is integer paise (nullable). The Dashboard "Needs attention" list consumes
  this endpoint; the planned `get_upcoming_obligations` MCP tool is not implemented yet.
- Scheduled reminders (daily 08:00 IST `send_reminders` job) run alongside this live view:
  EMIs start 3 days before and catch up on days 0–2 or once when overdue (stable 3-day
  dedupe key), insurance premiums and loan/gold-loan maturities at exact 30/7/1 days before,
  and monthly valuation/stale-valuation checks. They are deduplicated per entity/period in
  `activity_events` and surfaced in-app regardless of email configuration.

### In-app notifications (reminder alerts)

```sh
# Reminder notifications recorded by the daily 08:00 IST job (default limit 50)
curl -sS -b /tmp/wt.cookies "$BASE/api/v1/notifications"

# Optional limit (1–200; invalid values return 422)
curl -sS -b /tmp/wt.cookies "$BASE/api/v1/notifications?limit=20"
```

`GET /api/v1/notifications` is authenticated and scoped to the signed-in household. It
returns persisted **unresolved** reminder events newest-first (not the live `/upcoming` list),
reconciled against current entity state, shaped like:

```json
{
  "id": 123,
  "occurred_at": "2026-01-15T02:30:00Z",
  "kind": "emi",
  "title": "Car loan: EMI #4",
  "summary": "Car loan: EMI #4 due in 3 days (18/01/2026) - ₹2,000",
  "due_date": "2026-01-18",
  "days_until": 3,
  "overdue": false,
  "amount_paise": 200000,
  "source_type": "loan",
  "source_id": 12,
  "loan_id": 12,
  "policy_id": null,
  "asset_id": null,
  "period": "2026-01-18"
}
```

- `kind` is one of `emi`, `insurance_premium`, `loan_maturity`, `gold_loan_maturity`,
  `valuation`, `stale_valuation`.
- `days_until`/`overdue` are recomputed relative to the household-timezone today when read;
  monthly valuation/stale reminders have `due_date: null` and `period: "YYYY-MM"`. Reminders
  whose obligation is resolved are filtered out: paid EMIs, advanced premiums, closed
  loans/policies, revalued assets and cleared stale warnings no longer appear.
- Notifications are persisted without a schema migration as `activity_events` with action
  `reminder.<kind>`, source `system`, structured metadata/dedupe marker and delivery metadata
  (`email_status`, `email_attempts`, safe `email_error`) in `after_json`. Re-running the job
  for the same entity and period is a no-op; a later reminder window (for example 30 → 7 → 1
  days) or a new month creates a new notification.
- Email delivery is optional: with `WT_EMAIL_API_KEY` blank the job skips email (and
  logs/audits `reminders.run` with `email_status: "skipped"`); with a key configured it POSTs
  one plain-text digest per household to active household users via the Resend-compatible API.
  Provider/network failures are recorded as `failed`, never roll back in-app notifications,
  never include keys or message bodies in logs, and are retried on later runs without creating
  duplicate in-app notifications (resolved reminders are not retried). The `WT_EMAIL_API_KEY`
  setting is a `SecretStr` masked in repr/dumps. No email is claimed to be delivered when
  unconfigured.
- System reminder rows (`reminder.*` and `reminders.run`) are excluded from `GET /api/v1/activity`
  so the normal activity feed / History activity tab only shows user actions; they remain
  available in the database for notifications/audit.
- Reminder jobs serialize per household with a `SELECT ... FOR UPDATE` row lock on PostgreSQL
  through detection/write/email/commit; SQLite ignores `FOR UPDATE` (use one process). Email is
  at-least-once in the rare crash-after-provider-accept-before-commit window; see `docs/LLD.md`
  §11 for exact guarantees/limits.

### Recurring monthly investments

NPS/EPF/stocks/mutual-fund accounts with `monthly_investment_paise > 0` are automated by the
daily `monthly_investments` scheduler job at **09:00 IST** (Asia/Kolkata), with no schema
migration and no network/email side effects.

- For every active ledger asset with a positive fixed amount, the job adds one normal
  `investment` ledger transaction (`amount_paise = monthly_investment_paise`, note
  `"Monthly investment"`, dated that run's business day) if the current business month has no
  matching entry and no prior auto-run marker. Existing manual one-click entries are respected;
  reruns in the same month are no-ops.
- Only the current business month is processed: a missed run earlier in the month catches up on
  the next daily run, while a fully missed closed month is skipped (no retroactive backfill).
  Archived/sold assets, non-ledger categories and zero/unset amounts are skipped.
- Exact edit/removal behavior: an amount- or date-only edit to an auto entry keeps the same
  creation fingerprint and stays `recorded`/`auto` with no duplicate; editing its note away
  from `"Monthly investment"` leaves the month `skipped` and the job does not recreate it;
  removing an auto entry also leaves the month `skipped` until next month. Editing a manual
  entry's note away from `"Monthly investment"` or removing it has no auto marker, so if no
  matching entry remains the month returns to `pending` and the next run can auto-create it. A manual replacement after deleting an auto entry (even when SQLite
  reuses the deleted rowid) reports `source: "manual"` via the fingerprint.
- Auto entries record an `activity_events` audit row with action `asset.investment`,
  `source: "system"`, `actor: "scheduler"`, and `after_json` containing
  `monthly_investment: true`, `month`, `transaction_id`, `transaction_fingerprint` (`id`,
  `asset_id`, `kind`, `note`, normalized `created_at`), `amount_paise` and
  `dedupe_key: "monthly_investment:asset:<asset_id>:<YYYY-MM>"`. The marker also provides
  idempotency. Households are processed under a `SELECT ... FOR UPDATE` lock on PostgreSQL
  with per-asset savepoints; SQLite ignores row locks (run one process) and gets an explicit
  outer transaction before savepoints so a released savepoint cannot commit early. A narrow
  concurrent manual-add-vs-scheduler race remains because the manual HTTP endpoint does not
  take the household lock (concurrent scheduler workers are serialized on PostgreSQL and
  deduped by the marker); a household commit failure rolls back all its assets and is not
  counted as created.

`GET /api/v1/assets/{id}/investment` now includes a `monthly_plan` object derived from the
asset plan, this month's ledger rows and the marker:

```json
{
  "monthly_plan": {
    "amount_paise": 200000,
    "month": "2026-12",
    "status": "recorded",
    "source": "auto",
    "recorded_transaction_id": 42,
    "recorded_paise": 200000,
    "recorded_on": "2026-12-01"
  }
}
```

- `status`: `unset` (amount 0), `recorded` (matching `"Monthly investment"` investment entry
  exists in the month; takes precedence even if the asset was later archived), `inactive`
  (asset archived/sold with no current-month entry, plan paused), `pending` (active plan due
  this month), `skipped` (auto-run already processed this month and no matching current-month
  entry remains, e.g. auto note edited away or auto entry removed; not re-added this month).
- `source` (for `recorded`): `auto` only when the matched row's full creation fingerprint
  matches the auto marker (amount/date edits keep the same row identity); `manual` when
  recorded by the user (including the existing one-click **Invest ₹X for <Month>** action,
  confirmation, or a replacement row that reuses a deleted SQLite rowid). Regular
  contributions with other notes remain extra and do not suppress the monthly plan.
  `recorded_transaction_id`/`recorded_paise`/`recorded_on` identify the matching row; all are
  `null` when not recorded.
- Manual `POST/PATCH/DELETE /api/v1/assets/{id}/investment-transactions` still work normally,
  so users can record, adjust or remove monthly contributions manually. Manual entry dates,
  ledger replay/redemption validation and active-asset rules are unchanged.

### Per-member investment sub-ledgers (issue #39, no migration)

Investment-ledger accounts (`nps`, `epf`, `stocks`, `mutual_funds`) expose derived per-family-
member sub-ledgers from the existing household ledger plus the asset's current
`owner_allocations`. No schema change/migration and no export format change: JSON/CSV exports
still contain only `owner_allocations` and `investment_transactions`, and member breakdowns are
recomputed on read (so imports derive the same breakdown from stored data).

```sh
# All member sub-ledgers for the asset (household + members + reconciliation)
curl -sS -b /tmp/wt.cookies "$BASE/api/v1/assets/1/investment-ledger"

# Alias path (same response)
curl -sS -b /tmp/wt.cookies "$BASE/api/v1/assets/1/investment-ledger/member-ledgers"

# Optional case-insensitive owner filter: narrows members only; household/reconciliation stay full
curl -sS -b /tmp/wt.cookies "$BASE/api/v1/assets/1/investment-ledger?owner=priya"
```

- **Routes:** `GET /api/v1/assets/{id}/investment-ledger` and alias
  `GET /api/v1/assets/{id}/investment-ledger/member-ledgers`, optional `?owner=<name>`.
  Read-only, household-scoped. Cookie sessions and bearer tokens with `wealth:read` are accepted
  (write-only bearer -> 403 `insufficient_scope`); no CSRF required for GET, no audit emitted.
  Missing/cross-household asset -> 404 `asset not found`; non-ledger category -> 400
  `investment ledger is only available for NPS, EPF, stocks and mutual funds`. Archived/sold
  ledger assets remain readable. Existing `GET /assets/{id}/investment` is unchanged.
- **Response shape:** `asset_id`, `asset_name`, `category`, `status`, `as_of`,
  `ownership_state` (`unassigned` | `allocated` | `partial` | `over_allocated`),
  `filtered_owner`, `member_count`, `xirr_member_count`, `household`, `members`, and
  `reconciliation`. `household` has the same ledger totals as `GET /assets/{id}/investment`
  (`total_contributions_paise`, `total_redemptions_paise`, `total_realised_gain_paise`,
  `invested_paise`, `current_value_paise`, `gain_paise`, `simple_return_pct`, `xirr_pct`) plus
  `xirr_cash_flow_count` and `xirr_covered`. Each member has `owner`, `share_pct` (e.g.
  `"60.0%"`), `owner_active`, the same totals/return fields, coverage fields, and
  `transactions` rows (`id`, `kind`, `on`, `amount_paise`, `note`, `invested_after_paise`,
  `value_after_paise`, `amount_delta_paise`, `realised_gain_paise`; value updates use the
  member's new value as `amount_paise`). `reconciliation` has `share_total_pct`,
  `unallocated_share_pct`, member value/invested totals, value/invested/contributions/
  redemptions/gain differences, and `reconciles`.
- **Ownership semantics:** historical member flows are scaled by the asset's **current**
  ownership split on every read (same convention as `?owner=` net worth/asset-list scaling);
  editing `owner_allocations` via `PATCH /assets/{id}`, `PATCH /assets/{id}/owners`, the UI or
  import immediately rescales member flows while household totals and historical snapshots stay
  unchanged. There is no per-entry owner attribution stored.
- **Reconciliation/rounding:** for validated splits totaling 100%, each flow is assigned by
  deterministic largest remainder (sorted owner names; ties to alphabetically earlier owner),
  redemption cost basis is allocated by member cost, redemptions/value losses are capped at the
  member's available balance before overflow redistribution, and all member totals sum penny-
  exact to the household ledger (`reconciles: true`, all difference fields `0`). Unassigned `{}`
  returns `members: []` with household unchanged and `unallocated_share_pct: "100.0%"`.
  Legacy JSON-imported partial allocations attribute only their ownership fraction, scale
  redemption cost removal by the same factor, and leave the remainder unallocated (`partial`,
  `reconciles: false`); legacy totals above 100% are normalised proportionally
  (`over_allocated`) so members never exceed the household ledger. Reconciliation and member
  `share_pct` values preserve fractional precision instead of rounding away remainders (e.g.
  `"99.99%"` with `"0.01%"` unallocated, or `"100.04%"` over-allocated). Inactive owners remain
  in their member list with `owner_active: false`. Optional `?owner=` matches case-insensitively
  and affects only `members`/`member_count`/`xirr_member_count`; reconciliation always describes
  the full split.
- **XIRR:** each member's XIRR uses the same `domain/returns.py` money-weighted methodology on
  scaled dated flows (contributions out, redemptions in, terminal member value as business
  today; value updates are not cash flows). No solution returns `xirr_pct: null` (UI `—`) with
  `xirr_covered: false`; `xirr_cash_flow_count` reports dated flows considered (including the
  terminal value when positive) and `xirr_member_count` counts returned members with a
  solution. Full specification and edge-case details: `docs/INVESTMENT_LEDGER.md` §3.4/§4.

## MCP server

- **Endpoint:** `https://<your-host>/mcp/` (Streamable HTTP transport; the app redirects
  `/mcp` → `/mcp/` with 307 so clients that omit the trailing slash still work). Dev:
  `http://localhost:8000/mcp/`.
- **SDK:** official `mcp` Python SDK v2 (`MCPServer`), Streamable HTTP session manager.
- **Auth:** OAuth 2.1 resource server with Protected Resource Metadata, mandatory PKCE
  (`S256`), scoped, revocable, household-bound opaque access/refresh tokens. The optional
  static `WT_MCP_AUTH_TOKEN` Bearer fallback remains accepted (full legacy scopes) when
  explicitly configured; production allows OAuth-only with it empty, requires an explicit
  https `WT_PUBLIC_BASE_URL`, and rejects a configured static token shorter than 32 chars
  (startup guardrail). `WT_MCP_ENABLED=false` disables all MCP access with 404. Development
  with an empty static token still allows unauthenticated local use; non-ASCII Bearer
  headers are rejected cleanly.
- **Scopes:** `wealth:read` (read tools/resources) and `wealth:write` (write tools),
  configurable with `WT_MCP_READ_SCOPE` / `WT_MCP_WRITE_SCOPE`. `tools/list` is filtered to
  the token scopes; calling a tool outside scope returns HTTP 403 with
  `WWW-Authenticate: Bearer error="insufficient_scope", scope="<required>"`.
- **Challenges:** missing/invalid/expired/revoked tokens return 401 with
  `WWW-Authenticate: Bearer ... resource_metadata="<base>/.well-known/oauth-protected-resource", scope="wealth:read wealth:write"`
  (invalid tokens include `error="invalid_token"`).
- **Household binding and audit:** OAuth tool calls always use the token household. Passing
  a matching `household_id` is allowed, a different `household_id` is rejected with a tool
  error, and assets/loans/resources from another household are treated as not found. OAuth
  callers may omit `household_id` on tools that accept it. The static fallback keeps the
  legacy explicit `household_id` behavior (default 1). MCP write tools record
  `source=agent`; OAuth calls use the OAuth client name as the actor marker in activity.
- **Fail-closed scope defaults:** missing request authentication context denies tools and
  resources (no implicit read/write scopes), and unknown tool names require the write scope.
  Read tools/resources require `wealth:read`; write tools require `wealth:write`.
- **Tools and resources (88 tools total: 34 read, 54 write):** see
  [`LLD.md` §8](LLD.md#8-mcp-server-mcp) and [`MCP_SERVER.md`](MCP_SERVER.md) for the full
  catalogue.
  - **Read tools (`wealth:read`, 34):** `get_net_worth`, `get_net_worth_history`,
    `get_upcoming_obligations`, `list_assets`, `get_asset`, `list_asset_valuations`,
    `list_loans` (includes `next_due_on`), `get_loan` (includes `next_due_on`),
    `get_loan_schedule`, `list_loan_payments`, `list_insurance_policies`,
    `get_insurance_policy`, `list_cash_transactions`, `list_business_transactions`,
    `list_investment_transactions`, `get_latest_metal_rates`, `list_transactions`,
    `list_credit_cards`, `list_credit_card_bills`, `list_goals`, `get_goals_summary`,
    `get_goal`, `list_expenses`, `get_expense`, `get_expense_summary`,
    `list_expense_categories`, `list_recurring_expenses`, `list_income`, `get_latest_income`,
    `list_notifications`, `get_household`, `list_owners`, `list_custom_views`,
    `list_income_entries`.
  - **Write tools (`wealth:write`, 54):** `create_asset`, `update_asset`,
    `record_valuation`, `record_units_nav`, `dispose_asset`, `create_loan`, `update_loan`,
    `record_loan_payment`, `record_prepayment`, `close_loan`, `create_insurance_policy`,
    `update_insurance_policy`, `delete_insurance_policy`, `record_premium_payment`,
    `create_cash_transaction`, `delete_cash_transaction`, `create_business_transaction`,
    `delete_business_transaction`, `create_investment_transaction`,
    `delete_investment_transaction`, `record_metal_rates`, `update_monthly_income`,
    `create_credit_card`, `update_credit_card`, `delete_credit_card`,
    `upsert_credit_card_bill`, `mark_credit_card_bill_paid`, `toggle_credit_card_bill_split`,
    `delete_credit_card_bill`, `create_goal`, `update_goal`, `delete_goal`,
    `create_expense`, `update_expense`, `delete_expense`, `create_expense_category`,
    `update_expense_category`, `delete_expense_category`, `create_recurring_expense`,
    `update_recurring_expense`, `delete_recurring_expense`, `log_recurring_expense`,
    `dismiss_notification`, `dismiss_all_notifications`, `restore_notification`,
    `create_owner`, `update_owner`, `create_custom_view`, `update_custom_view`,
    `delete_custom_view`, `create_net_worth_snapshot`, `create_income_entry`,
    `update_income_entry`, `delete_income_entry`.
  - **Resources and templates:** `wealth://household/summary`,
    `wealth://networth/history`, `wealth://activity/recent`; templates
    `wealth://assets/{asset_id}`, `wealth://loans/{loan_id}`,
    `wealth://insurance/{policy_id}`.
  - Asset serializers include `details`, effective FD/RD values, `deposit_summary` and
    canonical `units`/`nav_paise` strings. `list_credit_cards` returns only
    `has_statement_password` bool (never plaintext or encrypted passwords). Asset images,
    entity documents, and `GET /api/v1/credit-cards/{card_id}/statement-password` are
    REST/session-only.
- **Current limitations:** itemized income entries (`/api/v1/income/entries`), notifications,
  household member management, and custom views are not yet exposed through MCP. Settings ->
  Agent access manages MCP OAuth grants/revocation and separate REST API bearer tokens (agent tokens are not accepted at
  `/mcp/`). Keep MCP behind TLS and consider network restrictions if enabling dynamic client
  registration on a public host.

### Itemized income entries (REST)

In addition to legacy monthly totals (`GET/PUT /api/v1/income`), itemized income streams are
available under `/api/v1/income/entries` (table `income_entries`, Alembic migration
`d4e8f1a2b9c3`):

- `GET /api/v1/income/entries?month=YYYY-MM&owner=...` lists itemized entries.
- `POST /api/v1/income/entries` (`201`) creates an entry (`label`, `category`, `amount_paise > 0`,
  optional `received_on`, `note`, `owner`). Categories: `salary`, `freelance`, `bonus`,
  `rental`, `dividend`, `interest`, `gift`, `other`.
- `PATCH /api/v1/income/entries/{entry_id}` updates an entry and resyncs both old and new
  `(month, owner)` buckets when moved.
- `DELETE /api/v1/income/entries/{entry_id}` (`204`) removes an entry and resyncs the bucket
  total (deleting the `income_records` row when the last entry in that bucket is removed).
- Creating the first itemized entry for a `(month, owner)` that already has a legacy
  `income_records` total automatically seeds a `Base income` (`salary`) entry to preserve it.

### OAuth 2.1 flow

1. **Discovery:** `GET /.well-known/oauth-protected-resource` (also at
   `/.well-known/oauth-protected-resource/mcp`) returns the canonical resource
   `<base>/mcp/`, `authorization_servers: [<base>]`, supported scopes
   (`wealth:read`, `wealth:write`), `bearer_methods_supported: ["header"]` and documentation
   links. `GET /.well-known/oauth-authorization-server` (also
   `/.well-known/openid-configuration`) advertises the endpoints, `S256` PKCE and public
   clients (`token_endpoint_auth_method=none`). Set `WT_PUBLIC_BASE_URL` to the canonical
   public https origin (required in production; blank derives from request Host in
   development only, to avoid Host-header poisoning).
2. **Dynamic client registration:** `POST /oauth/register` accepts JSON
   `{client_name, redirect_uris, grant_types?, response_types?, token_endpoint_auth_method?,
   scope?}` and returns `client_id` (no secret; public clients). Redirect URIs must be HTTPS
   or loopback HTTP (`localhost`, `127.0.0.1`, `::1`), 1–10 unique exact URIs, with no
   fragments, credentials or wildcards. Scopes default to `wealth:read`; unsupported grant
   types or auth methods are rejected. Duplicate JSON keys are rejected; registration is
   rate limited per IP (`WT_OAUTH_REGISTER_MAX_REQUESTS`, 429 + `Retry-After`) and body
   capped (`WT_OAUTH_MAX_BODY_BYTES`, 413).
3. **Authorization:** open `GET /oauth/authorize?response_type=code&client_id=...&redirect_uri=...&scope=wealth:read%20wealth:write&state=...&code_challenge=...&code_challenge_method=S256[&resource=<base>/mcp/]`.
   Unauthenticated browsers redirect to `/login?next=...`; the SPA validates `next` as a
   same-origin safe path, preserves it through Register, and performs a full-page navigation
   for backend `/oauth/authorize` paths. Signed-in users review the consent screen at
   `/oauth/consent` (client name, redirect URI, resource and requested scopes) and approve
   or deny via the CSRF-protected `/api/v1/oauth/consent` API; the screen submits the
   server-validated details fields rather than raw query parameters. Repeated query/form/JSON
   parameters are rejected with `invalid_request`. Approval redirects to the registered
   redirect URI with `code` + `state` (10-minute single-use hashed code bound to a token
   family); denial returns `error=access_denied`. Replaying a used code revokes that family.
   Requests missing PKCE S256, using an unregistered redirect URI, requesting scopes outside
   the client grant, or a non-canonical resource are rejected; consent decisions are rate
   limited per IP.
4. **Token exchange:** `POST /oauth/token` with
   `grant_type=authorization_code&code=...&redirect_uri=...&client_id=...&code_verifier=...`
   (form-encoded; JSON is also accepted) returns `access_token`, `token_type: Bearer`,
   `expires_in` (default 1800s), `refresh_token` and `scope`. Access TTL is
   `WT_ACCESS_TOKEN_TTL_MIN` (default 30 min); refresh TTL is `WT_REFRESH_TOKEN_TTL_DAYS`
   (default 30 days). Tokens are stored only as SHA-256 hashes, bound to the canonical
   `/mcp/` audience, scopes, user and household. Token/revocation endpoints are rate limited
   per IP and body capped; expired codes/tokens are purged opportunistically on consent,
   token and revocation operations.
5. **Refresh and rotation:** `POST /oauth/token` with `grant_type=refresh_token&refresh_token=...&client_id=...`
   rotates both tokens and revokes the previous access token in the family; the old refresh
   token is revoked and reuse of it revokes the whole family. Optional `scope` may narrow
   but not broaden the grant.
6. **Revocation and management:** `POST /oauth/revoke` with `token` (and optionally
   `client_id`) revokes the token family; unknown/mismatched tokens still return 200 per RFC
   7009. Public-client nuance: a mismatched `client_id` is a no-op, while omitting
   `client_id` still revokes based on possession of the token secret. Signed-in users can
   list their tokens without hashes via `GET /api/v1/oauth/tokens` (cookie auth; includes
   client id/name, scopes, created/last-used/expires/revoked timestamps and active/revoked/
   expired state), revoke one grant family via `DELETE /api/v1/oauth/tokens/{id}` (cookie +
   CSRF), or revoke all of their grants and pending authorization codes for one client via
   `DELETE /api/v1/oauth/clients/{client_id}/tokens` (cookie + CSRF, audit
   `oauth.client_tokens_revoked`; succeeds even when only pending codes exist and returns
   `{status, revoked_grants, revoked_codes}`). Settings → Agent access exposes these actions.
   OAuth rate limits use the configured shared store (or the in-process single-worker
   fallback); dynamic registration remains public per RFC 7591, so review network exposure
   and rate limits.

### OAuth discovery and registration example

```sh
BASE=https://wealth.example.com

curl -sS "$BASE/.well-known/oauth-protected-resource"
curl -sS "$BASE/.well-known/oauth-authorization-server"

# Register a public PKCE client (redirect URI must be HTTPS or loopback HTTP)
curl -sS -X POST "$BASE/oauth/register" \
  -H "Content-Type: application/json" \
  -d "{\"client_name\":\"Example MCP client\",\"redirect_uris\":[\"https://client.example/callback\"],\"scope\":\"wealth:read wealth:write\"}"
```

For PKCE, generate `code_verifier` (43–128 unreserved characters) and
`code_challenge = BASE64URL(SHA256(code_verifier))` without padding; authorize in a browser
at the returned `authorization_endpoint`, then exchange the code with the verifier above.
No plaintext access or refresh tokens are stored or logged server-side.

### MCP client configuration

Use the URL with the trailing slash. OAuth-capable MCP clients can use the advertised
Protected Resource Metadata and browser consent flow directly. Clients that only support a
static remote header can continue using the interim shared token:

```json
{
  "mcpServers": {
    "wealth-tracker": {
      "type": "http",
      "url": "https://wealth.example.com/mcp/",
      "headers": {
        "Authorization": "Bearer REPLACE_WITH_WT_MCP_AUTH_TOKEN"
      }
    }
  }
}
```

For the default Compose deployment the static token is generated into `.env` by
`install.sh` or `scripts/bootstrap.sh` (`grep WT_MCP_AUTH_TOKEN .env`). If a client only
supports stdio servers, use an HTTP-to-stdio bridge and forward the Authorization header;
see the client documentation for syntax.

### MCP smoke test with curl

```sh
TOKEN=REPLACE_WITH_OAUTH_ACCESS_TOKEN_OR_WT_MCP_AUTH_TOKEN

curl -sS -X POST "https://localhost:8443/mcp/" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d "{
    \"jsonrpc\": \"2.0\",
    \"id\": 1,
    \"method\": \"initialize\",
    \"params\": {
      \"protocolVersion\": \"2025-06-18\",
      \"capabilities\": {},
      \"clientInfo\": {\"name\": \"curl-smoke\", \"version\": \"0.1\"}
    }
  }"
```

The Streamable HTTP transport replies with an `Mcp-Session-Id` header (and an SSE/JSON
body). Subsequent JSON-RPC calls (`tools/list`, `tools/call`, `resources/read`, …) must send
that session id header. A normal MCP client handles this handshake for you. A missing or
invalid token returns 401 with a `WWW-Authenticate` header pointing at the Protected
Resource Metadata; a tool call outside the token scopes returns 403 `insufficient_scope`.
