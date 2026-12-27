"""Term-deposit (FD/RD) validation and maturity/accrual calculations (pure).

Indian bank-style fixed and recurring deposits are tracked in ``assets.details`` JSON so no
schema migration is required. A deposit is in *term mode* when its category is ``fd`` or
``rd`` and the required deposit keys are present; otherwise the asset keeps a manual current
value (legacy FD/RD rows continue to work unchanged).

Conventions
-----------
* Money is integer paise. Rates are annual percentages (0–100, up to 4 decimals) stored as
  canonical decimal strings. Calculations use :class:`~decimal.Decimal` at 50-digit precision
  and round half-up to integer paise once at the end (RD sums unrounded installment values
  before rounding).
* Tenure is a whole number of months (1–600). ``maturity_on = add_months(start_on,
  tenure_months)``, clamping to the last day of a short month (e.g. 31 Jan + 1 month =
  28/29 Feb). Callers may instead supply ``maturity_on`` if it matches a whole-month
  offset from ``start_on``; the server stores both canonical fields.
* Time is ACT/365: elapsed years = days / 365. After maturity values are capped at the
  maturity value; before the start date an FD is worth its principal and an RD has zero
  installments/value. Maturity dates must be after the start date and start dates cannot be
  in the future (validated on create/update).
* Compounding frequencies: ``simple``, ``annual`` (1/year), ``half_yearly`` (2/year),
  ``quarterly`` (4/year, default for both FD and RD) and ``monthly`` (12/year). Annual rate
  ``r`` is converted to a periodic rate ``r / (100 × n)``; value factor over ``t`` years is
  ``(1 + r / (100 × n)) ** (n × t)`` for compound frequencies and ``1 + r / 100 × t`` for
  simple interest.
* FD payout frequency: ``cumulative`` (default; interest compounded at the compounding
  frequency and paid at maturity) or ``periodic`` (non-cumulative; requires simple
  compounding; interest is paid out periodically and excluded from the deposit balance, so
  current value = principal and maturity payout = principal, while total interest over the
  term is reported separately). ``invested_paise`` = principal.
* RD: monthly installments due on ``start_on`` and each monthly anniversary through
  ``start_on + (tenure_months - 1) months``; the first installment is contributed on the
  start date. Maturity value is the sum over all installments of
  ``installment × factor(due_date → maturity_on)``. Current value is the sum over paid
  installments of ``installment × factor(due_date → min(as_of, maturity_on))`` capped at
  maturity value. ``invested_paise`` = installments paid to date × installment (so gain and
  net worth reflect actual money contributed plus accrued interest); ``total_committed`` is
  installment × tenure months. RD interest is cumulative (payout at maturity) only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, localcontext
from typing import Any

from wealthtracker.domain.dates import add_months, business_today
from wealthtracker.domain.formatting import format_percent
from wealthtracker.domain.money import round_paise

FD = "fd"
RD = "rd"
DEPOSIT_CATEGORIES = frozenset({FD, RD})
COMPOUNDING_FREQUENCIES = ("simple", "annual", "half_yearly", "quarterly", "monthly")
COMPOUNDING_PER_YEAR = {
    "simple": 0,
    "annual": 1,
    "half_yearly": 2,
    "quarterly": 4,
    "monthly": 12,
}
PAYOUT_FREQUENCIES = ("cumulative", "periodic")
DEFAULT_COMPOUNDING_FREQUENCY = "quarterly"
DEFAULT_PAYOUT_FREQUENCY = "cumulative"
MAX_ANNUAL_RATE_PCT = Decimal("100")
MAX_RATE_DECIMALS = 4
MAX_TENURE_MONTHS = 600
MAX_DEPOSIT_AMOUNT_PAISE = 9_000_000_000_000_000
MAX_DEPOSIT_VALUE_PAISE = 9_000_000_000_000_000
DAYS_PER_YEAR = Decimal("365")
_PERCENT = Decimal("100")
_ONE = Decimal("1")
_DECIMAL_PRECISION = 50

DEPOSIT_DETAIL_KEYS = frozenset(
    {
        "principal_paise",
        "monthly_installment_paise",
        "annual_rate_pct",
        "start_on",
        "tenure_months",
        "maturity_on",
        "compounding_frequency",
        "payout_frequency",
    }
)
_SHARED_REQUIRED_KEYS = ("annual_rate_pct", "start_on")
_RATE_INPUT_RE = re.compile(r"^(?:\d+(?:\.\d+)?|\.\d+)$", re.ASCII)


class DepositValidationError(ValueError):
    """User-facing validation error for FD/RD ``details`` fields."""


def _is_blank(value: object) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def deposit_terms_present(details: object) -> bool:
    """Whether ``details`` carries any non-blank deposit-term key (term mode attempt)."""
    if not isinstance(details, dict):
        return False
    return any(
        key in details and not _is_blank(details.get(key)) for key in DEPOSIT_DETAIL_KEYS
    )


def _parse_amount(value: object, path: str) -> int:
    if isinstance(value, bool):
        raise DepositValidationError(f"{path} must be a positive integer amount in paise")
    if isinstance(value, int):
        amount = value
    elif isinstance(value, float):
        if not (value == value and abs(value) != float("inf")) or not value.is_integer():
            raise DepositValidationError(f"{path} must be a positive integer amount in paise")
        amount = int(value)
    elif isinstance(value, Decimal):
        if not value.is_finite() or value != value.to_integral_value():
            raise DepositValidationError(f"{path} must be a positive integer amount in paise")
        amount = int(value)
    elif isinstance(value, str):
        raw = value.strip()
        if not raw:
            raise DepositValidationError(f"{path} must be a positive integer amount in paise")
        try:
            parsed = Decimal(raw)
        except InvalidOperation as exc:
            raise DepositValidationError(
                f"{path} must be a positive integer amount in paise"
            ) from exc
        if not parsed.is_finite() or parsed != parsed.to_integral_value():
            raise DepositValidationError(f"{path} must be a positive integer amount in paise")
        amount = int(parsed)
    else:
        raise DepositValidationError(f"{path} must be a positive integer amount in paise")
    if amount <= 0:
        raise DepositValidationError(f"{path} must be greater than zero")
    if amount > MAX_DEPOSIT_AMOUNT_PAISE:
        raise DepositValidationError(
            f"{path} must not exceed {MAX_DEPOSIT_AMOUNT_PAISE} paise"
        )
    return amount


def _parse_rate(value: object, path: str) -> Decimal:
    if isinstance(value, bool):
        raise DepositValidationError(f"{path} must be a percentage between 0 and 100")
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not (value == value and abs(value) != float("inf")):
            raise DepositValidationError(f"{path} must be a finite percentage between 0 and 100")
        raw = str(value)
    elif isinstance(value, Decimal):
        if not value.is_finite():
            raise DepositValidationError(f"{path} must be a finite percentage between 0 and 100")
        raw = str(value)
    elif isinstance(value, str):
        raw = value.strip()
        if not raw or _RATE_INPUT_RE.fullmatch(raw) is None:
            raise DepositValidationError(f"{path} must be a percentage between 0 and 100")
    else:
        raise DepositValidationError(f"{path} must be a percentage between 0 and 100")
    try:
        rate = Decimal(raw)
    except InvalidOperation as exc:
        raise DepositValidationError(
            f"{path} must be a percentage between 0 and 100"
        ) from exc
    if not rate.is_finite():
        raise DepositValidationError(f"{path} must be a finite percentage between 0 and 100")
    if rate < 0 or rate > MAX_ANNUAL_RATE_PCT:
        raise DepositValidationError(
            f"{path} must be between 0 and {MAX_ANNUAL_RATE_PCT} percent"
        )
    normalized = rate.normalize()
    exponent = normalized.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -MAX_RATE_DECIMALS:
        raise DepositValidationError(
            f"{path} can have at most {MAX_RATE_DECIMALS} decimal places"
        )
    return normalized


def _parse_tenure(value: object, path: str) -> int:
    if isinstance(value, bool):
        raise DepositValidationError(f"{path} must be a whole number of months")
    if isinstance(value, int):
        months = value
    elif isinstance(value, float):
        if not (value == value and abs(value) != float("inf")) or not value.is_integer():
            raise DepositValidationError(f"{path} must be a whole number of months")
        months = int(value)
    elif isinstance(value, Decimal):
        if not value.is_finite() or value != value.to_integral_value():
            raise DepositValidationError(f"{path} must be a whole number of months")
        months = int(value)
    elif isinstance(value, str):
        raw = value.strip()
        if not raw:
            raise DepositValidationError(f"{path} must be a whole number of months")
        try:
            parsed = Decimal(raw)
        except InvalidOperation as exc:
            raise DepositValidationError(f"{path} must be a whole number of months") from exc
        if not parsed.is_finite() or parsed != parsed.to_integral_value():
            raise DepositValidationError(f"{path} must be a whole number of months")
        months = int(parsed)
    else:
        raise DepositValidationError(f"{path} must be a whole number of months")
    if months <= 0:
        raise DepositValidationError(f"{path} must be greater than zero")
    if months > MAX_TENURE_MONTHS:
        raise DepositValidationError(f"{path} must not exceed {MAX_TENURE_MONTHS} months")
    return months


def _parse_date(value: object, path: str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        raise DepositValidationError(f"{path} must be an ISO date (YYYY-MM-DD)")
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise DepositValidationError(f"{path} must be an ISO date (YYYY-MM-DD)") from exc


def _canonical_rate(rate: Decimal) -> str:
    if rate == 0:
        return "0"
    return format(rate.normalize(), "f")


def _parse_frequency(
    value: object, path: str, allowed: tuple[str, ...]
) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DepositValidationError(f"{path} must be one of: {', '.join(allowed)}")
    frequency = value.strip().lower()
    if frequency not in allowed:
        raise DepositValidationError(f"{path} must be one of: {', '.join(allowed)}")
    return frequency


def _safe_add_months(value: date, months: int) -> date:
    try:
        return add_months(value, months)
    except (ValueError, OverflowError) as exc:
        raise DepositValidationError(
            "details.start_on and deposit tenure produce a date outside the supported "
            "calendar range"
        ) from exc


@dataclass(frozen=True)
class DepositTerms:
    category: str
    principal_paise: int | None
    monthly_installment_paise: int | None
    annual_rate_pct: Decimal
    start_on: date
    maturity_on: date
    tenure_months: int
    compounding_frequency: str
    payout_frequency: str


def _parse_terms(details: object, category: str) -> DepositTerms | None:
    """Parse validated terms from stored details; ``None`` when no deposit keys exist.

    Raises :class:`DepositValidationError` when deposit keys are present but incomplete or
    invalid. Does not itself enforce "start not in the future" (callers pass ``today`` to
    :func:`normalize_deposit_details` for that).
    """
    if category not in DEPOSIT_CATEGORIES:
        return None
    if details is None:
        return None
    if not isinstance(details, dict):
        raise DepositValidationError("details must be a JSON object")
    if not deposit_terms_present(details):
        return None

    if category == FD:
        if not _is_blank(details.get("monthly_installment_paise")):
            raise DepositValidationError(
                "details.monthly_installment_paise is only valid for RD deposits"
            )
        if _is_blank(details.get("principal_paise")):
            raise DepositValidationError(
                "details.principal_paise is required for FD deposit terms"
            )
        principal = _parse_amount(details.get("principal_paise"), "details.principal_paise")
        installment: int | None = None
    else:
        if not _is_blank(details.get("principal_paise")):
            raise DepositValidationError(
                "details.principal_paise is only valid for FD deposits"
            )
        if _is_blank(details.get("monthly_installment_paise")):
            raise DepositValidationError(
                "details.monthly_installment_paise is required for RD deposit terms"
            )
        installment = _parse_amount(
            details.get("monthly_installment_paise"), "details.monthly_installment_paise"
        )
        principal = None

    for key in _SHARED_REQUIRED_KEYS:
        if _is_blank(details.get(key)):
            raise DepositValidationError(f"details.{key} is required for deposit terms")

    rate = _parse_rate(details.get("annual_rate_pct"), "details.annual_rate_pct")
    start_on = _parse_date(details.get("start_on"), "details.start_on")

    raw_tenure = details.get("tenure_months")
    raw_maturity = details.get("maturity_on")
    tenure: int | None = None
    maturity_on: date | None = None
    if not _is_blank(raw_tenure):
        tenure = _parse_tenure(raw_tenure, "details.tenure_months")
        maturity_on = _safe_add_months(start_on, tenure)
    if not _is_blank(raw_maturity):
        supplied_maturity = _parse_date(raw_maturity, "details.maturity_on")
        if tenure is None:
            if supplied_maturity <= start_on:
                raise DepositValidationError(
                    "details.maturity_on must be after details.start_on"
                )
            for candidate in range(1, MAX_TENURE_MONTHS + 1):
                if _safe_add_months(start_on, candidate) == supplied_maturity:
                    tenure = candidate
                    break
            if tenure is None:
                raise DepositValidationError(
                    "details.maturity_on must be a whole number of months after "
                    "details.start_on (1–600 months); supply details.tenure_months instead"
                )
            maturity_on = supplied_maturity
        else:
            assert maturity_on is not None
            if supplied_maturity != maturity_on:
                raise DepositValidationError(
                    "details.maturity_on must equal details.start_on plus "
                    f"details.tenure_months ({maturity_on.isoformat()})"
                )
    if tenure is None or maturity_on is None:
        raise DepositValidationError(
            "details.tenure_months or details.maturity_on is required for deposit terms"
        )
    if maturity_on <= start_on:
        raise DepositValidationError("details.maturity_on must be after details.start_on")

    raw_payout = details.get("payout_frequency")
    payout = (
        DEFAULT_PAYOUT_FREQUENCY
        if _is_blank(raw_payout)
        else _parse_frequency(raw_payout, "details.payout_frequency", PAYOUT_FREQUENCIES)
    )
    if category == RD and payout != "cumulative":
        raise DepositValidationError(
            "details.payout_frequency must be cumulative for RD deposits (interest is paid at maturity)"
        )
    raw_compounding = details.get("compounding_frequency")
    if _is_blank(raw_compounding):
        compounding = (
            "simple"
            if payout == "periodic"
            else DEFAULT_COMPOUNDING_FREQUENCY
        )
    else:
        compounding = _parse_frequency(
            raw_compounding, "details.compounding_frequency", COMPOUNDING_FREQUENCIES
        )
    if payout == "periodic" and compounding != "simple":
        raise DepositValidationError(
            "details.compounding_frequency must be simple when details.payout_frequency is periodic"
        )

    return DepositTerms(
        category=category,
        principal_paise=principal,
        monthly_installment_paise=installment,
        annual_rate_pct=rate,
        start_on=start_on,
        maturity_on=maturity_on,
        tenure_months=tenure,
        compounding_frequency=compounding,
        payout_frequency=payout,
    )


def _growth_factor(rate_pct: Decimal, compounding: str, days: int) -> Decimal:
    """Growth factor for ``days`` ACT/365 from a value of 1 at rate ``rate_pct``."""
    if days <= 0 or rate_pct == 0:
        return _ONE
    years = Decimal(days) / DAYS_PER_YEAR
    if compounding == "simple":
        return _ONE + (rate_pct / _PERCENT) * years
    periods_per_year = Decimal(COMPOUNDING_PER_YEAR[compounding])
    with localcontext() as ctx:
        ctx.prec = _DECIMAL_PRECISION
        base = _ONE + (rate_pct / _PERCENT) / periods_per_year
        return base ** (periods_per_year * years)


def _to_paise(value: Decimal, label: str) -> int:
    rounded = int(round_paise(value))
    if rounded > MAX_DEPOSIT_VALUE_PAISE:
        raise DepositValidationError(f"{label} exceeds the maximum supported value")
    if rounded < 0:
        raise DepositValidationError(f"{label} cannot be negative")
    return rounded


def _clamp_progress(days: int, total_days: int) -> Decimal:
    if total_days <= 0 or days <= 0:
        return Decimal(0)
    if days >= total_days:
        return Decimal(100)
    return Decimal(days) / Decimal(total_days) * Decimal(100)


def _active_status(as_of: date, start_on: date, maturity_on: date) -> str:
    if as_of < start_on:
        return "upcoming"
    if as_of >= maturity_on:
        return "matured"
    return "active"


def _fd_summary(terms: DepositTerms, as_of: date) -> dict[str, Any]:
    assert terms.principal_paise is not None
    principal = terms.principal_paise
    start = terms.start_on
    maturity = terms.maturity_on
    total_days = max((maturity - start).days, 1)
    elapsed_days = 0
    if as_of >= maturity:
        elapsed_days = total_days
    elif as_of > start:
        elapsed_days = (as_of - start).days
    progress = _clamp_progress(elapsed_days, total_days)

    with localcontext() as ctx:
        ctx.prec = _DECIMAL_PRECISION
        if terms.payout_frequency == "periodic":
            total_interest = _to_paise(
                Decimal(principal)
                * (terms.annual_rate_pct / _PERCENT)
                * (Decimal(total_days) / DAYS_PER_YEAR),
                "deposit interest",
            )
            maturity_value = principal
            current_value = principal
            accrued_interest = 0
        else:
            maturity_factor = _growth_factor(
                terms.annual_rate_pct, terms.compounding_frequency, total_days
            )
            elapsed_factor = _growth_factor(
                terms.annual_rate_pct, terms.compounding_frequency, elapsed_days
            )
            maturity_value = _to_paise(
                Decimal(principal) * maturity_factor, "deposit maturity value"
            )
            current_value = _to_paise(
                Decimal(principal) * elapsed_factor, "deposit current value"
            )
            current_value = min(current_value, maturity_value)
            total_interest = maturity_value - principal
            accrued_interest = current_value - principal

    return {
        "kind": FD,
        "principal_paise": principal,
        "monthly_installment_paise": None,
        "annual_rate_pct": _canonical_rate(terms.annual_rate_pct),
        "start_on": start.isoformat(),
        "maturity_on": maturity.isoformat(),
        "tenure_months": terms.tenure_months,
        "compounding_frequency": terms.compounding_frequency,
        "payout_frequency": terms.payout_frequency,
        "maturity_value_paise": maturity_value,
        "current_value_paise": current_value,
        "invested_paise": principal,
        "total_committed_paise": principal,
        "accrued_interest_paise": accrued_interest,
        "total_interest_paise": total_interest,
        "installments_paid": None,
        "installments_total": None,
        "progress_pct": format_percent(progress),
        "status": _active_status(as_of, start, maturity),
    }


def _rd_summary(terms: DepositTerms, as_of: date) -> dict[str, Any]:
    assert terms.monthly_installment_paise is not None
    installment = terms.monthly_installment_paise
    start = terms.start_on
    maturity = terms.maturity_on
    months = terms.tenure_months
    total_committed = installment * months
    total_days = max((maturity - start).days, 1)
    elapsed_days = 0
    if as_of >= maturity:
        elapsed_days = total_days
    elif as_of > start:
        elapsed_days = (as_of - start).days
    progress = _clamp_progress(elapsed_days, total_days)

    due_dates = [_safe_add_months(start, index) for index in range(months)]
    with localcontext() as ctx:
        ctx.prec = _DECIMAL_PRECISION
        maturity_total = Decimal(0)
        for due in due_dates:
            maturity_total += Decimal(installment) * _growth_factor(
                terms.annual_rate_pct,
                terms.compounding_frequency,
                (maturity - due).days,
            )
        maturity_value = _to_paise(maturity_total, "RD maturity value")

        paid = 0
        if as_of >= maturity:
            paid = months
            current_value = maturity_value
        else:
            current_total = Decimal(0)
            for due in due_dates:
                if due <= as_of:
                    paid += 1
                    current_total += Decimal(installment) * _growth_factor(
                        terms.annual_rate_pct,
                        terms.compounding_frequency,
                        (as_of - due).days,
                    )
            current_value = _to_paise(current_total, "RD current value")
            current_value = min(current_value, maturity_value)
        invested = installment * paid
        accrued_interest = current_value - invested
        total_interest = maturity_value - total_committed

    return {
        "kind": RD,
        "principal_paise": None,
        "monthly_installment_paise": installment,
        "annual_rate_pct": _canonical_rate(terms.annual_rate_pct),
        "start_on": start.isoformat(),
        "maturity_on": maturity.isoformat(),
        "tenure_months": months,
        "compounding_frequency": terms.compounding_frequency,
        "payout_frequency": terms.payout_frequency,
        "maturity_value_paise": maturity_value,
        "current_value_paise": current_value,
        "invested_paise": invested,
        "total_committed_paise": total_committed,
        "accrued_interest_paise": accrued_interest,
        "total_interest_paise": total_interest,
        "installments_paid": paid,
        "installments_total": months,
        "progress_pct": format_percent(progress),
        "status": _active_status(as_of, start, maturity),
    }


def normalize_deposit_details(
    details: object, *, category: str, today: date | None = None
) -> dict[str, Any]:
    """Validate and canonicalise FD/RD ``details`` JSON.

    If no deposit-term keys are present the details are returned unchanged (legacy/manual
    mode; other existing keys are preserved). If any deposit-term key is non-blank the full
    required term set must be valid; unknown/unrelated keys are preserved. Explicit ``null``
    or blank strings clear keys (so PATCH can return to manual mode by nulling every term key).
    """
    if details is None:
        return {}
    if not isinstance(details, dict):
        raise DepositValidationError("details must be a JSON object")
    result = dict(details)
    for key in DEPOSIT_DETAIL_KEYS:
        if key in result and _is_blank(result[key]):
            result.pop(key, None)
    if not deposit_terms_present(result):
        return result
    terms = _parse_terms(result, category)
    assert terms is not None
    today = today or business_today()
    if terms.start_on > today:
        raise DepositValidationError("details.start_on cannot be in the future")
    summary = _fd_summary(terms, today) if category == FD else _rd_summary(terms, today)
    if summary["maturity_value_paise"] > MAX_DEPOSIT_VALUE_PAISE:
        raise DepositValidationError("deposit maturity value exceeds the maximum supported value")
    result["annual_rate_pct"] = _canonical_rate(terms.annual_rate_pct)
    result["start_on"] = terms.start_on.isoformat()
    result["tenure_months"] = terms.tenure_months
    result["maturity_on"] = terms.maturity_on.isoformat()
    result["compounding_frequency"] = terms.compounding_frequency
    result["payout_frequency"] = terms.payout_frequency
    if category == FD:
        assert terms.principal_paise is not None
        result["principal_paise"] = terms.principal_paise
        result.pop("monthly_installment_paise", None)
    else:
        assert terms.monthly_installment_paise is not None
        result["monthly_installment_paise"] = terms.monthly_installment_paise
        result.pop("principal_paise", None)
    return result


def compute_deposit_summary(
    details: object, category: str, *, as_of: date | None = None
) -> dict[str, Any] | None:
    """Return the computed FD/RD summary as of ``as_of`` (default business today).

    Returns ``None`` when no deposit terms are present. Raises
    :class:`DepositValidationError` when term keys are present but invalid.
    """
    terms = _parse_terms(details, category)
    if terms is None:
        return None
    as_of = as_of or business_today()
    summary = _fd_summary(terms, as_of) if category == FD else _rd_summary(terms, as_of)
    if summary["maturity_value_paise"] > MAX_DEPOSIT_VALUE_PAISE:
        raise DepositValidationError("deposit maturity value exceeds the maximum supported value")
    return summary


def deposit_effective_values(
    details: object, category: str, *, as_of: date | None = None
) -> tuple[int, int] | None:
    """Return ``(current_value_paise, invested_paise)`` for valid terms, else ``None``."""
    try:
        summary = compute_deposit_summary(details, category, as_of=as_of)
    except DepositValidationError:
        return None
    if summary is None:
        return None
    return int(summary["current_value_paise"]), int(summary["invested_paise"])


def deposit_cash_flows(
    details: object, category: str, *, as_of: date | None = None
) -> list[tuple[date, int]] | None:
    """Signed dated cash flows for XIRR of a term deposit (``None`` for manual mode).

    FD: principal outflow on ``start_on``; terminal value at ``as_of`` before maturity, or at
    ``maturity_on`` once matured. Periodic-payout FD adds the simple interest accrued/paid over
    the term as an inflow at the terminal date so its return is not reported as zero.
    RD: negative installment outflows on each due date up to ``as_of``, then the current value
    at ``as_of`` (or maturity value at ``maturity_on`` once matured).
    """
    terms = _parse_terms(details, category)
    if terms is None:
        return None
    as_of = as_of or business_today()
    if as_of < terms.start_on:
        return []
    summary = _fd_summary(terms, as_of) if category == FD else _rd_summary(terms, as_of)
    flows: list[tuple[date, int]] = []
    if category == FD:
        assert terms.principal_paise is not None
        flows.append((terms.start_on, -terms.principal_paise))
        if as_of >= terms.maturity_on:
            terminal = int(summary["maturity_value_paise"])
            if terms.payout_frequency == "periodic":
                terminal += int(summary["total_interest_paise"])
            flows.append((terms.maturity_on, terminal))
        else:
            terminal = int(summary["current_value_paise"])
            if terms.payout_frequency == "periodic":
                elapsed_days = max((as_of - terms.start_on).days, 0)
                with localcontext() as ctx:
                    ctx.prec = _DECIMAL_PRECISION
                    interest = round_paise(
                        Decimal(terms.principal_paise)
                        * (terms.annual_rate_pct / _PERCENT)
                        * (Decimal(elapsed_days) / DAYS_PER_YEAR)
                    )
                terminal += int(interest)
            if terminal > 0:
                flows.append((as_of, terminal))
    else:
        assert terms.monthly_installment_paise is not None
        for index in range(terms.tenure_months):
            due = _safe_add_months(terms.start_on, index)
            if due <= as_of:
                flows.append((due, -terms.monthly_installment_paise))
        if as_of >= terms.maturity_on:
            flows.append((terms.maturity_on, int(summary["maturity_value_paise"])))
        else:
            terminal = int(summary["current_value_paise"])
            if terminal > 0:
                flows.append((as_of, terminal))
    return [(day, amount) for day, amount in flows if amount != 0]
