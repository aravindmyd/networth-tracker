// Typed fetch wrapper for the Wealth Tracker REST API (base /api/v1).
// Auth travels in cookies (wt_session HttpOnly, wt_csrf readable). Unsafe methods echo
// the wt_csrf cookie in the X-CSRF-Token header. Every request includes credentials.

export const API_BASE = '/api/v1';

// Let the global offline notice reflect actual request reachability, not only the browser's
// `online`/`offline` events (which are unreliable on some platforms/emulators).
function notifyNetworkFailure(): void {
  if (typeof window !== 'undefined') window.dispatchEvent(new Event('wt:network-error'));
}

function notifyNetworkSuccess(): void {
  if (typeof window !== 'undefined') window.dispatchEvent(new Event('wt:network-ok'));
}

export class ApiError extends Error {
  status: number;
  detail: string;
  retryAfterSeconds: number | null;

  constructor(status: number, detail: string, retryAfterSeconds: number | null = null) {
    super(detail);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
    this.retryAfterSeconds = retryAfterSeconds;
  }
}

let unauthorizedHandler: (() => void) | null = null;

/** AuthProvider registers a handler so any 401 sends the person back to sign in. */
export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler;
}

function waitLabel(seconds: number): string {
  if (seconds >= 60) {
    const minutes = Math.ceil(seconds / 60);
    return `${minutes} ${minutes === 1 ? 'minute' : 'minutes'}`;
  }
  return `${Math.max(1, seconds)} ${seconds === 1 ? 'second' : 'seconds'}`;
}

function parseRetryAfter(value: string | null): number | null {
  if (!value) return null;
  const seconds = Number(value);
  if (Number.isFinite(seconds) && seconds > 0) return Math.ceil(seconds);
  const date = Date.parse(value);
  if (!Number.isNaN(date)) {
    const remaining = Math.ceil((date - Date.now()) / 1000);
    return remaining > 0 ? remaining : null;
  }
  return null;
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 429 && error.retryAfterSeconds !== null) {
      const rawBase = error.detail.replace(/\s*Try again later\.?$/i, '').trim();
      const base = rawBase
        ? /[.!?]$/.test(rawBase)
          ? rawBase
          : `${rawBase}.`
        : 'Too many attempts.';
      return `${base} Try again in ${waitLabel(error.retryAfterSeconds)}.`;
    }
    return error.detail;
  }
  if (error instanceof Error && error.message) return error.message;
  return 'Something went wrong. Try again.';
}

const SESSION_HINT_KEY = 'wt.authHint';

function safeDecode(value: string): string {
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

function readCookie(name: string): string | null {
  const prefix = `${name}=`;
  for (const part of document.cookie.split(';')) {
    const trimmed = part.trim();
    if (!trimmed.startsWith(prefix)) continue;
    const raw = trimmed.slice(prefix.length);
    return raw ? safeDecode(raw) : null;
  }
  return null;
}

function secureCookieSuffix(): string {
  return window.location.protocol === 'https:' ? '; Secure' : '';
}

function readLocalHint(): boolean {
  try {
    return window.localStorage.getItem(SESSION_HINT_KEY) === '1';
  } catch {
    return false;
  }
}

/**
 * Remember that this browser recently had a session and keep the readable CSRF
 * cookie in sync with the token returned by login/register/me. Auth remains
 * backend-authoritative; these hints only avoid probing /auth/me on logged-out
 * public pages and recover if the readable CSRF cookie is cleared while the
 * HttpOnly session is still valid.
 */
export function rememberSession(csrfToken?: string | null): void {
  try {
    window.localStorage.setItem(SESSION_HINT_KEY, '1');
  } catch {
    // Storage can be unavailable in private contexts; the CSRF cookie still works.
  }
  const token = csrfToken?.trim();
  if (token && readCookie('wt_csrf') !== token) {
    try {
      document.cookie = `wt_csrf=${encodeURIComponent(token)}; Path=/; SameSite=Lax${secureCookieSuffix()}`;
    } catch {
      // Ignore cookie write failures; backend auth remains authoritative.
    }
  }
}

/** Clear stale readable hints after logout, reset or a 401 session expiry. */
export function forgetSession(): void {
  try {
    window.localStorage.removeItem(SESSION_HINT_KEY);
  } catch {
    // Ignore storage failures.
  }
  try {
    document.cookie = `wt_csrf=; Max-Age=0; Path=/; SameSite=Lax${secureCookieSuffix()}`;
  } catch {
    // Ignore cookie clear failures.
  }
}

/** Readable session hint: CSRF cookie or the signed-in/signed-out local flag. */
export function hasSessionHint(): boolean {
  return readCookie('wt_csrf') !== null || readLocalHint();
}

function extractDetailPayload(body: unknown, fallback: string): string {
  if (body && typeof body === 'object' && 'detail' in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === 'string' && detail.trim()) return detail;
    if (Array.isArray(detail)) {
      const parts = detail.map((item) => {
        if (item && typeof item === 'object') {
          const record = item as { loc?: unknown; msg?: unknown };
          const loc = Array.isArray(record.loc)
            ? record.loc
                .filter((part) => part !== 'body')
                .map(String)
                .join('.')
            : '';
          const msg = typeof record.msg === 'string' ? record.msg : 'Invalid value';
          return loc ? `${loc}: ${msg}` : msg;
        }
        return String(item);
      });
      if (parts.length > 0) return parts.join('. ');
    }
  }
  return fallback;
}

