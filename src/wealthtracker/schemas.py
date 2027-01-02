"""Pydantic request/response schemas.

Money is returned as integer paise; clients format using ``domain.formatting``.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictInt, field_validator

from wealthtracker.auth.passwords import PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH
from wealthtracker.domain.amortization import MAX_LOAN_TENURE_MONTHS
from wealthtracker.domain.money import MAX_MONEY_PAISE
from wealthtracker.domain.units_nav import format_decimal_plain


class AssetCategory(StrEnum):
    business = "business"
    real_estate = "real_estate"
    nps = "nps"
    epf = "epf"
    fd = "fd"
    rd = "rd"
    gold = "gold"
    silver = "silver"
    jewellery = "jewellery"
    stocks = "stocks"
    mutual_funds = "mutual_funds"
    bank = "bank"
    cash = "cash"
    other = "other"


class AssetStatus(StrEnum):
    active = "active"
    sold = "sold"
    archived = "archived"


class AssetStatusFilter(StrEnum):
    active = "active"
    sold = "sold"
    archived = "archived"
    all = "all"


class AssetGroup(StrEnum):
    all = "all"
    real_estate = "real_estate"
    business = "business"
    equity = "equity"
    debt = "debt"
    coins = "coins"
    jewellery = "jewellery"
    other = "other"


class LoanType(StrEnum):
    personal = "personal"
    shop = "shop"
    gold = "gold"
    other = "other"


class LoanStatus(StrEnum):
    active = "active"
    closed = "closed"


# --- Assets ---


class AssetCreate(BaseModel):
    household_id: int = 1
    category: AssetCategory
    name: str
    # Whole-number percentages keyed by household family-member name; validated by the asset
    # service (canonical names, positive shares, total 100, or an empty mapping for Unassigned).
    owner_allocations: dict[str, StrictInt] = Field(default_factory=dict)
    acquired_on: date | None = None
    invested_paise: int = 0
    current_value_paise: int = 0
    monthly_investment_paise: int = 0
    # Optional units + NAV tracking for stocks/mutual funds (both or neither).
    units: str | None = None
    nav_paise: str | None = None
    # Optional generic quantity tracking for partial disposals.
    quantity_total: str | None = None
    quantity_unit: str | None = None
    valuation_on: date | None = None
    notes: str | None = None
    details: dict = Field(default_factory=dict)


class DepositSummaryOut(BaseModel):
    """Server-computed FD/RD terms, maturity value and accrued value as of today."""

    kind: Literal["fd", "rd"]
    principal_paise: int | None = None
    monthly_installment_paise: int | None = None
    annual_rate_pct: str
    start_on: date
    maturity_on: date
    tenure_months: int
    compounding_frequency: str
    payout_frequency: str
    maturity_value_paise: int
    current_value_paise: int
    invested_paise: int
    total_committed_paise: int
    accrued_interest_paise: int
    total_interest_paise: int
    installments_paid: int | None = None
    installments_total: int | None = None
    progress_pct: str
    # active / matured / upcoming; sold rows are reported as sold with current value 0.
    status: str = "active"


class AssetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    category: str
    name: str
    owner_allocations: dict
    acquired_on: date | None
    invested_paise: int
    current_value_paise: int
    monthly_investment_paise: int = 0
    units: str | None = None
    nav_paise: str | None = None
    quantity_total: str | None = None
    quantity_unit: str | None = None
    status: str
    valuation_on: date | None
    notes: str | None
    details: dict = Field(default_factory=dict)
    # FD/RD term-mode calculated summary (None for legacy/manual FD/RD without terms or
    # other categories). current_value_paise/invested_paise above mirror this as of today.
    deposit_summary: DepositSummaryOut | None = None
    # Annualised money-weighted return. Computed for list/detail responses; None when there
    # are not enough dated cash flows to calculate it.
    xirr_pct: str | None = None
    # Valuation staleness computed on read from valuation_on relative to today (Asia/Kolkata).
    # Age is null only when there is no known valuation date or the category is ledger-only
    # business; sold/archived assets keep their real age but are never stale.
    valuation_age_days: int | None = None
    valuation_stale: bool = False
    # False when a live-priced asset (jewellery) cannot be valued because its metal rate is
    # missing; current_value_paise is then 0 and excluded from net worth. valuation_message
    # explains how to fix it (refresh rates or save a manual override in Settings).
    current_value_available: bool = True
    valuation_message: str | None = None

    @field_validator("units", "nav_paise", "quantity_total", mode="before")
    @classmethod
    def _format_decimal_fields(cls, value: object) -> object:
        if isinstance(value, Decimal):
            return format_decimal_plain(value)
        return value


class AssetXirrOut(BaseModel):
    """Filtered money-weighted XIRR plus coverage counts for the Assets summary card."""

    xirr_pct: str | None = None
    xirr_asset_count: int = 0
    asset_count: int = 0
    status: str
    group: str
    # False for sold/archived/all views: XIRR is only defined for active assets.
    xirr_applicable: bool = True


class AssetImageOut(BaseModel):
    id: int
    asset_id: int
    original_name: str
    content_type: str
    size_bytes: int
    sort_order: int
    created_at: datetime
    url: str


class UploadConfigOut(BaseModel):
    upload_max_images_per_asset: int
    upload_max_image_bytes: int


class DocumentOut(BaseModel):
    id: int
    original_name: str
    content_type: str
    size_bytes: int
    uploaded_by: str | None = None
    created_at: datetime
    url: str


class DocumentConfigOut(BaseModel):
    upload_max_documents_per_entity: int
    upload_max_document_bytes: int
    upload_max_document_batch_bytes: int


class ValuationCreate(BaseModel):
    value_paise: int
    on: date | None = None
    source: str = "manual"
    note: str | None = None


class MetalPurchaseCreate(BaseModel):
    grams: Decimal
    amount_paise: int
    on: date | None = None
    note: str | None = None


class DisposalCreate(BaseModel):
    proceeds_paise: int
    on: date | None = None
    expenses_paise: int = 0
    quantity_sold: str | None = None  # Decimal, string to preserve precision
    note: str | None = None


# --- Loans ---


class LoanCreate(BaseModel):
    household_id: int = 1
    type: LoanType = LoanType.personal
    name: str
    lender: str | None = None
    owner: str | None = None
    principal_paise: int
    annual_rate_pct: str = "0"
    tenure_months: int = Field(default=0, ge=0, le=MAX_LOAN_TENURE_MONTHS)
    emi_paise: int | None = None
    first_due_on: date | None = None
    # Gold loans: start (pledging) date and closing/maturity date (default start + 11 months).
    start_on: date | None = None
    maturity_on: date | None = None
    opening_paid_instalments: int | None = None
    collateral: dict = Field(default_factory=dict)


class LoanOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    type: str
    name: str
    lender: str | None
    owner: str | None
    principal_paise: int
    annual_rate_pct: float
    tenure_months: int
    emi_paise: int
    first_due_on: date | None
    start_on: date | None
    maturity_on: date | None
    opening_paid_instalments: int
    outstanding_principal_paise: int
    remaining_total_paise: int
    status: str
    closed_on: date | None
    last_payment_on: date | None = None
    next_due_on: date | None = None
    has_legacy_prepayment: bool = False
    closure_type: str | None
    collateral: dict


class ScheduleItemOut(BaseModel):
    number: int
    due_on: date | None
    emi_paise: int
    principal_paise: int
    interest_paise: int
    balance_paise: int


class PaymentCreate(BaseModel):
    amount_paise: int
    on: date | None = None
    principal_paise: int | None = None
    interest_paise: int | None = None
    fees_paise: int = 0
    mode: str | None = Field(default=None, max_length=40)
    note: str | None = Field(default=None, max_length=500)


class PrepaymentCreate(BaseModel):
    amount_paise: int
    on: date | None = None
    mode: str = Field(default="reduce_tenure", max_length=40)  # reduce_tenure / reduce_emi
    note: str | None = Field(default=None, max_length=500)


class PaymentUpdate(BaseModel):
    on: date | None = None
    amount_paise: int | None = None
    principal_paise: int | None = None
    interest_paise: int | None = None
    fees_paise: int | None = None
    mode: str | None = Field(default=None, max_length=40)
    note: str | None = Field(default=None, max_length=500)


class CloseLoanRequest(BaseModel):
    on: date | None = None
    final_payment_paise: int = 0
    closure_type: str = "normal"
    note: str | None = Field(default=None, max_length=500)


class EmiPaidRequest(BaseModel):
    on: date | None = None


# --- Upcoming obligations ---


class UpcomingKind(StrEnum):
    emi = "emi"
    insurance_premium = "insurance_premium"
    loan_maturity = "loan_maturity"
    gold_loan_maturity = "gold_loan_maturity"
    credit_card_bill = "credit_card_bill"


class UpcomingItemOut(BaseModel):
    kind: UpcomingKind
    title: str
    due_date: date
    days_until: int
    overdue: bool
    amount_paise: int | None = None
    source_type: Literal["loan", "insurance_policy", "credit_card_bill"]
    source_id: int
    loan_id: int | None = None
    policy_id: int | None = None
    credit_card_id: int | None = None


class ReminderKind(StrEnum):
    emi = "emi"
    insurance_premium = "insurance_premium"
    loan_maturity = "loan_maturity"
    gold_loan_maturity = "gold_loan_maturity"
    credit_card_bill = "credit_card_bill"
    valuation = "valuation"
    stale_valuation = "stale_valuation"


class NotificationOut(BaseModel):
    id: int
    occurred_at: datetime
    kind: ReminderKind
    item_key: str
    title: str
    summary: str
    due_date: date | None = None
    days_until: int | None = None
    overdue: bool = False
    amount_paise: int | None = None
    source_type: str
    source_id: int | None = None
    loan_id: int | None = None
    policy_id: int | None = None
    asset_id: int | None = None
    credit_card_id: int | None = None
    period: str | None = None
    dismissed: bool = False
    dismissed_at: datetime | None = None


class NotificationDismissOut(BaseModel):
    item_key: str
    dismissed: bool
    dismissed_at: datetime | None = None


class NotificationDismissAllRequest(BaseModel):
    item_keys: list[str] | None = None


class NotificationDismissAllOut(BaseModel):
    dismissed_count: int
    item_keys: list[str]


# --- Net worth ---


class NetWorthAssetLine(BaseModel):
    category: str
    value_paise: int
    invested_paise: int
    share_pct: str


class NetWorthOut(BaseModel):
    household_id: int
    assets_paise: int
    liabilities_paise: int
    net_worth_paise: int
    invested_paise: int
    monthly_emi_paise: int
    monthly_income_paise: int
    emi_ratio_pct: str | None
    asset_lines: list[NetWorthAssetLine]
    # Money-weighted XIRR across assets with dated cash flows, plus coverage counts.
    portfolio_xirr_pct: str | None = None
    xirr_asset_count: int = 0
    asset_count: int = 0
    # Unpaid credit card bill balance counted in liabilities (0 unless the household opted in).
    card_bills_unpaid_paise: int = 0


# --- Auth ---


class RegisterRequest(BaseModel):
    household_name: str = Field(default="Household", max_length=120)
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(max_length=254)
    password: SecretStr = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)


class LoginRequest(BaseModel):
    email: str = Field(max_length=254)
    # Kept tolerant of legacy >20-char passwords (up to previous 128 cap) so existing users aren't locked out.
    password: SecretStr = Field(min_length=1, max_length=128)
    totp_code: str | None = Field(default=None, max_length=32)


class PasswordResetRequest(BaseModel):
    email: str = Field(min_length=1, max_length=254)


class PasswordResetConfirm(BaseModel):
    token: str = Field(min_length=1, max_length=512)
    new_password: SecretStr = Field(
        min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH
    )


class PasswordResetOut(BaseModel):
    status: str = "ok"
    message: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    household_id: int
    email: str
    name: str
    role: str


class AuthOut(BaseModel):
    user: UserOut
    csrf_token: str


class InviteAcceptRequest(BaseModel):
    token: str = Field(min_length=1, max_length=512)
    name: str = Field(min_length=1, max_length=120)
    password: SecretStr = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)


# --- Household members & invites (owner administration) ---


class HouseholdUserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    name: str
    role: str
    active: bool
    created_at: datetime
    last_login_at: datetime | None


class HouseholdUserUpdate(BaseModel):
    role: Literal["owner", "member"] | None = None
    active: bool | None = None


class InviteCreate(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    role: Literal["owner", "member"] = "member"


class InviteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    household_id: int
    email: str
    role: str
    invited_by_user_id: int
    expires_at: datetime
    accepted_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime
    accepted_user_id: int | None
    status: str


class InviteCreatedOut(InviteOut):
    accept_path: str
    accept_url: str
    email_status: str
    email_detail: str | None = None


class SessionRevokeOut(BaseModel):
    status: str = "ok"
    sessions_revoked: int = 0
    oauth_tokens_revoked: int = 0
    oauth_codes_invalidated: int = 0
    password_reset_tokens_revoked: int = 0


# --- Agent access ---


class AgentTokenCreate(BaseModel):
    name: str
    scopes: list[str] | str | None = None
    # Backwards/ergonomically convenient alias for a space-separated scope string.
    scope: str | None = None


class AgentTokenOut(BaseModel):
    id: int
    name: str
    scopes: list[str]
    last_used_at: datetime | None
    expires_at: datetime | None = None
    revoked: bool
    active: bool


class AgentTokenCreatedOut(AgentTokenOut):
    token: str
    token_type: str = "Bearer"


# --- Insurance ---


class PolicyCreate(BaseModel):
    household_id: int = 1
    category: str = "life"
    name: str
    owner: str | None = None
    insurer: str | None = None
    policy_no: str | None = None
    covered: str | None = None
    sum_insured_paise: int | None = None
    premium_paise: int = 0
    frequency: str = "annual"
    due_rule: dict = Field(default_factory=dict)
    next_due_on: date | None = None


class PolicyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    category: str
    name: str
    owner: str | None
    insurer: str | None
    policy_no: str | None
    covered: str | None
    sum_insured_paise: int | None
    premium_paise: int
    frequency: str
    next_due_on: date | None
    status: str


class PremiumCreate(BaseModel):
    amount_paise: int
    on: date | None = None
    period_covered: str | None = None
    note: str | None = None


# --- Income ---


IncomeCategory = Literal[
    "salary", "freelance", "bonus", "rental", "dividend", "interest", "gift", "other"
]


class IncomeUpsert(BaseModel):
    take_home_paise: int
    owner: str | None = None


class IncomeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    month: str
    owner: str | None
    take_home_paise: int


class IncomeEntryCreate(BaseModel):
    month: str
    owner: str | None = None
    label: str
    category: IncomeCategory = "salary"
    amount_paise: int = Field(gt=0)
    received_on: date | None = None
    note: str | None = None


class IncomeEntryUpdate(BaseModel):
    month: str | None = None
    owner: str | None = None
    label: str | None = None
    category: IncomeCategory | None = None
    amount_paise: int | None = Field(default=None, gt=0)
    received_on: date | None = None
    note: str | None = None


class IncomeEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    month: str
    owner: str | None
    label: str
    category: IncomeCategory
    amount_paise: int
    received_on: date | None
    note: str | None
    created_at: datetime


# --- History / snapshots / activity ---


class SnapshotCreate(BaseModel):
    month: str
    note: str | None = None


class SnapshotOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    month: str
    source: str
    assets_paise: int
    liabilities_paise: int
    net_worth_paise: int
    invested_paise: int
    note: str | None
    locked: bool


class ActivityOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    occurred_at: datetime
    actor: str | None
    source: str
    action: str
    summary: str
    entity_type: str | None
    entity_id: int | None


class ActivityPageOut(BaseModel):
    items: list[ActivityOut]
    next_cursor: str | None = None


# --- Metal rates ---


class MetalRateOverride(BaseModel):
    gold24k_per_gram: str | None = None
    gold22k_per_gram: str | None = None
    gold18k_per_gram: str | None = None
    silver999_per_gram: str | None = None
    platinum999_per_gram: str | None = None


class MetalRateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    fetched_at: datetime
    gold24k_per_gram: float | None
    gold22k_per_gram: float | None
    gold18k_per_gram: float | None
    silver999_per_gram: float | None
    platinum999_per_gram: float | None = None
    source: str | None
    override: bool


class MetalRateStatusOut(BaseModel):
    auto_refresh_enabled: bool
    refresh_time_ist: str
    last_auto_refresh_at: datetime | None = None
    last_auto_refresh_status: str | None = None
    last_auto_refresh_error: str | None = None


# --- Account / owners / household ---


class HouseholdOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    timezone: str
    financial_year_start_month: int
    include_card_bills_in_liabilities: bool = False


class HouseholdUpdate(BaseModel):
    name: str | None = None
    timezone: str | None = None
    financial_year_start_month: int | None = Field(default=None, ge=1, le=12)
    include_card_bills_in_liabilities: bool | None = None


class OwnerCreate(BaseModel):
    name: str


class OwnerUpdate(BaseModel):
    name: str | None = None
    active: bool | None = None


class OwnerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    active: bool


class CustomViewCreate(BaseModel):
    name: str
    members: list[str] = Field(default_factory=list)


class CustomViewUpdate(BaseModel):
    name: str | None = None
    members: list[str] | None = None


class CustomViewOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    members: list[str]


class PasswordChange(BaseModel):
    # Kept tolerant of legacy >20-char passwords (up to previous 128 cap) so existing users can still change them.
    current_password: SecretStr = Field(min_length=1, max_length=128)
    new_password: SecretStr = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)


class SessionOut(BaseModel):
    id: int
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None
    ip: str | None
    user_agent: str | None
    current: bool


# --- Updates & list outputs ---


class AssetUpdate(BaseModel):
    category: AssetCategory | None = None
    name: str | None = None
    owner_allocations: dict[str, StrictInt] | None = None
    acquired_on: date | None = None
    invested_paise: int | None = None
    current_value_paise: int | None = None
    monthly_investment_paise: int | None = None
    units: str | None = None
    nav_paise: str | None = None
    quantity_total: str | None = None
    quantity_unit: str | None = None
    valuation_on: date | None = None
    notes: str | None = None
    details: dict | None = None
    status: AssetStatus | None = None


class AssetOwnersUpdate(BaseModel):
    """Ownership split update for an existing asset; ``{}`` means Unassigned."""

    model_config = ConfigDict(extra="forbid")

    owner_allocations: dict[str, StrictInt] = Field(default_factory=dict)


class LoanUpdate(BaseModel):
    name: str | None = None
    lender: str | None = None
    owner: str | None = None
    type: LoanType | None = None
    collateral: dict | None = None
    # Terms: editable only while the loan is active and no payments have been recorded.
    principal_paise: int | None = None
    annual_rate_pct: str | None = None
    tenure_months: int | None = Field(
        default=None, ge=0, le=MAX_LOAN_TENURE_MONTHS
    )
    emi_paise: int | None = None
    first_due_on: date | None = None
    start_on: date | None = None
    maturity_on: date | None = None
    opening_paid_instalments: int | None = None


class PolicyUpdate(BaseModel):
    category: str | None = None
    name: str | None = None
    owner: str | None = None
    insurer: str | None = None
    policy_no: str | None = None
    covered: str | None = None
    sum_insured_paise: int | None = None
    premium_paise: int | None = None
    frequency: str | None = None
    due_rule: dict | None = None
    next_due_on: date | None = None
    status: str | None = None


class ValuationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    on: date
    value_paise: int
    source: str
    note: str | None


class PaymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    on: date
    amount_paise: int
    principal_paise: int
    interest_paise: int
    fees_paise: int
    mode: str | None
    note: str | None
    is_prepayment: bool
    split_explicit: bool = False


class PremiumPaymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    on: date
    amount_paise: int
    period_covered: str | None
    note: str | None


# --- Business activity ---


class BusinessTransactionCreate(BaseModel):
    kind: Literal["investment", "profit", "capital_withdrawal"]
    amount_paise: int
    reinvested_paise: int = 0
    on: date | None = None
    note: str | None = None
    owner: str | None = None


class BusinessTransactionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    on: date
    amount_paise: int
    reinvested_paise: int
    note: str | None
    owner: str | None


class BusinessOwnerSummaryOut(BaseModel):
    owner: str | None
    invested_paise: int
    profit_paise: int
    reinvested_paise: int
    profit_taken_paise: int
    withdrawn_paise: int
    capital_balance_paise: int
    xirr_pct: str | None
    simple_return_pct: str | None


class BusinessMonthSummaryOut(BaseModel):
    month: str
    opening_capital_paise: int
    invested_paise: int
    profit_paise: int
    reinvested_paise: int
    profit_taken_paise: int
    withdrawn_paise: int
    closing_capital_paise: int
    return_pct: str | None


class BusinessSummaryOut(BaseModel):
    transactions: list[BusinessTransactionOut]
    total_invested_paise: int
    total_profit_paise: int
    total_reinvested_paise: int
    total_profit_taken_paise: int
    total_withdrawn_paise: int
    capital_balance_paise: int
    xirr_pct: str | None
    simple_return_pct: str | None
    by_owner: list[BusinessOwnerSummaryOut]
    monthly: list[BusinessMonthSummaryOut]


# --- Investment account ledger (NPS, EPF, stocks, mutual funds) ---


class InvestmentTransactionCreate(BaseModel):
    kind: Literal["investment", "redemption", "value_update"]
    amount_paise: int
    on: date | None = None
    note: str | None = None


class InvestmentTransactionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    on: date
    amount_paise: int
    units: str | None = None
    nav_paise: str | None = None
    note: str | None
    invested_after_paise: int
    value_after_paise: int
    amount_delta_paise: int
    realised_gain_paise: int


class UnitsNavUpdate(BaseModel):
    """Record a stocks/mutual-fund valuation from units × NAV (paise per unit)."""

    units: str
    nav_paise: str
    on: date | None = None
    note: str | None = Field(default=None, max_length=500)


class UnitsNavSnapshotOut(BaseModel):
    id: int
    on: date
    units: str
    nav_paise: str
    value_paise: int
    note: str | None


class MonthlyInvestmentPlanOut(BaseModel):
    """Current-month state of an investment account's optional fixed monthly plan."""

    amount_paise: int
    month: str
    status: Literal["unset", "inactive", "pending", "recorded", "skipped"]
    source: Literal["auto", "manual"] | None = None
    recorded_transaction_id: int | None = None
    recorded_paise: int | None = None
    recorded_on: date | None = None


