/**
 * AUTO-GENERATED FILE - DO NOT EDIT.
 * Source: apps/web/openapi.json, exported from FastAPI app.openapi().
 * Generator: swagger-typescript-api (data contracts only).
 * Regenerate with: npm --prefix apps/web run generate:api
 */

/** ActivityOut */
export interface ActivityOut {
  /** Action */
  action: string;
  /** Actor */
  actor: string | null;
  /** Entity Id */
  entity_id: number | null;
  /** Entity Type */
  entity_type: string | null;
  /** Id */
  id: number;
  /**
   * Occurred At
   * @format date-time
   */
  occurred_at: string;
  /** Source */
  source: string;
  /** Summary */
  summary: string;
}

/** ActivityPageOut */
export interface ActivityPageOut {
  /** Items */
  items: ActivityOut[];
  /** Next Cursor */
  next_cursor?: string | null;
}

/** AgentTokenCreate */
export interface AgentTokenCreate {
  /** Name */
  name: string;
  /** Scope */
  scope?: string | null;
  /** Scopes */
  scopes?: string[] | string | null;
}

/** AgentTokenCreatedOut */
export interface AgentTokenCreatedOut {
  /** Active */
  active: boolean;
  /** Expires At */
  expires_at?: string | null;
  /** Id */
  id: number;
  /** Last Used At */
  last_used_at: string | null;
  /** Name */
  name: string;
  /** Revoked */
  revoked: boolean;
  /** Scopes */
  scopes: string[];
  /** Token */
  token: string;
  /**
   * Token Type
   * @default "Bearer"
   */
  token_type?: string;
}

/** AgentTokenOut */
export interface AgentTokenOut {
  /** Active */
  active: boolean;
  /** Expires At */
  expires_at?: string | null;
  /** Id */
  id: number;
  /** Last Used At */
  last_used_at: string | null;
  /** Name */
  name: string;
  /** Revoked */
  revoked: boolean;
  /** Scopes */
  scopes: string[];
}

/** AssetCategory */
export type AssetCategory =
  | "business"
  | "real_estate"
  | "nps"
  | "epf"
  | "fd"
  | "rd"
  | "gold"
  | "silver"
  | "jewellery"
  | "stocks"
  | "mutual_funds"
  | "bank"
  | "cash"
  | "other";

/** AssetCreate */
export interface AssetCreate {
  /** Acquired On */
  acquired_on?: string | null;
  category: AssetCategory;
  /**
   * Current Value Paise
   * @default 0
   */
  current_value_paise?: number;
  /** Details */
  details?: Record<string, any>;
  /**
   * Household Id
   * @default 1
   */
  household_id?: number;
  /**
   * Invested Paise
   * @default 0
   */
  invested_paise?: number;
  /**
   * Monthly Investment Paise
   * @default 0
   */
  monthly_investment_paise?: number;
  /** Name */
  name: string;
  /** Nav Paise */
  nav_paise?: string | null;
  /** Notes */
  notes?: string | null;
  /** Owner Allocations */
  owner_allocations?: Record<string, number>;
  /** Quantity Total */
  quantity_total?: string | null;
  /** Quantity Unit */
  quantity_unit?: string | null;
  /** Units */
  units?: string | null;
  /** Valuation On */
  valuation_on?: string | null;
}

/** AssetGroup */
export type AssetGroup =
  | "all"
  | "real_estate"
  | "business"
  | "equity"
  | "debt"
  | "coins"
  | "jewellery"
  | "other";

/** AssetImageOut */
export interface AssetImageOut {
  /** Asset Id */
  asset_id: number;
  /** Content Type */
  content_type: string;
  /**
   * Created At
   * @format date-time
   */
  created_at: string;
  /** Id */
  id: number;
  /** Original Name */
  original_name: string;
  /** Size Bytes */
  size_bytes: number;
  /** Sort Order */
  sort_order: number;
  /** Url */
  url: string;
}

/** AssetOut */
export interface AssetOut {
  /** Acquired On */
  acquired_on: string | null;
  /** Category */
  category: string;
  /**
   * Current Value Available
   * @default true
   */
  current_value_available?: boolean;
  /** Current Value Paise */
  current_value_paise: number;
  deposit_summary?: DepositSummaryOut | null;
  /** Details */
  details?: Record<string, any>;
  /** Id */
  id: number;
  /** Invested Paise */
  invested_paise: number;
  /**
   * Monthly Investment Paise
   * @default 0
   */
  monthly_investment_paise?: number;
  /** Name */
  name: string;
  /** Nav Paise */
  nav_paise?: string | null;
  /** Notes */
  notes: string | null;
  /** Owner Allocations */
  owner_allocations: Record<string, any>;
  /** Quantity Total */
  quantity_total?: string | null;
  /** Quantity Unit */
  quantity_unit?: string | null;
  /** Status */
  status: string;
  /** Units */
  units?: string | null;
  /** Valuation Age Days */
  valuation_age_days?: number | null;
  /** Valuation Message */
  valuation_message?: string | null;
  /** Valuation On */
  valuation_on: string | null;
  /**
   * Valuation Stale
   * @default false
   */
  valuation_stale?: boolean;
  /** Xirr Pct */
  xirr_pct?: string | null;
}

/**
 * AssetOwnersUpdate
 * Ownership split update for an existing asset; ``{}`` means Unassigned.
 */
export interface AssetOwnersUpdate {
  /** Owner Allocations */
  owner_allocations?: Record<string, number>;
}

/** AssetStatus */
export type AssetStatus = "active" | "sold" | "archived";

/** AssetStatusFilter */
export type AssetStatusFilter = "active" | "sold" | "archived" | "all";

/** AssetUpdate */
export interface AssetUpdate {
  /** Acquired On */
  acquired_on?: string | null;
  category?: AssetCategory | null;
  /** Current Value Paise */
  current_value_paise?: number | null;
  /** Details */
  details?: Record<string, any> | null;
  /** Invested Paise */
  invested_paise?: number | null;
  /** Monthly Investment Paise */
  monthly_investment_paise?: number | null;
  /** Name */
  name?: string | null;
  /** Nav Paise */
  nav_paise?: string | null;
  /** Notes */
  notes?: string | null;
  /** Owner Allocations */
  owner_allocations?: Record<string, number> | null;
  /** Quantity Total */
  quantity_total?: string | null;
  /** Quantity Unit */
  quantity_unit?: string | null;
  status?: AssetStatus | null;
  /** Units */
  units?: string | null;
  /** Valuation On */
  valuation_on?: string | null;
}

/**
 * AssetXirrOut
 * Filtered money-weighted XIRR plus coverage counts for the Assets summary card.
 */
export interface AssetXirrOut {
  /**
   * Asset Count
   * @default 0
   */
  asset_count?: number;
  /** Group */
  group: string;
  /** Status */
  status: string;
  /**
   * Xirr Applicable
   * @default true
   */
  xirr_applicable?: boolean;
  /**
   * Xirr Asset Count
   * @default 0
   */
  xirr_asset_count?: number;
  /** Xirr Pct */
  xirr_pct?: string | null;
}

/** AuthOut */
export interface AuthOut {
  /** Csrf Token */
  csrf_token: string;
  user: UserOut;
}

/** BackupConfigIn */
export interface BackupConfigIn {
  /**
   * Access Key Id
   * @minLength 1
   * @maxLength 255
   */
  access_key_id: string;
  /**
   * Bucket
   * @minLength 1
   * @maxLength 255
   */
  bucket: string;
  /**
   * Enabled
   * @default true
   */
  enabled?: boolean;
  /**
   * Endpoint Url
   * @minLength 1
   * @maxLength 500
   */
  endpoint_url: string;
  /**
   * Include Media
   * @default true
   */
  include_media?: boolean;
  /**
   * Prefix
   * @maxLength 255
   * @default "wealth-tracker/backups"
   */
  prefix?: string;
  /**
   * Region
   * @minLength 1
   * @maxLength 64
   * @default "us-east-1"
   */
  region?: string;
  /**
   * Retention Count
   * @min 1
   * @max 365
   * @default 14
   */
  retention_count?: number;
  /**
   * Schedule Time Ist
   * @default "02:00"
   * @pattern ^(?:[01]\d|2[0-3]):[0-5]\d$
   */
  schedule_time_ist?: string;
  /** Secret Access Key */
  secret_access_key?: string | null;
}

/** BackupConfigOut */
export interface BackupConfigOut {
  /** Access Key Id */
  access_key_id?: string | null;
  /** Bucket */
  bucket?: string | null;
  /**
   * Enabled
   * @default false
   */
  enabled?: boolean;
  /** Endpoint Url */
  endpoint_url?: string | null;
  /**
   * Has Secret Key
   * @default false
   */
  has_secret_key?: boolean;
  /**
   * Include Media
   * @default true
   */
  include_media?: boolean;
  /**
   * Prefix
   * @default "wealth-tracker/backups"
   */
  prefix?: string;
  /**
   * Provider Hint
   * @default "S3-compatible"
   */
  provider_hint?: string;
  /**
   * Region
   * @default "us-east-1"
   */
  region?: string;
  /**
   * Retention Count
   * @default 14
   */
  retention_count?: number;
  /**
   * Schedule Time Ist
   * @default "02:00"
   */
  schedule_time_ist?: string;
  /**
   * Source
   * @default "none"
   */
  source?: "ui" | "env" | "none";
  /** Updated At */
  updated_at?: string | null;
}

/** BackupTestIn */
export interface BackupTestIn {
  /** Access Key Id */
  access_key_id?: string | null;
  /** Bucket */
  bucket?: string | null;
  /** Endpoint Url */
  endpoint_url?: string | null;
  /** Prefix */
  prefix?: string | null;
  /** Region */
  region?: string | null;
  /** Secret Access Key */
  secret_access_key?: string | null;
}

/** BackupTestOut */
export interface BackupTestOut {
  /** Error */
  error?: string | null;
  /** Object Count */
  object_count?: number | null;
  /** Ok */
  ok: boolean;
  /** Provider Hint */
  provider_hint?: string | null;
}

/** BusinessMonthSummaryOut */
export interface BusinessMonthSummaryOut {
  /** Closing Capital Paise */
  closing_capital_paise: number;
  /** Invested Paise */
  invested_paise: number;
  /** Month */
  month: string;
  /** Opening Capital Paise */
  opening_capital_paise: number;
  /** Profit Paise */
  profit_paise: number;
  /** Profit Taken Paise */
  profit_taken_paise: number;
  /** Reinvested Paise */
  reinvested_paise: number;
  /** Return Pct */
  return_pct: string | null;
  /** Withdrawn Paise */
  withdrawn_paise: number;
}

/** BusinessOwnerSummaryOut */
export interface BusinessOwnerSummaryOut {
  /** Capital Balance Paise */
  capital_balance_paise: number;
  /** Invested Paise */
  invested_paise: number;
  /** Owner */
  owner: string | null;
  /** Profit Paise */
  profit_paise: number;
  /** Profit Taken Paise */
  profit_taken_paise: number;
  /** Reinvested Paise */
  reinvested_paise: number;
  /** Simple Return Pct */
  simple_return_pct: string | null;
  /** Withdrawn Paise */
  withdrawn_paise: number;
  /** Xirr Pct */
  xirr_pct: string | null;
}

/** BusinessSummaryOut */
export interface BusinessSummaryOut {
  /** By Owner */
  by_owner: BusinessOwnerSummaryOut[];
  /** Capital Balance Paise */
  capital_balance_paise: number;
  /** Monthly */
  monthly: BusinessMonthSummaryOut[];
  /** Simple Return Pct */
  simple_return_pct: string | null;
  /** Total Invested Paise */
  total_invested_paise: number;
  /** Total Profit Paise */
  total_profit_paise: number;
  /** Total Profit Taken Paise */
  total_profit_taken_paise: number;
  /** Total Reinvested Paise */
  total_reinvested_paise: number;
  /** Total Withdrawn Paise */
  total_withdrawn_paise: number;
  /** Transactions */
  transactions: BusinessTransactionOut[];
  /** Xirr Pct */
  xirr_pct: string | null;
}

/** BusinessTransactionCreate */
export interface BusinessTransactionCreate {
  /** Amount Paise */
  amount_paise: number;
  /** Kind */
  kind: "investment" | "profit" | "capital_withdrawal";
  /** Note */
  note?: string | null;
  /** On */
  on?: string | null;
  /** Owner */
  owner?: string | null;
  /**
   * Reinvested Paise
   * @default 0
   */
  reinvested_paise?: number;
}

/** BusinessTransactionOut */
export interface BusinessTransactionOut {
  /** Amount Paise */
  amount_paise: number;
  /** Id */
  id: number;
  /** Kind */
  kind: string;
  /** Note */
  note: string | null;
  /**
   * On
   * @format date
   */
  on: string;
  /** Owner */
  owner: string | null;
  /** Reinvested Paise */
  reinvested_paise: number;
}