async function extractError(response: Response, fallback: string): Promise<string> {
  try {
    return extractDetailPayload(await response.json(), fallback);
  } catch {
    return fallback;
  }
}

interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  body?: unknown;
  /** Raw body (e.g. CSV import Blob/ArrayBuffer). Takes precedence over JSON body. */
  rawBody?: BodyInit;
  /** Content-Type for rawBody; defaults to text/csv; charset=utf-8. */
  contentType?: string;
  /** Set to false on the login call so a 401 is shown on the form instead of redirecting. */
  handle401?: boolean;
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const method = options.method ?? 'GET';
  const headers: Record<string, string> = { Accept: 'application/json' };
  if (options.rawBody !== undefined) {
    headers['Content-Type'] = options.contentType ?? 'text/csv; charset=utf-8';
  } else if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json';
  }
  if (method !== 'GET') {
    const csrf = readCookie('wt_csrf');
    if (csrf) headers['X-CSRF-Token'] = csrf;
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      method,
      headers,
      credentials: 'include',
      body:
        options.rawBody !== undefined
          ? options.rawBody
          : options.body === undefined
            ? undefined
            : JSON.stringify(options.body),
    });
  } catch {
    notifyNetworkFailure();
    throw new ApiError(0, 'Could not reach the server. Check your connection and try again.');
  }
  notifyNetworkSuccess();

  if (response.status === 401) {
    const detail = await extractError(response, 'Your session has expired. Sign in again.');
    if (options.handle401 !== false) unauthorizedHandler?.();
    throw new ApiError(401, detail);
  }

  if (!response.ok) {
    const detail = await extractError(response, `Request failed (${response.status}).`);
    const retryAfterSeconds =
      response.status === 429 ? parseRetryAfter(response.headers.get('retry-after')) : null;
    throw new ApiError(response.status, detail, retryAfterSeconds);
  }

  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

function dispositionFilename(disposition: string, fallback: string): string {
  const star = /filename\*=UTF-8''([^;]+)/i.exec(disposition);
  if (star?.[1]) {
    try {
      return decodeURIComponent(star[1].trim());
    } catch {
      // Fall through to the ASCII filename or fallback.
    }
  }
  const quoted = /filename="([^"]+)"/i.exec(disposition);
  return quoted?.[1] ?? fallback;
}

async function downloadFile(
  path: string,
  fallbackFilename = 'wealth-tracker-export',
): Promise<{ blob: Blob; filename: string }> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      headers: { Accept: '*/*' },
      credentials: 'include',
    });
  } catch {
    notifyNetworkFailure();
    throw new ApiError(0, 'Could not reach the server. Check your connection and try again.');
  }
  notifyNetworkSuccess();
  if (response.status === 401) {
    const detail = await extractError(response, 'Your session has expired. Sign in again.');
    unauthorizedHandler?.();
    throw new ApiError(401, detail);
  }
  if (!response.ok) {
    const detail = await extractError(response, `Download failed (${response.status}).`);
    const retryAfterSeconds =
      response.status === 429 ? parseRetryAfter(response.headers.get('retry-after')) : null;
    throw new ApiError(response.status, detail, retryAfterSeconds);
  }
  const disposition = response.headers.get('content-disposition') ?? '';
  return {
    blob: await response.blob(),
    filename: dispositionFilename(disposition, fallbackFilename),
  };
}

// --- Types (mirror src/wealthtracker/schemas.py) ---

export interface User {
  id: number;
  household_id: number;
  email: string;
  name: string;
  role: string;
}

export interface AuthOut {
  user: User;
  csrf_token: string;
}

export interface Session {
  id: number;
  created_at: string;
  expires_at: string;
  revoked_at: string | null;
  ip: string | null;
  user_agent: string | null;
  current: boolean;
}

export interface Owner {
  id: number;
  name: string;
  active: boolean;
}

export interface OAuthToken {
  id: number;
  kind: string;
  client_id: string;
  client_name: string | null;
  scopes: string[];
  audience: string;
  created_at: string;
  expires_at: string;
  revoked_at: string | null;
  last_used_at: string | null;
  revoked: boolean;
  expired: boolean;
  active: boolean;
}

export interface AgentToken {
  id: number;
  name: string;
  scopes: string[];
  last_used_at: string | null;
  revoked: boolean;
  active: boolean;
}

export interface AgentTokenCreated extends AgentToken {
  token: string;
  token_type: string;
}

export interface AgentTokenInput {
  name: string;
  scopes?: string[];
}

export interface CustomView {
  id: number;
  name: string;
  members: string[];
}

export interface CustomViewInput {
  name: string;
  members: string[];
}

export interface RegisterInput {
  household_name: string;
  name: string;
  email: string;
  password: string;
}

export interface PasswordResetOut {
  status: string;
  message: string;
}

export type AssetCategory =
  | 'business'
  | 'real_estate'
  | 'nps'
  | 'epf'
  | 'fd'
  | 'rd'
  | 'gold'
  | 'silver'
  | 'jewellery'
  | 'stocks'
  | 'mutual_funds'
  | 'bank'
  | 'cash'
  | 'other';

export type AssetStatusFilter = 'active' | 'sold' | 'archived' | 'all';