class InvestmentSummaryOut(BaseModel):
    transactions: list[InvestmentTransactionOut]
    total_contributions_paise: int
    total_redemptions_paise: int
    total_realised_gain_paise: int
    invested_paise: int
    current_value_paise: int
    units: str | None = None
    nav_paise: str | None = None
    gain_paise: int
    simple_return_pct: str | None
    xirr_pct: str | None
    monthly_plan: MonthlyInvestmentPlanOut


class InvestmentLedgerTotalsOut(BaseModel):
    total_contributions_paise: int
    total_redemptions_paise: int
    total_realised_gain_paise: int
    invested_paise: int
    current_value_paise: int
    gain_paise: int
    simple_return_pct: str | None
    xirr_pct: str | None
    xirr_cash_flow_count: int
    xirr_covered: bool


class InvestmentMemberLedgerOut(BaseModel):
    owner: str
    share_pct: str
    owner_active: bool
    total_contributions_paise: int
    total_redemptions_paise: int
    total_realised_gain_paise: int
    invested_paise: int
    current_value_paise: int
    gain_paise: int
    simple_return_pct: str | None
    xirr_pct: str | None
    xirr_cash_flow_count: int
    xirr_covered: bool
    transactions: list[InvestmentTransactionOut]


class InvestmentLedgerReconciliationOut(BaseModel):
    share_total_pct: str
    unallocated_share_pct: str
    member_current_value_total_paise: int
    member_invested_total_paise: int
    value_difference_paise: int
    invested_difference_paise: int
    contributions_difference_paise: int
    redemptions_difference_paise: int
    gain_difference_paise: int
    reconciles: bool