/** CashLedgerSummaryOut */
export interface CashLedgerSummaryOut {
  /** Balance Paise */
  balance_paise: number;
  /** Entries */
  entries: CashTransactionOut[];
}

/** CashTransactionCreate */
export interface CashTransactionCreate {
  /** Amount Paise */
  amount_paise: number;
  /** Counterparty */
  counterparty?: string | null;
  /** Kind */
  kind: "opening" | "deposit" | "withdrawal" | "interest" | "adjustment";
  /** Note */
  note?: string | null;
  /** On */
  on?: string | null;
}

/** CashTransactionOut */
export interface CashTransactionOut {
  /** Amount Paise */
  amount_paise: number;
  /** Asset Id */
  asset_id: number;
  /** Counterparty */
  counterparty?: string | null;
  /** Id */
  id: number;
  /** Kind */
  kind: string;
  /** Note */
  note?: string | null;
  /**
   * On
   * @format date
   */
  on: string;
}

/** CashTransactionUpdate */
export interface CashTransactionUpdate {
  /** Amount Paise */
  amount_paise?: number | null;
  /** Counterparty */
  counterparty?: string | null;
  /** Kind */
  kind?:
    | "opening"
    | "deposit"
    | "withdrawal"
    | "interest"
    | "adjustment"
    | null;
  /** Note */
  note?: string | null;
  /** On */
  on?: string | null;
}

/** CloseLoanRequest */
export interface CloseLoanRequest {
  /**
   * Closure Type
   * @default "normal"
   */
  closure_type?: string;
  /**
   * Final Payment Paise
   * @default 0
   */
  final_payment_paise?: number;
  /** Note */
  note?: string | null;
  /** On */
  on?: string | null;
}

/** CreditCardBillMarkPaid */
export interface CreditCardBillMarkPaid {
  /**
   * Paid Amount Paise
   * @min 0
   */
  paid_amount_paise: number;
  /** Paid From Asset Id */
  paid_from_asset_id?: number | null;
  /** Paid On */
  paid_on?: string | null;
  /** Paid Via App */
  paid_via_app?: string | null;
}

/** CreditCardBillOut */
export interface CreditCardBillOut {
  /** Billing Month */
  billing_month: string;
  /**
   * Created At
   * @format date-time
   */
  created_at: string;
  /** Credit Card Id */
  credit_card_id: number;
  /**
   * Due Date
   * @format date
   */
  due_date: string;
  /** Household Id */
  household_id: number;
  /** Id */
  id: number;
  /** Note */
  note?: string | null;
  /** Own Pocket Paise */
  own_pocket_paise: number;
  /** Paid Amount Paise */
  paid_amount_paise: number;
  /** Paid From Asset Id */
  paid_from_asset_id?: number | null;
  /** Paid On */
  paid_on?: string | null;
  /** Paid Via App */
  paid_via_app?: string | null;
  /** Splits */
  splits: CreditCardBillSplitOut[];
  /** Statement Amount Paise */
  statement_amount_paise: number;
  /** Statement Date */
  statement_date?: string | null;
  /** Status */
  status: string;
}

/** CreditCardBillSplitIn */
export interface CreditCardBillSplitIn {
  /**
   * Amount Paise
   * @exclusiveMin 0
   */
  amount_paise: number;
  /**
   * Member Label
   * @minLength 1
   * @maxLength 80
   */
  member_label: string;
  /** Note */
  note?: string | null;
  /**
   * Reimbursed
   * @default false
   */
  reimbursed?: boolean;
}

/** CreditCardBillSplitOut */
export interface CreditCardBillSplitOut {
  /** Amount Paise */
  amount_paise: number;
  /** Bill Id */
  bill_id: number;
  /** Id */
  id: number;
  /** Member Label */
  member_label: string;
  /** Note */
  note?: string | null;
  /** Reimbursed */
  reimbursed: boolean;
}

/** CreditCardBillSplitUpdate */
export interface CreditCardBillSplitUpdate {
  /** Reimbursed */
  reimbursed: boolean;
}

/** CreditCardBillUpsert */
export interface CreditCardBillUpsert {
  /** Due Date */
  due_date?: string | null;
  /** Note */
  note?: string | null;
  /** Paid Amount Paise */
  paid_amount_paise?: number | null;
  /** Paid From Asset Id */
  paid_from_asset_id?: number | null;
  /** Paid On */
  paid_on?: string | null;
  /** Paid Via App */
  paid_via_app?: string | null;
  /** Splits */
  splits?: CreditCardBillSplitIn[];
  /**
   * Statement Amount Paise
   * @min 0
   */
  statement_amount_paise: number;
  /** Statement Date */
  statement_date?: string | null;
  /** Status */
  status?: "unpaid" | "partial" | "paid" | null;
}

/** CreditCardCreate */
export interface CreditCardCreate {
  /** Last4 */
  last4?: string | null;
  /**
   * Annual Fee Paise
   * @min 0
   * @default 0
   */
  annual_fee_paise?: number;
  /** Credit Limit Paise */
  credit_limit_paise?: number | null;
  /**
   * Due Day
   * @min 1
   * @max 31
   */
  due_day: number;
  /** Fee Renewal Month */
  fee_renewal_month?: number | null;
  /** Fee Waiver Spend Paise */
  fee_waiver_spend_paise?: number | null;
  /** Issuer */
  issuer?: string | null;
  /**
   * Name
   * @minLength 1
   * @maxLength 120
   */
  name: string;
  /** Notes */
  notes?: string | null;
  /** Owner */
  owner?: string | null;
  /** Statement Day */
  statement_day?: number | null;
  /** Statement Password */
  statement_password?: string | null;
  /**
   * Status
   * @default "active"
   */
  status?: "active" | "closed";
}

/** CreditCardOut */
export interface CreditCardOut {
  /** Last4 */
  last4?: string | null;
  /** Annual Fee Paise */
  annual_fee_paise: number;
  /** Closed On */
  closed_on?: string | null;
  /**
   * Created At
   * @format date-time
   */
  created_at: string;
  /** Credit Limit Paise */
  credit_limit_paise?: number | null;
  /** Due Day */
  due_day: number;
  /** Fee Renewal Month */
  fee_renewal_month?: number | null;
  /** Fee Waiver Spend Paise */
  fee_waiver_spend_paise?: number | null;
  /** Has Statement Password */
  has_statement_password: boolean;
  /** Household Id */
  household_id: number;
  /** Id */
  id: number;
  /** Issuer */
  issuer?: string | null;
  /** Name */
  name: string;
  /** Notes */
  notes?: string | null;
  /** Owner */
  owner?: string | null;
  /** Statement Day */
  statement_day?: number | null;
  /** Status */
  status: string;
}

/** CreditCardStatementPasswordOut */
export interface CreditCardStatementPasswordOut {
  /** Statement Password */
  statement_password?: string | null;
}

/** CreditCardUpdate */
export interface CreditCardUpdate {
  /** Last4 */
  last4?: string | null;
  /** Annual Fee Paise */
  annual_fee_paise?: number | null;
  /** Credit Limit Paise */
  credit_limit_paise?: number | null;
  /** Due Day */
  due_day?: number | null;
  /** Fee Renewal Month */
  fee_renewal_month?: number | null;
  /** Fee Waiver Spend Paise */
  fee_waiver_spend_paise?: number | null;
  /** Issuer */
  issuer?: string | null;
  /** Name */
  name?: string | null;
  /** Notes */
  notes?: string | null;
  /** Owner */
  owner?: string | null;
  /** Statement Day */
  statement_day?: number | null;
  /** Statement Password */
  statement_password?: string | null;
  /** Status */
  status?: "active" | "closed" | null;
}

/** CsvImportIssue */
export interface CsvImportIssue {
  /**
   * Column
   * Column name for field errors, or null for row-level errors such as a wrong column count.
   */
  column?: string | null;
  /** Message */
  message: string;
  /**
   * Row
   * CSV row number (header is row 1; blank lines are ignored).
   */
  row?: number | null;
}

/** CsvImportResult */
export interface CsvImportResult {
  /** Counts */
  counts?: Record<string, number>;
  /** Dry Run */
  dry_run: boolean;
  /** Errors */
  errors?: CsvImportIssue[];
  /** Invalid Rows */
  invalid_rows: number;
  /** Message */
  message: string;
  /** Module */
  module: string;
  /** Total Rows */
  total_rows: number;
  /** Valid */
  valid: boolean;
  /** Valid Rows */
  valid_rows: number;
  /** Warnings */
  warnings?: CsvImportIssue[];
}

/** CustomViewCreate */
export interface CustomViewCreate {
  /** Members */
  members?: string[];
  /** Name */
  name: string;
}

/** CustomViewOut */
export interface CustomViewOut {
  /** Id */
  id: number;
  /** Members */
  members: string[];
  /** Name */
  name: string;
}

/** CustomViewUpdate */
export interface CustomViewUpdate {
  /** Members */
  members?: string[] | null;
  /** Name */
  name?: string | null;
}

/**
 * DepositSummaryOut
 * Server-computed FD/RD terms, maturity value and accrued value as of today.
 */
export interface DepositSummaryOut {
  /** Accrued Interest Paise */
  accrued_interest_paise: number;
  /** Annual Rate Pct */
  annual_rate_pct: string;
  /** Compounding Frequency */
  compounding_frequency: string;
  /** Current Value Paise */
  current_value_paise: number;
  /** Installments Paid */
  installments_paid?: number | null;
  /** Installments Total */
  installments_total?: number | null;
  /** Invested Paise */
  invested_paise: number;
  /** Kind */
  kind: "fd" | "rd";
  /**
   * Maturity On
   * @format date
   */
  maturity_on: string;
  /** Maturity Value Paise */
  maturity_value_paise: number;
  /** Monthly Installment Paise */
  monthly_installment_paise?: number | null;
  /** Payout Frequency */
  payout_frequency: string;
  /** Principal Paise */
  principal_paise?: number | null;
  /** Progress Pct */
  progress_pct: string;
  /**
   * Start On
   * @format date
   */
  start_on: string;
  /**
   * Status
   * @default "active"
   */
  status?: string;
  /** Tenure Months */
  tenure_months: number;
  /** Total Committed Paise */
  total_committed_paise: number;
  /** Total Interest Paise */
  total_interest_paise: number;
}

/** DisposalCreate */
export interface DisposalCreate {
  /**
   * Expenses Paise
   * @default 0
   */
  expenses_paise?: number;
  /** Note */
  note?: string | null;
  /** On */
  on?: string | null;
  /** Proceeds Paise */
  proceeds_paise: number;
  /** Quantity Sold */
  quantity_sold?: string | null;
}

/** DocumentConfigOut */
export interface DocumentConfigOut {
  /** Upload Max Document Batch Bytes */
  upload_max_document_batch_bytes: number;
  /** Upload Max Document Bytes */
  upload_max_document_bytes: number;
  /** Upload Max Documents Per Entity */
  upload_max_documents_per_entity: number;
}

/** DocumentOut */
export interface DocumentOut {
  /** Content Type */
  content_type: string;
  /**
   * Created At
   * @format date-time
   */
  created_at: string;
  /** Id */
  id: number;
  /** Original Name */
  original_name: string;
  /** Size Bytes */
  size_bytes: number;
  /** Uploaded By */
  uploaded_by?: string | null;
  /** Url */
  url: string;
}

/** EmiPaidRequest */
export interface EmiPaidRequest {
  /** On */
  on?: string | null;
}

/**
 * ErrorEnvelopeOut
 * REST error response: primary structured envelope plus deprecated detail fallback.
 */
export interface ErrorEnvelopeOut {
  /**
   * Detail
   * Deprecated backwards-compatible detail field; prefer error.message/details.
   * @deprecated
   */
  detail: string | ValidationIssueOut[] | null;
  /** Structured error details in the REST error envelope. */
  error: ErrorInfoOut;
}

/**
 * ErrorInfoOut
 * Structured error details in the REST error envelope.
 */
export interface ErrorInfoOut {
  /**
   * Code
   * Stable machine-readable error code (for example domain_error).
   */
  code: string;
  /**
   * Details
   * Sanitized structured details: validation issue list for 422; optional object extensions for other details; otherwise null.
   */
  details: ValidationIssueOut[] | Record<string, any> | null;
  /**
   * Message
   * Human-readable, client-safe error message.
   */
  message: string;
  /**
   * Request Id
   * Request correlation ID (also returned in X-Request-ID).
   */
  request_id: string;
}

/** ExpenseCalendarDayOut */
export interface ExpenseCalendarDayOut {
  /**
   * On
   * @format date
   */
  on: string;
  /** Total Paise */
  total_paise: number;
}

/** ExpenseCalendarEntryOut */
export interface ExpenseCalendarEntryOut {
  /** Amount Paise */
  amount_paise: number;
  /** Category Id */
  category_id: number | null;
  /** Credit Card Id */
  credit_card_id: number | null;
  /** Id */
  id: number;
  /** Kind */
  kind: "expense" | "loan_payment";
  /** Label */
  label: string;
  /** Loan Id */
  loan_id: number | null;
  /** Note */
  note: string | null;
  /**
   * On
   * @format date
   */
  on: string;
  /** Owner */
  owner: string | null;
  /** Payment Method */
  payment_method: string | null;
}