export interface DepositSummary {
  kind: 'fd' | 'rd';
  principal_paise: number | null;
  monthly_installment_paise: number | null;
  annual_rate_pct: string;
  start_on: string;
  maturity_on: string;
  tenure_months: number;
  compounding_frequency: string;
  payout_frequency: string;
  maturity_value_paise: number;
  current_value_paise: number;
  invested_paise: number;
  total_committed_paise: number;
  accrued_interest_paise: number;
  total_interest_paise: number;
  installments_paid: number | null;
  installments_total: number | null;
  progress_pct: string;
  status: string;
}

export interface Asset {
  id: number;
  category: string;
  name: string;
  owner_allocations: Record<string, number | string>;
  acquired_on: string | null;
  invested_paise: number;
  current_value_paise: number;
  monthly_investment_paise: number;
  status: string;
  valuation_on: string | null;
  valuation_age_days: number | null;
  valuation_stale: boolean;
  current_value_available: boolean;
  valuation_message: string | null;
  notes: string | null;
  details: Record<string, unknown>;
  deposit_summary?: DepositSummary | null;
  xirr_pct: string | null;
}

export interface AssetXirr {
  xirr_pct: string | null;
  xirr_asset_count: number;
  asset_count: number;
  status: string;
  group: string;
  xirr_applicable: boolean;
}

export interface AssetImage {
  id: number;
  asset_id: number;
  original_name: string;
  content_type: string;
  size_bytes: number;
  sort_order: number;
  created_at: string;
  url: string;
}

export interface UploadConfig {
  upload_max_images_per_asset: number;
  upload_max_image_bytes: number;
}

export type DocumentEntityKind = 'asset' | 'loan' | 'insurance_policy';

export interface EntityDocument {
  id: number;
  original_name: string;
  content_type: string;
  size_bytes: number;
  uploaded_by: string | null;
  created_at: string;
  url: string;
}

export interface DocumentConfig {
  upload_max_documents_per_entity: number;
  upload_max_document_bytes: number;
  upload_max_document_batch_bytes: number;
}

function documentBasePath(kind: DocumentEntityKind, entityId: number): string {
  if (kind === 'asset') return `/assets/${entityId}`;
  if (kind === 'loan') return `/loans/${entityId}`;
  return `/insurance-policies/${entityId}`;
}

export interface AssetUpdateInput {
  category?: AssetCategory;
  name?: string;
  owner_allocations?: Record<string, number>;
  acquired_on?: string | null;
  invested_paise?: number;
  current_value_paise?: number;
  monthly_investment_paise?: number;
  valuation_on?: string | null;
  notes?: string | null;
  details?: Record<string, unknown>;
  status?: 'active' | 'archived' | 'sold';
}

export interface AssetCreateInput {
  category: AssetCategory;
  name: string;
  invested_paise?: number;
  current_value_paise?: number;
  monthly_investment_paise?: number;
  acquired_on?: string;
  notes?: string;
  owner_allocations?: Record<string, number>;
  details?: Record<string, unknown>;
}

export type BusinessTransactionKind = 'investment' | 'profit' | 'capital_withdrawal';

export interface BusinessTransaction {
  id: number;
  kind: BusinessTransactionKind;
  owner: string | null;
  on: string;
  amount_paise: number;
  reinvested_paise: number;
  note: string | null;
}

export interface BusinessOwnerSummary {
  owner: string | null;
  invested_paise: number;
  profit_paise: number;
  reinvested_paise: number;
  profit_taken_paise: number;
  withdrawn_paise: number;
  capital_balance_paise: number;
  xirr_pct: string | null;
  simple_return_pct: string | null;
}

export interface BusinessMonthSummary {
  month: string;
  opening_capital_paise: number;
  invested_paise: number;
  profit_paise: number;
  reinvested_paise: number;
  profit_taken_paise: number;
  withdrawn_paise: number;
  closing_capital_paise: number;
  return_pct: string | null;
}

export interface BusinessSummary {
  transactions: BusinessTransaction[];
  total_invested_paise: number;
  total_profit_paise: number;
  total_reinvested_paise: number;
  total_profit_taken_paise: number;
  total_withdrawn_paise: number;
  capital_balance_paise: number;
  xirr_pct: string | null;
  simple_return_pct: string | null;
  by_owner: BusinessOwnerSummary[];
  monthly: BusinessMonthSummary[];
}

export interface BusinessTransactionInput {
  kind: BusinessTransactionKind;
  amount_paise: number;
  reinvested_paise?: number;
  on?: string;
  note?: string;
  owner?: string | null;
}

export type InvestmentTransactionKind = 'investment' | 'redemption' | 'value_update';

export interface InvestmentTransaction {
  id: number;
  kind: InvestmentTransactionKind;
  on: string;
  amount_paise: number;
  note: string | null;
  invested_after_paise: number;
  value_after_paise: number;
  amount_delta_paise: number;
  realised_gain_paise: number;
}

export type MonthlyInvestmentPlanStatus =
  | 'unset'
  | 'inactive'
  | 'pending'
  | 'recorded'
  | 'skipped';

export interface MonthlyInvestmentPlan {
  amount_paise: number;
  month: string;
  status: MonthlyInvestmentPlanStatus;
  source: 'auto' | 'manual' | null;
  recorded_transaction_id: number | null;
  recorded_paise: number | null;
  recorded_on: string | null;
}

export interface InvestmentSummary {
  transactions: InvestmentTransaction[];
  total_contributions_paise: number;
  total_redemptions_paise: number;
  total_realised_gain_paise: number;
  invested_paise: number;
  current_value_paise: number;
  gain_paise: number;
  simple_return_pct: string | null;
  xirr_pct: string | null;
  monthly_plan: MonthlyInvestmentPlan;
}