class InvestmentMemberLedgersOut(BaseModel):
    asset_id: int
    asset_name: str
    category: str
    status: str
    as_of: date
    ownership_state: Literal["unassigned", "allocated", "partial", "over_allocated"]
    filtered_owner: str | None
    member_count: int
    xirr_member_count: int
    household: InvestmentLedgerTotalsOut
    members: list[InvestmentMemberLedgerOut]
    reconciliation: InvestmentLedgerReconciliationOut


# --- Import / export ---

EXPORT_FORMAT = "wealthtracker.export"
EXPORT_VERSION = 1
FULL_BACKUP_FORMAT = "wealthtracker.full_backup"
FULL_BACKUP_VERSION = 1
FULL_RESTORE_CONFIRMATION = "REPLACE"


class TransferModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ExportHousehold(TransferModel):
    name: str
    timezone: str = "Asia/Kolkata"
    financial_year_start_month: int = 4


class ExportOwner(TransferModel):
    name: str
    active: bool = True


class ExportCustomView(TransferModel):
    name: str
    members: list[str] = Field(default_factory=list)


class ExportValuation(TransferModel):
    on: date
    value_paise: int
    source: str = "manual"
    note: str | None = None


class ExportDisposal(TransferModel):
    on: date
    quantity_sold: Decimal | None = None
    proceeds_paise: int
    expenses_paise: int = 0
    cost_basis_paise: int = 0
    note: str | None = None