/** ExpenseCalendarPageOut */
export interface ExpenseCalendarPageOut {
  /** Items */
  items: ExpenseCalendarEntryOut[];
  /** Next Cursor */
  next_cursor?: string | null;
}

/** ExpenseCalendarTotalsOut */
export interface ExpenseCalendarTotalsOut {
  /** Days */
  days: ExpenseCalendarDayOut[];
}

/** ExpenseCategoryCreate */
export interface ExpenseCategoryCreate {
  /** Bucket */
  bucket: "needs" | "wants" | "loan" | "investment" | "excluded";
  /** Color */
  color?: string | null;
  /** Monthly Budget Paise */
  monthly_budget_paise?: number | null;
  /**
   * Name
   * @minLength 1
   * @maxLength 80
   */
  name: string;
  /** Sort Order */
  sort_order?: number | null;
}

/** ExpenseCategoryOut */
export interface ExpenseCategoryOut {
  /** Bucket */
  bucket: string;
  /** Color */
  color?: string | null;
  /**
   * Created At
   * @format date-time
   */
  created_at: string;
  /** Household Id */
  household_id: number;
  /** Id */
  id: number;
  /** Monthly Budget Paise */
  monthly_budget_paise?: number | null;
  /** Name */
  name: string;
  /** Sort Order */
  sort_order: number;
}

/** ExpenseCategorySummaryOut */
export interface ExpenseCategorySummaryOut {
  /** Amount Paise */
  amount_paise: number;
  /** Bucket */
  bucket: string;
  /** Category Id */
  category_id?: number | null;
  /** Color */
  color?: string | null;
  /** Count */
  count: number;
  /** Name */
  name: string;
  /** Pct Of Spent */
  pct_of_spent?: number | null;
}

/** ExpenseCategoryUpdate */
export interface ExpenseCategoryUpdate {
  /** Bucket */
  bucket?: "needs" | "wants" | "loan" | "investment" | "excluded" | null;
  /** Color */
  color?: string | null;
  /** Monthly Budget Paise */
  monthly_budget_paise?: number | null;
  /** Name */
  name?: string | null;
  /** Sort Order */
  sort_order?: number | null;
}

/** ExpenseCreate */
export interface ExpenseCreate {
  /**
   * Amount Paise
   * @exclusiveMin 0
   */
  amount_paise: number;
  /** Asset Id */
  asset_id?: number | null;
  /** Category Id */
  category_id?: number | null;
  /** Credit Card Id */
  credit_card_id?: number | null;
  /** External Ref */
  external_ref?: string | null;
  /**
   * Label
   * @minLength 1
   * @maxLength 200
   */
  label: string;
  /** Note */
  note?: string | null;
  /**
   * On
   * @format date
   */
  on: string;
  /** Owner */
  owner?: string | null;
  /**
   * Payment Method
   * @default "upi"
   */
  payment_method?:
    | "upi"
    | "bank"
    | "cash"
    | "credit_card"
    | "debit_card"
    | "other";
  /**
   * Source
   * @default "web"
   */
  source?: "web" | "import" | "agent";
}

/** ExpenseOut */
export interface ExpenseOut {
  /** Amount Paise */
  amount_paise: number;
  /** Asset Id */
  asset_id?: number | null;
  /** Category Id */
  category_id?: number | null;
  /**
   * Created At
   * @format date-time
   */
  created_at: string;
  /** Credit Card Id */
  credit_card_id?: number | null;
  /** External Ref */
  external_ref?: string | null;
  /** Household Id */
  household_id: number;
  /** Id */
  id: number;
  /** Label */
  label: string;
  /** Note */
  note?: string | null;
  /**
   * On
   * @format date
   */
  on: string;
  /** Owner */
  owner?: string | null;
  /** Payment Method */
  payment_method: string;
  /** Source */
  source: string;
}

/** ExpensePageOut */
export interface ExpensePageOut {
  /** Items */
  items: ExpenseOut[];
  /** Next Cursor */
  next_cursor?: string | null;
}

/** ExpenseUpdate */
export interface ExpenseUpdate {
  /** Amount Paise */
  amount_paise?: number | null;
  /** Asset Id */
  asset_id?: number | null;
  /** Category Id */
  category_id?: number | null;
  /** Credit Card Id */
  credit_card_id?: number | null;
  /** Label */
  label?: string | null;
  /** Note */
  note?: string | null;
  /** On */
  on?: string | null;
  /** Owner */
  owner?: string | null;
  /** Payment Method */
  payment_method?:
    | "upi"
    | "bank"
    | "cash"
    | "credit_card"
    | "debit_card"
    | "other"
    | null;
}

/** ExportActivity */
export interface ExportActivity {
  /** Action */
  action: string;
  /** Actor */
  actor?: string | null;
  /**
   * Occurred At
   * @format date-time
   */
  occurred_at: string;
  /**
   * Source
   * @default "web"
   */
  source?: string;
  /** Summary */
  summary: string;
}

/** ExportAssetImage */
export interface ExportAssetImage {
  /** Content Type */
  content_type: string;
  /** Created At */
  created_at?: string | null;
  /**
   * Original Name
   * @default "image"
   */
  original_name?: string;
  /**
   * Size Bytes
   * @default 0
   */
  size_bytes?: number;
  /**
   * Sort Order
   * @default 0
   */
  sort_order?: number;
}

/** ExportAsset */
export interface ExportAssetInput {
  /** Acquired On */
  acquired_on?: string | null;
  /** Business Transactions */
  business_transactions?: ExportBusinessTransaction[];
  /** Category */
  category: string;
  /**
   * Current Value Paise
   * @default 0
   */
  current_value_paise?: number;
  /** Details */
  details?: Record<string, any>;
  /** Disposals */
  disposals?: ExportDisposalInput[];
  /** Documents */
  documents?: ExportDocument[];
  /** Images */
  images?: ExportAssetImage[];
  /**
   * Invested Paise
   * @default 0
   */
  invested_paise?: number;
  /** Investment Transactions */
  investment_transactions?: ExportInvestmentTransactionInput[];
  /**
   * Monthly Investment Paise
   * @default 0
   */
  monthly_investment_paise?: number;
  /** Name */
  name: string;
  /** Nav Paise */
  nav_paise?: number | string | null;
  /** Notes */
  notes?: string | null;
  /** Owner Allocations */
  owner_allocations?: Record<string, any>;
  /**
   * Status
   * @default "active"
   */
  status?: string;
  /** Units */
  units?: number | string | null;
  /** Valuation On */
  valuation_on?: string | null;
  /** Valuations */
  valuations?: ExportValuation[];
}

/** ExportAsset */
export interface ExportAssetOutput {
  /** Acquired On */
  acquired_on?: string | null;
  /** Business Transactions */
  business_transactions?: ExportBusinessTransaction[];
  /** Category */
  category: string;
  /**
   * Current Value Paise
   * @default 0
   */
  current_value_paise?: number;
  /** Details */
  details?: Record<string, any>;
  /** Disposals */
  disposals?: ExportDisposalOutput[];
  /** Documents */
  documents?: ExportDocument[];
  /** Images */
  images?: ExportAssetImage[];
  /**
   * Invested Paise
   * @default 0
   */
  invested_paise?: number;
  /** Investment Transactions */
  investment_transactions?: ExportInvestmentTransactionOutput[];
  /**
   * Monthly Investment Paise
   * @default 0
   */
  monthly_investment_paise?: number;
  /** Name */
  name: string;
  /** Nav Paise */
  nav_paise?: string | null;
  /** Notes */
  notes?: string | null;
  /** Owner Allocations */
  owner_allocations?: Record<string, any>;
  /**
   * Status
   * @default "active"
   */
  status?: string;
  /** Units */
  units?: string | null;
  /** Valuation On */
  valuation_on?: string | null;
  /** Valuations */
  valuations?: ExportValuation[];
}

/** ExportBusinessTransaction */
export interface ExportBusinessTransaction {
  /** Amount Paise */
  amount_paise: number;
  /** Kind */
  kind: string;
  /** Note */
  note?: string | null;
  /**
   * On
   * @format date
   */
  on: string;
  /** Owner */
  owner?: string | null;
  /**
   * Reinvested Paise
   * @default 0
   */
  reinvested_paise?: number;
}

/** ExportCreditCard */
export interface ExportCreditCard {
  /** Last4 */
  last4?: string | null;
  /**
   * Annual Fee Paise
   * @default 0
   */
  annual_fee_paise?: number;
  /** Closed On */
  closed_on?: string | null;
  /** Credit Limit Paise */
  credit_limit_paise?: number | null;
  /** Due Day */
  due_day: number;
  /** Fee Renewal Month */
  fee_renewal_month?: number | null;
  /** Fee Waiver Spend Paise */
  fee_waiver_spend_paise?: number | null;
  /** Issuer */
  issuer?: string | null;
  /** Name */
  name: string;
  /** Notes */
  notes?: string | null;
  /** Owner */
  owner?: string | null;
  /** Statement Day */
  statement_day?: number | null;
  /**
   * Status
   * @default "active"
   */
  status?: string;
}

/** ExportCreditCardBill */
export interface ExportCreditCardBill {
  /** Billing Month */
  billing_month: string;
  /** Credit Card Index */
  credit_card_index: number;
  /**
   * Due Date
   * @format date
   */
  due_date: string;
  /** Note */
  note?: string | null;
  /**
   * Paid Amount Paise
   * @default 0
   */
  paid_amount_paise?: number;
  /** Paid From Asset Index */
  paid_from_asset_index?: number | null;
  /** Paid On */
  paid_on?: string | null;
  /** Paid Via App */
  paid_via_app?: string | null;
  /** Splits */
  splits?: ExportCreditCardBillSplit[];
  /** Statement Amount Paise */
  statement_amount_paise: number;
  /** Statement Date */
  statement_date?: string | null;
  /**
   * Status
   * @default "unpaid"
   */
  status?: string;
}

/** ExportCreditCardBillSplit */
export interface ExportCreditCardBillSplit {
  /** Amount Paise */
  amount_paise: number;
  /** Member Label */
  member_label: string;
  /** Note */
  note?: string | null;
  /**
   * Reimbursed
   * @default false
   */
  reimbursed?: boolean;
}

/** ExportCustomView */
export interface ExportCustomView {
  /** Members */
  members?: string[];
  /** Name */
  name: string;
}

/** ExportDisposal */
export interface ExportDisposalInput {
  /**
   * Cost Basis Paise
   * @default 0
   */
  cost_basis_paise?: number;
  /**
   * Expenses Paise
   * @default 0
   */
  expenses_paise?: number;
  /** Note */
  note?: string | null;
  /**
   * On
   * @format date
   */
  on: string;
  /** Proceeds Paise */
  proceeds_paise: number;
  /** Quantity Sold */
  quantity_sold?: number | string | null;
}

/** ExportDisposal */
export interface ExportDisposalOutput {
  /**
   * Cost Basis Paise
   * @default 0
   */
  cost_basis_paise?: number;
  /**
   * Expenses Paise
   * @default 0
   */
  expenses_paise?: number;
  /** Note */
  note?: string | null;
  /**
   * On
   * @format date
   */
  on: string;
  /** Proceeds Paise */
  proceeds_paise: number;
  /** Quantity Sold */
  quantity_sold?: string | null;
}

/** ExportDocument */
export interface ExportDocument {
  /** Content Type */
  content_type: string;
  /** Created At */
  created_at?: string | null;
  /**
   * Original Name
   * @default "document"
   */
  original_name?: string;
  /**
   * Size Bytes
   * @default 0
   */
  size_bytes?: number;
  /** Uploaded By */
  uploaded_by?: string | null;
}

/** ExportExpense */
export interface ExportExpense {
  /** Credit Card Last4 */
  credit_card_last4?: string | null;
  /** Amount Paise */
  amount_paise: number;
  /** Asset Index */
  asset_index?: number | null;
  /** Category */
  category?: string | null;
  /** Credit Card Index */
  credit_card_index?: number | null;
  /** Credit Card Issuer */
  credit_card_issuer?: string | null;
  /** Credit Card Name */
  credit_card_name?: string | null;
  /** External Ref */
  external_ref?: string | null;
  /** Label */
  label: string;
  /** Note */
  note?: string | null;
  /**
   * On
   * @format date
   */
  on: string;
  /** Owner */
  owner?: string | null;
  /**
   * Payment Method
   * @default "upi"
   */
  payment_method?: string;
  /**
   * Source
   * @default "web"
   */
  source?: string;
}

/** ExportExpenseCategory */
export interface ExportExpenseCategory {
  /** Bucket */
  bucket: string;
  /** Color */
  color?: string | null;
  /** Monthly Budget Paise */
  monthly_budget_paise?: number | null;
  /** Name */
  name: string;
  /**
   * Sort Order
   * @default 0
   */
  sort_order?: number;
}