export type InvestmentOwnershipState =
  | 'unassigned'
  | 'allocated'
  | 'partial'
  | 'over_allocated';

export interface InvestmentLedgerTotals {
  total_contributions_paise: number;
  total_redemptions_paise: number;
  total_realised_gain_paise: number;
  invested_paise: number;
  current_value_paise: number;
  gain_paise: number;
  simple_return_pct: string | null;
  xirr_pct: string | null;
  xirr_cash_flow_count: number;
  xirr_covered: boolean;
}

export interface InvestmentMemberLedger {
  owner: string;
  share_pct: string;
  owner_active: boolean;
  total_contributions_paise: number;
  total_redemptions_paise: number;
  total_realised_gain_paise: number;
  invested_paise: number;
  current_value_paise: number;
  gain_paise: number;
  simple_return_pct: string | null;
  xirr_pct: string | null;
  xirr_cash_flow_count: number;
  xirr_covered: boolean;
  transactions: InvestmentTransaction[];
}

export interface InvestmentLedgerReconciliation {
  share_total_pct: string;
  unallocated_share_pct: string;
  member_current_value_total_paise: number;
  member_invested_total_paise: number;
  value_difference_paise: number;
  invested_difference_paise: number;
  contributions_difference_paise: number;
  redemptions_difference_paise: number;
  gain_difference_paise: number;
  reconciles: boolean;
}

export interface InvestmentMemberLedgers {
  asset_id: number;
  asset_name: string;
  category: string;
  status: string;
  as_of: string;
  ownership_state: InvestmentOwnershipState;
  filtered_owner: string | null;
  member_count: number;
  xirr_member_count: number;
  household: InvestmentLedgerTotals;
  members: InvestmentMemberLedger[];
  reconciliation: InvestmentLedgerReconciliation;
}

export interface InvestmentTransactionInput {
  kind: InvestmentTransactionKind;
  amount_paise: number;
  on?: string;
  note?: string;
}

export interface ValuationInput {
  value_paise: number;
  on?: string;
  note?: string;
}

export interface DisposalInput {
  proceeds_paise: number;
  expenses_paise?: number;
  on?: string;
  note?: string;
}

export interface MetalPurchaseInput {
  grams: string | number;
  amount_paise: number;
  on?: string;
  note?: string;
}

export type LoanType = 'personal' | 'shop' | 'gold' | 'other';
export type LoanStatusFilter = 'active' | 'closed' | 'all';

export interface Loan {
  id: number;
  type: string;
  name: string;
  lender: string | null;
  owner: string | null;
  principal_paise: number;
  annual_rate_pct: number | string;
  tenure_months: number;
  emi_paise: number;
  first_due_on: string | null;
  start_on: string | null;
  maturity_on: string | null;
  opening_paid_instalments: number;
  outstanding_principal_paise: number;
  remaining_total_paise: number;
  status: string;
  closed_on: string | null;
  last_payment_on: string | null;
  has_legacy_prepayment: boolean;
  closure_type: string | null;
  collateral: Record<string, unknown>;
}

export interface LoanCreateInput {
  name: string;
  type: LoanType;
  lender?: string;
  owner?: string;
  principal_paise: number;
  annual_rate_pct: string;
  tenure_months: number;
  emi_paise?: number;
  first_due_on?: string;
  start_on?: string;
  maturity_on?: string;
  opening_paid_instalments?: number;
  collateral?: Record<string, unknown>;
}

export interface ScheduleItem {
  number: number;
  due_on: string | null;
  emi_paise: number;
  principal_paise: number;
  interest_paise: number;
  balance_paise: number;
}

export interface PaymentInput {
  amount_paise: number;
  on?: string;
  principal_paise?: number;
  interest_paise?: number;
  mode?: string;
  note?: string;
}

export type PrepaymentMode = 'reduce_tenure' | 'reduce_emi';

export interface PrepaymentInput {
  amount_paise: number;
  mode: PrepaymentMode;
}

export interface LoanPaymentUpdateInput {
  on?: string;
  amount_paise?: number;
  principal_paise?: number;
  interest_paise?: number;
  fees_paise?: number;
  mode?: string | null;
  note?: string | null;
}

export interface CloseLoanInput {
  on?: string;
  final_payment_paise?: number;
  closure_type?: string;
  note?: string;
}

export interface LoanUpdateInput {
  name?: string;
  lender?: string;
  owner?: string;
  type?: LoanType;
  principal_paise?: number;
  annual_rate_pct?: string;
  tenure_months?: number;
  emi_paise?: number | null;
  first_due_on?: string | null;
  start_on?: string | null;
  maturity_on?: string | null;
  opening_paid_instalments?: number | null;
  collateral?: Record<string, unknown>;
}

export interface LoanPayment {
  id: number;
  on: string;
  amount_paise: number;
  principal_paise: number;
  interest_paise: number;
  fees_paise: number;
  mode: string | null;
  note: string | null;
  is_prepayment: boolean;
  split_explicit: boolean;
}

export interface NetWorthAssetLine {
  category: string;
  value_paise: number;
  invested_paise: number;
  share_pct: string;
}