class ExportBusinessTransaction(TransferModel):
    kind: str
    owner: str | None = None
    on: date
    amount_paise: int
    reinvested_paise: int = 0
    note: str | None = None


class ExportInvestmentTransaction(TransferModel):
    kind: str
    on: date
    amount_paise: int
    units: Decimal | None = None
    nav_paise: Decimal | None = None
    note: str | None = None


class ExportAssetImage(TransferModel):
    original_name: str = "image"
    content_type: str
    size_bytes: int = 0
    sort_order: int = 0
    created_at: datetime | None = None


class ExportDocument(TransferModel):
    original_name: str = "document"
    content_type: str
    size_bytes: int = 0
    uploaded_by: str | None = None
    created_at: datetime | None = None


class ExportAsset(TransferModel):
    category: str
    name: str
    owner_allocations: dict[str, Any] = Field(default_factory=dict)
    acquired_on: date | None = None
    invested_paise: int = 0
    current_value_paise: int = 0
    monthly_investment_paise: int = 0
    units: Decimal | None = None
    nav_paise: Decimal | None = None
    valuation_on: date | None = None
    status: str = "active"
    notes: str | None = None
    details: dict = Field(default_factory=dict)
    images: list[ExportAssetImage] = Field(default_factory=list)
    documents: list[ExportDocument] = Field(default_factory=list)
    valuations: list[ExportValuation] = Field(default_factory=list)
    disposals: list[ExportDisposal] = Field(default_factory=list)
    business_transactions: list[ExportBusinessTransaction] = Field(default_factory=list)
    investment_transactions: list[ExportInvestmentTransaction] = Field(default_factory=list)


class ExportScheduleItem(TransferModel):
    number: int
    due_on: date | None = None
    emi_paise: int
    principal_paise: int
    interest_paise: int
    balance_paise: int


class ExportLoanPayment(TransferModel):
    on: date
    amount_paise: int
    principal_paise: int = 0
    interest_paise: int = 0
    fees_paise: int = 0
    mode: str | None = None
    note: str | None = None
    is_prepayment: bool = False
    recast_snapshot: dict[str, Any] | None = None
    split_explicit: bool = False


class ExportLoan(TransferModel):
    type: str = "personal"
    name: str
    lender: str | None = None
    owner: str | None = None
    principal_paise: int
    annual_rate_pct: Decimal
    tenure_months: int = 0
    emi_paise: int = 0
    base_tenure_months: int | None = None
    base_emi_paise: int | None = None
    first_due_on: date | None = None
    start_on: date | None = None
    maturity_on: date | None = None
    opening_paid_instalments: int = 0
    outstanding_principal_paise: int = 0
    remaining_total_paise: int = 0
    status: str = "active"
    closed_on: date | None = None
    closure_type: str | None = None
    collateral: dict = Field(default_factory=dict)
    schedule: list[ExportScheduleItem] = Field(default_factory=list)
    payments: list[ExportLoanPayment] = Field(default_factory=list)
    documents: list[ExportDocument] = Field(default_factory=list)


class ExportPremiumPayment(TransferModel):
    on: date
    amount_paise: int
    period_covered: str | None = None
    note: str | None = None


class ExportPolicy(TransferModel):
    category: str
    name: str
    owner: str | None = None
    insurer: str | None = None
    policy_no: str | None = None
    covered: str | None = None
    sum_insured_paise: int | None = None
    premium_paise: int = 0
    frequency: str = "annual"
    due_rule: dict = Field(default_factory=dict)
    next_due_on: date | None = None
    status: str = "active"
    premiums: list[ExportPremiumPayment] = Field(default_factory=list)
    documents: list[ExportDocument] = Field(default_factory=list)


