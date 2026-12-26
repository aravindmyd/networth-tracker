"""Household CSV import for the main ledger modules.

Supported modules are ``assets``, ``loans``, ``insurance`` and ``income``. Each module has a
downloadable, quoted CSV template whose headers are the same field names used by the REST
schemas. Parsing is strict: UTF-8 (optional BOM), exact headers (unknown/duplicate headers
rejected), no NUL bytes, balanced quotes, integer paise amounts, ISO dates and JSON-encoded
nested fields. Empty lines are ignored; short or trailing rows are reported with row numbers.

Preview/dry-run performs the same parsing and domain validation as commit inside a rolled-back
savepoint and never persists rows or audit events. Commit runs every row in one transaction;
any row error rolls the whole import back. Family members referenced by owner/owner_allocations
must already exist in the household. Assets, loans and insurance rows are appended as new
records; income rows upsert by ``(month, owner)`` like the existing income service.
"""

from __future__ import annotations

import csv
import io
import json
import math
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.models import IncomeRecord
from wealthtracker.schemas import (
    AssetCategory,
    AssetCreate,
    CsvImportIssue,
    CsvImportResult,
    LoanCreate,
    LoanType,
    PolicyCreate,
)
from wealthtracker.services import assets as assets_service
from wealthtracker.services import income as income_service
from wealthtracker.services import insurance as insurance_service
from wealthtracker.services import loans as loans_service
from wealthtracker.services.accounts import resolve_owner_name
from wealthtracker.services.audit import record_activity
from wealthtracker.services.errors import DomainError, NotFoundError

CSV_IMPORT_MODULES = ("assets", "loans", "insurance", "income")
MAX_CSV_IMPORT_ROWS = 5_000
MAX_CSV_FIELDS_PER_ROW = 64
MAX_JSON_NESTING_DEPTH = 32
MAX_LOAN_TENURE_MONTHS = 1_200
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
        "valuation_on",
        "notes",
        "details",
    ],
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
    "income": ["month", "owner", "take_home_paise"],
}

CSV_IMPORT_REQUIRED_COLUMNS: dict[str, tuple[str, ...]] = {
    "assets": ("category", "name"),
    "loans": ("name", "principal_paise"),
    "insurance": ("name",),
    "income": ("month", "take_home_paise"),
}

CSV_IMPORT_COUNT_KEYS = {
    "assets": "assets",
    "loans": "loans",
    "insurance": "insurance_policies",
    "income": "income_records",
}

_MONTH_RE = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$", re.ASCII)
_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$", re.ASCII)
_INT_RE = re.compile(r"^[+-]?[0-9]+$", re.ASCII)
_RATE_RE = re.compile(r"^[+-]?(?:[0-9]{1,4}(?:\.[0-9]{1,8})?|\.[0-9]{1,8})$", re.ASCII)
_POLICY_CATEGORIES = {"life", "health", "vehicle", "other"}
_POLICY_FREQUENCIES = {"monthly", "quarterly", "half_yearly", "semi_annual", "annual", "yearly"}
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
    for owner_name, share in allocations.items():
        owner_text = str(owner_name).strip()
        if not owner_text:
            problems.append(("owner_allocations", "owner names must be non-empty"))
        elif len(owner_text) > 80:
            problems.append(
                ("owner_allocations", f"{_short(owner_text)}: owner name is too long (max 80)")
            )
        if isinstance(share, bool) or not isinstance(share, int):
            problems.append(
                (
                    "owner_allocations",
                    f"{_short(owner_text)}: share must be an integer percentage",
                )
            )
        elif share < 0 or share > 100:
            problems.append(
                (
                    "owner_allocations",
                    f"{_short(owner_text)}: share must be between 0 and 100",
                )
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
                "must be one of: monthly, quarterly, half_yearly, semi_annual, annual, yearly",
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


def _prepare_row(
    module: str, raw: dict[str, str], household_id: int
) -> tuple[dict[str, Any] | None, list[Problem]]:
    if module == "assets":
        return _prepare_asset(raw, household_id)
    if module == "loans":
        return _prepare_loan(raw, household_id)
    if module == "insurance":
        return _prepare_policy(raw, household_id)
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
    content: bytes, module: str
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
                _validate_headers(header, module)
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
) -> None:
    try:
        if module == "assets":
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
    actor: str | None = None,
) -> CsvImportResult:
    """Validate (and optionally commit) one module CSV for the current household."""
    if module not in CSV_IMPORT_MODULES:
        raise NotFoundError("unknown import module")
    headers, raw_rows = _read_csv(content, module)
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
    schedule_state = {"lines": 0}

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
        await record_activity(
            session,
            household_id=household_id,
            action="import.completed",
            summary=f"Imported {module} CSV — {total} row(s)"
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
