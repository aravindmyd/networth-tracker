"""Household CSV import for ledger, reference and history modules.

Supported modules are ``assets``, ``valuations``, ``loans``, ``loan_payments``, ``insurance``,
``premiums``, ``income``, ``owners``, ``expenses``, ``credit_cards``, ``credit_card_bills``,
``goals``, ``business_transactions``, ``investment_transactions``, ``snapshots`` and
``custom_views``. Each module has a downloadable, quoted CSV template whose headers follow the
REST schemas and CSV export naming. Parsing is strict: UTF-8 (optional BOM), exact headers
(unknown/duplicate headers rejected), no NUL bytes, balanced quotes, integer paise amounts, ISO
dates and JSON-encoded nested fields. Empty lines are ignored; short or trailing rows are
reported with row numbers.

Preview/dry-run performs the same parsing and domain validation as commit inside a rolled-back
savepoint and never persists rows or audit events. Commit runs every row in one transaction;
any row error rolls the whole import back. Family members referenced by owner/owner_allocations
must already exist in the household. History rows reference exactly one existing parent in the
current household by its unique ``*_name`` (an unknown, cross-household or ambiguous duplicate
name is rejected). Assets, loans, insurance policies, owners, ledger transactions and goals are
validated through the existing services; income rows upsert by ``(month, owner)``, goals upsert
by case-insensitive name with full link replacement, snapshots upsert by month (locked months
are skipped), and custom views skip existing case-insensitive names.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.domain.amortization import MAX_LOAN_TENURE_MONTHS
from wealthtracker.domain.dates import business_today
from wealthtracker.domain.units_nav import (
    UnitsNavError,
    compute_units_nav_value_paise,
    format_decimal_plain,
    is_units_nav_category,
    parse_units_nav_pair,
)
from wealthtracker.models import (
    Asset,
    CreditCard,
    CustomView,
    Expense,
    ExpenseCategory,
    Goal,
    IncomeRecord,
    InsurancePolicy,
    Loan,
    MonthlySnapshot,
)
from wealthtracker.schemas import (
    AssetCategory,
    AssetCreate,
    BusinessTransactionCreate,
    CreditCardCreate,
    CsvImportIssue,
    CsvImportResult,
    CustomViewCreate,
    GoalCreate,
    GoalLinkIn,
    GoalUpdate,
    InvestmentTransactionCreate,
    LoanCreate,
    LoanType,
    OwnerCreate,
    PaymentCreate,
    PolicyCreate,
    PremiumCreate,
    PrepaymentCreate,
    UnitsNavUpdate,
    ValuationCreate,
)
from wealthtracker.services import accounts as accounts_service
from wealthtracker.services import assets as assets_service
from wealthtracker.services import credit_cards as credit_cards_service
from wealthtracker.services import expenses as expenses_service
from wealthtracker.services import goals as goals_service
from wealthtracker.services import income as income_service
from wealthtracker.services import insurance as insurance_service
from wealthtracker.services import investments as investments_service
from wealthtracker.services import loans as loans_service
from wealthtracker.services import views as views_service
from wealthtracker.services.accounts import resolve_owner_name
from wealthtracker.services.audit import record_activity
from wealthtracker.services.errors import DomainError, NotFoundError

CSV_IMPORT_MODULES = (
    "assets",
    "valuations",
    "loans",
    "loan_payments",
    "insurance",
    "premiums",
    "income",
    "owners",
    "expenses",
    "credit_cards",
    "credit_card_bills",
    "goals",
    "business_transactions",
    "investment_transactions",
    "snapshots",
    "custom_views",
)
MAX_CSV_IMPORT_ROWS = 5_000
MAX_CSV_FIELDS_PER_ROW = 64
MAX_JSON_NESTING_DEPTH = 32
MAX_CSV_SCHEDULE_LINES = 50_000
INT64_MAX = 2**63 - 1
_MAX_ECHO_LENGTH = 60

CSV_IMPORT_HEADERS: dict[str, list[str]] = {
    "assets": [
        "category",
        "name",
        "owner_allocations",
        "acquired_on",
        "invested_paise",
        "current_value_paise",
        "monthly_investment_paise",
        "units",
        "nav_paise",
        "valuation_on",
        "notes",
        "details",
    ],
    "valuations": ["asset_name", "on", "value_paise", "source", "note"],
    "loans": [
        "type",
        "name",
        "lender",
        "owner",
        "principal_paise",
        "annual_rate_pct",
        "tenure_months",
        "emi_paise",
        "first_due_on",
        "start_on",
        "maturity_on",
        "opening_paid_instalments",
        "collateral",
    ],
    "loan_payments": [
        "loan_name",
        "on",
        "amount_paise",
        "principal_paise",
        "interest_paise",
        "fees_paise",
        "mode",
        "note",
        "is_prepayment",
    ],
    "insurance": [
        "category",
        "name",
        "owner",
        "insurer",
        "policy_no",
        "covered",
        "sum_insured_paise",
        "premium_paise",
        "frequency",
        "due_rule",
        "next_due_on",
    ],
    "premiums": ["policy_name", "on", "amount_paise", "period_covered", "note"],
    "income": ["month", "owner", "take_home_paise"],
    "owners": ["name", "active"],
    "expenses": [
        "on",
        "label",
        "amount_paise",
        "category",
        "owner",
        "payment_method",
        "asset_name",
        "credit_card_name",
        "note",
        "external_ref",
    ],
    "credit_cards": [
        "name",
        "issuer",
        "last4",
        "owner",
        "credit_limit_paise",
        "statement_day",
        "due_day",
        "annual_fee_paise",
        "fee_waiver_spend_paise",
        "fee_renewal_month",
        "notes",
        "status",
        "closed_on",
    ],
    "credit_card_bills": [
        "card_name",
        "billing_month",
        "statement_date",
        "due_date",
        "statement_amount_paise",
        "paid_amount_paise",
        "paid_on",
        "paid_via_app",
        "note",
    ],
    "goals": [
        "name",
        "target_amount_paise",
        "target_date",
        "owner",
        "status",
        "notes",
        "sort_order",
        "links",
    ],
    "business_transactions": [
        "asset_name",
        "kind",
        "owner",
        "on",
        "amount_paise",
        "reinvested_paise",
        "note",
    ],
    "investment_transactions": [
        "asset_name",
        "kind",
        "on",
        "amount_paise",
        "units",
        "nav_paise",
        "note",
    ],
    "snapshots": [
        "month",
        "source",
        "assets_paise",
        "liabilities_paise",
        "net_worth_paise",
        "invested_paise",
        "note",
        "locked",
    ],
    "custom_views": ["name", "members"],
}

CSV_IMPORT_REQUIRED_COLUMNS: dict[str, tuple[str, ...]] = {
    "assets": ("category", "name"),
    "valuations": ("asset_name", "value_paise"),
    "loans": ("name", "principal_paise"),
    "loan_payments": ("loan_name", "amount_paise"),
    "insurance": ("name",),
    "premiums": ("policy_name", "amount_paise"),
    "income": ("month", "take_home_paise"),
    "owners": ("name",),
    "expenses": ("on", "label", "amount_paise"),
    "credit_cards": ("name", "due_day"),
    "credit_card_bills": ("card_name", "billing_month", "statement_amount_paise"),
    "goals": ("name", "target_amount_paise"),
    "business_transactions": ("asset_name", "kind", "amount_paise"),
    "investment_transactions": ("asset_name", "kind", "amount_paise"),
    "snapshots": ("month", "assets_paise", "liabilities_paise"),
    "custom_views": ("name", "members"),
}

CSV_IMPORT_COUNT_KEYS = {
    "assets": "assets",
    "valuations": "valuations",
    "loans": "loans",
    "loan_payments": "loan_payments",
    "insurance": "insurance_policies",
    "premiums": "premium_payments",
    "income": "income_records",
    "owners": "owners",
    "expenses": "expenses",
    "credit_cards": "credit_cards",
    "credit_card_bills": "credit_card_bills",
    "goals": "goals",
    "business_transactions": "business_transactions",
    "investment_transactions": "investment_transactions",
    "snapshots": "snapshots",
    "custom_views": "custom_views",
}

_MONTH_RE = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$", re.ASCII)
_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$", re.ASCII)
_INT_RE = re.compile(r"^[+-]?[0-9]+$", re.ASCII)
_RATE_RE = re.compile(r"^[+-]?(?:[0-9]{1,4}(?:\.[0-9]{1,8})?|\.[0-9]{1,8})$", re.ASCII)
_POLICY_CATEGORIES = {"life", "health", "vehicle", "other"}
_POLICY_FREQUENCIES = {
    "monthly",
    "quarterly",
    "half_yearly",
    "semi_annual",
    "annual",
    "yearly",
    "biennial",
    "triennial",
}
_LAST4_CSV_RE = re.compile(r"^[0-9]{4}$", re.ASCII)
_CARD_STATUSES = {"active", "closed"}
_GOAL_STATUSES = {"active", "achieved", "paused", "archived"}
_BUSINESS_KINDS = {"investment", "profit", "capital_withdrawal"}
_INVESTMENT_KINDS = {"investment", "redemption", "value_update"}
_MAX_GOAL_LINKS = 100
_MAX_VIEW_MEMBERS = 100
_MAX_ERRORS_IN_DETAIL = 8

Problem = tuple[str | None, str]


class _RowFailure(Exception):
    def __init__(self, column: str | None, message: str) -> None:
        super().__init__(message)
        self.column = column
        self.message = message


def template_csv(module: str) -> str:
    """Return a headers-only, fully quoted CSV template for a supported module."""
    if module not in CSV_IMPORT_MODULES:
        raise NotFoundError("unknown import module")
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, quoting=csv.QUOTE_ALL, lineterminator="\n")
    writer.writerow(CSV_IMPORT_HEADERS[module])
    return buffer.getvalue()


def _short(value: str, limit: int = _MAX_ECHO_LENGTH) -> str:
    return value if len(value) <= limit else value[:limit] + "..."


def _reject_json_constant(value: str) -> Any:
    raise ValueError(f"invalid JSON constant {value}")


def _required_text(raw: dict[str, str], column: str, problems: list[Problem]) -> str:
    value = raw.get(column, "").strip()
    if not value:
        problems.append((column, "is required"))
    return value


def _optional_text(raw: dict[str, str], column: str) -> str | None:
    value = raw.get(column, "").strip()
    return value or None


def _check_length(value: str | None, column: str, max_len: int, problems: list[Problem]) -> None:
    if value is not None and len(value) > max_len:
        problems.append((column, f"must be at most {max_len} characters"))


def _parse_int(
    raw: dict[str, str],
    column: str,
    problems: list[Problem],
    *,
    required: bool = False,
    default: int | None = None,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int | None:
    text = raw.get(column, "").strip()
    if not text:
        if required:
            problems.append((column, "is required"))
            return None
        return default
    if not _INT_RE.fullmatch(text):
        problems.append((column, "must be an integer"))
        return None
    if len(text.lstrip("+-")) > 19:
        problems.append((column, "is too large"))
        return None
    try:
        value = int(text)
    except ValueError:
        problems.append((column, "must be an integer"))
        return None
    if minimum is not None and value < minimum:
        message = "cannot be negative" if minimum == 0 else f"must be at least {minimum}"
        problems.append((column, message))
        return None
    if maximum is not None and value > maximum:
        problems.append((column, f"must be at most {maximum}"))
        return None
    return value


def _parse_bool(
    raw: dict[str, str], column: str, problems: list[Problem], *, default: bool
) -> bool:
    text = raw.get(column, "").strip()
    if not text:
        return default
    if text == "true":
        return True
    if text == "false":
        return False
    problems.append((column, "must be true or false"))
    return default


def _parse_positive_int(
    raw: dict[str, str],
    column: str,
    problems: list[Problem],
    *,
    required: bool = False,
    default: int | None = None,
) -> int | None:
    value = _parse_int(
        raw,
        column,
        problems,
        required=required,
        default=default,
        minimum=0,
        maximum=INT64_MAX,
    )
    if value == 0:
        problems.append((column, "must be positive"))
        return None
    return value


def _parse_date(raw: dict[str, str], column: str, problems: list[Problem]) -> date | None:
    text = raw.get(column, "").strip()
    if not text:
        return None
    if not _DATE_RE.fullmatch(text):
        problems.append((column, "must be an ISO date (YYYY-MM-DD)"))
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        problems.append((column, "must be an ISO date (YYYY-MM-DD)"))
        return None


def _parse_rate(raw: dict[str, str], column: str, problems: list[Problem]) -> str:
    text = raw.get(column, "").strip()
    if not text:
        return "0"
    if not _RATE_RE.fullmatch(text):
        problems.append((column, "must be a number"))
        return "0"
    try:
        value = Decimal(text)
    except InvalidOperation:
        problems.append((column, "must be a number"))
        return "0"
    if not value.is_finite():
        problems.append((column, "must be a finite number"))
        return "0"
    if value < 0 or value > 1000:
        problems.append((column, "must be between 0 and 1000"))
        return "0"
    return text


def _json_within_depth(text: str, max_depth: int) -> bool:
    depth = 0
    in_string = False
    escaped = False
    for char in text:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char in "[{":
            depth += 1
            if depth > max_depth:
                return False
        elif char in "]}" and depth > 0:
            depth -= 1
    return True


def _json_numbers_finite(value: Any) -> bool:
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, dict):
        return all(_json_numbers_finite(item) for item in value.values())
    if isinstance(value, list):
        return all(_json_numbers_finite(item) for item in value)
    return True


def _parse_json_object(raw: dict[str, str], column: str, problems: list[Problem]) -> dict[str, Any]:
    text = raw.get(column, "").strip()
    if not text:
        return {}
    if not _json_within_depth(text, MAX_JSON_NESTING_DEPTH):
        problems.append(
            (column, f"JSON nesting is too deep (max {MAX_JSON_NESTING_DEPTH})")
        )
        return {}
    try:
        parsed = json.loads(text, parse_constant=_reject_json_constant)
    except RecursionError:
        problems.append(
            (column, f"JSON nesting is too deep (max {MAX_JSON_NESTING_DEPTH})")
        )
        return {}
    except (json.JSONDecodeError, ValueError):
        problems.append((column, "must be a valid JSON object"))
        return {}
    if not isinstance(parsed, dict):
        problems.append((column, "must be a JSON object"))
        return {}
    if not _json_numbers_finite(parsed):
        problems.append((column, "must contain only finite numbers"))
        return {}
    return parsed


def _parse_json_array(raw: dict[str, str], column: str, problems: list[Problem]) -> list[Any]:
    text = raw.get(column, "").strip()
    if not text:
        return []
    if not _json_within_depth(text, MAX_JSON_NESTING_DEPTH):
        problems.append(
            (column, f"JSON nesting is too deep (max {MAX_JSON_NESTING_DEPTH})")
        )
        return []
    try:
        parsed = json.loads(text, parse_constant=_reject_json_constant)
    except RecursionError:
        problems.append(
            (column, f"JSON nesting is too deep (max {MAX_JSON_NESTING_DEPTH})")
        )
        return []
    except (json.JSONDecodeError, ValueError):
        problems.append((column, "must be a valid JSON array"))
        return []
    if not isinstance(parsed, list):
        problems.append((column, "must be a JSON array"))
        return []
    if not _json_numbers_finite(parsed):
        problems.append((column, "must contain only finite numbers"))
        return []
    return parsed


def _validation_problems(exc: ValidationError) -> list[Problem]:
    problems: list[Problem] = []
    for error in exc.errors():
        loc = error.get("loc") or ()
        column = str(loc[0]) if loc else None
        message = str(error.get("msg") or "invalid value")
        if len(loc) > 1:
            message = f"{'.'.join(_short(str(part), 40) for part in loc[1:])}: {message}"
        problems.append((column, _short(message, 300)))
    return problems


def _prepare_asset(
    raw: dict[str, str], household_id: int
) -> tuple[dict[str, Any] | None, list[Problem]]:
    problems: list[Problem] = []
    category = _required_text(raw, "category", problems)
    _check_length(category, "category", 40, problems)
    if category:
        try:
            AssetCategory(category)
        except ValueError:
            problems.append(("category", f"unknown asset category {_short(category)!r}"))
    name = _required_text(raw, "name", problems)
    _check_length(name, "name", 160, problems)
    allocations = _parse_json_object(raw, "owner_allocations", problems)
    if len(allocations) > 100:
        problems.append(("owner_allocations", "too many owner allocations (max 100)"))
    shares_valid = True
    share_total = 0
    for owner_name, share in allocations.items():
        owner_text = str(owner_name).strip()
        if not owner_text:
            problems.append(("owner_allocations", "owner names must be non-empty"))
        elif len(owner_text) > 80:
            problems.append(
                ("owner_allocations", f"{_short(owner_text)}: owner name is too long (max 80)")
            )
        if isinstance(share, bool) or not isinstance(share, int):
            shares_valid = False
            problems.append(
                (
                    "owner_allocations",
                    f"{_short(owner_text)}: share must be an integer percentage",
                )
            )
        elif share < 0 or share > 100:
            shares_valid = False
            problems.append(
                (
                    "owner_allocations",
                    f"{_short(owner_text)}: share must be between 0 and 100",
                )
            )
        elif share == 0:
            shares_valid = False
            problems.append(
                (
                    "owner_allocations",
                    f"{_short(owner_text)}: share must be greater than 0",
                )
            )
        else:
            share_total += share
    if allocations and shares_valid and share_total != 100:
        problems.append(
            ("owner_allocations", f"owner shares must total 100% (got {share_total}%)")
        )
    acquired_on = _parse_date(raw, "acquired_on", problems)
    invested = _parse_int(
        raw, "invested_paise", problems, default=0, minimum=0, maximum=INT64_MAX
    )
    current = _parse_int(
        raw, "current_value_paise", problems, default=0, minimum=0, maximum=INT64_MAX
    )
    monthly = _parse_int(
        raw,
        "monthly_investment_paise",
        problems,
        default=0,
        minimum=0,
        maximum=INT64_MAX,
    )
    units = _optional_text(raw, "units")
    nav_paise = _optional_text(raw, "nav_paise")
    valuation_on = _parse_date(raw, "valuation_on", problems)
    notes = _optional_text(raw, "notes")
    _check_length(notes, "notes", 1000, problems)
    details = _parse_json_object(raw, "details", problems)
    if problems:
        return None, problems
    try:
        payload = AssetCreate(
            household_id=household_id,
            category=category,
            name=name,
            owner_allocations=allocations,
            acquired_on=acquired_on,
            invested_paise=invested or 0,
            current_value_paise=current or 0,
            monthly_investment_paise=monthly or 0,
            units=units,
            nav_paise=nav_paise,
            valuation_on=valuation_on,
            notes=notes,
            details=details,
        )
    except ValidationError as exc:
        return None, _validation_problems(exc)
    return {"payload": payload}, []


def _prepare_loan(
    raw: dict[str, str], household_id: int
) -> tuple[dict[str, Any] | None, list[Problem]]:
    problems: list[Problem] = []
    loan_type = _optional_text(raw, "type") or "personal"
    _check_length(loan_type, "type", 20, problems)
    try:
        LoanType(loan_type)
    except ValueError:
        problems.append(("type", f"unknown loan type {_short(loan_type)!r}"))
    name = _required_text(raw, "name", problems)
    _check_length(name, "name", 160, problems)
    lender = _optional_text(raw, "lender")
    _check_length(lender, "lender", 160, problems)
    owner = _optional_text(raw, "owner")
    _check_length(owner, "owner", 80, problems)
    principal = _parse_int(
        raw, "principal_paise", problems, required=True, minimum=0, maximum=INT64_MAX
    )
    rate = _parse_rate(raw, "annual_rate_pct", problems)
    tenure = _parse_int(
        raw,
        "tenure_months",
        problems,
        default=0,
        minimum=0,
        maximum=MAX_LOAN_TENURE_MONTHS,
    )
    emi = _parse_int(
        raw, "emi_paise", problems, default=None, minimum=0, maximum=INT64_MAX
    )
    first_due_on = _parse_date(raw, "first_due_on", problems)
    start_on = _parse_date(raw, "start_on", problems)
    maturity_on = _parse_date(raw, "maturity_on", problems)
    opening_paid = _parse_int(
        raw,
        "opening_paid_instalments",
        problems,
        default=None,
        minimum=0,
        maximum=MAX_LOAN_TENURE_MONTHS,
    )
    collateral = _parse_json_object(raw, "collateral", problems)
    if problems:
        return None, problems
    try:
        payload = LoanCreate(
            household_id=household_id,
            type=loan_type,
            name=name,
            lender=lender,
            owner=owner,
            principal_paise=principal if principal is not None else 0,
            annual_rate_pct=rate,
            tenure_months=tenure or 0,
            emi_paise=emi,
            first_due_on=first_due_on,
            start_on=start_on,
            maturity_on=maturity_on,
            opening_paid_instalments=opening_paid,
            collateral=collateral,
        )
    except ValidationError as exc:
        return None, _validation_problems(exc)
    return {"payload": payload}, []


def _prepare_policy(
    raw: dict[str, str], household_id: int
) -> tuple[dict[str, Any] | None, list[Problem]]:
    problems: list[Problem] = []
    category = _optional_text(raw, "category") or "life"
    _check_length(category, "category", 20, problems)
    if category not in _POLICY_CATEGORIES:
        problems.append(("category", "must be one of: life, health, vehicle, other"))
    name = _required_text(raw, "name", problems)
    _check_length(name, "name", 160, problems)
    owner = _optional_text(raw, "owner")
    _check_length(owner, "owner", 80, problems)
    insurer = _optional_text(raw, "insurer")
    _check_length(insurer, "insurer", 160, problems)
    policy_no = _optional_text(raw, "policy_no")
    _check_length(policy_no, "policy_no", 120, problems)
    covered = _optional_text(raw, "covered")
    _check_length(covered, "covered", 200, problems)
    sum_insured = _parse_int(
        raw, "sum_insured_paise", problems, default=None, minimum=0, maximum=INT64_MAX
    )
    premium = _parse_int(
        raw, "premium_paise", problems, default=0, minimum=0, maximum=INT64_MAX
    )
    frequency = _optional_text(raw, "frequency") or "annual"
    _check_length(frequency, "frequency", 20, problems)
    if frequency not in _POLICY_FREQUENCIES:
        problems.append(
            (
                "frequency",
                "must be one of: monthly, quarterly, half_yearly, semi_annual, annual, yearly, "
                "biennial, triennial",
            )
        )
    due_rule = _parse_json_object(raw, "due_rule", problems)
    next_due_on = _parse_date(raw, "next_due_on", problems)
    if problems:
        return None, problems
    try:
        payload = PolicyCreate(
            household_id=household_id,
            category=category,
            name=name,
            owner=owner,
            insurer=insurer,
            policy_no=policy_no,
            covered=covered,
            sum_insured_paise=sum_insured,
            premium_paise=premium or 0,
            frequency=frequency,
            due_rule=due_rule,
            next_due_on=next_due_on,
        )
    except ValidationError as exc:
        return None, _validation_problems(exc)
    return {"payload": payload}, []


def _prepare_income(
    raw: dict[str, str], household_id: int  # noqa: ARG001 (uniform dispatcher signature)
) -> tuple[dict[str, Any] | None, list[Problem]]:
    problems: list[Problem] = []
    month = _required_text(raw, "month", problems)
    if month and not _MONTH_RE.fullmatch(month):
        problems.append(("month", "must be in YYYY-MM format"))
    owner = _optional_text(raw, "owner")
    _check_length(owner, "owner", 80, problems)
    take_home = _parse_int(
        raw, "take_home_paise", problems, required=True, minimum=0, maximum=INT64_MAX
    )
    if problems:
        return None, problems
    return {"month": month, "owner": owner, "take_home_paise": take_home or 0}, []


def _prepare_owner(
    raw: dict[str, str], household_id: int  # noqa: ARG001 (uniform dispatcher signature)
) -> tuple[dict[str, Any] | None, list[Problem]]:
    problems: list[Problem] = []
    name = _required_text(raw, "name", problems)
    _check_length(name, "name", 80, problems)
    active = _parse_bool(raw, "active", problems, default=True)
    if problems:
        return None, problems
    return {"name": name, "active": active}, []


def _prepare_valuation(
    raw: dict[str, str], household_id: int  # noqa: ARG001 (uniform dispatcher signature)
) -> tuple[dict[str, Any] | None, list[Problem]]:
    problems: list[Problem] = []
    asset_name = _required_text(raw, "asset_name", problems)
    _check_length(asset_name, "asset_name", 160, problems)
    on_date = _parse_date(raw, "on", problems)
    value_paise = _parse_int(
        raw, "value_paise", problems, required=True, minimum=0, maximum=INT64_MAX
    )
    source = _optional_text(raw, "source") or "manual"
    _check_length(source, "source", 20, problems)
    note = _optional_text(raw, "note")
    _check_length(note, "note", 500, problems)
    if problems:
        return None, problems
    payload = ValuationCreate(
        value_paise=value_paise if value_paise is not None else 0,
        on=on_date,
        source=source,
        note=note,
    )
    return {"asset_name": asset_name, "payload": payload}, []


def _prepare_loan_payment(
    raw: dict[str, str], household_id: int  # noqa: ARG001 (uniform dispatcher signature)
) -> tuple[dict[str, Any] | None, list[Problem]]:
    problems: list[Problem] = []
    loan_name = _required_text(raw, "loan_name", problems)
    _check_length(loan_name, "loan_name", 160, problems)
    on_date = _parse_date(raw, "on", problems)
    amount = _parse_positive_int(raw, "amount_paise", problems, required=True)
    principal_text = raw.get("principal_paise", "").strip()
    interest_text = raw.get("interest_paise", "").strip()
    principal = _parse_int(
        raw, "principal_paise", problems, default=None, minimum=0, maximum=INT64_MAX
    )
    interest = _parse_int(
        raw, "interest_paise", problems, default=None, minimum=0, maximum=INT64_MAX
    )
    if bool(principal_text) != bool(interest_text):
        missing = "interest_paise" if principal_text else "principal_paise"
        problems.append(
            (missing, "principal_paise and interest_paise must be provided together")
        )
    fees = _parse_int(
        raw, "fees_paise", problems, default=0, minimum=0, maximum=INT64_MAX
    )
    mode = _optional_text(raw, "mode")
    _check_length(mode, "mode", 40, problems)
    note = _optional_text(raw, "note")
    _check_length(note, "note", 500, problems)
    is_prepayment = _parse_bool(raw, "is_prepayment", problems, default=False)
    if (
        amount is not None
        and principal is not None
        and interest is not None
    ):
        if principal + interest > amount:
            problems.append(
                (
                    "principal_paise",
                    "principal_paise + interest_paise cannot exceed amount_paise",
                )
            )
        elif principal + interest < amount:
            problems.append(
                (
                    "principal_paise",
                    "principal_paise + interest_paise must equal amount_paise",
                )
            )
    if problems:
        return None, problems
    return {
        "loan_name": loan_name,
        "on": on_date,
        "amount_paise": amount,
        "principal_paise": principal,
        "interest_paise": interest,
        "fees_paise": fees or 0,
        "mode": mode,
        "note": note,
        "is_prepayment": is_prepayment,
    }, []


def _prepare_premium(
    raw: dict[str, str], household_id: int  # noqa: ARG001 (uniform dispatcher signature)
) -> tuple[dict[str, Any] | None, list[Problem]]:
    problems: list[Problem] = []
    policy_name = _required_text(raw, "policy_name", problems)
    _check_length(policy_name, "policy_name", 160, problems)
    on_date = _parse_date(raw, "on", problems)
    amount = _parse_positive_int(raw, "amount_paise", problems, required=True)
    period_covered = _optional_text(raw, "period_covered")
    _check_length(period_covered, "period_covered", 120, problems)
    note = _optional_text(raw, "note")
    _check_length(note, "note", 500, problems)
    if problems:
        return None, problems
    payload = PremiumCreate(
        amount_paise=amount if amount is not None else 0,
        on=on_date,
        period_covered=period_covered,
        note=note,
    )
    return {"policy_name": policy_name, "payload": payload}, []


def _prepare_expense(
    raw: dict[str, str], household_id: int  # noqa: ARG001 (uniform dispatcher signature)
) -> tuple[dict[str, Any] | None, list[Problem]]:
    problems: list[Problem] = []
    on_text = _required_text(raw, "on", problems)
    on_date = _parse_date(raw, "on", problems) if on_text else None
    label = _required_text(raw, "label", problems)
    _check_length(label, "label", 200, problems)
    amount = _parse_positive_int(raw, "amount_paise", problems, required=True)
    category = _optional_text(raw, "category")
    _check_length(category, "category", 80, problems)
    owner = _optional_text(raw, "owner")
    _check_length(owner, "owner", 80, problems)
    payment_method = raw.get("payment_method", "").strip().lower() or "upi"
    if payment_method not in expenses_service.VALID_PAYMENT_METHODS:
        allowed = ", ".join(sorted(expenses_service.VALID_PAYMENT_METHODS))
        problems.append(("payment_method", f"must be one of: {allowed}"))
    asset_name = _optional_text(raw, "asset_name")
    _check_length(asset_name, "asset_name", 160, problems)
    credit_card_name = _optional_text(raw, "credit_card_name")
    _check_length(credit_card_name, "credit_card_name", 120, problems)
    note = _optional_text(raw, "note")
    _check_length(note, "note", 500, problems)
    external_ref = _optional_text(raw, "external_ref")
    _check_length(external_ref, "external_ref", 120, problems)
    if problems:
        return None, problems
    return {
        "on": on_date,
        "label": label,
        "amount_paise": amount,
        "category": category,
        "owner": owner,
        "payment_method": payment_method,
        "asset_name": asset_name,
        "credit_card_name": credit_card_name,
        "note": note,
        "external_ref": external_ref,
    }, []


def _prepare_credit_card(
    raw: dict[str, str], household_id: int  # noqa: ARG001 (uniform dispatcher signature)
) -> tuple[dict[str, Any] | None, list[Problem]]:
    problems: list[Problem] = []
    name = _required_text(raw, "name", problems)
    _check_length(name, "name", 120, problems)
    issuer = _optional_text(raw, "issuer")
    _check_length(issuer, "issuer", 80, problems)
    last4 = _optional_text(raw, "last4")
    if last4 is not None and not _LAST4_CSV_RE.fullmatch(last4):
        problems.append(("last4", "must be exactly 4 digits"))
    owner = _optional_text(raw, "owner")
    _check_length(owner, "owner", 80, problems)
    credit_limit = _parse_int(
        raw, "credit_limit_paise", problems, default=None, minimum=0, maximum=INT64_MAX
    )
    statement_day = _parse_int(
        raw, "statement_day", problems, default=None, minimum=1, maximum=31
    )
    due_day = _parse_int(raw, "due_day", problems, required=True, minimum=1, maximum=31)
    annual_fee = _parse_int(
        raw, "annual_fee_paise", problems, default=0, minimum=0, maximum=INT64_MAX
    )
    fee_waiver = _parse_int(
        raw, "fee_waiver_spend_paise", problems, default=None, minimum=0, maximum=INT64_MAX
    )
    fee_renewal = _parse_int(
        raw, "fee_renewal_month", problems, default=None, minimum=1, maximum=12
    )
    notes = _optional_text(raw, "notes")
    _check_length(notes, "notes", 500, problems)
    status = _optional_text(raw, "status") or "active"
    if status not in _CARD_STATUSES:
        problems.append(("status", "must be one of: active, closed"))
    closed_on = _parse_date(raw, "closed_on", problems)
    if closed_on is not None and status != "closed":
        problems.append(("closed_on", "only closed cards can set closed_on"))
    if problems:
        return None, problems
    try:
        payload = CreditCardCreate(
            name=name,
            issuer=issuer,
            last4=last4,
            owner=owner,
            credit_limit_paise=credit_limit,
            statement_day=statement_day,
            due_day=due_day if due_day is not None else 0,
            annual_fee_paise=annual_fee or 0,
            fee_waiver_spend_paise=fee_waiver,
            fee_renewal_month=fee_renewal,
            notes=notes,
            status=status,
        )
    except ValidationError as exc:
        return None, _validation_problems(exc)
    return {"payload": payload, "closed_on": closed_on}, []


def _prepare_credit_card_bill(
    raw: dict[str, str], household_id: int  # noqa: ARG001 (uniform dispatcher signature)
) -> tuple[dict[str, Any] | None, list[Problem]]:
    problems: list[Problem] = []
    card_name = _required_text(raw, "card_name", problems)
    _check_length(card_name, "card_name", 120, problems)
    billing_month = _required_text(raw, "billing_month", problems)
    if billing_month and not _MONTH_RE.fullmatch(billing_month):
        problems.append(("billing_month", "must be in YYYY-MM format"))
    statement_date = _parse_date(raw, "statement_date", problems)
    due_date = _parse_date(raw, "due_date", problems)
    statement_amount = _parse_int(
        raw, "statement_amount_paise", problems, required=True, minimum=0, maximum=INT64_MAX
    )
    paid_amount = _parse_int(
        raw, "paid_amount_paise", problems, default=0, minimum=0, maximum=INT64_MAX
    )
    paid_on = _parse_date(raw, "paid_on", problems)
    paid_via_app = _optional_text(raw, "paid_via_app")
    _check_length(paid_via_app, "paid_via_app", 80, problems)
    note = _optional_text(raw, "note")
    _check_length(note, "note", 500, problems)
    if problems:
        return None, problems
    return {
        "card_name": card_name,
        "billing_month": billing_month,
        "statement_date": statement_date,
        "due_date": due_date,
        "statement_amount_paise": statement_amount or 0,
        "paid_amount_paise": paid_amount or 0,
        "paid_on": paid_on,
        "paid_via_app": paid_via_app,
        "note": note,
    }, []


def _parse_goal_links(
    raw: dict[str, str], problems: list[Problem]
) -> list[dict[str, Any]]:
    items = _parse_json_array(raw, "links", problems)
    if not items:
        return []
    if len(items) > _MAX_GOAL_LINKS:
        problems.append(("links", f"too many links (max {_MAX_GOAL_LINKS})"))
    allowed_keys = {"link_type", "asset_id", "asset_name", "category", "allocation_pct"}
    links: list[dict[str, Any]] = []
    seen_assets: set[int] = set()
    seen_asset_names: set[str] = set()
    seen_categories: set[str] = set()
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            problems.append(("links", f"link {index} must be a JSON object"))
            continue
        unknown = sorted(str(key) for key in item if key not in allowed_keys)
        if unknown:
            problems.append(
                ("links", f"link {index} has unknown key(s): {', '.join(unknown)}")
            )
            continue
        allocation_raw = item.get("allocation_pct", 100)
        if isinstance(allocation_raw, bool) or not isinstance(allocation_raw, int):
            problems.append(
                ("links", f"link {index}: allocation_pct must be an integer")
            )
            allocation_pct = 100
        elif not 1 <= allocation_raw <= 100:
            problems.append(
                ("links", f"link {index}: allocation_pct must be between 1 and 100")
            )
            allocation_pct = 100
        else:
            allocation_pct = allocation_raw

        raw_category = item.get("category")
        raw_asset_name = item.get("asset_name")
        raw_asset_id = item.get("asset_id")
        raw_link_type = item.get("link_type")
        category_text: str | None = None
        asset_name_text: str | None = None
        asset_id_value: int | None = None
        if raw_category is not None:
            if not isinstance(raw_category, str):
                problems.append(("links", f"link {index}: category must be a string"))
            else:
                category_text = raw_category.strip() or None
        if raw_asset_name is not None:
            if not isinstance(raw_asset_name, str):
                problems.append(
                    ("links", f"link {index}: asset_name must be a string")
                )
            else:
                asset_name_text = raw_asset_name.strip() or None
        if raw_asset_id is not None:
            if isinstance(raw_asset_id, bool) or not isinstance(raw_asset_id, int):
                problems.append(
                    ("links", f"link {index}: asset_id must be an integer")
                )
            elif raw_asset_id < 1:
                problems.append(
                    ("links", f"link {index}: asset_id must be positive")
                )
            elif raw_asset_id > INT64_MAX:
                problems.append(
                    ("links", f"link {index}: asset_id is too large")
                )
            else:
                asset_id_value = raw_asset_id

        if raw_link_type is None or (
            isinstance(raw_link_type, str) and not raw_link_type.strip()
        ):
            has_asset_target = asset_name_text is not None or asset_id_value is not None
            has_category_target = category_text is not None
            if has_asset_target and not has_category_target:
                link_type = "asset"
            elif has_category_target and not has_asset_target:
                link_type = "category"
            else:
                problems.append(
                    (
                        "links",
                        f"link {index}: link_type must be asset or category",
                    )
                )
                continue
        elif not isinstance(raw_link_type, str) or raw_link_type.strip() not in {
            "asset",
            "category",
        }:
            problems.append(
                ("links", f"link {index}: link_type must be asset or category")
            )
            continue
        else:
            link_type = raw_link_type.strip()

        if link_type == "asset":
            if category_text is not None:
                problems.append(
                    ("links", f"link {index}: asset links cannot set category")
                )
                continue
            if asset_name_text is None and asset_id_value is None:
                if raw_asset_id is None:
                    problems.append(
                        ("links", f"link {index}: asset links require asset_name or asset_id")
                    )
                continue
            if asset_name_text is not None:
                if len(asset_name_text) > 160:
                    problems.append(
                        (
                            "links",
                            f"link {index}: asset_name must be at most 160 characters",
                        )
                    )
                    continue
                key = asset_name_text.lower()
                if key in seen_asset_names:
                    problems.append(
                        ("links", f"link {index}: duplicate asset link target")
                    )
                    continue
                seen_asset_names.add(key)
            elif asset_id_value is not None:
                if asset_id_value in seen_assets:
                    problems.append(
                        ("links", f"link {index}: duplicate asset link target")
                    )
                    continue
                seen_assets.add(asset_id_value)
            links.append(
                {
                    "link_type": "asset",
                    "asset_name": asset_name_text,
                    "asset_id": asset_id_value,
                    "category": None,
                    "allocation_pct": allocation_pct,
                }
            )
        else:
            if asset_name_text is not None or asset_id_value is not None:
                problems.append(
                    (
                        "links",
                        f"link {index}: category links cannot set asset_name or asset_id",
                    )
                )
                continue
            if category_text is None:
                problems.append(
                    ("links", f"link {index}: category links require category")
                )
                continue
            try:
                category_value = AssetCategory(category_text)
            except ValueError:
                problems.append(
                    (
                        "links",
                        f"link {index}: unknown asset category {_short(category_text)!r}",
                    )
                )
                continue
            canonical_category = category_value.value
            if canonical_category in seen_categories:
                problems.append(
                    ("links", f"link {index}: duplicate category link target")
                )
                continue
            seen_categories.add(canonical_category)
            links.append(
                {
                    "link_type": "category",
                    "asset_name": None,
                    "asset_id": None,
                    "category": canonical_category,
                    "allocation_pct": allocation_pct,
                }
            )
    return links


def _prepare_goal(
    raw: dict[str, str], household_id: int  # noqa: ARG001 (uniform dispatcher signature)
) -> tuple[dict[str, Any] | None, list[Problem]]:
    problems: list[Problem] = []
    name = _required_text(raw, "name", problems)
    _check_length(name, "name", 120, problems)
    target_amount = _parse_positive_int(
        raw, "target_amount_paise", problems, required=True
    )
    target_date = _parse_date(raw, "target_date", problems)
    owner = _optional_text(raw, "owner")
    _check_length(owner, "owner", 80, problems)
    status = _optional_text(raw, "status") or "active"
    if status not in _GOAL_STATUSES:
        problems.append(
            ("status", "must be one of: active, achieved, paused, archived")
        )
    notes = _optional_text(raw, "notes")
    _check_length(notes, "notes", 500, problems)
    sort_order = _parse_int(
        raw,
        "sort_order",
        problems,
        default=0,
        minimum=-(2**31),
        maximum=2**31 - 1,
    )
    links = _parse_goal_links(raw, problems)
    if problems:
        return None, problems
    return {
        "name": name,
        "target_amount_paise": target_amount,
        "target_date": target_date,
        "owner": owner,
        "status": status,
        "notes": notes,
        "sort_order": sort_order,
        "links": links,
    }, []


def _prepare_business_transaction(
    raw: dict[str, str], household_id: int  # noqa: ARG001 (uniform dispatcher signature)
) -> tuple[dict[str, Any] | None, list[Problem]]:
    problems: list[Problem] = []
    asset_name = _required_text(raw, "asset_name", problems)
    _check_length(asset_name, "asset_name", 160, problems)
    kind = _required_text(raw, "kind", problems)
    if kind and kind not in _BUSINESS_KINDS:
        problems.append(
            ("kind", "must be one of: investment, profit, capital_withdrawal")
        )
    owner = _optional_text(raw, "owner")
    _check_length(owner, "owner", 80, problems)
    on_date = _parse_date(raw, "on", problems)
    amount = _parse_positive_int(raw, "amount_paise", problems, required=True)
    reinvested = _parse_int(
        raw,
        "reinvested_paise",
        problems,
        default=0,
        minimum=0,
        maximum=INT64_MAX,
    )
    note = _optional_text(raw, "note")
    _check_length(note, "note", 500, problems)
    if kind in _BUSINESS_KINDS and reinvested is not None:
        if kind != "profit" and reinvested:
            problems.append(
                ("reinvested_paise", "reinvested_paise is only allowed for profit entries")
            )
        elif (
            kind == "profit"
            and amount is not None
            and reinvested > amount
        ):
            problems.append(
                ("reinvested_paise", "reinvested_paise cannot exceed amount_paise")
            )
    if problems:
        return None, problems
    return {
        "asset_name": asset_name,
        "kind": kind,
        "owner": owner,
        "on": on_date,
        "amount_paise": amount,
        "reinvested_paise": reinvested or 0,
        "note": note,
    }, []


def _parse_units_nav_cell(
    raw: dict[str, str], problems: list[Problem]
) -> tuple[Decimal | None, Decimal | None]:
    units_text = raw.get("units", "").strip()
    nav_text = raw.get("nav_paise", "").strip()
    try:
        parsed = parse_units_nav_pair(units_text or None, nav_text or None)
    except UnitsNavError as exc:
        message = str(exc)
        if message.startswith("nav_paise"):
            column = "nav_paise"
        elif "provided together" in message:
            column = "units" if not units_text else "nav_paise"
        else:
            column = "units"
        problems.append((column, message))
        return None, None
    if parsed is None:
        return None, None
    return parsed


def _prepare_investment_transaction(
    raw: dict[str, str], household_id: int  # noqa: ARG001 (uniform dispatcher signature)
) -> tuple[dict[str, Any] | None, list[Problem]]:
    problems: list[Problem] = []
    asset_name = _required_text(raw, "asset_name", problems)
    _check_length(asset_name, "asset_name", 160, problems)
    kind = _required_text(raw, "kind", problems)
    if kind and kind not in _INVESTMENT_KINDS:
        problems.append(
            ("kind", "must be one of: investment, redemption, value_update")
        )
    on_date = _parse_date(raw, "on", problems)
    amount = _parse_int(
        raw,
        "amount_paise",
        problems,
        required=True,
        minimum=0,
        maximum=INT64_MAX,
    )
    if kind in {"investment", "redemption"} and amount == 0:
        problems.append(("amount_paise", "must be positive"))
    units, nav_paise = _parse_units_nav_cell(raw, problems)
    if units is not None and nav_paise is not None:
        if kind in _INVESTMENT_KINDS and kind != "value_update":
            problems.append(
                (
                    "units",
                    "units and nav_paise are only allowed for value_update entries",
                )
            )
        elif kind == "value_update" and amount is not None:
            computed = compute_units_nav_value_paise(units, nav_paise)
            if amount != computed:
                problems.append(
                    (
                        "amount_paise",
                        "amount_paise must equal units × nav_paise "
                        f"({computed} paise)",
                    )
                )
    note = _optional_text(raw, "note")
    _check_length(note, "note", 500, problems)
    if problems:
        return None, problems
    return {
        "asset_name": asset_name,
        "kind": kind,
        "on": on_date,
        "amount_paise": amount,
        "units": units,
        "nav_paise": nav_paise,
        "note": note,
    }, []


def _prepare_snapshot(
    raw: dict[str, str], household_id: int  # noqa: ARG001 (uniform dispatcher signature)
) -> tuple[dict[str, Any] | None, list[Problem]]:
    problems: list[Problem] = []
    month = _required_text(raw, "month", problems)
    if month and not _MONTH_RE.fullmatch(month):
        problems.append(("month", "must be in YYYY-MM format"))
    source = _optional_text(raw, "source") or "manual"
    _check_length(source, "source", 20, problems)
    assets = _parse_int(
        raw,
        "assets_paise",
        problems,
        required=True,
        minimum=0,
        maximum=INT64_MAX,
    )
    liabilities = _parse_int(
        raw,
        "liabilities_paise",
        problems,
        required=True,
        minimum=0,
        maximum=INT64_MAX,
    )
    net_worth_text = raw.get("net_worth_paise", "").strip()
    net_worth: int | None = None
    if net_worth_text:
        parsed_net = _parse_int(
            raw, "net_worth_paise", problems, maximum=INT64_MAX
        )
        if parsed_net is not None:
            net_worth = parsed_net
    invested = _parse_int(
        raw,
        "invested_paise",
        problems,
        default=0,
        minimum=0,
        maximum=INT64_MAX,
    )
    note = _optional_text(raw, "note")
    _check_length(note, "note", 500, problems)
    locked = _parse_bool(raw, "locked", problems, default=False)
    if assets is not None and liabilities is not None:
        expected_net = assets - liabilities
        if not net_worth_text:
            net_worth = expected_net
        elif net_worth is not None and net_worth != expected_net:
            problems.append(
                (
                    "net_worth_paise",
                    f"must equal assets_paise - liabilities_paise ({expected_net} paise)",
                )
            )
    if problems:
        return None, problems
    return {
        "month": month,
        "source": source,
        "assets_paise": assets,
        "liabilities_paise": liabilities,
        "net_worth_paise": net_worth,
        "invested_paise": invested or 0,
        "note": note,
        "locked": locked,
    }, []


def _prepare_custom_view(
    raw: dict[str, str], household_id: int  # noqa: ARG001 (uniform dispatcher signature)
) -> tuple[dict[str, Any] | None, list[Problem]]:
    problems: list[Problem] = []
    name = _required_text(raw, "name", problems)
    _check_length(name, "name", 80, problems)
    members_raw = _parse_json_array(raw, "members", problems)
    members: list[str] = []
    if members_raw:
        if len(members_raw) > _MAX_VIEW_MEMBERS:
            problems.append(
                ("members", f"too many members (max {_MAX_VIEW_MEMBERS})")
            )
        for index, item in enumerate(members_raw, start=1):
            if not isinstance(item, str):
                problems.append(
                    ("members", f"member {index} must be a string")
                )
                continue
            member = item.strip()
            if not member:
                continue
            if len(member) > 80:
                problems.append(
                    ("members", f"member {index} must be at most 80 characters")
                )
                continue
            members.append(member)
    if not problems and not members:
        problems.append(("members", "choose at least one family member"))
    if problems:
        return None, problems
    return {"name": name, "members": members}, []


def _prepare_row(
    module: str, raw: dict[str, str], household_id: int
) -> tuple[dict[str, Any] | None, list[Problem]]:
    if module == "expenses":
        return _prepare_expense(raw, household_id)
    if module == "assets":
        return _prepare_asset(raw, household_id)
    if module == "valuations":
        return _prepare_valuation(raw, household_id)
    if module == "loans":
        return _prepare_loan(raw, household_id)
    if module == "loan_payments":
        return _prepare_loan_payment(raw, household_id)
    if module == "insurance":
        return _prepare_policy(raw, household_id)
    if module == "premiums":
        return _prepare_premium(raw, household_id)
    if module == "owners":
        return _prepare_owner(raw, household_id)
    if module == "credit_cards":
        return _prepare_credit_card(raw, household_id)
    if module == "credit_card_bills":
        return _prepare_credit_card_bill(raw, household_id)
    if module == "goals":
        return _prepare_goal(raw, household_id)
    if module == "business_transactions":
        return _prepare_business_transaction(raw, household_id)
    if module == "investment_transactions":
        return _prepare_investment_transaction(raw, household_id)
    if module == "snapshots":
        return _prepare_snapshot(raw, household_id)
    if module == "custom_views":
        return _prepare_custom_view(raw, household_id)
    return _prepare_income(raw, household_id)


def _format_column_names(values: list[str], *, limit: int = 8) -> str:
    shown = [repr(_short(value, 40)) for value in values[:limit]]
    text = ", ".join(shown)
    if len(values) > limit:
        text += f" (and {len(values) - limit} more)"
    return text


def _validate_headers(headers: list[str], module: str) -> None:
    expected = CSV_IMPORT_HEADERS[module]
    required = CSV_IMPORT_REQUIRED_COLUMNS[module]
    if not headers or any(not header for header in headers):
        raise DomainError("CSV header row contains an empty column name")
    seen: set[str] = set()
    duplicates: list[str] = []
    for header in headers:
        if header in seen and header not in duplicates:
            duplicates.append(header)
        seen.add(header)
    if duplicates:
        raise DomainError(f"Duplicate CSV column(s): {_format_column_names(duplicates)}")
    unknown = [header for header in headers if header not in expected]
    if unknown:
        raise DomainError(f"Unexpected CSV column(s): {_format_column_names(unknown)}")
    missing = [column for column in required if column not in seen]
    if missing:
        raise DomainError(f"Missing required CSV column(s): {_format_column_names(missing)}")


def _enforce_field_limit(text: str) -> None:
    fields = 1
    field_start = True
    in_quotes = False
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if in_quotes:
            if char == '"':
                if index + 1 < length and text[index + 1] == '"':
                    index += 2
                    continue
                in_quotes = False
            index += 1
            continue
        if char == ",":
            fields += 1
            if fields > MAX_CSV_FIELDS_PER_ROW:
                raise DomainError(
                    f"CSV row has too many columns (max {MAX_CSV_FIELDS_PER_ROW})"
                )
            field_start = True
        elif char in "\r\n":
            fields = 1
            field_start = True
        elif char == '"' and field_start:
            in_quotes = True
            field_start = False
        else:
            field_start = False
        index += 1


def _read_csv(
    content: bytes, module: str, mapping: dict[str, str] | None = None
) -> tuple[list[str], list[tuple[int, list[str] | int]]]:
    if not content:
        raise DomainError("CSV file is empty")
    if b"\x00" in content:
        raise DomainError("CSV file contains binary data (NUL bytes)")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DomainError("CSV file must be UTF-8 encoded text") from exc
    if not text.strip():
        raise DomainError("CSV file is empty")
    _enforce_field_limit(text)

    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    header: list[str] | None = None
    rows: list[tuple[int, list[str] | int]] = []
    data_index = 0
    try:
        for record in reader:
            if not record or all(not cell.strip() for cell in record):
                continue
            if header is None:
                header = record
                if mapping is None:
                    _validate_headers(header, module)
                else:
                    expected = set(CSV_IMPORT_HEADERS[module])
                    required = set(CSV_IMPORT_REQUIRED_COLUMNS[module])
                    if not mapping or any(target not in expected for target in mapping):
                        raise DomainError("Column mapping contains an unknown or empty target")
                    if any(not isinstance(source, str) or not source for source in mapping.values()):
                        raise DomainError("Column mapping sources must be non-empty column names")
                    if len(set(mapping.values())) != len(mapping):
                        raise DomainError("Each CSV source column can map to only one field")
                    missing_sources = [source for source in mapping.values() if source not in header]
                    if missing_sources:
                        raise DomainError(
                            "Mapped CSV column(s) not found: "
                            + _format_column_names(missing_sources)
                        )
                    missing_required = sorted(required - set(mapping))
                    if missing_required:
                        raise DomainError(
                            "Missing required CSV mapping(s): "
                            + _format_column_names(missing_required)
                        )
                    if any(not name for name in header):
                        raise DomainError("CSV header row contains an empty column name")
                    if len(set(header)) != len(header):
                        raise DomainError("CSV header row contains duplicate column names")
                continue
            data_index += 1
            row_number = data_index + 1
            if len(record) != len(header):
                rows.append((row_number, len(record)))
            else:
                rows.append((row_number, record))
            if len(rows) > MAX_CSV_IMPORT_ROWS:
                raise DomainError(f"CSV file has too many rows (max {MAX_CSV_IMPORT_ROWS})")
    except csv.Error as exc:
        raise DomainError(f"Malformed CSV near line {reader.line_num}: {exc}") from exc
    if header is None:
        raise DomainError("CSV file is empty")
    if not rows:
        raise DomainError("CSV file has no data rows")
    if mapping is not None:
        source_indexes = {source: header.index(source) for source in mapping.values()}
        mapped_rows = [
            (
                row_number,
                row if isinstance(row, int) else [row[source_indexes[source]] for source in mapping.values()],
            )
            for row_number, row in rows
        ]
        return list(mapping), mapped_rows
    return header, rows


def _owner_key(name: str | None) -> str:
    return (name or "").strip().lower()


def _guess_column(module: str, message: str) -> str | None:
    best: str | None = None
    for column in CSV_IMPORT_HEADERS[module]:
        if column in message and (best is None or len(column) > len(best)):
            best = column
    if best is not None:
        return best
    lowered = message.lower()
    aliases = [
        ("opening investment date", "acquired_on"),
        ("monthly investment", "monthly_investment_paise"),
        ("monthly investments", "monthly_investment_paise"),
        ("closing date", "maturity_on"),
        ("all instalments", "opening_paid_instalments"),
        ("owner not found", "owner"),
        ("month must be", "month"),
    ]
    for token, column in aliases:
        if token in lowered:
            return column
    return None


def _planned_loan_schedule_lines(payload: LoanCreate) -> int:
    loan_type = getattr(payload.type, "value", str(payload.type))
    if loan_type == "gold" or payload.tenure_months <= 0:
        return 0
    opening_paid = int(payload.opening_paid_instalments or 0)
    return max(int(payload.tenure_months) - opening_paid, 0)


async def _resolve_owner(
    session: AsyncSession,
    household_id: int,
    owner: str | None,
    column: str,
) -> str | None:
    if owner is None:
        return None
    try:
        return await resolve_owner_name(session, household_id, owner)
    except DomainError as exc:
        raise _RowFailure(column, str(exc)) from exc


async def _resolve_unique_named(
    session: AsyncSession,
    model: Any,
    household_id: int,
    column: str,
    name: str,
    label: str,
) -> Any:
    rows = (
        (
            await session.execute(
                select(model)
                .where(
                    model.household_id == household_id,
                    func.lower(model.name) == name.lower(),
                )
                .limit(2)
            )
        )
        .scalars()
        .all()
    )
    if not rows:
        raise _RowFailure(column, f"{label} {_short(name)!r} was not found in this household")
    if len(rows) > 1:
        raise _RowFailure(
            column,
            f"{label} name {_short(name)!r} is ambiguous in this household "
            "(multiple matches); use a unique name",
        )
    return rows[0]


def _payment_error_column(message: str) -> str | None:
    lowered = message.lower()
    if "payment date cannot be" in lowered or "premium date cannot be" in lowered:
        return "on"
    if "prepayment cannot exceed outstanding principal" in lowered:
        return "amount_paise"
    if "cannot exceed total outstanding" in lowered:
        return "amount_paise"
    if "amount must be positive" in lowered:
        return "amount_paise"
    if "no remaining instalments to recast" in lowered:
        return "mode"
    if "loan is closed" in lowered or "loan not found" in lowered:
        return "loan_name"
    if "principal" in lowered:
        return "principal_paise"
    if "interest" in lowered:
        return "interest_paise"
    if "fees" in lowered:
        return "fees_paise"
    if "mode" in lowered:
        return "mode"
    if "instalment" in lowered:
        return "loan_name"
    return None


async def _apply_loan_payment(
    session: AsyncSession,
    household_id: int,
    prepared: dict[str, Any],
    sequence_dates: dict[tuple[str, int], date],
) -> None:
    loan = await _resolve_unique_named(
        session, Loan, household_id, "loan_name", str(prepared["loan_name"]), "loan"
    )
    amount = int(prepared["amount_paise"])
    on_date = prepared["on"]
    effective_on = on_date or business_today()
    date_key = ("loan", loan.id)
    previous_on = sequence_dates.get(date_key)
    if previous_on is not None and effective_on < previous_on:
        raise _RowFailure(
            "on",
            "payment date cannot be before the previous row's date "
            f"({previous_on.isoformat()})",
        )
    principal = prepared["principal_paise"]
    interest = prepared["interest_paise"]
    fees = int(prepared["fees_paise"] or 0)
    mode = prepared["mode"]
    note = prepared["note"]
    is_prepayment = bool(prepared["is_prepayment"])
    if is_prepayment:
        if fees:
            raise _RowFailure("fees_paise", "prepayments do not support fees_paise")
        if loan.type != "gold":
            if principal is not None and principal != amount:
                raise _RowFailure(
                    "principal_paise",
                    "for regular-loan prepayments principal_paise must equal amount_paise",
                )
            if interest is not None and interest != 0:
                raise _RowFailure(
                    "interest_paise", "for regular-loan prepayments interest_paise must be 0"
                )
        elif (
            principal is not None
            and interest is not None
            and principal + interest != amount
        ):
            raise _RowFailure(
                "principal_paise",
                "for prepayments principal_paise + interest_paise must equal amount_paise",
            )
        recast_mode = mode or "reduce_tenure"
        if recast_mode not in {"reduce_tenure", "reduce_emi"}:
            raise _RowFailure("mode", "prepayment mode must be reduce_tenure or reduce_emi")
        try:
            await loans_service.record_prepayment(
                session,
                loan.id,
                PrepaymentCreate(
                    amount_paise=amount,
                    on=on_date,
                    mode=recast_mode,
                    note=note,
                ),
                household_id=household_id,
                commit=False,
                audit=False,
            )
        except (DomainError, ValueError) as exc:
            raise _RowFailure(_payment_error_column(str(exc)), str(exc)) from exc
        sequence_dates[date_key] = effective_on
        return
    try:
        await loans_service.record_payment(
            session,
            loan.id,
            PaymentCreate(
                amount_paise=amount,
                on=on_date,
                principal_paise=principal,
                interest_paise=interest,
                fees_paise=fees,
                mode=mode,
                note=note,
            ),
            household_id=household_id,
            commit=False,
            audit=False,
        )
    except (DomainError, ValueError) as exc:
        raise _RowFailure(_payment_error_column(str(exc)), str(exc)) from exc
    sequence_dates[date_key] = effective_on


def _business_error_column(message: str) -> str:
    lowered = message.lower()
    if "date" in lowered or "future" in lowered:
        return "on"
    if "reinvested" in lowered:
        return "reinvested_paise"
    if "kind" in lowered:
        return "kind"
    if "owner" in lowered:
        return "owner"
    if "amount" in lowered or "capital balance" in lowered:
        return "amount_paise"
    return "asset_name"


def _investment_error_column(message: str) -> str:
    lowered = message.lower()
    if "date" in lowered or "future" in lowered:
        return "on"
    if "nav_paise" in lowered and "units" not in lowered:
        return "nav_paise"
    if "units" in lowered:
        return "units"
    if "kind" in lowered:
        return "kind"
    if "amount" in lowered or "redemption" in lowered:
        return "amount_paise"
    return "asset_name"


def _goal_error_column(message: str) -> str:
    lowered = message.lower()
    # Link/overlap messages can embed existing goal/asset names containing any of the
    # generic field words below (for example a goal named "Owner note date"), so classify
    # link/allocation errors before owner/status/target/date/note tokens.
    if any(
        token in lowered
        for token in ("link", "asset", "allocated", "allocation", "category")
    ):
        return "links"
    if "owner" in lowered:
        return "owner"
    if "status" in lowered:
        return "status"
    if "date" in lowered:
        return "target_date"
    if "target" in lowered:
        return "target_amount_paise"
    if "note" in lowered:
        return "notes"
    return "name"


async def _apply_row(
    session: AsyncSession,
    household_id: int,
    module: str,
    prepared: dict[str, Any],
    row_number: int,
    counts: dict[str, int],
    warnings: list[CsvImportIssue],
    existing_income_keys: dict[tuple[str, str], IncomeRecord],
    seen_income_keys: set[tuple[str, str]],
    schedule_state: dict[str, int],
    sequence_dates: dict[tuple[str, int], date],
    existing_expense_refs: set[str],
    existing_goals: dict[str, list[Goal]],
    seen_goal_names: set[str],
    existing_snapshots: dict[str, MonthlySnapshot],
    seen_snapshot_months: set[str],
    existing_view_keys: set[str],
    seen_view_keys: set[str],
) -> None:
    try:
        if module == "expenses":
            dedupe_ref = str(prepared["dedupe_ref"])
            if dedupe_ref in existing_expense_refs:
                warnings.append(
                    CsvImportIssue(
                        row=row_number,
                        column="external_ref",
                        message="already imported; this row will be skipped",
                    )
                )
                return
            category_id: int | None = None
            if prepared["category"] is not None:
                category = await _resolve_unique_named(
                    session,
                    ExpenseCategory,
                    household_id,
                    "category",
                    str(prepared["category"]),
                    "expense category",
                )
                category_id = category.id
            owner = await _resolve_owner(session, household_id, prepared["owner"], "owner")
            asset_id: int | None = None
            if prepared["asset_name"] is not None:
                asset = await _resolve_unique_named(
                    session,
                    Asset,
                    household_id,
                    "asset_name",
                    str(prepared["asset_name"]),
                    "asset",
                )
                asset_id = asset.id
            credit_card_id: int | None = None
            if prepared["credit_card_name"] is not None:
                card = await _resolve_unique_named(
                    session,
                    CreditCard,
                    household_id,
                    "credit_card_name",
                    str(prepared["credit_card_name"]),
                    "credit card",
                )
                credit_card_id = card.id
            await expenses_service.create_expense(
                session,
                household_id,
                on=prepared["on"],
                label=str(prepared["label"]),
                amount_paise=int(prepared["amount_paise"]),
                category_id=category_id,
                owner=owner,
                payment_method=str(prepared["payment_method"]),
                asset_id=asset_id,
                credit_card_id=credit_card_id,
                note=prepared["note"],
                source="import",
                external_ref=dedupe_ref,
                allow_loan_category=True,
                commit=False,
                audit=False,
            )
        elif module == "assets":
            payload: AssetCreate = prepared["payload"]
            allocations: dict[str, int] = {}
            for owner_name, share in payload.owner_allocations.items():
                canonical = await _resolve_owner(
                    session, household_id, owner_name, "owner_allocations"
                )
                assert canonical is not None
                if canonical in allocations:
                    raise _RowFailure(
                        "owner_allocations", f"duplicate owner allocation for {canonical}"
                    )
                allocations[canonical] = share
            payload = payload.model_copy(update={"owner_allocations": allocations})
            await assets_service.create_asset(session, payload, commit=False, audit=False)
        elif module == "loans":
            loan_payload: LoanCreate = prepared["payload"]
            owner = await _resolve_owner(session, household_id, loan_payload.owner, "owner")
            loan_payload = loan_payload.model_copy(update={"owner": owner})
            planned_lines = _planned_loan_schedule_lines(loan_payload)
            projected_lines = schedule_state["lines"] + planned_lines
            if projected_lines > MAX_CSV_SCHEDULE_LINES:
                raise _RowFailure(
                    "tenure_months",
                    "loan schedules would exceed the CSV limit of "
                    f"{MAX_CSV_SCHEDULE_LINES} schedule rows",
                )
            await loans_service.create_loan(session, loan_payload, commit=False, audit=False)
            schedule_state["lines"] = projected_lines
        elif module == "insurance":
            policy_payload: PolicyCreate = prepared["payload"]
            owner = await _resolve_owner(session, household_id, policy_payload.owner, "owner")
            policy_payload = policy_payload.model_copy(update={"owner": owner})
            await insurance_service.create_policy(
                session, policy_payload, commit=False, audit=False
            )
        elif module == "owners":
            await accounts_service.create_owner(
                session,
                household_id,
                OwnerCreate(name=str(prepared["name"])),
                active=bool(prepared["active"]),
                commit=False,
                audit=False,
            )
        elif module == "valuations":
            valuation_payload: ValuationCreate = prepared["payload"]
            asset = await _resolve_unique_named(
                session,
                Asset,
                household_id,
                "asset_name",
                str(prepared["asset_name"]),
                "asset",
            )
            try:
                await assets_service.record_valuation(
                    session,
                    asset.id,
                    valuation_payload,
                    household_id=household_id,
                    commit=False,
                    audit=False,
                )
            except DomainError as exc:
                raise _RowFailure("asset_name", str(exc)) from exc
        elif module == "loan_payments":
            await _apply_loan_payment(session, household_id, prepared, sequence_dates)
        elif module == "premiums":
            premium_payload: PremiumCreate = prepared["payload"]
            policy = await _resolve_unique_named(
                session,
                InsurancePolicy,
                household_id,
                "policy_name",
                str(prepared["policy_name"]),
                "insurance policy",
            )
            effective_on = premium_payload.on or business_today()
            date_key = ("premium", policy.id)
            previous_on = sequence_dates.get(date_key)
            if previous_on is not None and effective_on < previous_on:
                raise _RowFailure(
                    "on",
                    "premium date cannot be before the previous row's date "
                    f"({previous_on.isoformat()})",
                )
            try:
                await insurance_service.record_premium(
                    session,
                    policy.id,
                    household_id,
                    premium_payload,
                    commit=False,
                    audit=False,
                )
            except DomainError as exc:
                column = "on" if "date" in str(exc).lower() else "policy_name"
                raise _RowFailure(column, str(exc)) from exc
            sequence_dates[date_key] = effective_on
        elif module == "credit_cards":
            card_payload: CreditCardCreate = prepared["payload"]
            owner = await _resolve_owner(session, household_id, card_payload.owner, "owner")
            card_payload = card_payload.model_copy(update={"owner": owner})
            duplicate_id = await session.scalar(
                select(CreditCard.id)
                .where(
                    CreditCard.household_id == household_id,
                    func.lower(CreditCard.name) == card_payload.name.lower(),
                )
                .limit(1)
            )
            if duplicate_id is not None:
                raise _RowFailure(
                    "name",
                    f"credit card {_short(card_payload.name)!r} already exists in this household",
                )
            closed_on = prepared.get("closed_on")
            if closed_on is None and card_payload.status == "closed":
                closed_on = business_today()
            await credit_cards_service.add_imported_card(
                session,
                household_id,
                card_payload,
                closed_on=closed_on,
            )
        elif module == "credit_card_bills":
            card = await _resolve_unique_named(
                session,
                CreditCard,
                household_id,
                "card_name",
                str(prepared["card_name"]),
                "credit card",
            )
            billing_month = str(prepared["billing_month"])
            if await credit_cards_service.find_bill(session, card.id, billing_month) is not None:
                raise _RowFailure(
                    "billing_month",
                    f"a bill for {billing_month} already exists on this card; "
                    "edit it in Credit cards instead",
                )
            await credit_cards_service.add_imported_bill(
                session,
                household_id,
                card,
                billing_month,
                statement_date=prepared["statement_date"],
                due_date=prepared["due_date"],
                statement_amount_paise=int(prepared["statement_amount_paise"]),
                paid_amount_paise=int(prepared["paid_amount_paise"]),
                paid_on=prepared["paid_on"],
                paid_via_app=prepared["paid_via_app"],
                note=prepared["note"],
            )
        elif module == "goals":
            resolved_links: list[GoalLinkIn] = []
            seen_targets: set[tuple[str, int | str]] = set()
            for link in prepared["links"]:
                if link["link_type"] == "asset":
                    linked_asset: Asset | None = None
                    if link["asset_name"] is not None:
                        linked_asset = await _resolve_unique_named(
                            session,
                            Asset,
                            household_id,
                            "links",
                            str(link["asset_name"]),
                            "asset",
                        )
                    else:
                        linked_asset = await session.scalar(
                            select(Asset).where(
                                Asset.id == link["asset_id"],
                                Asset.household_id == household_id,
                            )
                        )
                        if linked_asset is None:
                            raise _RowFailure(
                                "links",
                                f"asset {link['asset_id']} was not found in this household",
                            )
                    target: tuple[str, int | str] = ("asset", linked_asset.id)
                    if target in seen_targets:
                        raise _RowFailure(
                            "links",
                            f"duplicate asset link for {_short(linked_asset.name)!r}",
                        )
                    seen_targets.add(target)
                    resolved_links.append(
                        GoalLinkIn(
                            link_type="asset",
                            asset_id=linked_asset.id,
                            allocation_pct=int(link["allocation_pct"]),
                        )
                    )
                else:
                    category = str(link["category"])
                    target = ("category", category)
                    if target in seen_targets:
                        raise _RowFailure(
                            "links", f"duplicate category link for {category!r}"
                        )
                    seen_targets.add(target)
                    resolved_links.append(
                        GoalLinkIn(
                            link_type="category",
                            category=AssetCategory(category),
                            allocation_pct=int(link["allocation_pct"]),
                        )
                    )
            owner = await _resolve_owner(
                session, household_id, prepared["owner"], "owner"
            )
            goal_key = _owner_key(str(prepared["name"]))
            if goal_key in seen_goal_names:
                raise _RowFailure(
                    "name",
                    f"duplicate goal name {_short(str(prepared['name']))!r} in CSV file",
                )
            existing_matches = existing_goals.get(goal_key, [])
            if len(existing_matches) > 1:
                raise _RowFailure(
                    "name",
                    f"goal name {_short(str(prepared['name']))!r} is ambiguous in this "
                    "household (multiple matches)",
                )
            goal_fields: dict[str, Any] = {
                "name": str(prepared["name"]),
                "target_amount_paise": int(prepared["target_amount_paise"]),
                "target_date": prepared["target_date"],
                "owner": owner,
                "status": str(prepared["status"]),
                "notes": prepared["notes"],
                "sort_order": int(prepared["sort_order"]),
                "links": resolved_links,
            }
            try:
                if existing_matches:
                    await goals_service.update_goal(
                        session,
                        household_id,
                        existing_matches[0].id,
                        GoalUpdate(**goal_fields),
                        commit=False,
                        audit=False,
                    )
                    warnings.append(
                        CsvImportIssue(
                            row=row_number,
                            column="name",
                            message=(
                                f"existing goal {_short(str(prepared['name']))!r} will "
                                "be updated; its links will be replaced"
                            ),
                        )
                    )
                else:
                    await goals_service.create_goal(
                        session,
                        household_id,
                        GoalCreate(**goal_fields),
                        commit=False,
                        audit=False,
                    )
            except DomainError as exc:
                raise _RowFailure(_goal_error_column(str(exc)), str(exc)) from exc
            seen_goal_names.add(goal_key)
        elif module == "business_transactions":
            asset = await _resolve_unique_named(
                session,
                Asset,
                household_id,
                "asset_name",
                str(prepared["asset_name"]),
                "asset",
            )
            if asset.category != "business":
                raise _RowFailure(
                    "asset_name", "business transactions are only supported for business assets"
                )
            if asset.status != "active":
                raise _RowFailure(
                    "asset_name", "transactions can only be added to an active business"
                )
            owner = await _resolve_owner(
                session, household_id, prepared["owner"], "owner"
            )
            try:
                await assets_service.add_business_transaction(
                    session,
                    asset.id,
                    household_id,
                    BusinessTransactionCreate(
                        kind=prepared["kind"],
                        amount_paise=int(prepared["amount_paise"]),
                        reinvested_paise=int(prepared["reinvested_paise"]),
                        on=prepared["on"],
                        note=prepared["note"],
                        owner=owner,
                    ),
                    commit=False,
                    audit=False,
                )
            except DomainError as exc:
                raise _RowFailure(
                    _business_error_column(str(exc)), str(exc)
                ) from exc
        elif module == "investment_transactions":
            asset = await _resolve_unique_named(
                session,
                Asset,
                household_id,
                "asset_name",
                str(prepared["asset_name"]),
                "asset",
            )
            if not investments_service.is_investment_category(asset.category):
                raise _RowFailure(
                    "asset_name",
                    "investment ledger is only available for NPS, EPF, stocks and mutual funds",
                )
            if asset.status != "active":
                raise _RowFailure(
                    "asset_name", "entries can only be added to an active investment"
                )
            units = prepared["units"]
            nav_paise = prepared["nav_paise"]
            try:
                if units is not None and nav_paise is not None:
                    if not is_units_nav_category(asset.category):
                        raise _RowFailure(
                            "units",
                            "units and nav_paise are only allowed for stocks and mutual funds",
                        )
                    await investments_service.record_units_nav_update(
                        session,
                        asset.id,
                        household_id,
                        UnitsNavUpdate(
                            units=format_decimal_plain(units) or "",
                            nav_paise=format_decimal_plain(nav_paise) or "",
                            on=prepared["on"],
                            note=prepared["note"],
                        ),
                        commit=False,
                        audit=False,
                    )
                else:
                    await investments_service.add_investment_transaction(
                        session,
                        asset.id,
                        household_id,
                        InvestmentTransactionCreate(
                            kind=prepared["kind"],
                            amount_paise=int(prepared["amount_paise"]),
                            on=prepared["on"],
                            note=prepared["note"],
                        ),
                        commit=False,
                        audit=False,
                    )
            except DomainError as exc:
                raise _RowFailure(
                    _investment_error_column(str(exc)), str(exc)
                ) from exc
        elif module == "snapshots":
            month = str(prepared["month"])
            if month in seen_snapshot_months:
                raise _RowFailure(
                    "month", f"duplicate snapshot month {month} in CSV file"
                )
            seen_snapshot_months.add(month)
            existing_snapshot = existing_snapshots.get(month)
            if existing_snapshot is not None and existing_snapshot.locked:
                warnings.append(
                    CsvImportIssue(
                        row=row_number,
                        column="month",
                        message=(
                            f"existing snapshot for {month} is locked; this row will be skipped"
                        ),
                    )
                )
                return
            if existing_snapshot is not None:
                existing_snapshot.source = str(prepared["source"])
                existing_snapshot.assets_paise = int(prepared["assets_paise"])
                existing_snapshot.liabilities_paise = int(prepared["liabilities_paise"])
                existing_snapshot.net_worth_paise = int(prepared["net_worth_paise"])
                existing_snapshot.invested_paise = int(prepared["invested_paise"])
                existing_snapshot.note = prepared["note"]
                existing_snapshot.locked = bool(prepared["locked"])
                warnings.append(
                    CsvImportIssue(
                        row=row_number,
                        column="month",
                        message=f"existing snapshot for {month} will be updated",
                    )
                )
            else:
                snapshot = MonthlySnapshot(
                    household_id=household_id,
                    month=month,
                    source=str(prepared["source"]),
                    assets_paise=int(prepared["assets_paise"]),
                    liabilities_paise=int(prepared["liabilities_paise"]),
                    net_worth_paise=int(prepared["net_worth_paise"]),
                    invested_paise=int(prepared["invested_paise"]),
                    note=prepared["note"],
                    locked=bool(prepared["locked"]),
                )
                session.add(snapshot)
                existing_snapshots[month] = snapshot
        elif module == "custom_views":
            name = str(prepared["name"])
            view_key = _owner_key(name)
            if view_key in seen_view_keys:
                raise _RowFailure(
                    "name",
                    f"duplicate custom view name {_short(name)!r} in CSV file",
                )
            seen_view_keys.add(view_key)
            if view_key in existing_view_keys:
                warnings.append(
                    CsvImportIssue(
                        row=row_number,
                        column="name",
                        message=(
                            f"existing custom view {_short(name)!r} will be skipped"
                        ),
                    )
                )
                return
            try:
                await views_service.create_view(
                    session,
                    household_id,
                    CustomViewCreate(name=name, members=list(prepared["members"])),
                    commit=False,
                    audit=False,
                )
            except DomainError as exc:
                lowered = str(exc).lower()
                # Owner/member resolution errors (for example "owner name is ambiguous")
                # belong to the members column; only actual view-name errors use "name".
                if lowered.startswith("view name") or "view with this name already exists" in lowered:
                    column = "name"
                else:
                    column = "members"
                raise _RowFailure(column, str(exc)) from exc
            existing_view_keys.add(view_key)
        else:
            month = str(prepared["month"])
            owner = await _resolve_owner(session, household_id, prepared["owner"], "owner")
            income_key = (month, _owner_key(owner))
            if income_key in seen_income_keys:
                raise _RowFailure(
                    "month",
                    f"duplicate income for {month} / {owner or 'Unassigned'} in CSV file",
                )
            will_update = income_key in existing_income_keys
            await income_service.upsert_income(
                session,
                household_id,
                month,
                int(prepared["take_home_paise"]),
                owner=owner,
                commit=False,
                audit=False,
            )
            seen_income_keys.add(income_key)
            if will_update:
                warnings.append(
                    CsvImportIssue(
                        row=row_number,
                        column="month",
                        message=(
                            f"existing income for {month} / {_short(owner or 'Unassigned')} "
                            "will be updated"
                        ),
                    )
                )
        key = CSV_IMPORT_COUNT_KEYS[module]
        counts[key] = counts.get(key, 0) + 1
    except _RowFailure:
        raise
    except (DomainError, ValueError) as exc:
        raise _RowFailure(_guess_column(module, str(exc)), str(exc)) from exc


def _assign_expense_dedupe_refs(
    parsed: list[tuple[int, dict[str, Any]]], errors: list[CsvImportIssue]
) -> list[tuple[int, dict[str, Any]]]:
    """Attach a stable dedupe key to each expense row.

    Explicit ``external_ref`` values are used as given and must be unique within the file.
    Blank refs derive from the row content, with an occurrence suffix for identical rows, so
    re-importing the same file yields the same keys and nothing is duplicated.
    """
    accepted: list[tuple[int, dict[str, Any]]] = []
    explicit_refs = {
        str(prepared["external_ref"])
        for _, prepared in parsed
        if prepared["external_ref"] is not None
    }
    reserved_refs = set(explicit_refs)
    seen_explicit_refs: set[str] = set()
    occurrences: dict[str, int] = {}
    for row_number, prepared in parsed:
        explicit = prepared["external_ref"]
        if explicit is not None:
            if explicit in seen_explicit_refs:
                errors.append(
                    CsvImportIssue(
                        row=row_number,
                        column="external_ref",
                        message="duplicate external_ref in CSV file",
                    )
                )
                continue
            seen_explicit_refs.add(explicit)
            prepared["dedupe_ref"] = explicit
        else:
            canonical_parts: list[Any] = [
                prepared["on"].isoformat(),
                prepared["label"],
                prepared["amount_paise"],
                (prepared["category"] or "").lower(),
                (prepared["owner"] or "").lower(),
                prepared["payment_method"],
                prepared["note"] or "",
            ]
            # Keep the historical hash unchanged for rows without asset/card links while
            # differentiating linked expenses so re-imports stay idempotent per target.
            if prepared.get("asset_name"):
                canonical_parts.append(("asset", str(prepared["asset_name"]).lower()))
            if prepared.get("credit_card_name"):
                canonical_parts.append(
                    ("credit_card", str(prepared["credit_card_name"]).lower())
                )
            canonical = json.dumps(canonical_parts, ensure_ascii=False)
            digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            occurrence = occurrences.get(digest, 0)
            candidate = f"csv:{digest}" if occurrence == 0 else f"csv:{digest}:{occurrence}"
            while candidate in reserved_refs:
                occurrence += 1
                candidate = f"csv:{digest}:{occurrence}"
            occurrences[digest] = occurrence + 1
            prepared["dedupe_ref"] = candidate
            reserved_refs.add(candidate)
        accepted.append((row_number, prepared))
    return accepted


def _format_row_errors(errors: list[CsvImportIssue]) -> str:
    parts: list[str] = []
    for issue in errors[:_MAX_ERRORS_IN_DETAIL]:
        location: list[str] = []
        if issue.row is not None:
            location.append(f"row {issue.row}")
        if issue.column:
            location.append(_short(str(issue.column), 60))
        prefix = ", ".join(location)
        message = _short(issue.message, 300)
        parts.append(f"{prefix}: {message}" if prefix else message)
    remaining = len(errors) - _MAX_ERRORS_IN_DETAIL
    if remaining > 0:
        parts.append(f"and {remaining} more error(s)")
    return "CSV validation failed: " + "; ".join(parts)


def _result_message(
    dry_run: bool,
    errors: list[CsvImportIssue],
    warnings: list[CsvImportIssue],
    counts: dict[str, int],
) -> str:
    if errors:
        error_rows = len({issue.row for issue in errors if issue.row is not None})
        return (
            f"Preview found {len(errors)} error(s) across {error_rows} row(s). "
            "Fix the CSV and preview again."
        )
    imported = sum(counts.values())
    message = (
        f"Preview OK: {imported} row(s) ready to import."
        if dry_run
        else f"Imported {imported} row(s) from CSV."
    )
    if warnings:
        message += f" {len(warnings)} warning(s)."
    return message


async def import_module_csv(
    session: AsyncSession,
    household_id: int,
    module: str,
    content: bytes,
    *,
    dry_run: bool = True,
    mapping: dict[str, str] | None = None,
    actor: str | None = None,
) -> CsvImportResult:
    """Validate (and optionally commit) one module CSV for the current household."""
    if module not in CSV_IMPORT_MODULES:
        raise NotFoundError("unknown import module")
    headers, raw_rows = _read_csv(content, module, mapping)
    total_rows = len(raw_rows)
    errors: list[CsvImportIssue] = []
    warnings: list[CsvImportIssue] = []
    parsed: list[tuple[int, dict[str, Any]]] = []
    for row_number, values in raw_rows:
        if isinstance(values, int):
            errors.append(
                CsvImportIssue(
                    row=row_number,
                    column=None,
                    message=f"row has {values} columns; expected {len(headers)}",
                )
            )
            continue
        raw = dict(zip(headers, values, strict=True))
        try:
            prepared, problems = _prepare_row(module, raw, household_id)
        except Exception:  # noqa: BLE001
            errors.append(
                CsvImportIssue(
                    row=row_number,
                    column=None,
                    message="could not parse row; check the values and try again",
                )
            )
            continue
        if problems:
            for column, message in problems:
                errors.append(CsvImportIssue(row=row_number, column=column, message=message))
            continue
        assert prepared is not None
        parsed.append((row_number, prepared))

    if module == "expenses":
        parsed = _assign_expense_dedupe_refs(parsed, errors)

    existing_expense_refs: set[str] = set()
    if module == "expenses":
        existing_expense_refs = {
            ref
            for ref in (
                await session.execute(
                    select(Expense.external_ref).where(
                        Expense.household_id == household_id,
                        Expense.source == "import",
                        Expense.external_ref.is_not(None),
                    )
                )
            )
            .scalars()
            .all()
            if ref is not None
        }

    counts: dict[str, int] = {}
    existing_income_keys: dict[tuple[str, str], IncomeRecord] = {}
    if module == "income":
        existing_rows = (
            await session.execute(
                select(IncomeRecord).where(IncomeRecord.household_id == household_id)
            )
        ).scalars()
        for existing in existing_rows:
            existing_income_keys[(existing.month, _owner_key(existing.owner))] = existing
    seen_income_keys: set[tuple[str, str]] = set()
    existing_goals: dict[str, list[Goal]] = {}
    if module == "goals":
        for stored_goal in (
            (
                await session.execute(
                    select(Goal).where(Goal.household_id == household_id).order_by(Goal.id)
                )
            )
            .scalars()
            .all()
        ):
            existing_goals.setdefault(_owner_key(stored_goal.name), []).append(stored_goal)
    seen_goal_names: set[str] = set()
    existing_snapshots: dict[str, MonthlySnapshot] = {}
    if module == "snapshots":
        for stored_snapshot in (
            (
                await session.execute(
                    select(MonthlySnapshot).where(
                        MonthlySnapshot.household_id == household_id
                    )
                )
            )
            .scalars()
            .all()
        ):
            existing_snapshots[stored_snapshot.month] = stored_snapshot
    seen_snapshot_months: set[str] = set()
    existing_view_keys: set[str] = set()
    if module == "custom_views":
        existing_view_keys = {
            _owner_key(name)
            for name in (
                await session.execute(
                    select(CustomView.name).where(CustomView.household_id == household_id)
                )
            )
            .scalars()
            .all()
        }
    seen_view_keys: set[str] = set()
    schedule_state = {"lines": 0}
    sequence_dates: dict[tuple[str, int], date] = {}

    async def apply_all() -> None:
        for row_number, prepared in parsed:
            try:
                await _apply_row(
                    session,
                    household_id,
                    module,
                    prepared,
                    row_number,
                    counts,
                    warnings,
                    existing_income_keys,
                    seen_income_keys,
                    schedule_state,
                    sequence_dates,
                    existing_expense_refs,
                    existing_goals,
                    seen_goal_names,
                    existing_snapshots,
                    seen_snapshot_months,
                    existing_view_keys,
                    seen_view_keys,
                )
            except _RowFailure as exc:
                errors.append(
                    CsvImportIssue(row=row_number, column=exc.column, message=exc.message)
                )

    if dry_run:
        nested = await session.begin_nested()
        try:
            await apply_all()
        except Exception as exc:  # noqa: BLE001
            await nested.rollback()
            if isinstance(exc, DomainError):
                raise
            raise DomainError("CSV import preview failed; no changes were saved") from exc
        await nested.rollback()
        invalid_rows = len({issue.row for issue in errors if issue.row is not None})
        valid_rows = max(total_rows - invalid_rows, 0)
        return CsvImportResult(
            module=module,
            dry_run=True,
            valid=not errors,
            total_rows=total_rows,
            valid_rows=valid_rows,
            invalid_rows=invalid_rows,
            counts=counts,
            warnings=warnings,
            errors=errors,
            message=_result_message(True, errors, warnings, counts),
        )

    if errors:
        raise DomainError(_format_row_errors(errors))
    try:
        await apply_all()
        if errors:
            await session.rollback()
            raise DomainError(_format_row_errors(errors))
        total = sum(counts.values())
        summary = ", ".join(f"{key}: {counts[key]}" for key in sorted(counts))
        if counts.get("expenses"):
            await record_activity(
                session,
                household_id=household_id,
                action="expense.imported",
                summary=f"Imported {counts['expenses']} expense(s) from CSV",
                actor=actor,
                source="web",
                after={"imported": counts["expenses"], "skipped": len(warnings)},
            )
        await record_activity(
            session,
            household_id=household_id,
            action="import.completed",
            summary=f"Imported {module} CSV: {total} row(s)"
            + (f" ({summary})" if summary else ""),
            actor=actor,
            source="web",
            after={
                "module": module,
                "rows": total,
                "imported": counts,
                "warnings": len(warnings),
                "format": "csv",
            },
        )
        await session.commit()
    except DomainError:
        await session.rollback()
        raise
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        raise DomainError("CSV import failed; no changes were saved") from exc
    return CsvImportResult(
        module=module,
        dry_run=False,
        valid=True,
        total_rows=total_rows,
        valid_rows=total_rows,
        invalid_rows=0,
        counts=counts,
        warnings=warnings,
        errors=[],
        message=_result_message(False, [], warnings, counts),
    )