class ExportIncome(TransferModel):
    month: str
    owner: str | None = None
    take_home_paise: int


class ExportSnapshot(TransferModel):
    month: str
    source: str = "manual"
    assets_paise: int
    liabilities_paise: int
    net_worth_paise: int
    invested_paise: int = 0
    note: str | None = None
    locked: bool = False


class ExportGoalLink(TransferModel):
    link_type: Literal["asset", "category"]
    asset_index: int | None = Field(default=None, ge=0)
    category: str | None = None
    allocation_pct: int = Field(ge=1, le=100)


class ExportGoal(TransferModel):
    name: str
    target_amount_paise: int = Field(gt=0)
    target_date: date | None = None
    owner: str | None = None
    status: Literal["active", "achieved", "paused", "archived"] = "active"
    notes: str | None = None
    sort_order: int = 0
    links: list[ExportGoalLink] = Field(default_factory=list)


class ExportExpenseCategory(TransferModel):
    name: str
    bucket: str
    color: str | None = None
    monthly_budget_paise: int | None = None
    sort_order: int = 0


class ExportExpense(TransferModel):
    on: date
    label: str
    amount_paise: int
    category: str | None = None
    owner: str | None = None
    payment_method: str = "upi"
    asset_index: int | None = None
    credit_card_index: int | None = None
    credit_card_name: str | None = None
    credit_card_issuer: str | None = None
    credit_card_last4: str | None = None
    note: str | None = None
    source: str = "web"
    external_ref: str | None = None


class ExportCreditCardBillSplit(TransferModel):
    member_label: str
    amount_paise: int
    reimbursed: bool = False
    note: str | None = None


class ExportCreditCard(TransferModel):
    # Encrypted statement passwords (statement_password_enc) and plaintext passwords are
    # intentionally never exported.
    name: str
    issuer: str | None = None
    last4: str | None = None
    owner: str | None = None
    credit_limit_paise: int | None = None
    statement_day: int | None = None
    due_day: int
    annual_fee_paise: int = 0
    fee_waiver_spend_paise: int | None = None
    fee_renewal_month: int | None = None
    notes: str | None = None
    status: str = "active"
    closed_on: date | None = None


class ExportCreditCardBill(TransferModel):
    credit_card_index: int
    billing_month: str
    statement_date: date | None = None
    due_date: date
    statement_amount_paise: int
    paid_amount_paise: int = 0
    paid_on: date | None = None
    paid_via_app: str | None = None
    paid_from_asset_index: int | None = None
    status: str = "unpaid"
    note: str | None = None
    splits: list[ExportCreditCardBillSplit] = Field(default_factory=list)


class ExportActivity(TransferModel):
    occurred_at: datetime
    actor: str | None = None
    source: str = "web"
    action: str
    summary: str


class ExportPayload(TransferModel):
    format: str
    version: int
    exported_at: datetime | None = None
    household: ExportHousehold
    owners: list[ExportOwner] = Field(default_factory=list)
    custom_views: list[ExportCustomView] = Field(default_factory=list)
    assets: list[ExportAsset] = Field(default_factory=list)
    loans: list[ExportLoan] = Field(default_factory=list)
    insurance_policies: list[ExportPolicy] = Field(default_factory=list)
    income: list[ExportIncome] = Field(default_factory=list)
    snapshots: list[ExportSnapshot] = Field(default_factory=list)
    goals: list[ExportGoal] = Field(default_factory=list)
    expense_categories: list[ExportExpenseCategory] = Field(default_factory=list)
    expenses: list[ExportExpense] = Field(default_factory=list)
    credit_cards: list[ExportCreditCard] = Field(default_factory=list)
    credit_card_bills: list[ExportCreditCardBill] = Field(default_factory=list)
    activity: list[ExportActivity] = Field(default_factory=list)


class ImportResult(BaseModel):
    mode: Literal["merge", "replace"]
    household_updated: bool
    imported: dict[str, int]
    skipped: dict[str, int]
    message: str


_SHA256_HEX = r"^[0-9a-f]{64}$"


class FullBackupBackupRef(TransferModel):
    path: str = Field(min_length=1, max_length=500)
    format: str
    version: StrictInt
    size_bytes: StrictInt = Field(ge=0)
    sha256: str = Field(pattern=_SHA256_HEX)


class FullBackupEntry(TransferModel):
    path: str = Field(min_length=1, max_length=500)
    kind: Literal["backup", "asset_image", "entity_document"]
    size_bytes: StrictInt = Field(ge=0)
    sha256: str = Field(pattern=_SHA256_HEX)


class FullBackupImageMedia(TransferModel):
    kind: Literal["asset_image"]
    path: str = Field(min_length=1, max_length=500)
    asset_index: StrictInt = Field(ge=0)
    image_index: StrictInt = Field(ge=0)


class FullBackupDocumentMedia(TransferModel):
    kind: Literal["entity_document"]
    path: str = Field(min_length=1, max_length=500)
    entity_type: Literal["asset", "loan", "insurance_policy"]
    entity_index: StrictInt = Field(ge=0)
    document_index: StrictInt = Field(ge=0)


class FullBackupManifest(TransferModel):
    format: str
    version: StrictInt
    created_at: datetime
    backup: FullBackupBackupRef
    entries: list[FullBackupEntry]
    media: list[FullBackupImageMedia | FullBackupDocumentMedia]
    warnings: list[str] = Field(default_factory=list)


class FullBackupConfigOut(BaseModel):
    full_backup_max_bytes: int
    full_backup_max_uncompressed_bytes: int
    full_backup_max_files: int
    full_backup_max_compression_ratio: float
    orphan_upload_files: int = 0


class FullBackupStatusOut(BaseModel):
    ready: bool
    issues: list[str] = Field(default_factory=list)
    orphan_upload_files: int = 0


class CsvImportIssue(BaseModel):
    row: int | None = Field(
        default=None,
        description="CSV row number (header is row 1; blank lines are ignored).",
    )
    column: str | None = Field(
        default=None,
        description=(
            "Column name for field errors, or null for row-level errors such as a "
            "wrong column count."
        ),
    )
    message: str


class CsvImportResult(BaseModel):
    module: str
    dry_run: bool
    valid: bool
    total_rows: int
    valid_rows: int
    invalid_rows: int
    counts: dict[str, int] = Field(default_factory=dict)
    warnings: list[CsvImportIssue] = Field(default_factory=list)
    errors: list[CsvImportIssue] = Field(default_factory=list)
    message: str


class VersionOut(BaseModel):
    """Public application version and optional latest-release check metadata."""

    version: str
    latest_version: str | None = None
    release_url: str | None = None
    update_available: bool = False
    release_check_status: Literal["ok", "disabled", "unavailable"] | None = None
    release_check_error: str | None = None
    checked_at: str | None = None


class ValidationIssueOut(BaseModel):
    """Sanitized Pydantic/FastAPI validation issue (never includes input or ctx)."""

    type: str = Field(description="Machine-readable validation error type.")
    loc: list[str | int] = Field(
        description="Location path of the invalid field (body/query/path components)."
    )
    msg: str = Field(description="Human-readable validation message.")


class ErrorInfoOut(BaseModel):
    """Structured error details in the REST error envelope."""

    code: str = Field(description="Stable machine-readable error code (for example domain_error).")
    message: str = Field(description="Human-readable, client-safe error message.")
    details: list[ValidationIssueOut] | dict[str, Any] | None = Field(
        description=(
            "Sanitized structured details: validation issue list for 422; optional object "
            "extensions for other details; otherwise null."
        ),
    )
    request_id: str = Field(description="Request correlation ID (also returned in X-Request-ID).")