export interface NetWorth {
  household_id: number;
  assets_paise: number;
  liabilities_paise: number;
  net_worth_paise: number;
  invested_paise: number;
  monthly_emi_paise: number;
  monthly_income_paise: number;
  emi_ratio_pct: string | null;
  asset_lines: NetWorthAssetLine[];
  portfolio_xirr_pct: string | null;
  xirr_asset_count: number;
  asset_count: number;
}

export type PolicyCategory = 'life' | 'health' | 'vehicle' | 'other';
export type PremiumFrequency = 'monthly' | 'quarterly' | 'half_yearly' | 'annual';

export interface Policy {
  id: number;
  category: string;
  name: string;
  owner: string | null;
  insurer: string | null;
  policy_no: string | null;
  covered: string | null;
  sum_insured_paise: number | null;
  premium_paise: number;
  frequency: string;
  next_due_on: string | null;
  status: string;
}

export interface PolicyCreateInput {
  name: string;
  category: PolicyCategory;
  owner?: string | null;
  insurer?: string;
  policy_no?: string;
  covered?: string;
  premium_paise?: number;
  frequency?: PremiumFrequency;
  next_due_on?: string;
}

export interface PolicyUpdateInput {
  name?: string;
  category?: PolicyCategory;
  owner?: string | null;
  insurer?: string;
  policy_no?: string;
  covered?: string;
  premium_paise?: number;
  frequency?: PremiumFrequency;
  next_due_on?: string | null;
  status?: string;
}

export interface PremiumInput {
  amount_paise: number;
  on?: string;
  period_covered?: string;
  note?: string;
}

export interface Income {
  month: string;
  owner: string | null;
  take_home_paise: number;
}

export interface Snapshot {
  id: number;
  month: string;
  source: string;
  assets_paise: number;
  liabilities_paise: number;
  net_worth_paise: number;
  invested_paise: number;
  note: string | null;
  locked: boolean;
}

export interface Activity {
  id: number;
  occurred_at: string;
  actor: string | null;
  source: string;
  action: string;
  summary: string;
  entity_type: string | null;
  entity_id: number | null;
}

export type UpcomingKind =
  | 'emi'
  | 'insurance_premium'
  | 'loan_maturity'
  | 'gold_loan_maturity';

export interface UpcomingItem {
  kind: UpcomingKind;
  title: string;
  due_date: string;
  days_until: number;
  overdue: boolean;
  amount_paise: number | null;
  source_type: 'loan' | 'insurance_policy';
  source_id: number;
  loan_id: number | null;
  policy_id: number | null;
}

export type ReminderKind =
  | 'emi'
  | 'insurance_premium'
  | 'loan_maturity'
  | 'gold_loan_maturity'
  | 'valuation'
  | 'stale_valuation';

export interface ReminderNotification {
  id: number;
  occurred_at: string;
  kind: ReminderKind;
  title: string;
  summary: string;
  due_date: string | null;
  days_until: number | null;
  overdue: boolean;
  amount_paise: number | null;
  source_type: string;
  source_id: number | null;
  loan_id: number | null;
  policy_id: number | null;
  asset_id: number | null;
  period: string | null;
}

export interface MetalRates {
  fetched_at: string;
  gold24k_per_gram: number | null;
  gold22k_per_gram: number | null;
  gold18k_per_gram: number | null;
  silver999_per_gram: number | null;
  platinum999_per_gram: number | null;
  source: string | null;
  override: boolean;
}

export type MetalRateKey =
  | 'gold24k_per_gram'
  | 'gold22k_per_gram'
  | 'gold18k_per_gram'
  | 'silver999_per_gram'
  | 'platinum999_per_gram';

export type MetalOverrideInput = Partial<Record<MetalRateKey, string>>;

export type ImportMode = 'merge' | 'replace';

export interface ImportResult {
  mode: ImportMode;
  household_updated: boolean;
  imported: Record<string, number>;
  skipped: Record<string, number>;
  message: string;
}

export interface CsvImportIssue {
  row: number | null;
  column: string | null;
  message: string;
}

export interface CsvImportResult {
  module: string;
  dry_run: boolean;
  valid: boolean;
  total_rows: number;
  valid_rows: number;
  invalid_rows: number;
  counts: Record<string, number>;
  warnings: CsvImportIssue[];
  errors: CsvImportIssue[];
  message: string;
}

// --- Endpoints ---

