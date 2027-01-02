// Typed fetch wrapper for the Wealth Tracker REST API (base /api/v1).
// Auth travels in cookies (wt_session HttpOnly, wt_csrf readable). Unsafe methods echo
// the wt_csrf cookie in the X-CSRF-Token header. Every request includes credentials.

import type * as OpenApi from './generated/api';
import { extractApiErrorText } from './apiError.ts';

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
  return extractApiErrorText(body, fallback);
}

async function extractError(response: Response, fallback: string): Promise<string> {
  try {
    return extractApiErrorText(await response.json(), fallback);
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

// --- Types (generated from the FastAPI OpenAPI snapshot) ---
//
// API contracts come from src/generated/api.ts (regenerate with `npm run generate:api`).
// Response DTOs are mapped with RequiredFields because FastAPI marks fields that have
// defaults as optional in OpenAPI even though responses always include them. Types for
// endpoints whose handlers return plain dicts/lists (not Pydantic response models) and
// UI-only filter/validation unions remain explicit below.

type RequiredFields<T> = { [K in keyof T]-?: Exclude<T[K], undefined> };
type ReplaceField<T, K extends keyof T, V extends Exclude<T[K], undefined>> = Omit<T, K> & {
  [P in K]: V;
};
type OptionalField<T, K extends keyof T, V extends Exclude<T[K], undefined>> = Omit<T, K> & {
  [P in K]?: V;
};

export type ApiErrorEnvelope = OpenApi.ErrorEnvelopeOut;
export type ApiValidationIssue = OpenApi.ValidationIssueOut;
export type RemoteBackupStatus = OpenApi.RemoteBackupStatusOut;
export type RemoteBackupRun = OpenApi.RemoteBackupRunOut;
export type BackupConfig = OpenApi.BackupConfigOut;
export type BackupConfigInput = OpenApi.BackupConfigIn;
export type BackupTestInput = OpenApi.BackupTestIn;
export type BackupTestResult = OpenApi.BackupTestOut;
export type PendingTransaction = OpenApi.PendingTransactionOut;
export type PendingTransactionStatus = OpenApi.PendingTransactionOut['status'];
export type PendingTransactionDirection = OpenApi.PendingTransactionOut['direction'];
export type PendingConfirmInput = OpenApi.PendingConfirmIn;
export type PendingConfirmResult = OpenApi.PendingConfirmOut;
export type PendingIgnoreAllResult = OpenApi.PendingIgnoreAllOut;
export type IngestStatus = OpenApi.IngestStatusOut;
export type IngestPollResult = OpenApi.IngestPollOut;
export type ImapConfig = OpenApi.ImapConfigOut;
export type ImapConfigInput = OpenApi.ImapConfigUpsert;
export type ImapTestInput = OpenApi.ImapTestIn;
export type ImapTestResult = OpenApi.ImapTestOut;
export type SlmConfig = OpenApi.SlmConfigOut;
export type SlmConfigInput = OpenApi.SlmConfigUpsert;
export type SlmTestInput = OpenApi.SlmTestIn;
export type SlmTestResult = OpenApi.SlmTestOut;
export type IngestMessageInput = {
  source?: 'email' | 'sms';
  sender?: string | null;
  subject?: string | null;
  body: string;
  is_html?: boolean;
  received_on?: string | null;
};
export type IngestMessageResult = OpenApi.IngestMessageOut;

export type User = RequiredFields<OpenApi.UserOut>;
export type AuthOut = RequiredFields<OpenApi.AuthOut>;
export type Session = RequiredFields<OpenApi.SessionOut>;
export type Owner = RequiredFields<OpenApi.OwnerOut>;
export type HouseholdRole = 'owner' | 'member';
export type HouseholdUser = ReplaceField<
  RequiredFields<OpenApi.HouseholdUserOut>,
  'role',
  HouseholdRole
>;
type HouseholdUserUpdateContract = RequiredFields<OpenApi.HouseholdUserUpdate>;
export type HouseholdUserUpdate = Partial<{
  role: Exclude<HouseholdUserUpdateContract['role'], null>;
  active: Exclude<HouseholdUserUpdateContract['active'], null>;
}>;
export type HouseholdInvite = ReplaceField<
  RequiredFields<OpenApi.InviteOut>,
  'role',
  HouseholdRole
>;
export type HouseholdInviteCreated = ReplaceField<
  RequiredFields<OpenApi.InviteCreatedOut>,
  'role',
  HouseholdRole
>;
export type HouseholdInviteInput = OpenApi.InviteCreate;
export type InviteAcceptInput = OpenApi.InviteAcceptRequest;
export type SessionRevokeResult = RequiredFields<OpenApi.SessionRevokeOut>;

/** OAuth management endpoint returns dicts rather than a Pydantic model; keep explicit. */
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

export type AgentToken = RequiredFields<OpenApi.AgentTokenOut>;
export type AgentTokenCreated = RequiredFields<OpenApi.AgentTokenCreatedOut>;
export type AgentTokenInput = OpenApi.AgentTokenCreate;
export type CustomView = RequiredFields<OpenApi.CustomViewOut>;
export type CustomViewInput = OpenApi.CustomViewCreate;
export type RegisterInput = OpenApi.RegisterRequest;
export type PasswordResetOut = RequiredFields<OpenApi.PasswordResetOut>;
export type AssetCategory = OpenApi.AssetCategory;
export type Goal = OpenApi.GoalOut;
export type GoalDetail = OpenApi.GoalDetailOut;
export type GoalStatus = 'active' | 'achieved' | 'paused' | 'archived';
export type GoalCreateInput = OpenApi.GoalCreate;
export type GoalLinkIn = OpenApi.GoalLinkIn;
export type GoalUpdateInput = OpenApi.GoalUpdate;
export type AssetStatusFilter = OpenApi.AssetStatusFilter;
export type DepositSummary = RequiredFields<OpenApi.DepositSummaryOut>;

type AssetResponse = RequiredFields<OpenApi.AssetOut>;
export type Asset = ReplaceField<
  ReplaceField<
    ReplaceField<AssetResponse, 'details', Record<string, unknown>>,
    'owner_allocations',
    Record<string, number | string>
  >,
  'deposit_summary',
  DepositSummary | null
>;

export type AssetXirr = RequiredFields<OpenApi.AssetXirrOut>;
export type AssetImage = RequiredFields<OpenApi.AssetImageOut>;
export type UploadConfig = RequiredFields<OpenApi.UploadConfigOut>;
/** UI path selector for entity document endpoints (not an API schema). */
export type DocumentEntityKind = 'asset' | 'loan' | 'insurance_policy';
export type EntityDocument = RequiredFields<OpenApi.DocumentOut>;
export type DocumentConfig = RequiredFields<OpenApi.DocumentConfigOut>;
export type AssetUpdateInput = OptionalField<
  OpenApi.AssetUpdate,
  'details',
  Record<string, unknown>
>;
export type AssetCreateInput = OptionalField<
  OpenApi.AssetCreate,
  'details',
  Record<string, unknown>
>;
export type BusinessTransactionKind = OpenApi.BusinessTransactionCreate['kind'];
export type BusinessTransaction = ReplaceField<
  RequiredFields<OpenApi.BusinessTransactionOut>,
  'kind',
  BusinessTransactionKind
>;
export type BusinessOwnerSummary = RequiredFields<OpenApi.BusinessOwnerSummaryOut>;
export type BusinessMonthSummary = RequiredFields<OpenApi.BusinessMonthSummaryOut>;
type BusinessSummaryContract = RequiredFields<OpenApi.BusinessSummaryOut>;
export type BusinessSummary = ReplaceField<
  ReplaceField<
    ReplaceField<BusinessSummaryContract, 'transactions', BusinessTransaction[]>,
    'by_owner',
    BusinessOwnerSummary[]
  >,
  'monthly',
  BusinessMonthSummary[]
>;
export type BusinessTransactionInput = OpenApi.BusinessTransactionCreate;
export type InvestmentTransactionKind = OpenApi.InvestmentTransactionCreate['kind'];
export type InvestmentTransaction = ReplaceField<
  RequiredFields<OpenApi.InvestmentTransactionOut>,
  'kind',
  InvestmentTransactionKind
>;
export type MonthlyInvestmentPlanStatus = OpenApi.MonthlyInvestmentPlanOut['status'];
export type MonthlyInvestmentPlan = RequiredFields<OpenApi.MonthlyInvestmentPlanOut>;
type InvestmentSummaryContract = RequiredFields<OpenApi.InvestmentSummaryOut>;
export type InvestmentSummary = ReplaceField<
  ReplaceField<InvestmentSummaryContract, 'monthly_plan', MonthlyInvestmentPlan>,
  'transactions',
  InvestmentTransaction[]
>;
export type InvestmentOwnershipState =
  OpenApi.InvestmentMemberLedgersOut['ownership_state'];
export type InvestmentLedgerTotals = RequiredFields<OpenApi.InvestmentLedgerTotalsOut>;
export type InvestmentMemberLedger = ReplaceField<
  RequiredFields<OpenApi.InvestmentMemberLedgerOut>,
  'transactions',
  InvestmentTransaction[]
>;
export type InvestmentLedgerReconciliation =
  RequiredFields<OpenApi.InvestmentLedgerReconciliationOut>;
type InvestmentMemberLedgersContract = RequiredFields<OpenApi.InvestmentMemberLedgersOut>;
export type InvestmentMemberLedgers = ReplaceField<
  ReplaceField<
    ReplaceField<InvestmentMemberLedgersContract, 'household', InvestmentLedgerTotals>,
    'members',
    InvestmentMemberLedger[]
  >,
  'reconciliation',
  InvestmentLedgerReconciliation
>;
export type InvestmentTransactionInput = OpenApi.InvestmentTransactionCreate;
export type UnitsNavInput = OpenApi.UnitsNavUpdate;
export type UnitsNavSnapshot = RequiredFields<OpenApi.UnitsNavSnapshotOut>;
export type ValuationInput = OpenApi.ValuationCreate;
export type DisposalInput = OpenApi.DisposalCreate;
export type MetalPurchaseInput = OpenApi.MetalPurchaseCreate;
export type LoanType = OpenApi.LoanType;
/** Loan list filter accepts `all` in addition to stored statuses (OpenAPI query enum). */
export type LoanStatusFilter = 'active' | 'closed' | 'all';
export type Loan = ReplaceField<
  RequiredFields<OpenApi.LoanOut>,
  'collateral',
  Record<string, unknown>
>;
export type LoanCreateInput = OptionalField<
  OpenApi.LoanCreate,
  'collateral',
  Record<string, unknown>
>;
export type ScheduleItem = RequiredFields<OpenApi.ScheduleItemOut>;
export type PaymentInput = OpenApi.PaymentCreate;
/** UI-enforced prepayment modes; backend schema currently accepts a bounded string. */
export type PrepaymentMode = 'reduce_tenure' | 'reduce_emi';
export type PrepaymentInput = ReplaceField<
  OpenApi.PrepaymentCreate,
  'mode',
  PrepaymentMode
>;
export type LoanPaymentUpdateInput = OpenApi.PaymentUpdate;
export type CloseLoanInput = OpenApi.CloseLoanRequest;
export type LoanUpdateInput = OptionalField<
  OpenApi.LoanUpdate,
  'collateral',
  Record<string, unknown>
>;
export type LoanPayment = RequiredFields<OpenApi.PaymentOut>;
export type NetWorthAssetLine = RequiredFields<OpenApi.NetWorthAssetLine>;
export type NetWorth = RequiredFields<OpenApi.NetWorthOut>;
export type Household = RequiredFields<OpenApi.HouseholdOut>;
/** UI-enforced policy categories/frequencies; backend schemas currently use strings. */
export type PolicyCategory = 'life' | 'health' | 'vehicle' | 'other';
export type PremiumFrequency =
  | 'monthly'
  | 'quarterly'
  | 'half_yearly'
  | 'annual'
  | 'biennial'
  | 'triennial';
export type Policy = RequiredFields<OpenApi.PolicyOut>;
type PolicyCreateContract = ReplaceField<OpenApi.PolicyCreate, 'category', PolicyCategory>;
export type PolicyCreateInput = OptionalField<
  PolicyCreateContract,
  'frequency',
  PremiumFrequency
>;
export type PolicyUpdateInput = OptionalField<
  OptionalField<OpenApi.PolicyUpdate, 'category', PolicyCategory>,
  'frequency',
  PremiumFrequency
>;
export type PremiumInput = OpenApi.PremiumCreate;
export type PremiumPayment = RequiredFields<OpenApi.PremiumPaymentOut>;
export type Income = RequiredFields<OpenApi.IncomeOut>;
export type IncomeCategory = OpenApi.IncomeEntryOut['category'];
export type IncomeEntry = RequiredFields<OpenApi.IncomeEntryOut>;
export type IncomeEntryInput = OpenApi.IncomeEntryCreate;
export type IncomeEntryUpdateInput = OpenApi.IncomeEntryUpdate;
export type Snapshot = RequiredFields<OpenApi.SnapshotOut>;
export type Activity = RequiredFields<OpenApi.ActivityOut>;
export type UpcomingKind = OpenApi.UpcomingKind;
export type UpcomingItem = RequiredFields<OpenApi.UpcomingItemOut>;
export type ReminderKind = OpenApi.ReminderKind;
export type ReminderNotification = RequiredFields<OpenApi.NotificationOut>;
export type NotificationDismissResult = RequiredFields<OpenApi.NotificationDismissOut>;
export type NotificationDismissAllResult = RequiredFields<OpenApi.NotificationDismissAllOut>;
export type MetalRates = RequiredFields<OpenApi.MetalRateOut>;
export type MetalRateKey = keyof OpenApi.MetalRateOverride;
export type MetalOverrideInput = OpenApi.MetalRateOverride;
export type ImportMode = OpenApi.ImportResult['mode'];
export type ImportResult = RequiredFields<OpenApi.ImportResult>;
export type FullBackupConfig = RequiredFields<OpenApi.FullBackupConfigOut>;
export type FullBackupStatus = RequiredFields<OpenApi.FullBackupStatusOut>;
export type CsvImportIssue = RequiredFields<OpenApi.CsvImportIssue>;
type CsvImportResultContract = RequiredFields<OpenApi.CsvImportResult>;
export type CsvImportResult = ReplaceField<
  ReplaceField<CsvImportResultContract, 'errors', CsvImportIssue[]>,
  'warnings',
  CsvImportIssue[]
>;

// Credit cards
export type CreditCardStatus = 'active' | 'closed';
export type CreditCard = ReplaceField<
  RequiredFields<OpenApi.CreditCardOut>,
  'status',
  CreditCardStatus
>;
export type CreditCardCreateInput = OpenApi.CreditCardCreate;
export type CreditCardUpdateInput = OpenApi.CreditCardUpdate;
export type CreditCardStatementPassword = RequiredFields<OpenApi.CreditCardStatementPasswordOut>;
export type CreditCardBillStatus = 'unpaid' | 'partial' | 'paid';
export type CreditCardBillSplit = RequiredFields<OpenApi.CreditCardBillSplitOut>;
export type CreditCardBillSplitInput = OpenApi.CreditCardBillSplitIn;
export type CreditCardBill = ReplaceField<
  ReplaceField<RequiredFields<OpenApi.CreditCardBillOut>, 'status', CreditCardBillStatus>,
  'splits',
  CreditCardBillSplit[]
>;
export type CreditCardBillUpsertInput = OpenApi.CreditCardBillUpsert;
export type CreditCardBillMarkPaidInput = OpenApi.CreditCardBillMarkPaid;

// Expenses & Money Flow
export type ExpenseBucket = OpenApi.ExpenseCategoryCreate['bucket'];
export type ExpensePaymentMethod = NonNullable<OpenApi.ExpenseCreate['payment_method']>;
export type ExpenseSource = NonNullable<OpenApi.ExpenseCreate['source']>;
export type ExpenseCategory = ReplaceField<
  RequiredFields<OpenApi.ExpenseCategoryOut>,
  'bucket',
  ExpenseBucket
>;
export type ExpenseCategoryCreateInput = OpenApi.ExpenseCategoryCreate;
export type ExpenseCategoryUpdateInput = OpenApi.ExpenseCategoryUpdate;
export type Expense = ReplaceField<
  ReplaceField<RequiredFields<OpenApi.ExpenseOut>, 'payment_method', ExpensePaymentMethod>,
  'source',
  ExpenseSource
>;
export type ExpenseCreateInput = OpenApi.ExpenseCreate;
export type ExpenseUpdateInput = OpenApi.ExpenseUpdate;
export type ExpensePage = ReplaceField<
  RequiredFields<OpenApi.ExpensePageOut>,
  'items',
  Expense[]
>;
export type ExpenseCategorySummary = RequiredFields<OpenApi.ExpenseCategorySummaryOut>;
export type ExpenseCalendarDay = RequiredFields<OpenApi.ExpenseCalendarDayOut>;
export type ExpenseCalendarTotals = ReplaceField<
  RequiredFields<OpenApi.ExpenseCalendarTotalsOut>,
  'days',
  ExpenseCalendarDay[]
>;
export type ExpenseCalendarEntry = RequiredFields<OpenApi.ExpenseCalendarEntryOut>;
export type ExpenseCalendarEntryPage = ReplaceField<
  RequiredFields<OpenApi.ExpenseCalendarPageOut>,
  'items',
  ExpenseCalendarEntry[]
>;
export type MoneyFlowSummary = ReplaceField<
  ReplaceField<
    RequiredFields<OpenApi.MoneyFlowSummaryOut>,
    'by_category',
    ExpenseCategorySummary[]
  >,
  'top_categories',
  ExpenseCategorySummary[]
>;

// Recurring expenses & bills
export type RecurringCadence = OpenApi.RecurringExpenseCreate['cadence'] extends infer T
  ? NonNullable<T>
  : never;
export type RecurringExpense = ReplaceField<
  ReplaceField<
    RequiredFields<OpenApi.RecurringExpenseOut>,
    'payment_method',
    ExpensePaymentMethod
  >,
  'cadence',
  RecurringCadence
>;
export type RecurringExpenseCreateInput = OpenApi.RecurringExpenseCreate;
export type RecurringExpenseUpdateInput = OpenApi.RecurringExpenseUpdate;
export type RecurringExpenseLogInput = OpenApi.RecurringExpenseLogIn;
export type RecurringExpenseLogResult = {
  recurring_expense: RecurringExpense;
  expense: Expense;
};

/** OAuth consent details endpoint returns a dict rather than a Pydantic model; keep explicit. */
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

export type OAuthConsentDecisionInput = OpenApi.OAuthConsentDecision;

function documentBasePath(kind: DocumentEntityKind, entityId: number): string {
  if (kind === 'asset') return `/assets/${entityId}`;
  if (kind === 'loan') return `/loans/${entityId}`;
  return `/insurance-policies/${entityId}`;
}

// --- Endpoints ---

export const api = {
  version: (options?: { refresh?: boolean }) =>
    request<OpenApi.VersionOut>(options?.refresh ? '/version?refresh=1' : '/version'),

  // Auth
  me: () => request<AuthOut>('/auth/me'),
  login: (body: OpenApi.LoginRequest) =>
    request<AuthOut>('/auth/login', { method: 'POST', body, handle401: false }),
  register: (body: RegisterInput) =>
    request<AuthOut>('/auth/register', { method: 'POST', body, handle401: false }),
  logout: () => request<{ status: string }>('/auth/logout', { method: 'POST' }),
  changePassword: (body: OpenApi.PasswordChange) =>
    request<{ status: string }>('/auth/password', { method: 'POST', body }),
  getTwoFactorStatus: () => request<OpenApi.TotpStatusOut>('/auth/2fa'),
  setupTwoFactor: () => request<OpenApi.TotpSetupOut>('/auth/2fa/setup', { method: 'POST' }),
  confirmTwoFactor: (code: string) =>
    request<OpenApi.TotpRecoveryCodesOut>('/auth/2fa/confirm', { method: 'POST', body: { code } }),
  regenerateRecoveryCodes: (code: string) =>
    request<OpenApi.TotpRecoveryCodesOut>('/auth/2fa/recovery-codes', {
      method: 'POST',
      body: { code },
    }),
  disableTwoFactor: (code: string) =>
    request<{ disabled: boolean }>('/auth/2fa/disable', { method: 'POST', body: { code } }),
  requestPasswordReset: (body: OpenApi.PasswordResetRequest) =>
    request<PasswordResetOut>('/auth/password-reset/request', {
      method: 'POST',
      body,
      handle401: false,
    }),
  confirmPasswordReset: (body: OpenApi.PasswordResetConfirm) =>
    request<PasswordResetOut>('/auth/password-reset/confirm', {
      method: 'POST',
      body,
      handle401: false,
    }),
  acceptInvite: (body: InviteAcceptInput) =>
    request<AuthOut>('/auth/accept-invite', {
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
    request<Owner>('/owners', { method: 'POST', body: { name } satisfies OpenApi.OwnerCreate }),
  updateOwner: (id: number, body: OpenApi.OwnerUpdate) =>
    request<Owner>(`/owners/${id}`, { method: 'PATCH', body }),

  // Household settings (owner administration for updates)
  getHousehold: () => request<Household>('/household'),
  updateHousehold: (body: OpenApi.HouseholdUpdate) =>
    request<Household>('/household', { method: 'PATCH', body }),

  // Household users & invites (owner administration)
  listHouseholdUsers: () => request<HouseholdUser[]>('/household/users'),
  updateHouseholdUser: (id: number, body: HouseholdUserUpdate) =>
    request<HouseholdUser>(`/household/users/${id}`, { method: 'PATCH', body }),
  revokeHouseholdUserSessions: (id: number) =>
    request<SessionRevokeResult>(`/household/users/${id}/revoke-sessions`, {
      method: 'POST',
    }),
  listHouseholdInvites: () => request<HouseholdInvite[]>('/household/invites'),
  createHouseholdInvite: (body: HouseholdInviteInput) =>
    request<HouseholdInviteCreated>('/household/invites', { method: 'POST', body }),
  revokeHouseholdInvite: (id: number) =>
    request<{ status: string }>(`/household/invites/${id}`, { method: 'DELETE' }),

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
    request<{
      id: number;
      cost_basis_paise: number;
      quantity_sold?: string | null;
      remaining_quantity?: string | null;
      realised_gain_paise?: number;
      status?: string;
    }>(`/assets/${id}/disposals`, { method: 'POST', body }),
  listCashTransactions: (
    assetId: number,
    params: { kind?: string; date_from?: string; date_to?: string } = {},
  ) => {
    const query = new URLSearchParams();
    if (params.kind) query.set('kind', params.kind);
    if (params.date_from) query.set('date_from', params.date_from);
    if (params.date_to) query.set('date_to', params.date_to);
    const qs = query.toString();
    return request<OpenApi.CashLedgerSummaryOut>(
      `/assets/${assetId}/cash-transactions${qs ? `?${qs}` : ''}`,
    );
  },
  addCashTransaction: (assetId: number, body: OpenApi.CashTransactionCreate) =>
    request<OpenApi.CashTransactionOut>(`/assets/${assetId}/cash-transactions`, {
      method: 'POST',
      body,
    }),
  deleteCashTransaction: (assetId: number, entryId: number) =>
    request<{ deleted: boolean; balance_paise: number }>(
      `/assets/${assetId}/cash-transactions/${entryId}`,
      { method: 'DELETE' },
    ),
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
  getUnitsNavHistory: (id: number) =>
    request<UnitsNavSnapshot[]>(`/assets/${id}/units-nav`),
  updateUnitsNav: (id: number, body: UnitsNavInput) =>
    request<Asset>(`/assets/${id}/units-nav`, { method: 'POST', body }),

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
  listPremiums: (id: number) =>
    request<PremiumPayment[]>(`/insurance-policies/${id}/premiums`),
  recordPremium: (id: number, body: PremiumInput) =>
    request<{ id: number; amount_paise: number }>(`/insurance-policies/${id}/premiums`, {
      method: 'POST',
      body,
    }),

  // Credit cards
  listCreditCards: (status?: CreditCardStatus) => {
    const query = status ? `?status=${encodeURIComponent(status)}` : '';
    return request<CreditCard[]>(`/credit-cards${query}`);
  },

  // Financial goals
  listGoals: (status: GoalStatus = 'active', owner?: string | null, viewId?: number | null) => {
    const query = new URLSearchParams({ status });
    if (owner) query.set('owner', owner);
    if (viewId) query.set('view_id', String(viewId));
    return request<OpenApi.GoalListOut>(`/goals?${query.toString()}`);
  },
  goalsSummary: (owner?: string | null, viewId?: number | null) => {
    const query = new URLSearchParams();
    if (owner) query.set('owner', owner);
    if (viewId) query.set('view_id', String(viewId));
    const qs = query.toString();
    return request<OpenApi.GoalSummaryOut>(`/goals/summary${qs ? `?${qs}` : ''}`);
  },
  createGoal: (body: GoalCreateInput) =>
    request<GoalDetail>('/goals', { method: 'POST', body }),
  updateGoal: (id: number, body: GoalUpdateInput) =>
    request<GoalDetail>(`/goals/${id}`, { method: 'PATCH', body }),
  deleteGoal: (id: number) => request<{ status: string }>(`/goals/${id}`, { method: 'DELETE' }),
  createCreditCard: (body: CreditCardCreateInput) =>
    request<CreditCard>('/credit-cards', { method: 'POST', body }),
  updateCreditCard: (cardId: number, body: CreditCardUpdateInput) =>
    request<CreditCard>(`/credit-cards/${cardId}`, { method: 'PATCH', body }),
  deleteCreditCard: (cardId: number) =>
    request<{ status: string }>(`/credit-cards/${cardId}`, { method: 'DELETE' }),
  revealStatementPassword: (cardId: number) =>
    request<CreditCardStatementPassword>(`/credit-cards/${cardId}/statement-password`),
  listCreditCardBills: (params: { billing_month?: string; status?: CreditCardBillStatus } = {}) => {
    const query = new URLSearchParams();
    if (params.billing_month) query.set('billing_month', params.billing_month);
    if (params.status) query.set('status', params.status);
    const qs = query.toString();
    return request<CreditCardBill[]>(`/credit-card-bills${qs ? `?${qs}` : ''}`);
  },
  upsertCreditCardBill: (
    cardId: number,
    billingMonth: string,
    body: CreditCardBillUpsertInput,
  ) =>
    request<CreditCardBill>(
      `/credit-cards/${cardId}/bills/${encodeURIComponent(billingMonth)}`,
      { method: 'PUT', body },
    ),
  markCreditCardBillPaid: (billId: number, body: CreditCardBillMarkPaidInput) =>
    request<CreditCardBill>(`/credit-card-bills/${billId}/pay`, { method: 'POST', body }),
  toggleCreditCardBillSplit: (billId: number, splitId: number, reimbursed: boolean) =>
    request<CreditCardBillSplit>(`/credit-card-bills/${billId}/splits/${splitId}`, {
      method: 'PATCH',
      body: { reimbursed } satisfies OpenApi.CreditCardBillSplitUpdate,
    }),
  deleteCreditCardBill: (billId: number) =>
    request<{ status: string }>(`/credit-card-bills/${billId}`, { method: 'DELETE' }),

  // Expenses & Money Flow
  listExpenseCategories: () => request<ExpenseCategory[]>('/expense-categories'),
  createExpenseCategory: (body: ExpenseCategoryCreateInput) =>
    request<ExpenseCategory>('/expense-categories', { method: 'POST', body }),
  updateExpenseCategory: (id: number, body: ExpenseCategoryUpdateInput) =>
    request<ExpenseCategory>(`/expense-categories/${id}`, { method: 'PATCH', body }),
  deleteExpenseCategory: (id: number) =>
    request<{ status: string }>(`/expense-categories/${id}`, { method: 'DELETE' }),
  moneyFlowSummary: (params: {
    month?: string | null;
    owner?: string | null;
    viewId?: number | null;
  } = {}) => {
    const query = new URLSearchParams();
    if (params.month) query.set('month', params.month);
    if (params.owner) query.set('owner', params.owner);
    if (params.viewId) query.set('view_id', String(params.viewId));
    const qs = query.toString();
    return request<MoneyFlowSummary>(`/expenses/summary${qs ? `?${qs}` : ''}`);
  },
  listExpenses: (params: {
    month?: string | null;
    date_from?: string | null;
    date_to?: string | null;
    category_id?: number | null;
    bucket?: ExpenseBucket | null;
    owner?: string | null;
    view_id?: number | null;
    payment_method?: ExpensePaymentMethod | null;
    credit_card_id?: number | null;
    q?: string | null;
    limit?: number;
    cursor?: string | null;
  } = {}) => {
    const query = new URLSearchParams();
    if (params.month) query.set('month', params.month);
    if (params.date_from) query.set('date_from', params.date_from);
    if (params.date_to) query.set('date_to', params.date_to);
    if (params.category_id != null) query.set('category_id', String(params.category_id));
    if (params.bucket) query.set('bucket', params.bucket);
    if (params.owner) query.set('owner', params.owner);
    if (params.view_id != null) query.set('view_id', String(params.view_id));
    if (params.payment_method) query.set('payment_method', params.payment_method);
    if (params.credit_card_id != null) query.set('credit_card_id', String(params.credit_card_id));
    if (params.q && params.q.trim()) query.set('q', params.q.trim());
    if (params.limit != null) query.set('limit', String(params.limit));
    if (params.cursor) query.set('cursor', params.cursor);
    const qs = query.toString();
    return request<ExpensePage>(`/expenses${qs ? `?${qs}` : ''}`);
  },
  expenseCalendarTotals: (params: {
    date_from: string;
    date_to: string;
    category_id?: number | null;
    bucket?: ExpenseBucket | null;
    owner?: string | null;
    view_id?: number | null;
    payment_method?: ExpensePaymentMethod | null;
    credit_card_id?: number | null;
    q?: string | null;
  }) => {
    const query = new URLSearchParams({
      date_from: params.date_from,
      date_to: params.date_to,
    });
    if (params.category_id != null) query.set('category_id', String(params.category_id));
    if (params.bucket) query.set('bucket', params.bucket);
    if (params.owner) query.set('owner', params.owner);
    if (params.view_id != null) query.set('view_id', String(params.view_id));
    if (params.payment_method) query.set('payment_method', params.payment_method);
    if (params.credit_card_id != null) query.set('credit_card_id', String(params.credit_card_id));
    if (params.q && params.q.trim()) query.set('q', params.q.trim());
    return request<ExpenseCalendarTotals>(`/expenses/calendar/totals?${query.toString()}`);
  },
  expenseCalendarEntries: (params: {
    on: string;
    category_id?: number | null;
    bucket?: ExpenseBucket | null;
    owner?: string | null;
    view_id?: number | null;
    payment_method?: ExpensePaymentMethod | null;
    credit_card_id?: number | null;
    q?: string | null;
    limit?: number;
    cursor?: string | null;
  }) => {
    const query = new URLSearchParams({ on: params.on });
    if (params.category_id != null) query.set('category_id', String(params.category_id));
    if (params.bucket) query.set('bucket', params.bucket);
    if (params.owner) query.set('owner', params.owner);
    if (params.view_id != null) query.set('view_id', String(params.view_id));
    if (params.payment_method) query.set('payment_method', params.payment_method);
    if (params.credit_card_id != null) query.set('credit_card_id', String(params.credit_card_id));
    if (params.q && params.q.trim()) query.set('q', params.q.trim());
    if (params.limit != null) query.set('limit', String(params.limit));
    if (params.cursor) query.set('cursor', params.cursor);
    return request<ExpenseCalendarEntryPage>(`/expenses/calendar/entries?${query.toString()}`);
  },
  createExpense: (body: ExpenseCreateInput) =>
    request<Expense>('/expenses', { method: 'POST', body }),
  updateExpense: (id: number, body: ExpenseUpdateInput) =>
    request<Expense>(`/expenses/${id}`, { method: 'PATCH', body }),
  deleteExpense: (id: number) =>
    request<{ status: string }>(`/expenses/${id}`, { method: 'DELETE' }),

  // Recurring expenses & bills
  listRecurringExpenses: () => request<RecurringExpense[]>('/recurring-expenses'),
  createRecurringExpense: (body: RecurringExpenseCreateInput) =>
    request<RecurringExpense>('/recurring-expenses', { method: 'POST', body }),
  updateRecurringExpense: (id: number, body: RecurringExpenseUpdateInput) =>
    request<RecurringExpense>(`/recurring-expenses/${id}`, { method: 'PATCH', body }),
  deleteRecurringExpense: (id: number) =>
    request<{ status: string }>(`/recurring-expenses/${id}`, { method: 'DELETE' }),
  logRecurringExpense: (id: number, body: RecurringExpenseLogInput = {}) =>
    request<RecurringExpenseLogResult>(`/recurring-expenses/${id}/log`, {
      method: 'POST',
      body,
    }),

  // Income (per family member; owner = null is unassigned)
  listIncome: () => request<Income[]>('/income'),
  putIncome: (month: string, takeHomePaise: number, owner: string | null = null) =>
    request<Income>(`/income/${month}`, {
      method: 'PUT',
      body: { take_home_paise: takeHomePaise, owner } satisfies OpenApi.IncomeUpsert,
    }),
  listIncomeEntries: (params?: { month?: string; owner?: string }) => {
    const query = new URLSearchParams();
    if (params?.month) query.set('month', params.month);
    if (params?.owner !== undefined) query.set('owner', params.owner);
    const qs = query.toString();
    return request<IncomeEntry[]>(`/income/entries${qs ? `?${qs}` : ''}`);
  },
  createIncomeEntry: (body: OpenApi.IncomeEntryCreate) =>
    request<IncomeEntry>('/income/entries', { method: 'POST', body }),
  updateIncomeEntry: (id: number, body: OpenApi.IncomeEntryUpdate) =>
    request<IncomeEntry>(`/income/entries/${id}`, { method: 'PATCH', body }),
  deleteIncomeEntry: (id: number) =>
    request<void>(`/income/entries/${id}`, { method: 'DELETE' }),

  // History & activity
  listHistory: (
    owner?: string,
    viewId?: number | null,
    filters?: { loanType?: string; assetGroup?: string },
  ) => {
    const query = new URLSearchParams();
    if (owner) query.set('owner', owner);
    if (viewId) query.set('view_id', String(viewId));
    if (filters?.loanType) query.set('loan_type', filters.loanType);
    if (filters?.assetGroup) query.set('asset_group', filters.assetGroup);
    const suffix = query.toString();
    return request<Snapshot[]>(suffix ? `/history?${suffix}` : '/history');
  },
  createSnapshot: (body: OpenApi.SnapshotCreate) =>
    request<Snapshot>('/history/snapshots', { method: 'POST', body }),
  listActivity: (limit = 50) => request<Activity[]>(`/activity?limit=${limit}`),
  listActivityPage: (params: {
    limit?: number;
    entity_type?: string;
    entity_id?: number;
    actor?: string;
    source?: string;
    q?: string;
    date_from?: string;
    date_to?: string;
    cursor?: string;
  } = {}) => {
    const query = new URLSearchParams();
    if (params.limit !== undefined) query.set('limit', String(params.limit));
    if (params.entity_type) query.set('entity_type', params.entity_type);
    if (params.entity_id !== undefined) query.set('entity_id', String(params.entity_id));
    if (params.actor) query.set('actor', params.actor);
    if (params.source) query.set('source', params.source);
    if (params.q) query.set('q', params.q);
    if (params.date_from) query.set('date_from', params.date_from);
    if (params.date_to) query.set('date_to', params.date_to);
    if (params.cursor) query.set('cursor', params.cursor);
    const qs = query.toString();
    return request<{ items: Activity[]; next_cursor: string | null }>(
      `/activity/page${qs ? `?${qs}` : ''}`,
    );
  },
  listUpcoming: (days?: number) => {
    const query = days === undefined ? '' : `?days=${days}`;
    return request<UpcomingItem[]>(`/upcoming${query}`);
  },
  listNotifications: (limit = 50, includeDismissed = false) => {
    const query = new URLSearchParams({ limit: String(limit) });
    if (includeDismissed) query.set('include_dismissed', 'true');
    return request<ReminderNotification[]>(`/notifications?${query.toString()}`);
  },
  dismissNotification: (key: string) =>
    request<NotificationDismissResult>(
      `/notifications/${encodeURIComponent(key)}/dismiss`,
      { method: 'POST' },
    ),
  dismissAllNotifications: (itemKeys?: string[]) =>
    request<NotificationDismissAllResult>('/notifications/dismiss-all', {
      method: 'POST',
      body: itemKeys ? ({ item_keys: itemKeys } satisfies OpenApi.NotificationDismissAllRequest) : undefined,
    }),
  restoreNotification: (key: string) =>
    request<NotificationDismissResult>(
      `/notifications/${encodeURIComponent(key)}/dismiss`,
      { method: 'DELETE' },
    ),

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
  importCsv: (module: string, csv: Blob, dryRun: boolean, mapping?: Record<string, string>) => {
    const query = new URLSearchParams({ dry_run: String(dryRun) });
    if (mapping) query.set('mapping_json', JSON.stringify(mapping));
    return request<CsvImportResult>(
      `/import/${encodeURIComponent(module)}.csv?${query.toString()}`,
      { method: 'POST', rawBody: csv, contentType: 'text/csv; charset=utf-8' },
    );
  },
  fullBackupConfig: () => request<FullBackupConfig>('/backup/full/config'),
  fullBackupStatus: () => request<FullBackupStatus>('/backup/full/status'),
  fullBackupDownloadUrl: () => `${API_BASE}/backup/full`,
  remoteBackupStatus: () => request<RemoteBackupStatus>('/backups/status'),
  runRemoteBackup: () => request<RemoteBackupRun>('/backups/run', { method: 'POST' }),
  backupConfig: () => request<BackupConfig>('/backups/config'),
  saveBackupConfig: (payload: BackupConfigInput) =>
    request<BackupConfig>('/backups/config', { method: 'PUT', body: payload }),
  deleteBackupConfig: () => request<BackupConfig>('/backups/config', { method: 'DELETE' }),
  testBackupConfig: (payload: BackupTestInput = {}) =>
    request<BackupTestResult>('/backups/config/test', { method: 'POST', body: payload }),
  // Email / SMS ingest & pending transaction inbox
  ingestStatus: () => request<IngestStatus>('/ingest/status'),
  ingestConfig: () => request<ImapConfig>('/ingest/config'),
  saveIngestConfig: (payload: ImapConfigInput) =>
    request<ImapConfig>('/ingest/config', { method: 'PUT', body: payload }),
  deleteIngestConfig: () => request<ImapConfig>('/ingest/config', { method: 'DELETE' }),
  testIngestConfig: (payload: ImapTestInput = {}) =>
    request<ImapTestResult>('/ingest/config/test', { method: 'POST', body: payload }),
  slmConfig: () => request<SlmConfig>('/ingest/slm/config'),
  saveSlmConfig: (payload: SlmConfigInput) =>
    request<SlmConfig>('/ingest/slm/config', { method: 'PUT', body: payload }),
  deleteSlmConfig: () => request<SlmConfig>('/ingest/slm/config', { method: 'DELETE' }),
  testSlmConfig: (payload: SlmTestInput = {}) =>
    request<SlmTestResult>('/ingest/slm/test', { method: 'POST', body: payload }),
  triggerIngestPoll: () => request<IngestPollResult>('/ingest/poll', { method: 'POST' }),
  listPendingTransactions: (status: PendingTransactionStatus | 'all' = 'pending') =>
    request<PendingTransaction[]>(`/ingest/pending?status=${encodeURIComponent(status)}`),
  confirmPendingTransaction: (pendingId: number, payload: PendingConfirmInput = {}) =>
    request<PendingConfirmResult>(`/ingest/pending/${pendingId}/confirm`, {
      method: 'POST',
      body: payload,
    }),
  ignorePendingTransaction: (pendingId: number) =>
    request<PendingTransaction>(`/ingest/pending/${pendingId}/ignore`, {
      method: 'POST',
    }),
  ignoreAllPendingTransactions: () =>
    request<PendingIgnoreAllResult>('/ingest/pending/ignore-all', {
      method: 'POST',
    }),
  ingestMessage: (payload: IngestMessageInput) =>
    request<IngestMessageResult>('/ingest/message', {
      method: 'POST',
      body: payload,
    }),
  restoreFullBackup: (
    file: File,
    confirmation: string,
    password: string,
    onProgress?: (percent: number) => void,
  ): Promise<ImportResult> => {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open('POST', `${API_BASE}/restore/full`);
      xhr.withCredentials = true;
      xhr.setRequestHeader('Accept', 'application/json');
      const csrf = readCookie('wt_csrf');
      if (csrf) xhr.setRequestHeader('X-CSRF-Token', csrf);
      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable && onProgress) {
          onProgress(Math.round((event.loaded / event.total) * 100));
        }
      };
      xhr.upload.onload = () => onProgress?.(100);
      xhr.onerror = () => {
        notifyNetworkFailure();
        reject(
          new ApiError(0, 'Could not reach the server. Check your connection and try again.'),
        );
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
          if (payload && typeof payload === 'object' && 'message' in payload) {
            resolve(payload as ImportResult);
          } else {
            reject(
              new ApiError(xhr.status, 'Unexpected response while restoring the full backup.'),
            );
          }
          return;
        }
        if (xhr.status === 401) unauthorizedHandler?.();
        const detail = extractDetailPayload(payload, `Restore failed (${xhr.status}).`);
        const retryHeader = xhr.status === 429 ? xhr.getResponseHeader('Retry-After') : null;
        const retryAfterSeconds = retryHeader ? parseRetryAfter(retryHeader) : null;
        reject(new ApiError(xhr.status, detail, retryAfterSeconds));
      };
      const form = new FormData();
      form.append('file', file, file.name);
      form.append('confirmation', confirmation);
      form.append('password', password);
      xhr.send(form);
    });
  },
};