class ErrorEnvelopeOut(BaseModel):
    """REST error response: primary structured envelope plus deprecated detail fallback."""

    error: ErrorInfoOut
    detail: str | list[ValidationIssueOut] | None = Field(
        deprecated=True,
        description="Deprecated backwards-compatible detail field; prefer error.message/details.",
    )


# --- Cash / bank transaction ledger ---


CashTransactionKind = Literal["opening", "deposit", "withdrawal", "interest", "adjustment"]


class CashTransactionCreate(BaseModel):
    kind: CashTransactionKind
    amount_paise: int
    on: date | None = None
    counterparty: str | None = None
    note: str | None = None


class CashTransactionUpdate(BaseModel):
    kind: CashTransactionKind | None = None
    amount_paise: int | None = None
    on: date | None = None
    counterparty: str | None = None
    note: str | None = None


class CashTransactionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    asset_id: int
    kind: str
    on: date
    amount_paise: int
    counterparty: str | None = None
    note: str | None = None


class CashLedgerSummaryOut(BaseModel):
    balance_paise: int
    entries: list[CashTransactionOut]


# --- Credit cards ---


CreditCardStatus = Literal["active", "closed"]
CreditCardBillStatus = Literal["unpaid", "partial", "paid"]


class CreditCardCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    issuer: str | None = Field(default=None, max_length=80)
    last4: str | None = Field(default=None, max_length=4)
    owner: str | None = Field(default=None, max_length=80)
    credit_limit_paise: int | None = Field(default=None, ge=0)
    statement_day: int | None = Field(default=None, ge=1, le=31)
    due_day: int = Field(ge=1, le=31)
    annual_fee_paise: int = Field(default=0, ge=0)
    fee_waiver_spend_paise: int | None = Field(default=None, ge=0)
    fee_renewal_month: int | None = Field(default=None, ge=1, le=12)
    statement_password: str | None = Field(default=None, max_length=256)
    notes: str | None = Field(default=None, max_length=500)
    status: CreditCardStatus = "active"


class CreditCardUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    issuer: str | None = Field(default=None, max_length=80)
    last4: str | None = Field(default=None, max_length=4)
    owner: str | None = Field(default=None, max_length=80)
    credit_limit_paise: int | None = Field(default=None, ge=0)
    statement_day: int | None = Field(default=None, ge=1, le=31)
    due_day: int | None = Field(default=None, ge=1, le=31)
    annual_fee_paise: int | None = Field(default=None, ge=0)
    fee_waiver_spend_paise: int | None = Field(default=None, ge=0)
    fee_renewal_month: int | None = Field(default=None, ge=1, le=12)
    statement_password: str | None = Field(default=None, max_length=256)
    notes: str | None = Field(default=None, max_length=500)
    status: CreditCardStatus | None = None


class CreditCardOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    household_id: int
    name: str
    issuer: str | None = None
    last4: str | None = None
    owner: str | None = None
    credit_limit_paise: int | None = None
    statement_day: int | None = None
    due_day: int
    annual_fee_paise: int
    fee_waiver_spend_paise: int | None = None
    fee_renewal_month: int | None = None
    has_statement_password: bool
    notes: str | None = None
    status: str
    closed_on: date | None = None
    created_at: datetime


class CreditCardStatementPasswordOut(BaseModel):
    statement_password: str | None = None


class CreditCardBillSplitIn(BaseModel):
    member_label: str = Field(min_length=1, max_length=80)
    amount_paise: int = Field(gt=0)
    reimbursed: bool = False
    note: str | None = Field(default=None, max_length=200)


class CreditCardBillSplitUpdate(BaseModel):
    reimbursed: bool


class CreditCardBillSplitOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    bill_id: int
    member_label: str
    amount_paise: int
    reimbursed: bool
    note: str | None = None


class CreditCardBillUpsert(BaseModel):
    statement_date: date | None = None
    due_date: date | None = None
    statement_amount_paise: int = Field(ge=0)
    paid_amount_paise: int | None = Field(default=None, ge=0)
    paid_on: date | None = None
    paid_via_app: str | None = Field(default=None, max_length=80)
    paid_from_asset_id: int | None = None
    status: CreditCardBillStatus | None = None
    note: str | None = Field(default=None, max_length=500)
    splits: list[CreditCardBillSplitIn] = Field(default_factory=list)


class CreditCardBillMarkPaid(BaseModel):
    paid_amount_paise: int = Field(ge=0)
    paid_on: date | None = None
    paid_via_app: str | None = Field(default=None, max_length=80)
    paid_from_asset_id: int | None = None


class CreditCardBillOut(BaseModel):
    id: int
    household_id: int
    credit_card_id: int
    billing_month: str
    statement_date: date | None = None
    due_date: date
    statement_amount_paise: int
    paid_amount_paise: int
    paid_on: date | None = None
    paid_via_app: str | None = None
    paid_from_asset_id: int | None = None
    status: str
    note: str | None = None
    own_pocket_paise: int
    splits: list[CreditCardBillSplitOut]
    created_at: datetime


# --- Expenses & Money Flow ---


ExpenseBucket = Literal["needs", "wants", "loan", "investment", "excluded"]
ExpensePaymentMethod = Literal["upi", "bank", "cash", "credit_card", "debit_card", "other"]
ExpenseSource = Literal["web", "import", "agent"]


class ExpenseCategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    bucket: ExpenseBucket
    color: str | None = Field(default=None, max_length=16)
    monthly_budget_paise: int | None = Field(default=None, ge=0, le=MAX_MONEY_PAISE)
    # When omitted, the service appends the new category after existing ones.
    sort_order: int | None = None


class ExpenseCategoryUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    bucket: ExpenseBucket | None = None
    color: str | None = Field(default=None, max_length=16)
    monthly_budget_paise: int | None = Field(default=None, ge=0, le=MAX_MONEY_PAISE)
    sort_order: int | None = None


class ExpenseCategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    household_id: int
    name: str
    bucket: str
    color: str | None = None
    monthly_budget_paise: int | None = None
    sort_order: int
    created_at: datetime


class ExpenseCreate(BaseModel):
    on: date
    label: str = Field(min_length=1, max_length=200)
    amount_paise: int = Field(gt=0)
    category_id: int | None = None
    owner: str | None = Field(default=None, max_length=80)
    payment_method: ExpensePaymentMethod = "upi"
    asset_id: int | None = None
    credit_card_id: int | None = None
    note: str | None = Field(default=None, max_length=500)
    source: ExpenseSource = "web"
    external_ref: str | None = Field(default=None, max_length=120)


class ExpenseUpdate(BaseModel):
    on: date | None = None
    label: str | None = Field(default=None, min_length=1, max_length=200)
    amount_paise: int | None = Field(default=None, gt=0)
    category_id: int | None = None
    owner: str | None = Field(default=None, max_length=80)
    payment_method: ExpensePaymentMethod | None = None
    asset_id: int | None = None
    credit_card_id: int | None = None
    note: str | None = Field(default=None, max_length=500)


class ExpenseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    household_id: int
    on: date
    label: str
    amount_paise: int
    category_id: int | None = None
    owner: str | None = None
    payment_method: str
    asset_id: int | None = None
    credit_card_id: int | None = None
    note: str | None = None
    source: str
    external_ref: str | None = None
    created_at: datetime