/** ExportGoal */
export interface ExportGoal {
  /** Links */
  links?: ExportGoalLink[];
  /** Name */
  name: string;
  /** Notes */
  notes?: string | null;
  /** Owner */
  owner?: string | null;
  /**
   * Sort Order
   * @default 0
   */
  sort_order?: number;
  /**
   * Status
   * @default "active"
   */
  status?: "active" | "achieved" | "paused" | "archived";
  /**
   * Target Amount Paise
   * @exclusiveMin 0
   */
  target_amount_paise: number;
  /** Target Date */
  target_date?: string | null;
}

/** ExportGoalLink */
export interface ExportGoalLink {
  /**
   * Allocation Pct
   * @min 1
   * @max 100
   */
  allocation_pct: number;
  /** Asset Index */
  asset_index?: number | null;
  /** Category */
  category?: string | null;
  /** Link Type */
  link_type: "asset" | "category";
}

/** ExportHousehold */
export interface ExportHousehold {
  /**
   * Financial Year Start Month
   * @default 4
   */
  financial_year_start_month?: number;
  /** Name */
  name: string;
  /**
   * Timezone
   * @default "Asia/Kolkata"
   */
  timezone?: string;
}

/** ExportIncome */
export interface ExportIncome {
  /** Month */
  month: string;
  /** Owner */
  owner?: string | null;
  /** Take Home Paise */
  take_home_paise: number;
}

/** ExportInvestmentTransaction */
export interface ExportInvestmentTransactionInput {
  /** Amount Paise */
  amount_paise: number;
  /** Kind */
  kind: string;
  /** Nav Paise */
  nav_paise?: number | string | null;
  /** Note */
  note?: string | null;
  /**
   * On
   * @format date
   */
  on: string;
  /** Units */
  units?: number | string | null;
}

/** ExportInvestmentTransaction */
export interface ExportInvestmentTransactionOutput {
  /** Amount Paise */
  amount_paise: number;
  /** Kind */
  kind: string;
  /** Nav Paise */
  nav_paise?: string | null;
  /** Note */
  note?: string | null;
  /**
   * On
   * @format date
   */
  on: string;
  /** Units */
  units?: string | null;
}

/** ExportLoan */
export interface ExportLoanInput {
  /** Annual Rate Pct */
  annual_rate_pct: number | string;
  /** Base Emi Paise */
  base_emi_paise?: number | null;
  /** Base Tenure Months */
  base_tenure_months?: number | null;
  /** Closed On */
  closed_on?: string | null;
  /** Closure Type */
  closure_type?: string | null;
  /** Collateral */
  collateral?: Record<string, any>;
  /** Documents */
  documents?: ExportDocument[];
  /**
   * Emi Paise
   * @default 0
   */
  emi_paise?: number;
  /** First Due On */
  first_due_on?: string | null;
  /** Lender */
  lender?: string | null;
  /** Maturity On */
  maturity_on?: string | null;
  /** Name */
  name: string;
  /**
   * Opening Paid Instalments
   * @default 0
   */
  opening_paid_instalments?: number;
  /**
   * Outstanding Principal Paise
   * @default 0
   */
  outstanding_principal_paise?: number;
  /** Owner */
  owner?: string | null;
  /** Payments */
  payments?: ExportLoanPayment[];
  /** Principal Paise */
  principal_paise: number;
  /**
   * Remaining Total Paise
   * @default 0
   */
  remaining_total_paise?: number;
  /** Schedule */
  schedule?: ExportScheduleItem[];
  /** Start On */
  start_on?: string | null;
  /**
   * Status
   * @default "active"
   */
  status?: string;
  /**
   * Tenure Months
   * @default 0
   */
  tenure_months?: number;
  /**
   * Type
   * @default "personal"
   */
  type?: string;
}

/** ExportLoan */
export interface ExportLoanOutput {
  /** Annual Rate Pct */
  annual_rate_pct: string;
  /** Base Emi Paise */
  base_emi_paise?: number | null;
  /** Base Tenure Months */
  base_tenure_months?: number | null;
  /** Closed On */
  closed_on?: string | null;
  /** Closure Type */
  closure_type?: string | null;
  /** Collateral */
  collateral?: Record<string, any>;
  /** Documents */
  documents?: ExportDocument[];
  /**
   * Emi Paise
   * @default 0
   */
  emi_paise?: number;
  /** First Due On */
  first_due_on?: string | null;
  /** Lender */
  lender?: string | null;
  /** Maturity On */
  maturity_on?: string | null;
  /** Name */
  name: string;
  /**
   * Opening Paid Instalments
   * @default 0
   */
  opening_paid_instalments?: number;
  /**
   * Outstanding Principal Paise
   * @default 0
   */
  outstanding_principal_paise?: number;
  /** Owner */
  owner?: string | null;
  /** Payments */
  payments?: ExportLoanPayment[];
  /** Principal Paise */
  principal_paise: number;
  /**
   * Remaining Total Paise
   * @default 0
   */
  remaining_total_paise?: number;
  /** Schedule */
  schedule?: ExportScheduleItem[];
  /** Start On */
  start_on?: string | null;
  /**
   * Status
   * @default "active"
   */
  status?: string;
  /**
   * Tenure Months
   * @default 0
   */
  tenure_months?: number;
  /**
   * Type
   * @default "personal"
   */
  type?: string;
}

/** ExportLoanPayment */
export interface ExportLoanPayment {
  /** Amount Paise */
  amount_paise: number;
  /**
   * Fees Paise
   * @default 0
   */
  fees_paise?: number;
  /**
   * Interest Paise
   * @default 0
   */
  interest_paise?: number;
  /**
   * Is Prepayment
   * @default false
   */
  is_prepayment?: boolean;
  /** Mode */
  mode?: string | null;
  /** Note */
  note?: string | null;
  /**
   * On
   * @format date
   */
  on: string;
  /**
   * Principal Paise
   * @default 0
   */
  principal_paise?: number;
  /** Recast Snapshot */
  recast_snapshot?: Record<string, any> | null;
  /**
   * Split Explicit
   * @default false
   */
  split_explicit?: boolean;
}

/** ExportOwner */
export interface ExportOwner {
  /**
   * Active
   * @default true
   */
  active?: boolean;
  /** Name */
  name: string;
}

/** ExportPayload */
export interface ExportPayloadInput {
  /** Activity */
  activity?: ExportActivity[];
  /** Assets */
  assets?: ExportAssetInput[];
  /** Credit Card Bills */
  credit_card_bills?: ExportCreditCardBill[];
  /** Credit Cards */
  credit_cards?: ExportCreditCard[];
  /** Custom Views */
  custom_views?: ExportCustomView[];
  /** Expense Categories */
  expense_categories?: ExportExpenseCategory[];
  /** Expenses */
  expenses?: ExportExpense[];
  /** Exported At */
  exported_at?: string | null;
  /** Format */
  format: string;
  /** Goals */
  goals?: ExportGoal[];
  household: ExportHousehold;
  /** Income */
  income?: ExportIncome[];
  /** Insurance Policies */
  insurance_policies?: ExportPolicy[];
  /** Loans */
  loans?: ExportLoanInput[];
  /** Owners */
  owners?: ExportOwner[];
  /** Snapshots */
  snapshots?: ExportSnapshot[];
  /** Version */
  version: number;
}

/** ExportPayload */
export interface ExportPayloadOutput {
  /** Activity */
  activity?: ExportActivity[];
  /** Assets */
  assets?: ExportAssetOutput[];
  /** Credit Card Bills */
  credit_card_bills?: ExportCreditCardBill[];
  /** Credit Cards */
  credit_cards?: ExportCreditCard[];
  /** Custom Views */
  custom_views?: ExportCustomView[];
  /** Expense Categories */
  expense_categories?: ExportExpenseCategory[];
  /** Expenses */
  expenses?: ExportExpense[];
  /** Exported At */
  exported_at?: string | null;
  /** Format */
  format: string;
  /** Goals */
  goals?: ExportGoal[];
  household: ExportHousehold;
  /** Income */
  income?: ExportIncome[];
  /** Insurance Policies */
  insurance_policies?: ExportPolicy[];
  /** Loans */
  loans?: ExportLoanOutput[];
  /** Owners */
  owners?: ExportOwner[];
  /** Snapshots */
  snapshots?: ExportSnapshot[];
  /** Version */
  version: number;
}

/** ExportPolicy */
export interface ExportPolicy {
  /** Category */
  category: string;
  /** Covered */
  covered?: string | null;
  /** Documents */
  documents?: ExportDocument[];
  /** Due Rule */
  due_rule?: Record<string, any>;
  /**
   * Frequency
   * @default "annual"
   */
  frequency?: string;
  /** Insurer */
  insurer?: string | null;
  /** Name */
  name: string;
  /** Next Due On */
  next_due_on?: string | null;
  /** Owner */
  owner?: string | null;
  /** Policy No */
  policy_no?: string | null;
  /**
   * Premium Paise
   * @default 0
   */
  premium_paise?: number;
  /** Premiums */
  premiums?: ExportPremiumPayment[];
  /**
   * Status
   * @default "active"
   */
  status?: string;
  /** Sum Insured Paise */
  sum_insured_paise?: number | null;
}

/** ExportPremiumPayment */
export interface ExportPremiumPayment {
  /** Amount Paise */
  amount_paise: number;
  /** Note */
  note?: string | null;
  /**
   * On
   * @format date
   */
  on: string;
  /** Period Covered */
  period_covered?: string | null;
}

/** ExportScheduleItem */
export interface ExportScheduleItem {
  /** Balance Paise */
  balance_paise: number;
  /** Due On */
  due_on?: string | null;
  /** Emi Paise */
  emi_paise: number;
  /** Interest Paise */
  interest_paise: number;
  /** Number */
  number: number;
  /** Principal Paise */
  principal_paise: number;
}

/** ExportSnapshot */
export interface ExportSnapshot {
  /** Assets Paise */
  assets_paise: number;
  /**
   * Invested Paise
   * @default 0
   */
  invested_paise?: number;
  /** Liabilities Paise */
  liabilities_paise: number;
  /**
   * Locked
   * @default false
   */
  locked?: boolean;
  /** Month */
  month: string;
  /** Net Worth Paise */
  net_worth_paise: number;
  /** Note */
  note?: string | null;
  /**
   * Source
   * @default "manual"
   */
  source?: string;
}

/** ExportValuation */
export interface ExportValuation {
  /** Note */
  note?: string | null;
  /**
   * On
   * @format date
   */
  on: string;
  /**
   * Source
   * @default "manual"
   */
  source?: string;
  /** Value Paise */
  value_paise: number;
}

/** FullBackupConfigOut */
export interface FullBackupConfigOut {
  /** Full Backup Max Bytes */
  full_backup_max_bytes: number;
  /** Full Backup Max Compression Ratio */
  full_backup_max_compression_ratio: number;
  /** Full Backup Max Files */
  full_backup_max_files: number;
  /** Full Backup Max Uncompressed Bytes */
  full_backup_max_uncompressed_bytes: number;
  /**
   * Orphan Upload Files
   * @default 0
   */
  orphan_upload_files?: number;
}

/** FullBackupStatusOut */
export interface FullBackupStatusOut {
  /** Issues */
  issues?: string[];
  /**
   * Orphan Upload Files
   * @default 0
   */
  orphan_upload_files?: number;
  /** Ready */
  ready: boolean;
}

/** GoalBreakdownOut */
export interface GoalBreakdownOut {
  /** Allocation Pct */
  allocation_pct: number;
  /** Asset Count */
  asset_count: number;
  /** Asset Id */
  asset_id?: number | null;
  /** Asset Name */
  asset_name?: string | null;
  /** Category */
  category?: string | null;
  /** Contributed Paise */
  contributed_paise: number;
  /** Link Id */
  link_id: number;
  /** Link Type */
  link_type: string;
  /** Scoped Value Paise */
  scoped_value_paise: number;
}

/** GoalCreate */
export interface GoalCreate {
  /**
   * Links
   * @maxItems 100
   */
  links?: GoalLinkIn[];
  /**
   * Name
   * @minLength 1
   * @maxLength 120
   */
  name: string;
  /** Notes */
  notes?: string | null;
  /** Owner */
  owner?: string | null;
  /**
   * Sort Order
   * @default 0
   */
  sort_order?: number;
  /**
   * Status
   * @default "active"
   */
  status?: "active" | "achieved" | "paused" | "archived";
  /**
   * Target Amount Paise
   * @exclusiveMin 0
   */
  target_amount_paise: number;
  /** Target Date */
  target_date?: string | null;
}