export const api = {
  // Auth
  me: () => request<AuthOut>('/auth/me'),
  login: (body: { email: string; password: string }) =>
    request<AuthOut>('/auth/login', { method: 'POST', body, handle401: false }),
  register: (body: RegisterInput) =>
    request<AuthOut>('/auth/register', { method: 'POST', body, handle401: false }),
  logout: () => request<{ status: string }>('/auth/logout', { method: 'POST' }),
  changePassword: (body: { current_password: string; new_password: string }) =>
    request<{ status: string }>('/auth/password', { method: 'POST', body }),
  requestPasswordReset: (body: { email: string }) =>
    request<PasswordResetOut>('/auth/password-reset/request', {
      method: 'POST',
      body,
      handle401: false,
    }),
  confirmPasswordReset: (body: { token: string; new_password: string }) =>
    request<PasswordResetOut>('/auth/password-reset/confirm', {
      method: 'POST',
      body,
      handle401: false,
    }),
  listSessions: () => request<Session[]>('/auth/sessions'),
  revokeSession: (id: number) =>
    request<{ status: string }>(`/auth/sessions/${id}`, { method: 'DELETE' }),

  oauthConsent: (params: URLSearchParams) =>
    request<OAuthConsentDetails>(`/oauth/consent?${params.toString()}`),
  decideOAuthConsent: (body: OAuthConsentDecisionInput) =>
    request<{ redirect_to: string }>('/oauth/consent', { method: 'POST', body }),

  // Agent access: OAuth grants for MCP + REST agent tokens
  listOAuthTokens: () => request<OAuthToken[]>('/oauth/tokens'),
  revokeOAuthToken: (id: number) =>
    request<{ status: string }>(`/oauth/tokens/${id}`, { method: 'DELETE' }),
  revokeOAuthClientTokens: (clientId: string) =>
    request<{ status: string; revoked_grants: number; revoked_codes: number }>(
      `/oauth/clients/${encodeURIComponent(clientId)}/tokens`,
      { method: 'DELETE' },
    ),
  listAgentTokens: () => request<AgentToken[]>('/agent-tokens'),
  createAgentToken: (body: AgentTokenInput) =>
    request<AgentTokenCreated>('/agent-tokens', { method: 'POST', body }),
  revokeAgentToken: (id: number) =>
    request<{ status: string }>(`/agent-tokens/${id}`, { method: 'DELETE' }),

  // Net worth
  netWorth: (owner?: string, viewId?: number | null) => {
    const query = new URLSearchParams();
    if (owner) query.set('owner', owner);
    if (viewId) query.set('view_id', String(viewId));
    const suffix = query.toString();
    return request<NetWorth>(suffix ? `/networth?${suffix}` : '/networth');
  },

  // Owners (family members)
  listOwners: () => request<Owner[]>('/owners'),
  createOwner: (name: string) =>
    request<Owner>('/owners', { method: 'POST', body: { name } }),
  updateOwner: (id: number, body: { name?: string; active?: boolean }) =>
    request<Owner>(`/owners/${id}`, { method: 'PATCH', body }),

  // Custom views (saved groups of family members)
  listViews: () => request<CustomView[]>('/views'),
  createView: (body: CustomViewInput) =>
    request<CustomView>('/views', { method: 'POST', body }),
  updateView: (id: number, body: Partial<CustomViewInput>) =>
    request<CustomView>(`/views/${id}`, { method: 'PATCH', body }),
  deleteView: (id: number) =>
    request<{ status: string }>(`/views/${id}`, { method: 'DELETE' }),

  // Assets
  listAssets: (
    status: AssetStatusFilter,
    owner?: string | null,
    category?: AssetCategory | null,
    viewId?: number | null,
  ) => {
    const query = new URLSearchParams({ status });
    if (owner) query.set('owner', owner);
    if (category) query.set('category', category);
    if (viewId) query.set('view_id', String(viewId));
    return request<Asset[]>(`/assets?${query.toString()}`);
  },
  assetXirr: (params: {
    status: AssetStatusFilter;
    group?: string;
    search?: string;
    owner?: string | null;
    viewId?: number | null;
  }) => {
    const query = new URLSearchParams({ status: params.status, group: params.group ?? 'all' });
    if (params.owner) query.set('owner', params.owner);
    if (params.viewId) query.set('view_id', String(params.viewId));
    const search = params.search?.trim();
    if (search) query.set('search', search);
    return request<AssetXirr>(`/assets/xirr?${query.toString()}`);
  },
  getAsset: (id: number) => request<Asset>(`/assets/${id}`),
  createAsset: (body: AssetCreateInput) => request<Asset>('/assets', { method: 'POST', body }),
  updateAsset: (id: number, body: AssetUpdateInput) =>
    request<Asset>(`/assets/${id}`, { method: 'PATCH', body }),
  addValuation: (id: number, body: ValuationInput) =>
    request<{ id: number; value_paise: number }>(`/assets/${id}/valuations`, { method: 'POST', body }),
  disposeAsset: (id: number, body: DisposalInput) =>
    request<{ id: number; cost_basis_paise: number }>(`/assets/${id}/disposals`, { method: 'POST', body }),
  addMetalPurchase: (id: number, body: MetalPurchaseInput) =>
    request<Asset>(`/assets/${id}/metal-purchases`, { method: 'POST', body }),
  removeMetalPurchase: (id: number, purchaseId: number) =>
    request<Asset>(`/assets/${id}/metal-purchases/${purchaseId}`, { method: 'DELETE' }),
  uploadConfig: () => request<UploadConfig>('/uploads/config'),
  listAssetImages: (assetId: number) =>
    request<AssetImage[]>(`/assets/${assetId}/images`),
  uploadAssetImages: (
    assetId: number,
    files: File[],
    onProgress?: (percent: number) => void,
  ): Promise<AssetImage[]> => {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open('POST', `${API_BASE}/assets/${assetId}/images`);
      xhr.withCredentials = true;
      xhr.setRequestHeader('Accept', 'application/json');
      const csrf = readCookie('wt_csrf');
      if (csrf) xhr.setRequestHeader('X-CSRF-Token', csrf);
      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable && onProgress) {
          onProgress(Math.round((event.loaded / event.total) * 100));
        }
      };
      xhr.onerror = () => {
        notifyNetworkFailure();
        reject(new ApiError(0, 'Could not reach the server. Check your connection and try again.'));
      };
      xhr.onload = () => {
        notifyNetworkSuccess();
        let payload: unknown = null;
        try {
          payload = xhr.responseText ? JSON.parse(xhr.responseText) : null;
        } catch {
          payload = null;
        }
        if (xhr.status >= 200 && xhr.status < 300) {
          resolve((payload as AssetImage[]) ?? []);
          return;
        }
        if (xhr.status === 401) unauthorizedHandler?.();
        const detail = extractDetailPayload(payload, `Upload failed (${xhr.status}).`);
        reject(new ApiError(xhr.status, detail));
      };
      const form = new FormData();
      for (const file of files) form.append('files', file, file.name);
      xhr.send(form);
    });
  },
  deleteAssetImage: (assetId: number, imageId: number) =>
    request<{ status: string }>(`/assets/${assetId}/images/${imageId}`, { method: 'DELETE' }),
  documentConfig: () => request<DocumentConfig>('/documents/config'),
  listEntityDocuments: (kind: DocumentEntityKind, entityId: number) =>
    request<EntityDocument[]>(`${documentBasePath(kind, entityId)}/documents`),
  uploadEntityDocuments: (
    kind: DocumentEntityKind,
    entityId: number,
    files: File[],
    onProgress?: (percent: number) => void,
  ): Promise<EntityDocument[]> => {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open('POST', `${API_BASE}${documentBasePath(kind, entityId)}/documents`);
      xhr.withCredentials = true;
      xhr.setRequestHeader('Accept', 'application/json');
      const csrf = readCookie('wt_csrf');
      if (csrf) xhr.setRequestHeader('X-CSRF-Token', csrf);
      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable && onProgress) {
          onProgress(Math.round((event.loaded / event.total) * 100));
        }
      };
      xhr.onerror = () => {
        notifyNetworkFailure();
        reject(new ApiError(0, 'Could not reach the server. Check your connection and try again.'));
      };
      xhr.onload = () => {
        notifyNetworkSuccess();
        let payload: unknown = null;
        try {
          payload = xhr.responseText ? JSON.parse(xhr.responseText) : null;
        } catch {
          payload = null;
        }
        if (xhr.status >= 200 && xhr.status < 300) {
          resolve((payload as EntityDocument[]) ?? []);
          return;
        }
        if (xhr.status === 401) unauthorizedHandler?.();
        const detail = extractDetailPayload(payload, `Upload failed (${xhr.status}).`);
        reject(new ApiError(xhr.status, detail));
      };
      const form = new FormData();
      for (const file of files) form.append('files', file, file.name);
      xhr.send(form);
    });
  },
  downloadEntityDocument: (document: EntityDocument) =>
    downloadFile(
      document.url.startsWith(API_BASE) ? document.url.slice(API_BASE.length) : document.url,
      document.original_name,
    ),
  deleteEntityDocument: (
    kind: DocumentEntityKind,
    entityId: number,
    documentId: number,
  ) =>
    request<{ status: string }>(
      `${documentBasePath(kind, entityId)}/documents/${documentId}`,
      { method: 'DELETE' },
    ),
  getBusinessSummary: (id: number) => request<BusinessSummary>(`/assets/${id}/business`),
  addBusinessTransaction: (id: number, body: BusinessTransactionInput) =>
    request<BusinessTransaction>(`/assets/${id}/business-transactions`, { method: 'POST', body }),
  updateBusinessTransaction: (assetId: number, transactionId: number, body: BusinessTransactionInput) =>
    request<BusinessTransaction>(`/assets/${assetId}/business-transactions/${transactionId}`, {
      method: 'PATCH',
      body,
    }),
  removeBusinessTransaction: (assetId: number, transactionId: number) =>
    request<{ status: string }>(`/assets/${assetId}/business-transactions/${transactionId}`, {
      method: 'DELETE',
    }),
  getInvestmentSummary: (id: number) => request<InvestmentSummary>(`/assets/${id}/investment`),
  getInvestmentMemberLedgers: (id: number) =>
    request<InvestmentMemberLedgers>(`/assets/${id}/investment-ledger`),
  addInvestmentTransaction: (id: number, body: InvestmentTransactionInput) =>
    request<InvestmentTransaction>(`/assets/${id}/investment-transactions`, {
      method: 'POST',
      body,
    }),
  updateInvestmentTransaction: (
    assetId: number,
    transactionId: number,
    body: InvestmentTransactionInput,
  ) =>
    request<InvestmentTransaction>(`/assets/${assetId}/investment-transactions/${transactionId}`, {
      method: 'PATCH',
      body,
    }),
  removeInvestmentTransaction: (assetId: number, transactionId: number) =>
    request<{ status: string }>(`/assets/${assetId}/investment-transactions/${transactionId}`, {
      method: 'DELETE',
    }),

  // Loans
  listLoans: (
    status: LoanStatusFilter,
    owner?: string | null,
    type?: LoanType | null,
    viewId?: number | null,
  ) => {
    const query = new URLSearchParams({ status });
    if (owner) query.set('owner', owner);
    if (type) query.set('type', type);
    if (viewId) query.set('view_id', String(viewId));
    return request<Loan[]>(`/loans?${query.toString()}`);
  },
  getLoan: (id: number) => request<Loan>(`/loans/${id}`),
  createLoan: (body: LoanCreateInput) => request<Loan>('/loans', { method: 'POST', body }),
  updateLoan: (id: number, body: LoanUpdateInput) =>
    request<Loan>(`/loans/${id}`, { method: 'PATCH', body }),
  getLoanSchedule: (id: number) => request<ScheduleItem[]>(`/loans/${id}/schedule`),
  listLoanPayments: (id: number) => request<LoanPayment[]>(`/loans/${id}/payments`),
  recordLoanPayment: (id: number, body: PaymentInput) =>
    request<{ id: number; amount_paise: number }>(`/loans/${id}/payments`, { method: 'POST', body }),
  markEmiPaid: (id: number, on?: string) =>
    request<{
      id: number;
      on: string;
      amount_paise: number;
      principal_paise: number;
      interest_paise: number;
    }>(`/loans/${id}/emi-paid`, { method: 'POST', body: on ? { on } : {} }),
  recordPrepayment: (id: number, body: PrepaymentInput) =>
    request<{ id: number; amount_paise: number }>(`/loans/${id}/prepayments`, { method: 'POST', body }),
  updateLoanPayment: (loanId: number, paymentId: number, body: LoanPaymentUpdateInput) =>
    request<LoanPayment>(`/loans/${loanId}/payments/${paymentId}`, {
      method: 'PATCH',
      body,
    }),
  removeLoanPayment: (loanId: number, paymentId: number) =>
    request<Loan>(`/loans/${loanId}/payments/${paymentId}`, { method: 'DELETE' }),
  closeLoan: (id: number, body: CloseLoanInput) =>
    request<Loan>(`/loans/${id}/close`, { method: 'POST', body }),
  removeLoan: (id: number) => request<{ status: string }>(`/loans/${id}`, { method: 'DELETE' }),

  // Insurance
  listPolicies: (
    status: 'active' | 'all' = 'active',
    owner?: string | null,
    viewId?: number | null,
  ) => {
    const query = new URLSearchParams({ status });
    if (owner) query.set('owner', owner);
    if (viewId) query.set('view_id', String(viewId));
    return request<Policy[]>(`/insurance-policies?${query.toString()}`);
  },
  getPolicy: (id: number) => request<Policy>(`/insurance-policies/${id}`),
  createPolicy: (body: PolicyCreateInput) =>
    request<Policy>('/insurance-policies', { method: 'POST', body }),
  updatePolicy: (id: number, body: PolicyUpdateInput) =>
    request<Policy>(`/insurance-policies/${id}`, { method: 'PATCH', body }),
  removePolicy: (id: number) =>
    request<{ status: string }>(`/insurance-policies/${id}`, { method: 'DELETE' }),
  recordPremium: (id: number, body: PremiumInput) =>
    request<{ id: number; amount_paise: number }>(`/insurance-policies/${id}/premiums`, {
      method: 'POST',
      body,
    }),

  // Income (per family member; owner = null is unassigned)
  listIncome: () => request<Income[]>('/income'),
  putIncome: (month: string, takeHomePaise: number, owner: string | null = null) =>
    request<Income>(`/income/${month}`, {
      method: 'PUT',
      body: { take_home_paise: takeHomePaise, owner },
    }),

  // History & activity
  listHistory: () => request<Snapshot[]>('/history'),
  createSnapshot: (body: { month: string; note?: string }) =>
    request<Snapshot>('/history/snapshots', { method: 'POST', body }),
  listActivity: (limit = 50) => request<Activity[]>(`/activity?limit=${limit}`),
  listUpcoming: (days?: number) => {
    const query = days === undefined ? '' : `?days=${days}`;
    return request<UpcomingItem[]>(`/upcoming${query}`);
  },
  listNotifications: (limit = 50) =>
    request<ReminderNotification[]>(`/notifications?limit=${limit}`),

  // Metal rates
  latestMetalRates: () => request<MetalRates>('/metal-rates/latest'),
  setMetalOverride: (body: MetalOverrideInput) =>
    request<MetalRates>('/metal-rates/override', { method: 'PUT', body }),
  refreshMetalRates: () => request<MetalRates>('/metal-rates/refresh', { method: 'POST' }),

  // Backup / export / import
  exportJson: () => downloadFile('/export'),
  exportCsv: (module: string) => downloadFile(`/export/${encodeURIComponent(module)}.csv`),
  importData: (payload: unknown, mode: ImportMode = 'merge', confirm?: string) => {
    const query = new URLSearchParams({ mode });
    if (confirm) query.set('confirm', confirm);
    return request<ImportResult>(`/import?${query.toString()}`, {
      method: 'POST',
      body: payload,
    });
  },
  importCsvTemplate: (module: string) =>
    downloadFile(`/import/${encodeURIComponent(module)}/template.csv`),
  importCsv: (module: string, csv: Blob, dryRun: boolean) =>
    request<CsvImportResult>(
      `/import/${encodeURIComponent(module)}.csv?dry_run=${dryRun ? 'true' : 'false'}`,
      { method: 'POST', rawBody: csv, contentType: 'text/csv; charset=utf-8' },
    ),
};

export interface OAuthConsentScopeDetail {
  scope: string;
  label: string;
  description: string;
}

export interface OAuthConsentDetails {
  client_id: string;
  client_name: string;
  redirect_uri: string;
  resource: string;
  scopes: string[];
  scope_details: OAuthConsentScopeDetail[];
  state: string | null;
  response_type: string;
  code_challenge: string;
  code_challenge_method: string;
  user: { email: string; name: string };
}

export interface OAuthConsentDecisionInput {
  response_type: string;
  client_id: string;
  redirect_uri: string;
  scope?: string | null;
  state?: string | null;
  code_challenge: string;
  code_challenge_method: string;
  resource?: string | null;
  decision: 'approve' | 'deny';
}