class ExpensePageOut(BaseModel):
    items: list[ExpenseOut]
    next_cursor: str | None = None


class ExpenseCalendarDayOut(BaseModel):
    on: date
    total_paise: int


class ExpenseCalendarTotalsOut(BaseModel):
    days: list[ExpenseCalendarDayOut]


class ExpenseCalendarEntryOut(BaseModel):
    kind: Literal["expense", "loan_payment"]
    id: int
    on: date
    label: str
    amount_paise: int
    owner: str | None
    category_id: int | None
    payment_method: str | None
    credit_card_id: int | None
    note: str | None
    loan_id: int | None


class ExpenseCalendarPageOut(BaseModel):
    items: list[ExpenseCalendarEntryOut]
    next_cursor: str | None = None


# --- Recurring Expenses & Bills ---


RecurringCadence = Literal["monthly", "quarterly", "yearly"]


class RecurringExpenseCreate(BaseModel):
    label: str = Field(min_length=1, max_length=200)
    amount_paise: int = Field(gt=0, le=MAX_MONEY_PAISE)
    category_id: int | None = None
    owner: str | None = Field(default=None, max_length=80)
    payment_method: ExpensePaymentMethod = "upi"
    credit_card_id: int | None = None
    cadence: RecurringCadence = "monthly"
    day_of_month: int = Field(ge=1, le=31)
    next_due_date: date
    note: str | None = Field(default=None, max_length=500)
    active: bool = True


class RecurringExpenseUpdate(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=200)
    amount_paise: int | None = Field(default=None, gt=0, le=MAX_MONEY_PAISE)
    category_id: int | None = None
    owner: str | None = Field(default=None, max_length=80)
    payment_method: ExpensePaymentMethod | None = None
    credit_card_id: int | None = None
    cadence: RecurringCadence | None = None
    day_of_month: int | None = Field(default=None, ge=1, le=31)
    next_due_date: date | None = None
    note: str | None = Field(default=None, max_length=500)
    active: bool | None = None


class RecurringExpenseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    household_id: int
    label: str
    amount_paise: int
    category_id: int | None = None
    owner: str | None = None
    payment_method: ExpensePaymentMethod
    credit_card_id: int | None = None
    cadence: RecurringCadence
    day_of_month: int
    next_due_date: date
    note: str | None = None
    active: bool
    last_logged_on: date | None = None
    created_at: datetime
    updated_at: datetime


class RecurringExpenseLogIn(BaseModel):
    on: date | None = None


class RecurringExpenseLogOut(BaseModel):
    recurring_expense: RecurringExpenseOut
    expense: ExpenseOut


class ExpenseCategorySummaryOut(BaseModel):
    category_id: int | None = None
    name: str
    bucket: str
    color: str | None = None
    amount_paise: int
    count: int
    pct_of_spent: float | None = None


class MoneyFlowSummaryOut(BaseModel):
    month: str | None = None
    scope: Literal["month", "all"]
    owner: str | None = None
    income_paise: int
    needs_paise: int
    wants_paise: int
    spent_paise: int
    insurance_paise: int
    loan_repayment_paise: int
    invested_paise: int
    total_outflow_paise: int
    cash_in_hand_paise: int
    excluded_loan_paise: int
    excluded_investment_paise: int
    excluded_other_paise: int
    expense_count: int
    total_expense_count: int
    needs_pct: float | None = None
    wants_pct: float | None = None
    spent_pct: float | None = None
    insurance_pct: float | None = None
    loan_repayment_pct: float | None = None
    invested_pct: float | None = None
    cash_in_hand_pct: float | None = None
    by_category: list[ExpenseCategorySummaryOut]
    top_categories: list[ExpenseCategorySummaryOut]


GoalStatus = Literal["active", "achieved", "paused", "archived"]
GoalLinkType = Literal["asset", "category"]


class GoalLinkIn(BaseModel):
    link_type: GoalLinkType
    asset_id: int | None = None
    category: AssetCategory | None = None
    allocation_pct: int = Field(default=100, ge=1, le=100)


class GoalCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    target_amount_paise: int = Field(gt=0)
    target_date: date | None = None
    owner: str | None = Field(default=None, max_length=80)
    status: GoalStatus = "active"
    notes: str | None = Field(default=None, max_length=500)
    sort_order: int = 0
    links: list[GoalLinkIn] = Field(default_factory=list, max_length=100)


class GoalUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    target_amount_paise: int | None = Field(default=None, gt=0)
    target_date: date | None = None
    owner: str | None = Field(default=None, max_length=80)
    status: GoalStatus | None = None
    notes: str | None = Field(default=None, max_length=500)
    sort_order: int | None = None
    links: list[GoalLinkIn] | None = Field(default=None, max_length=100)


class GoalLinkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    link_type: str
    asset_id: int | None = None
    category: str | None = None
    allocation_pct: int


class GoalOut(BaseModel):
    id: int
    household_id: int
    name: str
    target_amount_paise: int
    target_date: date | None = None
    owner: str | None = None
    status: str
    notes: str | None = None
    sort_order: int
    links: list[GoalLinkOut]
    current_paise: int
    remaining_paise: int
    progress_pct: float
    months_left: int | None = None
    required_monthly_paise: int | None = None
    past_due: bool
    created_at: datetime
    updated_at: datetime


class GoalBreakdownOut(BaseModel):
    link_id: int
    link_type: str
    asset_id: int | None = None
    asset_name: str | None = None
    category: str | None = None
    allocation_pct: int
    asset_count: int
    scoped_value_paise: int
    contributed_paise: int


class GoalDetailOut(GoalOut):
    breakdown: list[GoalBreakdownOut]


class GoalListOut(BaseModel):
    items: list[GoalOut]
    overlapping_asset_ids: list[int]


class GoalSummaryOut(BaseModel):
    active_goal_count: int
    total_target_paise: int
    total_current_paise: int
    total_remaining_paise: int
    total_required_monthly_paise: int
    funded_pct: float | None = None


BackupConfigSource = Literal["ui", "env", "none"]


class RemoteBackupStatusOut(BaseModel):
    configured: bool
    enabled: bool
    source: BackupConfigSource = "none"
    provider_hint: str
    schedule_time_ist: str
    retention_count: int
    include_media: bool
    last_run_at: str | None = None
    last_status: Literal["ok", "error", "never"] = "never"
    last_error: str | None = None
    last_object_key: str | None = None
    last_size_bytes: int | None = None


class BackupConfigIn(BaseModel):
    enabled: bool = True
    endpoint_url: str = Field(..., min_length=1, max_length=500)
    region: str = Field(default="us-east-1", min_length=1, max_length=64)
    bucket: str = Field(..., min_length=1, max_length=255)
    prefix: str = Field(default="wealth-tracker/backups", max_length=255)
    access_key_id: str = Field(..., min_length=1, max_length=255)
    secret_access_key: str | None = Field(default=None, max_length=512)
    schedule_time_ist: str = Field(
        default="02:00",
        pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$",
    )
    retention_count: int = Field(default=14, ge=1, le=365)
    include_media: bool = True