/** GoalDetailOut */
export interface GoalDetailOut {
  /** Breakdown */
  breakdown: GoalBreakdownOut[];
  /**
   * Created At
   * @format date-time
   */
  created_at: string;
  /** Current Paise */
  current_paise: number;
  /** Household Id */
  household_id: number;
  /** Id */
  id: number;
  /** Links */
  links: GoalLinkOut[];
  /** Months Left */
  months_left?: number | null;
  /** Name */
  name: string;
  /** Notes */
  notes?: string | null;
  /** Owner */
  owner?: string | null;
  /** Past Due */
  past_due: boolean;
  /** Progress Pct */
  progress_pct: number;
  /** Remaining Paise */
  remaining_paise: number;
  /** Required Monthly Paise */
  required_monthly_paise?: number | null;
  /** Sort Order */
  sort_order: number;
  /** Status */
  status: string;
  /** Target Amount Paise */
  target_amount_paise: number;
  /** Target Date */
  target_date?: string | null;
  /**
   * Updated At
   * @format date-time
   */
  updated_at: string;
}

/** GoalLinkIn */
export interface GoalLinkIn {
  /**
   * Allocation Pct
   * @min 1
   * @max 100
   * @default 100
   */
  allocation_pct?: number;
  /** Asset Id */
  asset_id?: number | null;
  category?: AssetCategory | null;
  /** Link Type */
  link_type: "asset" | "category";
}

/** GoalLinkOut */
export interface GoalLinkOut {
  /** Allocation Pct */
  allocation_pct: number;
  /** Asset Id */
  asset_id?: number | null;
  /** Category */
  category?: string | null;
  /** Id */
  id: number;
  /** Link Type */
  link_type: string;
}

/** GoalListOut */
export interface GoalListOut {
  /** Items */
  items: GoalOut[];
  /** Overlapping Asset Ids */
  overlapping_asset_ids: number[];
}

/** GoalOut */
export interface GoalOut {
  /**
   * Created At
   * @format date-time
   */
  created_at: string;
  /** Current Paise */
  current_paise: number;
  /** Household Id */
  household_id: number;
  /** Id */
  id: number;
  /** Links */
  links: GoalLinkOut[];
  /** Months Left */
  months_left?: number | null;
  /** Name */
  name: string;
  /** Notes */
  notes?: string | null;
  /** Owner */
  owner?: string | null;
  /** Past Due */
  past_due: boolean;
  /** Progress Pct */
  progress_pct: number;
  /** Remaining Paise */
  remaining_paise: number;
  /** Required Monthly Paise */
  required_monthly_paise?: number | null;
  /** Sort Order */
  sort_order: number;
  /** Status */
  status: string;
  /** Target Amount Paise */
  target_amount_paise: number;
  /** Target Date */
  target_date?: string | null;
  /**
   * Updated At
   * @format date-time
   */
  updated_at: string;
}

/** GoalSummaryOut */
export interface GoalSummaryOut {
  /** Active Goal Count */
  active_goal_count: number;
  /** Funded Pct */
  funded_pct?: number | null;
  /** Total Current Paise */
  total_current_paise: number;
  /** Total Remaining Paise */
  total_remaining_paise: number;
  /** Total Required Monthly Paise */
  total_required_monthly_paise: number;
  /** Total Target Paise */
  total_target_paise: number;
}

/** GoalUpdate */
export interface GoalUpdate {
  /** Links */
  links?: GoalLinkIn[] | null;
  /** Name */
  name?: string | null;
  /** Notes */
  notes?: string | null;
  /** Owner */
  owner?: string | null;
  /** Sort Order */
  sort_order?: number | null;
  /** Status */
  status?: "active" | "achieved" | "paused" | "archived" | null;
  /** Target Amount Paise */
  target_amount_paise?: number | null;
  /** Target Date */
  target_date?: string | null;
}

/** HTTPValidationError */
export interface HTTPValidationError {
  /** Detail */
  detail?: ValidationError[];
}

/** HouseholdOut */
export interface HouseholdOut {
  /** Financial Year Start Month */
  financial_year_start_month: number;
  /** Id */
  id: number;
  /**
   * Include Card Bills In Liabilities
   * @default false
   */
  include_card_bills_in_liabilities?: boolean;
  /** Name */
  name: string;
  /** Timezone */
  timezone: string;
}

/** HouseholdUpdate */
export interface HouseholdUpdate {
  /** Financial Year Start Month */
  financial_year_start_month?: number | null;
  /** Include Card Bills In Liabilities */
  include_card_bills_in_liabilities?: boolean | null;
  /** Name */
  name?: string | null;
  /** Timezone */
  timezone?: string | null;
}

/** HouseholdUserOut */
export interface HouseholdUserOut {
  /** Active */
  active: boolean;
  /**
   * Created At
   * @format date-time
   */
  created_at: string;
  /** Email */
  email: string;
  /** Id */
  id: number;
  /** Last Login At */
  last_login_at: string | null;
  /** Name */
  name: string;
  /** Role */
  role: string;
}

/** HouseholdUserUpdate */
export interface HouseholdUserUpdate {
  /** Active */
  active?: boolean | null;
  /** Role */
  role?: "owner" | "member" | null;
}

/** ImapConfigOut */
export interface ImapConfigOut {
  /**
   * Enabled
   * @default false
   */
  enabled?: boolean;
  /**
   * Folder
   * @default "INBOX"
   */
  folder?: string;
  /**
   * Has Password
   * @default false
   */
  has_password?: boolean;
  /** Host */
  host?: string | null;
  /**
   * Lookback Days
   * @default 7
   */
  lookback_days?: number;
  /**
   * Poll Interval Minutes
   * @default 15
   */
  poll_interval_minutes?: number;
  /**
   * Port
   * @default 993
   */
  port?: number;
  /** Sender Allowlist */
  sender_allowlist?: string | null;
  /**
   * Source
   * @default "none"
   */
  source?: "ui" | "env" | "none";
  /** Updated At */
  updated_at?: string | null;
  /** Username */
  username?: string | null;
}

/** ImapConfigUpsert */
export interface ImapConfigUpsert {
  /**
   * Enabled
   * @default true
   */
  enabled?: boolean;
  /**
   * Folder
   * @minLength 1
   * @maxLength 120
   * @default "INBOX"
   */
  folder?: string;
  /**
   * Host
   * @minLength 1
   * @maxLength 255
   */
  host: string;
  /**
   * Lookback Days
   * @min 1
   * @max 30
   * @default 7
   */
  lookback_days?: number;
  /** Password */
  password?: string | null;
  /**
   * Poll Interval Minutes
   * @min 5
   * @max 1440
   * @default 15
   */
  poll_interval_minutes?: number;
  /**
   * Port
   * @min 1
   * @max 65535
   * @default 993
   */
  port?: number;
  /** Sender Allowlist */
  sender_allowlist?: string | null;
  /**
   * Username
   * @minLength 1
   * @maxLength 255
   */
  username: string;
}

/** ImapTestIn */
export interface ImapTestIn {
  /** Folder */
  folder?: string | null;
  /** Host */
  host?: string | null;
  /** Password */
  password?: string | null;
  /** Port */
  port?: number | null;
  /** Username */
  username?: string | null;
}

/** ImapTestOut */
export interface ImapTestOut {
  /** Error */
  error?: string | null;
  /** Folder */
  folder?: string | null;
  /** Message Count */
  message_count?: number | null;
  /** Ok */
  ok: boolean;
}

/** ImportResult */
export interface ImportResult {
  /** Household Updated */
  household_updated: boolean;
  /** Imported */
  imported: Record<string, number>;
  /** Message */
  message: string;
  /** Mode */
  mode: "merge" | "replace";
  /** Skipped */
  skipped: Record<string, number>;
}

/** IncomeEntryCreate */
export interface IncomeEntryCreate {
  /**
   * Amount Paise
   * @exclusiveMin 0
   */
  amount_paise: number;
  /**
   * Category
   * @default "salary"
   */
  category?:
    | "salary"
    | "freelance"
    | "bonus"
    | "rental"
    | "dividend"
    | "interest"
    | "gift"
    | "other";
  /** Label */
  label: string;
  /** Month */
  month: string;
  /** Note */
  note?: string | null;
  /** Owner */
  owner?: string | null;
  /** Received On */
  received_on?: string | null;
}

/** IncomeEntryOut */
export interface IncomeEntryOut {
  /** Amount Paise */
  amount_paise: number;
  /** Category */
  category:
    | "salary"
    | "freelance"
    | "bonus"
    | "rental"
    | "dividend"
    | "interest"
    | "gift"
    | "other";
  /**
   * Created At
   * @format date-time
   */
  created_at: string;
  /** Id */
  id: number;
  /** Label */
  label: string;
  /** Month */
  month: string;
  /** Note */
  note: string | null;
  /** Owner */
  owner: string | null;
  /** Received On */
  received_on: string | null;
}

/** IncomeEntryUpdate */
export interface IncomeEntryUpdate {
  /** Amount Paise */
  amount_paise?: number | null;
  /** Category */
  category?:
    | "salary"
    | "freelance"
    | "bonus"
    | "rental"
    | "dividend"
    | "interest"
    | "gift"
    | "other"
    | null;
  /** Label */
  label?: string | null;
  /** Month */
  month?: string | null;
  /** Note */
  note?: string | null;
  /** Owner */
  owner?: string | null;
  /** Received On */
  received_on?: string | null;
}

/** IncomeOut */
export interface IncomeOut {
  /** Month */
  month: string;
  /** Owner */
  owner: string | null;
  /** Take Home Paise */
  take_home_paise: number;
}

/** IncomeUpsert */
export interface IncomeUpsert {
  /** Owner */
  owner?: string | null;
  /** Take Home Paise */
  take_home_paise: number;
}

/** IngestMessageOut */
export interface IngestMessageOut {
  pending?: PendingTransactionOut | null;
  /** Status */
  status: "queued" | "duplicate" | "dropped";
}

/** IngestPollOut */
export interface IngestPollOut {
  /** Dropped */
  dropped: number;
  /** Duplicates */
  duplicates: number;
  /** Imported */
  imported: number;
  /**
   * Polled At
   * @format date-time
   */
  polled_at: string;
  /** Scanned */
  scanned: number;
}

/** IngestStatusOut */
export interface IngestStatusOut {
  /** Configured */
  configured: boolean;
  /** Enabled */
  enabled: boolean;
  /** Folder */
  folder: string;
  /** Last Error */
  last_error?: string | null;
  /**
   * Last Imported Count
   * @default 0
   */
  last_imported_count?: number;
  /** Last Poll At */
  last_poll_at?: string | null;
  /**
   * Last Status
   * @default "never"
   */
  last_status?: "ok" | "error" | "never";
  /**
   * Pending Count
   * @default 0
   */
  pending_count?: number;
  /** Poll Interval Minutes */
  poll_interval_minutes: number;
  /**
   * Source
   * @default "none"
   */
  source?: "ui" | "env" | "none";
  /** Sync Detail */
  sync_detail?: string | null;
  /**
   * Sync Dropped
   * @default 0
   */
  sync_dropped?: number;
  /**
   * Sync Duplicates
   * @default 0
   */
  sync_duplicates?: number;
  /**
   * Sync Imported
   * @default 0
   */
  sync_imported?: number;
  /**
   * Sync In Progress
   * @default false
   */
  sync_in_progress?: boolean;
  /**
   * Sync Processed
   * @default 0
   */
  sync_processed?: number;
  /**
   * Sync Stage
   * @default "idle"
   */
  sync_stage?: "idle" | "connecting" | "parsing" | "done" | "error";
  /**
   * Sync Total
   * @default 0
   */
  sync_total?: number;
}

/** InvestmentLedgerReconciliationOut */
export interface InvestmentLedgerReconciliationOut {
  /** Contributions Difference Paise */
  contributions_difference_paise: number;
  /** Gain Difference Paise */
  gain_difference_paise: number;
  /** Invested Difference Paise */
  invested_difference_paise: number;
  /** Member Current Value Total Paise */
  member_current_value_total_paise: number;
  /** Member Invested Total Paise */
  member_invested_total_paise: number;
  /** Reconciles */
  reconciles: boolean;
  /** Redemptions Difference Paise */
  redemptions_difference_paise: number;
  /** Share Total Pct */
  share_total_pct: string;
  /** Unallocated Share Pct */
  unallocated_share_pct: string;
  /** Value Difference Paise */
  value_difference_paise: number;
}

/** InvestmentLedgerTotalsOut */
export interface InvestmentLedgerTotalsOut {
  /** Current Value Paise */
  current_value_paise: number;
  /** Gain Paise */
  gain_paise: number;
  /** Invested Paise */
  invested_paise: number;
  /** Simple Return Pct */
  simple_return_pct: string | null;
  /** Total Contributions Paise */
  total_contributions_paise: number;
  /** Total Realised Gain Paise */
  total_realised_gain_paise: number;
  /** Total Redemptions Paise */
  total_redemptions_paise: number;
  /** Xirr Cash Flow Count */
  xirr_cash_flow_count: number;
  /** Xirr Covered */
  xirr_covered: boolean;
  /** Xirr Pct */
  xirr_pct: string | null;
}