class BackupConfigOut(BaseModel):
    source: BackupConfigSource = "none"
    enabled: bool = False
    endpoint_url: str | None = None
    region: str = "us-east-1"
    bucket: str | None = None
    prefix: str = "wealth-tracker/backups"
    access_key_id: str | None = None
    has_secret_key: bool = False
    provider_hint: str = "S3-compatible"
    schedule_time_ist: str = "02:00"
    retention_count: int = 14
    include_media: bool = True
    updated_at: datetime | None = None


class BackupTestIn(BaseModel):
    endpoint_url: str | None = Field(default=None, max_length=500)
    region: str | None = Field(default=None, max_length=64)
    bucket: str | None = Field(default=None, max_length=255)
    prefix: str | None = Field(default=None, max_length=255)
    access_key_id: str | None = Field(default=None, max_length=255)
    secret_access_key: str | None = Field(default=None, max_length=512)


class BackupTestOut(BaseModel):
    ok: bool
    provider_hint: str | None = None
    object_count: int | None = None
    error: str | None = None


class RemoteBackupRunOut(RemoteBackupStatusOut):
    uploaded_object_key: str
    uploaded_size_bytes: int
    pruned_count: int = 0


# --- Email / SMS Ingest & Pending Transaction Inbox (issue #494) ---


PendingTransactionSource = Literal["email", "sms"]
PendingTransactionDirection = Literal["debit", "credit"]
PendingTransactionConfidence = Literal["high", "medium", "low"]
PendingTransactionStatus = Literal["pending", "confirmed", "ignored"]
PendingDuplicateMatchKind = Literal["expense", "loan_payment", "recurring_expense"]


class PendingDuplicateMatchOut(BaseModel):
    kind: PendingDuplicateMatchKind
    id: int
    label: str
    amount_paise: int
    delta_paise: int
    match_date: date
    day_diff: int


class PendingTransactionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source: PendingTransactionSource
    bank: str | None = None
    sender: str | None = None
    subject: str | None = None
    occurred_on: date
    direction: PendingTransactionDirection
    amount_paise: int
    merchant: str
    account_hint: str | None = None
    payment_method: str
    suggested_category_id: int | None = None
    confidence: PendingTransactionConfidence
    status: PendingTransactionStatus
    raw_snippet: str | None = None
    linked_expense_id: int | None = None
    linked_income_entry_id: int | None = None
    created_at: datetime
    resolved_at: datetime | None = None
    possible_matches: list[PendingDuplicateMatchOut] = Field(default_factory=list)


class PendingConfirmIn(BaseModel):
    direction: PendingTransactionDirection | None = None
    merchant: str | None = Field(default=None, min_length=1, max_length=200)
    amount_paise: int | None = Field(default=None, gt=0, le=MAX_MONEY_PAISE)
    occurred_on: date | None = None
    category_id: int | None = None
    income_category: str | None = Field(default=None, max_length=40)
    owner: str | None = Field(default=None, max_length=80)
    payment_method: str | None = Field(default=None, max_length=32)
    credit_card_id: int | None = None
    note: str | None = Field(default=None, max_length=500)


class PendingIgnoreAllOut(BaseModel):
    ignored_count: int


class PendingConfirmOut(BaseModel):
    pending: PendingTransactionOut
    expense_id: int | None = None
    income_entry_id: int | None = None


ImapConfigSource = Literal["ui", "env", "none"]


class IngestStatusOut(BaseModel):
    configured: bool
    enabled: bool
    source: ImapConfigSource = "none"
    folder: str
    poll_interval_minutes: int
    last_poll_at: datetime | None = None
    last_status: Literal["ok", "error", "never"] = "never"
    last_error: str | None = None
    last_imported_count: int = 0
    pending_count: int = 0
    sync_in_progress: bool = False
    sync_stage: Literal["idle", "connecting", "parsing", "done", "error"] = "idle"
    sync_total: int = 0
    sync_processed: int = 0
    sync_imported: int = 0
    sync_duplicates: int = 0
    sync_dropped: int = 0
    sync_detail: str | None = None


class ImapConfigOut(BaseModel):
    source: ImapConfigSource = "none"
    enabled: bool = False
    host: str | None = None
    port: int = 993
    username: str | None = None
    has_password: bool = False
    folder: str = "INBOX"
    poll_interval_minutes: int = 15
    lookback_days: int = 7
    sender_allowlist: str | None = None
    updated_at: datetime | None = None


class ImapConfigUpsert(BaseModel):
    enabled: bool = True
    host: str = Field(..., min_length=1, max_length=255)
    port: int = Field(default=993, ge=1, le=65535)
    username: str = Field(..., min_length=1, max_length=255)
    password: str | None = Field(default=None, max_length=512)
    folder: str = Field(default="INBOX", min_length=1, max_length=120)
    poll_interval_minutes: int = Field(default=15, ge=5, le=1440)
    lookback_days: int = Field(default=7, ge=1, le=30)
    sender_allowlist: str | None = Field(default=None, max_length=1000)


class ImapTestIn(BaseModel):
    host: str | None = Field(default=None, max_length=255)
    port: int | None = Field(default=None, ge=1, le=65535)
    username: str | None = Field(default=None, max_length=255)
    password: str | None = Field(default=None, max_length=512)
    folder: str | None = Field(default=None, max_length=120)


class ImapTestOut(BaseModel):
    ok: bool
    message_count: int | None = None
    folder: str | None = None
    error: str | None = None


class IngestPollOut(BaseModel):
    scanned: int
    imported: int
    duplicates: int
    dropped: int
    polled_at: datetime


class IngestMessageIn(BaseModel):
    source: PendingTransactionSource = "sms"
    sender: str | None = Field(default=None, max_length=160)
    subject: str | None = Field(default=None, max_length=240)
    body: str = Field(..., min_length=1, max_length=16384)
    is_html: bool = False
    received_on: date | None = None


class IngestMessageOut(BaseModel):
    status: Literal["queued", "duplicate", "dropped"]
    pending: PendingTransactionOut | None = None


SlmConfigSource = Literal["ui", "env", "none"]


class SlmConfigOut(BaseModel):
    source: SlmConfigSource = "none"
    enabled: bool = False
    base_url: str | None = None
    model: str = "qwen2.5:1.5b"
    has_api_key: bool = False
    timeout_seconds: float = 15.0
    updated_at: datetime | None = None
    last_status: Literal["ok", "error", "never"] = "never"
    last_latency_ms: int | None = None
    last_error: str | None = None
    last_tested_at: datetime | None = None


class SlmConfigUpsert(BaseModel):
    enabled: bool = True
    base_url: str = Field(..., min_length=1, max_length=500)
    model: str = Field(default="qwen2.5:1.5b", min_length=1, max_length=120)
    api_key: str | None = Field(default=None, max_length=512)
    timeout_seconds: float = Field(default=15.0, ge=2.0, le=60.0)


class SlmTestIn(BaseModel):
    base_url: str | None = Field(default=None, max_length=500)
    model: str | None = Field(default=None, max_length=120)
    api_key: str | None = Field(default=None, max_length=512)
    timeout_seconds: float | None = Field(default=None, ge=2.0, le=60.0)


class SlmTestSampleOut(BaseModel):
    direction: PendingTransactionDirection
    amount_paise: int
    merchant: str
    bank: str | None = None
    account_hint: str | None = None
    payment_method: str
    occurred_on: date


class SlmTestOut(BaseModel):
    ok: bool
    latency_ms: int | None = None
    model: str | None = None
    sample_parsed: SlmTestSampleOut | None = None
    error: str | None = None