/** InvestmentMemberLedgerOut */
export interface InvestmentMemberLedgerOut {
  /** Current Value Paise */
  current_value_paise: number;
  /** Gain Paise */
  gain_paise: number;
  /** Invested Paise */
  invested_paise: number;
  /** Owner */
  owner: string;
  /** Owner Active */
  owner_active: boolean;
  /** Share Pct */
  share_pct: string;
  /** Simple Return Pct */
  simple_return_pct: string | null;
  /** Total Contributions Paise */
  total_contributions_paise: number;
  /** Total Realised Gain Paise */
  total_realised_gain_paise: number;
  /** Total Redemptions Paise */
  total_redemptions_paise: number;
  /** Transactions */
  transactions: InvestmentTransactionOut[];
  /** Xirr Cash Flow Count */
  xirr_cash_flow_count: number;
  /** Xirr Covered */
  xirr_covered: boolean;
  /** Xirr Pct */
  xirr_pct: string | null;
}

/** InvestmentMemberLedgersOut */
export interface InvestmentMemberLedgersOut {
  /**
   * As Of
   * @format date
   */
  as_of: string;
  /** Asset Id */
  asset_id: number;
  /** Asset Name */
  asset_name: string;
  /** Category */
  category: string;
  /** Filtered Owner */
  filtered_owner: string | null;
  household: InvestmentLedgerTotalsOut;
  /** Member Count */
  member_count: number;
  /** Members */
  members: InvestmentMemberLedgerOut[];
  /** Ownership State */
  ownership_state: "unassigned" | "allocated" | "partial" | "over_allocated";
  reconciliation: InvestmentLedgerReconciliationOut;
  /** Status */
  status: string;
  /** Xirr Member Count */
  xirr_member_count: number;
}

/** InvestmentSummaryOut */
export interface InvestmentSummaryOut {
  /** Current Value Paise */
  current_value_paise: number;
  /** Gain Paise */
  gain_paise: number;
  /** Invested Paise */
  invested_paise: number;
  /** Current-month state of an investment account's optional fixed monthly plan. */
  monthly_plan: MonthlyInvestmentPlanOut;
  /** Nav Paise */
  nav_paise?: string | null;
  /** Simple Return Pct */
  simple_return_pct: string | null;
  /** Total Contributions Paise */
  total_contributions_paise: number;
  /** Total Realised Gain Paise */
  total_realised_gain_paise: number;
  /** Total Redemptions Paise */
  total_redemptions_paise: number;
  /** Transactions */
  transactions: InvestmentTransactionOut[];
  /** Units */
  units?: string | null;
  /** Xirr Pct */
  xirr_pct: string | null;
}

/** InvestmentTransactionCreate */
export interface InvestmentTransactionCreate {
  /** Amount Paise */
  amount_paise: number;
  /** Kind */
  kind: "investment" | "redemption" | "value_update";
  /** Note */
  note?: string | null;
  /** On */
  on?: string | null;
}

/** InvestmentTransactionOut */
export interface InvestmentTransactionOut {
  /** Amount Delta Paise */
  amount_delta_paise: number;
  /** Amount Paise */
  amount_paise: number;
  /** Id */
  id: number;
  /** Invested After Paise */
  invested_after_paise: number;
  /** Kind */
  kind: string;
  /** Nav Paise */
  nav_paise?: string | null;
  /** Note */
  note: string | null;
  /**
   * On
   * @format date
   */
  on: string;
  /** Realised Gain Paise */
  realised_gain_paise: number;
  /** Units */
  units?: string | null;
  /** Value After Paise */
  value_after_paise: number;
}

/** InviteAcceptRequest */
export interface InviteAcceptRequest {
  /**
   * Name
   * @minLength 1
   * @maxLength 120
   */
  name: string;
  /**
   * Password
   * @format password
   * @minLength 8
   * @maxLength 20
   */
  password: string;
  /**
   * Token
   * @minLength 1
   * @maxLength 512
   */
  token: string;
}

/** InviteCreate */
export interface InviteCreate {
  /**
   * Email
   * @minLength 3
   * @maxLength 254
   */
  email: string;
  /**
   * Role
   * @default "member"
   */
  role?: "owner" | "member";
}

/** InviteCreatedOut */
export interface InviteCreatedOut {
  /** Accept Path */
  accept_path: string;
  /** Accept Url */
  accept_url: string;
  /** Accepted At */
  accepted_at: string | null;
  /** Accepted User Id */
  accepted_user_id: number | null;
  /**
   * Created At
   * @format date-time
   */
  created_at: string;
  /** Email */
  email: string;
  /** Email Detail */
  email_detail?: string | null;
  /** Email Status */
  email_status: string;
  /**
   * Expires At
   * @format date-time
   */
  expires_at: string;
  /** Household Id */
  household_id: number;
  /** Id */
  id: number;
  /** Invited By User Id */
  invited_by_user_id: number;
  /** Revoked At */
  revoked_at: string | null;
  /** Role */
  role: string;
  /** Status */
  status: string;
}

/** InviteOut */
export interface InviteOut {
  /** Accepted At */
  accepted_at: string | null;
  /** Accepted User Id */
  accepted_user_id: number | null;
  /**
   * Created At
   * @format date-time
   */
  created_at: string;
  /** Email */
  email: string;
  /**
   * Expires At
   * @format date-time
   */
  expires_at: string;
  /** Household Id */
  household_id: number;
  /** Id */
  id: number;
  /** Invited By User Id */
  invited_by_user_id: number;
  /** Revoked At */
  revoked_at: string | null;
  /** Role */
  role: string;
  /** Status */
  status: string;
}

/** LoanCreate */
export interface LoanCreate {
  /**
   * Annual Rate Pct
   * @default "0"
   */
  annual_rate_pct?: string;
  /** Collateral */
  collateral?: Record<string, any>;
  /** Emi Paise */
  emi_paise?: number | null;
  /** First Due On */
  first_due_on?: string | null;
  /**
   * Household Id
   * @default 1
   */
  household_id?: number;
  /** Lender */
  lender?: string | null;
  /** Maturity On */
  maturity_on?: string | null;
  /** Name */
  name: string;
  /** Opening Paid Instalments */
  opening_paid_instalments?: number | null;
  /** Owner */
  owner?: string | null;
  /** Principal Paise */
  principal_paise: number;
  /** Start On */
  start_on?: string | null;
  /**
   * Tenure Months
   * @min 0
   * @max 1200
   * @default 0
   */
  tenure_months?: number;
  /** @default "personal" */
  type?: LoanType;
}

/** LoanOut */
export interface LoanOut {
  /** Annual Rate Pct */
  annual_rate_pct: number;
  /** Closed On */
  closed_on: string | null;
  /** Closure Type */
  closure_type: string | null;
  /** Collateral */
  collateral: Record<string, any>;
  /** Emi Paise */
  emi_paise: number;
  /** First Due On */
  first_due_on: string | null;
  /**
   * Has Legacy Prepayment
   * @default false
   */
  has_legacy_prepayment?: boolean;
  /** Id */
  id: number;
  /** Last Payment On */
  last_payment_on?: string | null;
  /** Lender */
  lender: string | null;
  /** Maturity On */
  maturity_on: string | null;
  /** Name */
  name: string;
  /** Next Due On */
  next_due_on?: string | null;
  /** Opening Paid Instalments */
  opening_paid_instalments: number;
  /** Outstanding Principal Paise */
  outstanding_principal_paise: number;
  /** Owner */
  owner: string | null;
  /** Principal Paise */
  principal_paise: number;
  /** Remaining Total Paise */
  remaining_total_paise: number;
  /** Start On */
  start_on: string | null;
  /** Status */
  status: string;
  /** Tenure Months */
  tenure_months: number;
  /** Type */
  type: string;
}

/** LoanType */
export type LoanType = "personal" | "shop" | "gold" | "other";

/** LoanUpdate */
export interface LoanUpdate {
  /** Annual Rate Pct */
  annual_rate_pct?: string | null;
  /** Collateral */
  collateral?: Record<string, any> | null;
  /** Emi Paise */
  emi_paise?: number | null;
  /** First Due On */
  first_due_on?: string | null;
  /** Lender */
  lender?: string | null;
  /** Maturity On */
  maturity_on?: string | null;
  /** Name */
  name?: string | null;
  /** Opening Paid Instalments */
  opening_paid_instalments?: number | null;
  /** Owner */
  owner?: string | null;
  /** Principal Paise */
  principal_paise?: number | null;
  /** Start On */
  start_on?: string | null;
  /** Tenure Months */
  tenure_months?: number | null;
  type?: LoanType | null;
}

/** LoginRequest */
export interface LoginRequest {
  /**
   * Email
   * @maxLength 254
   */
  email: string;
  /**
   * Password
   * @format password
   * @minLength 1
   * @maxLength 128
   */
  password: string;
  /** Totp Code */
  totp_code?: string | null;
}

/** MetalPurchaseCreate */
export interface MetalPurchaseCreate {
  /** Amount Paise */
  amount_paise: number;
  /** Grams */
  grams: number | string;
  /** Note */
  note?: string | null;
  /** On */
  on?: string | null;
}

/** MetalRateOut */
export interface MetalRateOut {
  /** Gold18K Per Gram */
  gold18k_per_gram: number | null;
  /** Gold22K Per Gram */
  gold22k_per_gram: number | null;
  /** Gold24K Per Gram */
  gold24k_per_gram: number | null;
  /** Platinum999 Per Gram */
  platinum999_per_gram?: number | null;
  /** Silver999 Per Gram */
  silver999_per_gram: number | null;
  /**
   * Fetched At
   * @format date-time
   */
  fetched_at: string;
  /** Override */
  override: boolean;
  /** Source */
  source: string | null;
}

/** MetalRateOverride */
export interface MetalRateOverride {
  /** Gold18K Per Gram */
  gold18k_per_gram?: string | null;
  /** Gold22K Per Gram */
  gold22k_per_gram?: string | null;
  /** Gold24K Per Gram */
  gold24k_per_gram?: string | null;
  /** Platinum999 Per Gram */
  platinum999_per_gram?: string | null;
  /** Silver999 Per Gram */
  silver999_per_gram?: string | null;
}

/** MetalRateStatusOut */
export interface MetalRateStatusOut {
  /** Auto Refresh Enabled */
  auto_refresh_enabled: boolean;
  /** Last Auto Refresh At */
  last_auto_refresh_at?: string | null;
  /** Last Auto Refresh Error */
  last_auto_refresh_error?: string | null;
  /** Last Auto Refresh Status */
  last_auto_refresh_status?: string | null;
  /** Refresh Time Ist */
  refresh_time_ist: string;
}

/** MoneyFlowSummaryOut */
export interface MoneyFlowSummaryOut {
  /** By Category */
  by_category: ExpenseCategorySummaryOut[];
  /** Cash In Hand Paise */
  cash_in_hand_paise: number;
  /** Cash In Hand Pct */
  cash_in_hand_pct?: number | null;
  /** Excluded Investment Paise */
  excluded_investment_paise: number;
  /** Excluded Loan Paise */
  excluded_loan_paise: number;
  /** Excluded Other Paise */
  excluded_other_paise: number;
  /** Expense Count */
  expense_count: number;
  /** Income Paise */
  income_paise: number;
  /** Insurance Paise */
  insurance_paise: number;
  /** Insurance Pct */
  insurance_pct?: number | null;
  /** Invested Paise */
  invested_paise: number;
  /** Invested Pct */
  invested_pct?: number | null;
  /** Loan Repayment Paise */
  loan_repayment_paise: number;
  /** Loan Repayment Pct */
  loan_repayment_pct?: number | null;
  /** Month */
  month?: string | null;
  /** Needs Paise */
  needs_paise: number;
  /** Needs Pct */
  needs_pct?: number | null;
  /** Owner */
  owner?: string | null;
  /** Scope */
  scope: "month" | "all";
  /** Spent Paise */
  spent_paise: number;
  /** Spent Pct */
  spent_pct?: number | null;
  /** Top Categories */
  top_categories: ExpenseCategorySummaryOut[];
  /** Total Expense Count */
  total_expense_count: number;
  /** Total Outflow Paise */
  total_outflow_paise: number;
  /** Wants Paise */
  wants_paise: number;
  /** Wants Pct */
  wants_pct?: number | null;
}

/**
 * MonthlyInvestmentPlanOut
 * Current-month state of an investment account's optional fixed monthly plan.
 */
export interface MonthlyInvestmentPlanOut {
  /** Amount Paise */
  amount_paise: number;
  /** Month */
  month: string;
  /** Recorded On */
  recorded_on?: string | null;
  /** Recorded Paise */
  recorded_paise?: number | null;
  /** Recorded Transaction Id */
  recorded_transaction_id?: number | null;
  /** Source */
  source?: "auto" | "manual" | null;
  /** Status */
  status: "unset" | "inactive" | "pending" | "recorded" | "skipped";
}

/** NetWorthAssetLine */
export interface NetWorthAssetLine {
  /** Category */
  category: string;
  /** Invested Paise */
  invested_paise: number;
  /** Share Pct */
  share_pct: string;
  /** Value Paise */
  value_paise: number;
}

/** NetWorthOut */
export interface NetWorthOut {
  /**
   * Asset Count
   * @default 0
   */
  asset_count?: number;
  /** Asset Lines */
  asset_lines: NetWorthAssetLine[];
  /** Assets Paise */
  assets_paise: number;
  /**
   * Card Bills Unpaid Paise
   * @default 0
   */
  card_bills_unpaid_paise?: number;
  /** Emi Ratio Pct */
  emi_ratio_pct: string | null;
  /** Household Id */
  household_id: number;
  /** Invested Paise */
  invested_paise: number;
  /** Liabilities Paise */
  liabilities_paise: number;
  /** Monthly Emi Paise */
  monthly_emi_paise: number;
  /** Monthly Income Paise */
  monthly_income_paise: number;
  /** Net Worth Paise */
  net_worth_paise: number;
  /** Portfolio Xirr Pct */
  portfolio_xirr_pct?: string | null;
  /**
   * Xirr Asset Count
   * @default 0
   */
  xirr_asset_count?: number;
}

/** NotificationDismissAllOut */
export interface NotificationDismissAllOut {
  /** Dismissed Count */
  dismissed_count: number;
  /** Item Keys */
  item_keys: string[];
}

/** NotificationDismissAllRequest */
export interface NotificationDismissAllRequest {
  /** Item Keys */
  item_keys?: string[] | null;
}

/** NotificationDismissOut */
export interface NotificationDismissOut {
  /** Dismissed */
  dismissed: boolean;
  /** Dismissed At */
  dismissed_at?: string | null;
  /** Item Key */
  item_key: string;
}

/** NotificationOut */
export interface NotificationOut {
  /** Amount Paise */
  amount_paise?: number | null;
  /** Asset Id */
  asset_id?: number | null;
  /** Credit Card Id */
  credit_card_id?: number | null;
  /** Days Until */
  days_until?: number | null;
  /**
   * Dismissed
   * @default false
   */
  dismissed?: boolean;
  /** Dismissed At */
  dismissed_at?: string | null;
  /** Due Date */
  due_date?: string | null;
  /** Id */
  id: number;
  /** Item Key */
  item_key: string;
  kind: ReminderKind;
  /** Loan Id */
  loan_id?: number | null;
  /**
   * Occurred At
   * @format date-time
   */
  occurred_at: string;
  /**
   * Overdue
   * @default false
   */
  overdue?: boolean;
  /** Period */
  period?: string | null;
  /** Policy Id */
  policy_id?: number | null;
  /** Source Id */
  source_id?: number | null;
  /** Source Type */
  source_type: string;
  /** Summary */
  summary: string;
  /** Title */
  title: string;
}

/** OAuthConsentDecision */
export interface OAuthConsentDecision {
  /** Client Id */
  client_id: string;
  /** Code Challenge */
  code_challenge: string;
  /**
   * Code Challenge Method
   * @default "S256"
   */
  code_challenge_method?: string;
  /** Decision */
  decision: "approve" | "deny";
  /** Redirect Uri */
  redirect_uri: string;
  /** Resource */
  resource?: string | null;
  /**
   * Response Type
   * @default "code"
   */
  response_type?: string;
  /** Scope */
  scope?: string | null;
  /** State */
  state?: string | null;
}

/** OwnerCreate */
export interface OwnerCreate {
  /** Name */
  name: string;
}

/** OwnerOut */
export interface OwnerOut {
  /** Active */
  active: boolean;
  /** Id */
  id: number;
  /** Name */
  name: string;
}

/** OwnerUpdate */
export interface OwnerUpdate {
  /** Active */
  active?: boolean | null;
  /** Name */
  name?: string | null;
}

/** PasswordChange */
export interface PasswordChange {
  /**
   * Current Password
   * @format password
   * @minLength 1
   * @maxLength 128
   */
  current_password: string;
  /**
   * New Password
   * @format password
   * @minLength 8
   * @maxLength 20
   */
  new_password: string;
}

/** PasswordResetConfirm */
export interface PasswordResetConfirm {
  /**
   * New Password
   * @format password
   * @minLength 8
   * @maxLength 20
   */
  new_password: string;
  /**
   * Token
   * @minLength 1
   * @maxLength 512
   */
  token: string;
}

/** PasswordResetOut */
export interface PasswordResetOut {
  /** Message */
  message: string;
  /**
   * Status
   * @default "ok"
   */
  status?: string;
}

/** PasswordResetRequest */
export interface PasswordResetRequest {
  /**
   * Email
   * @minLength 1
   * @maxLength 254
   */
  email: string;
}

/** PaymentCreate */
export interface PaymentCreate {
  /** Amount Paise */
  amount_paise: number;
  /**
   * Fees Paise
   * @default 0
   */
  fees_paise?: number;
  /** Interest Paise */
  interest_paise?: number | null;
  /** Mode */
  mode?: string | null;
  /** Note */
  note?: string | null;
  /** On */
  on?: string | null;
  /** Principal Paise */
  principal_paise?: number | null;
}

/** PaymentOut */
export interface PaymentOut {
  /** Amount Paise */
  amount_paise: number;
  /** Fees Paise */
  fees_paise: number;
  /** Id */
  id: number;
  /** Interest Paise */
  interest_paise: number;
  /** Is Prepayment */
  is_prepayment: boolean;
  /** Mode */
  mode: string | null;
  /** Note */
  note: string | null;
  /**
   * On
   * @format date
   */
  on: string;
  /** Principal Paise */
  principal_paise: number;
  /**
   * Split Explicit
   * @default false
   */
  split_explicit?: boolean;
}

/** PaymentUpdate */
export interface PaymentUpdate {
  /** Amount Paise */
  amount_paise?: number | null;
  /** Fees Paise */
  fees_paise?: number | null;
  /** Interest Paise */
  interest_paise?: number | null;
  /** Mode */
  mode?: string | null;
  /** Note */
  note?: string | null;
  /** On */
  on?: string | null;
  /** Principal Paise */
  principal_paise?: number | null;
}

/** PendingConfirmIn */
export interface PendingConfirmIn {
  /** Amount Paise */
  amount_paise?: number | null;
  /** Category Id */
  category_id?: number | null;
  /** Credit Card Id */
  credit_card_id?: number | null;
  /** Direction */
  direction?: "debit" | "credit" | null;
  /** Income Category */
  income_category?: string | null;
  /** Merchant */
  merchant?: string | null;
  /** Note */
  note?: string | null;
  /** Occurred On */
  occurred_on?: string | null;
  /** Owner */
  owner?: string | null;
  /** Payment Method */
  payment_method?: string | null;
}

/** PendingConfirmOut */
export interface PendingConfirmOut {
  /** Expense Id */
  expense_id?: number | null;
  /** Income Entry Id */
  income_entry_id?: number | null;
  pending: PendingTransactionOut;
}

/** PendingDuplicateMatchOut */
export interface PendingDuplicateMatchOut {
  /** Amount Paise */
  amount_paise: number;
  /** Day Diff */
  day_diff: number;
  /** Delta Paise */
  delta_paise: number;
  /** Id */
  id: number;
  /** Kind */
  kind: "expense" | "loan_payment" | "recurring_expense";
  /** Label */
  label: string;
  /**
   * Match Date
   * @format date
   */
  match_date: string;
}

/** PendingIgnoreAllOut */
export interface PendingIgnoreAllOut {
  /** Ignored Count */
  ignored_count: number;
}

/** PendingTransactionOut */
export interface PendingTransactionOut {
  /** Account Hint */
  account_hint?: string | null;
  /** Amount Paise */
  amount_paise: number;
  /** Bank */
  bank?: string | null;
  /** Confidence */
  confidence: "high" | "medium" | "low";
  /**
   * Created At
   * @format date-time
   */
  created_at: string;
  /** Direction */
  direction: "debit" | "credit";
  /** Id */
  id: number;
  /** Linked Expense Id */
  linked_expense_id?: number | null;
  /** Linked Income Entry Id */
  linked_income_entry_id?: number | null;
  /** Merchant */
  merchant: string;
  /**
   * Occurred On
   * @format date
   */
  occurred_on: string;
  /** Payment Method */
  payment_method: string;
  /** Possible Matches */
  possible_matches?: PendingDuplicateMatchOut[];
  /** Raw Snippet */
  raw_snippet?: string | null;
  /** Resolved At */
  resolved_at?: string | null;
  /** Sender */
  sender?: string | null;
  /** Source */
  source: "email" | "sms";
  /** Status */
  status: "pending" | "confirmed" | "ignored";
  /** Subject */
  subject?: string | null;
  /** Suggested Category Id */
  suggested_category_id?: number | null;
}

/** PolicyCreate */
export interface PolicyCreate {
  /**
   * Category
   * @default "life"
   */
  category?: string;
  /** Covered */
  covered?: string | null;
  /** Due Rule */
  due_rule?: Record<string, any>;
  /**
   * Frequency
   * @default "annual"
   */
  frequency?: string;
  /**
   * Household Id
   * @default 1
   */
  household_id?: number;
  /** Insurer */
  insurer?: string | null;
  /** Name */
  name: string;
  /** Next Due On */
  next_due_on?: string | null;
  /** Owner */
  owner?: string | null;
  /** Policy No */
  policy_no?: string | null;
  /**
   * Premium Paise
   * @default 0
   */
  premium_paise?: number;
  /** Sum Insured Paise */
  sum_insured_paise?: number | null;
}

/** PolicyOut */
export interface PolicyOut {
  /** Category */
  category: string;
  /** Covered */
  covered: string | null;
  /** Frequency */
  frequency: string;
  /** Id */
  id: number;
  /** Insurer */
  insurer: string | null;
  /** Name */
  name: string;
  /** Next Due On */
  next_due_on: string | null;
  /** Owner */
  owner: string | null;
  /** Policy No */
  policy_no: string | null;
  /** Premium Paise */
  premium_paise: number;
  /** Status */
  status: string;
  /** Sum Insured Paise */
  sum_insured_paise: number | null;
}

/** PolicyUpdate */
export interface PolicyUpdate {
  /** Category */
  category?: string | null;
  /** Covered */
  covered?: string | null;
  /** Due Rule */
  due_rule?: Record<string, any> | null;
  /** Frequency */
  frequency?: string | null;
  /** Insurer */
  insurer?: string | null;
  /** Name */
  name?: string | null;
  /** Next Due On */
  next_due_on?: string | null;
  /** Owner */
  owner?: string | null;
  /** Policy No */
  policy_no?: string | null;
  /** Premium Paise */
  premium_paise?: number | null;
  /** Status */
  status?: string | null;
  /** Sum Insured Paise */
  sum_insured_paise?: number | null;
}

/** PremiumCreate */
export interface PremiumCreate {
  /** Amount Paise */
  amount_paise: number;
  /** Note */
  note?: string | null;
  /** On */
  on?: string | null;
  /** Period Covered */
  period_covered?: string | null;
}

/** PremiumPaymentOut */
export interface PremiumPaymentOut {
  /** Amount Paise */
  amount_paise: number;
  /** Id */
  id: number;
  /** Note */
  note: string | null;
  /**
   * On
   * @format date
   */
  on: string;
  /** Period Covered */
  period_covered: string | null;
}

/** PrepaymentCreate */
export interface PrepaymentCreate {
  /** Amount Paise */
  amount_paise: number;
  /**
   * Mode
   * @maxLength 40
   * @default "reduce_tenure"
   */
  mode?: string;
  /** Note */
  note?: string | null;
  /** On */
  on?: string | null;
}

/** RecurringExpenseCreate */
export interface RecurringExpenseCreate {
  /**
   * Active
   * @default true
   */
  active?: boolean;
  /**
   * Amount Paise
   * @exclusiveMin 0
   * @max 9223372036854776000
   */
  amount_paise: number;
  /**
   * Cadence
   * @default "monthly"
   */
  cadence?: "monthly" | "quarterly" | "yearly";
  /** Category Id */
  category_id?: number | null;
  /** Credit Card Id */
  credit_card_id?: number | null;
  /**
   * Day Of Month
   * @min 1
   * @max 31
   */
  day_of_month: number;
  /**
   * Label
   * @minLength 1
   * @maxLength 200
   */
  label: string;
  /**
   * Next Due Date
   * @format date
   */
  next_due_date: string;
  /** Note */
  note?: string | null;
  /** Owner */
  owner?: string | null;
  /**
   * Payment Method
   * @default "upi"
   */
  payment_method?:
    | "upi"
    | "bank"
    | "cash"
    | "credit_card"
    | "debit_card"
    | "other";
}

/** RecurringExpenseLogIn */
export interface RecurringExpenseLogIn {
  /** On */
  on?: string | null;
}

/** RecurringExpenseLogOut */
export interface RecurringExpenseLogOut {
  expense: ExpenseOut;
  recurring_expense: RecurringExpenseOut;
}

/** RecurringExpenseOut */
export interface RecurringExpenseOut {
  /** Active */
  active: boolean;
  /** Amount Paise */
  amount_paise: number;
  /** Cadence */
  cadence: "monthly" | "quarterly" | "yearly";
  /** Category Id */
  category_id?: number | null;
  /**
   * Created At
   * @format date-time
   */
  created_at: string;
  /** Credit Card Id */
  credit_card_id?: number | null;
  /** Day Of Month */
  day_of_month: number;
  /** Household Id */
  household_id: number;
  /** Id */
  id: number;
  /** Label */
  label: string;
  /** Last Logged On */
  last_logged_on?: string | null;
  /**
   * Next Due Date
   * @format date
   */
  next_due_date: string;
  /** Note */
  note?: string | null;
  /** Owner */
  owner?: string | null;
  /** Payment Method */
  payment_method:
    | "upi"
    | "bank"
    | "cash"
    | "credit_card"
    | "debit_card"
    | "other";
  /**
   * Updated At
   * @format date-time
   */
  updated_at: string;
}

/** RecurringExpenseUpdate */
export interface RecurringExpenseUpdate {
  /** Active */
  active?: boolean | null;
  /** Amount Paise */
  amount_paise?: number | null;
  /** Cadence */
  cadence?: "monthly" | "quarterly" | "yearly" | null;
  /** Category Id */
  category_id?: number | null;
  /** Credit Card Id */
  credit_card_id?: number | null;
  /** Day Of Month */
  day_of_month?: number | null;
  /** Label */
  label?: string | null;
  /** Next Due Date */
  next_due_date?: string | null;
  /** Note */
  note?: string | null;
  /** Owner */
  owner?: string | null;
  /** Payment Method */
  payment_method?:
    | "upi"
    | "bank"
    | "cash"
    | "credit_card"
    | "debit_card"
    | "other"
    | null;
}

/** RegisterRequest */
export interface RegisterRequest {
  /**
   * Email
   * @maxLength 254
   */
  email: string;
  /**
   * Household Name
   * @maxLength 120
   * @default "Household"
   */
  household_name?: string;
  /**
   * Name
   * @minLength 1
   * @maxLength 120
   */
  name: string;
  /**
   * Password
   * @format password
   * @minLength 8
   * @maxLength 20
   */
  password: string;
}

/** ReminderKind */
export type ReminderKind =
  | "emi"
  | "insurance_premium"
  | "loan_maturity"
  | "gold_loan_maturity"
  | "credit_card_bill"
  | "valuation"
  | "stale_valuation";

/** RemoteBackupRunOut */
export interface RemoteBackupRunOut {
  /** Configured */
  configured: boolean;
  /** Enabled */
  enabled: boolean;
  /** Include Media */
  include_media: boolean;
  /** Last Error */
  last_error?: string | null;
  /** Last Object Key */
  last_object_key?: string | null;
  /** Last Run At */
  last_run_at?: string | null;
  /** Last Size Bytes */
  last_size_bytes?: number | null;
  /**
   * Last Status
   * @default "never"
   */
  last_status?: "ok" | "error" | "never";
  /** Provider Hint */
  provider_hint: string;
  /**
   * Pruned Count
   * @default 0
   */
  pruned_count?: number;
  /** Retention Count */
  retention_count: number;
  /** Schedule Time Ist */
  schedule_time_ist: string;
  /**
   * Source
   * @default "none"
   */
  source?: "ui" | "env" | "none";
  /** Uploaded Object Key */
  uploaded_object_key: string;
  /** Uploaded Size Bytes */
  uploaded_size_bytes: number;
}

/** RemoteBackupStatusOut */
export interface RemoteBackupStatusOut {
  /** Configured */
  configured: boolean;
  /** Enabled */
  enabled: boolean;
  /** Include Media */
  include_media: boolean;
  /** Last Error */
  last_error?: string | null;
  /** Last Object Key */
  last_object_key?: string | null;
  /** Last Run At */
  last_run_at?: string | null;
  /** Last Size Bytes */
  last_size_bytes?: number | null;
  /**
   * Last Status
   * @default "never"
   */
  last_status?: "ok" | "error" | "never";
  /** Provider Hint */
  provider_hint: string;
  /** Retention Count */
  retention_count: number;
  /** Schedule Time Ist */
  schedule_time_ist: string;
  /**
   * Source
   * @default "none"
   */
  source?: "ui" | "env" | "none";
}

/** ScheduleItemOut */
export interface ScheduleItemOut {
  /** Balance Paise */
  balance_paise: number;
  /** Due On */
  due_on: string | null;
  /** Emi Paise */
  emi_paise: number;
  /** Interest Paise */
  interest_paise: number;
  /** Number */
  number: number;
  /** Principal Paise */
  principal_paise: number;
}

/** SessionOut */
export interface SessionOut {
  /**
   * Created At
   * @format date-time
   */
  created_at: string;
  /** Current */
  current: boolean;
  /**
   * Expires At
   * @format date-time
   */
  expires_at: string;
  /** Id */
  id: number;
  /** Ip */
  ip: string | null;
  /** Revoked At */
  revoked_at: string | null;
  /** User Agent */
  user_agent: string | null;
}

/** SessionRevokeOut */
export interface SessionRevokeOut {
  /**
   * Oauth Codes Invalidated
   * @default 0
   */
  oauth_codes_invalidated?: number;
  /**
   * Oauth Tokens Revoked
   * @default 0
   */
  oauth_tokens_revoked?: number;
  /**
   * Password Reset Tokens Revoked
   * @default 0
   */
  password_reset_tokens_revoked?: number;
  /**
   * Sessions Revoked
   * @default 0
   */
  sessions_revoked?: number;
  /**
   * Status
   * @default "ok"
   */
  status?: string;
}

/** SlmConfigOut */
export interface SlmConfigOut {
  /** Base Url */
  base_url?: string | null;
  /**
   * Enabled
   * @default false
   */
  enabled?: boolean;
  /**
   * Has Api Key
   * @default false
   */
  has_api_key?: boolean;
  /** Last Error */
  last_error?: string | null;
  /** Last Latency Ms */
  last_latency_ms?: number | null;
  /**
   * Last Status
   * @default "never"
   */
  last_status?: "ok" | "error" | "never";
  /** Last Tested At */
  last_tested_at?: string | null;
  /**
   * Model
   * @default "qwen2.5:1.5b"
   */
  model?: string;
  /**
   * Source
   * @default "none"
   */
  source?: "ui" | "env" | "none";
  /**
   * Timeout Seconds
   * @default 15
   */
  timeout_seconds?: number;
  /** Updated At */
  updated_at?: string | null;
}

/** SlmConfigUpsert */
export interface SlmConfigUpsert {
  /** Api Key */
  api_key?: string | null;
  /**
   * Base Url
   * @minLength 1
   * @maxLength 500
   */
  base_url: string;
  /**
   * Enabled
   * @default true
   */
  enabled?: boolean;
  /**
   * Model
   * @minLength 1
   * @maxLength 120
   * @default "qwen2.5:1.5b"
   */
  model?: string;
  /**
   * Timeout Seconds
   * @min 2
   * @max 60
   * @default 15
   */
  timeout_seconds?: number;
}

/** SlmTestIn */
export interface SlmTestIn {
  /** Api Key */
  api_key?: string | null;
  /** Base Url */
  base_url?: string | null;
  /** Model */
  model?: string | null;
  /** Timeout Seconds */
  timeout_seconds?: number | null;
}

/** SlmTestOut */
export interface SlmTestOut {
  /** Error */
  error?: string | null;
  /** Latency Ms */
  latency_ms?: number | null;
  /** Model */
  model?: string | null;
  /** Ok */
  ok: boolean;
  sample_parsed?: SlmTestSampleOut | null;
}

/** SlmTestSampleOut */
export interface SlmTestSampleOut {
  /** Account Hint */
  account_hint?: string | null;
  /** Amount Paise */
  amount_paise: number;
  /** Bank */
  bank?: string | null;
  /** Direction */
  direction: "debit" | "credit";
  /** Merchant */
  merchant: string;
  /**
   * Occurred On
   * @format date
   */
  occurred_on: string;
  /** Payment Method */
  payment_method: string;
}

/** SnapshotCreate */
export interface SnapshotCreate {
  /** Month */
  month: string;
  /** Note */
  note?: string | null;
}

/** SnapshotOut */
export interface SnapshotOut {
  /** Assets Paise */
  assets_paise: number;
  /** Id */
  id: number;
  /** Invested Paise */
  invested_paise: number;
  /** Liabilities Paise */
  liabilities_paise: number;
  /** Locked */
  locked: boolean;
  /** Month */
  month: string;
  /** Net Worth Paise */
  net_worth_paise: number;
  /** Note */
  note: string | null;
  /** Source */
  source: string;
}

/** TotpCodeRequest */
export interface TotpCodeRequest {
  /**
   * Code
   * @minLength 6
   * @maxLength 32
   */
  code: string;
}

/** TotpRecoveryCodesOut */
export interface TotpRecoveryCodesOut {
  /** Recovery Codes */
  recovery_codes: string[];
}

/** TotpSetupOut */
export interface TotpSetupOut {
  /** Otpauth Uri */
  otpauth_uri: string;
  /** Secret */
  secret: string;
}

/** TotpStatusOut */
export interface TotpStatusOut {
  /** Enabled */
  enabled: boolean;
  /** Enabled At */
  enabled_at?: string | null;
  /** Recovery Codes Remaining */
  recovery_codes_remaining: number;
}

/** UnitsNavSnapshotOut */
export interface UnitsNavSnapshotOut {
  /** Id */
  id: number;
  /** Nav Paise */
  nav_paise: string;
  /** Note */
  note: string | null;
  /**
   * On
   * @format date
   */
  on: string;
  /** Units */
  units: string;
  /** Value Paise */
  value_paise: number;
}

/**
 * UnitsNavUpdate
 * Record a stocks/mutual-fund valuation from units × NAV (paise per unit).
 */
export interface UnitsNavUpdate {
  /** Nav Paise */
  nav_paise: string;
  /** Note */
  note?: string | null;
  /** On */
  on?: string | null;
  /** Units */
  units: string;
}

/** UpcomingItemOut */
export interface UpcomingItemOut {
  /** Amount Paise */
  amount_paise?: number | null;
  /** Credit Card Id */
  credit_card_id?: number | null;
  /** Days Until */
  days_until: number;
  /**
   * Due Date
   * @format date
   */
  due_date: string;
  kind: UpcomingKind;
  /** Loan Id */
  loan_id?: number | null;
  /** Overdue */
  overdue: boolean;
  /** Policy Id */
  policy_id?: number | null;
  /** Source Id */
  source_id: number;
  /** Source Type */
  source_type: "loan" | "insurance_policy" | "credit_card_bill";
  /** Title */
  title: string;
}

/** UpcomingKind */
export type UpcomingKind =
  | "emi"
  | "insurance_premium"
  | "loan_maturity"
  | "gold_loan_maturity"
  | "credit_card_bill";

/** UploadConfigOut */
export interface UploadConfigOut {
  /** Upload Max Image Bytes */
  upload_max_image_bytes: number;
  /** Upload Max Images Per Asset */
  upload_max_images_per_asset: number;
}

/** UserOut */
export interface UserOut {
  /** Email */
  email: string;
  /** Household Id */
  household_id: number;
  /** Id */
  id: number;
  /** Name */
  name: string;
  /** Role */
  role: string;
}

/** ValidationError */
export interface ValidationError {
  /** Context */
  ctx?: object;
  /** Input */
  input?: any;
  /** Location */
  loc: (string | number)[];
  /** Message */
  msg: string;
  /** Error Type */
  type: string;
}

/**
 * ValidationIssueOut
 * Sanitized Pydantic/FastAPI validation issue (never includes input or ctx).
 */
export interface ValidationIssueOut {
  /**
   * Loc
   * Location path of the invalid field (body/query/path components).
   */
  loc: (string | number)[];
  /**
   * Msg
   * Human-readable validation message.
   */
  msg: string;
  /**
   * Type
   * Machine-readable validation error type.
   */
  type: string;
}

/** ValuationCreate */
export interface ValuationCreate {
  /** Note */
  note?: string | null;
  /** On */
  on?: string | null;
  /**
   * Source
   * @default "manual"
   */
  source?: string;
  /** Value Paise */
  value_paise: number;
}

/** ValuationOut */
export interface ValuationOut {
  /** Id */
  id: number;
  /** Note */
  note: string | null;
  /**
   * On
   * @format date
   */
  on: string;
  /** Source */
  source: string;
  /** Value Paise */
  value_paise: number;
}

/**
 * VersionOut
 * Public application version and optional latest-release check metadata.
 */
export interface VersionOut {
  /** Checked At */
  checked_at?: string | null;
  /** Latest Version */
  latest_version?: string | null;
  /** Release Check Error */
  release_check_error?: string | null;
  /** Release Check Status */
  release_check_status?: "ok" | "disabled" | "unavailable" | null;
  /** Release Url */
  release_url?: string | null;
  /**
   * Update Available
   * @default false
   */
  update_available?: boolean;
  /** Version */
  version: string;
}
