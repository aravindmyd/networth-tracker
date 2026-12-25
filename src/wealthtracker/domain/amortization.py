"""Reducing-balance loan amortization.

The schedule is computed with :mod:`decimal` and rounded half-up to integer
paise. The final instalment absorbs any rounding drift so the balance closes
exactly at zero.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_CEILING, Decimal

from wealthtracker.domain.money import Paise, paise, round_paise

_PERCENT = Decimal("100")
_MONTHS = Decimal("12")


@dataclass(frozen=True)
class ScheduleLine:
    number: int
    emi: Paise
    principal: Paise
    interest: Paise
    balance: Paise  # closing balance after this instalment
    due_date: date | None = None


def _monthly_rate(annual_rate_pct: Decimal) -> Decimal:
    return annual_rate_pct / _MONTHS / _PERCENT


def emi_amount(principal: Paise, annual_rate_pct: Decimal, tenure_months: int) -> Paise:
    """Monthly EMI for a reducing-balance loan."""
    if tenure_months <= 0:
        raise ValueError("tenure_months must be positive")
    p = Decimal(int(principal))
    r = _monthly_rate(annual_rate_pct)
    n = Decimal(tenure_months)
    if r == 0:
        return round_paise(p / n)
    factor = (1 + r) ** n
    return round_paise(p * r * factor / (factor - 1))


def _add_months(value: date, months: int) -> date:
    total = value.year * 12 + (value.month - 1) + months
    year, month0 = divmod(total, 12)
    month = month0 + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(value.day, last_day))


def build_schedule(
    principal: Paise,
    annual_rate_pct: Decimal,
    tenure_months: int,
    *,
    emi: Paise | None = None,
    first_due_date: date | None = None,
) -> list[ScheduleLine]:
    """Build a full amortization schedule.

    If ``emi`` is omitted it is derived from principal/rate/tenure. The final
    instalment is adjusted so principal sums exactly and the balance ends at 0.
    """
    if tenure_months <= 0:
        raise ValueError("tenure_months must be positive")

    r = _monthly_rate(annual_rate_pct)
    n = int(tenure_months)
    emi_value = emi if emi is not None else emi_amount(principal, annual_rate_pct, n)

    balance = int(principal)
    lines: list[ScheduleLine] = []
    for index in range(1, n + 1):
        interest = round_paise(Decimal(balance) * r)
        if index == n:
            principal_part = paise(balance)
            emi_part = paise(int(principal_part) + int(interest))
        else:
            principal_part = paise(int(emi_value) - int(interest))
            emi_part = emi_value
        new_balance = paise(max(balance - int(principal_part), 0))
        due = _add_months(first_due_date, index - 1) if first_due_date else None
        lines.append(ScheduleLine(index, emi_part, principal_part, interest, new_balance, due))
        balance = int(new_balance)

    return lines


def remaining_months(balance: Paise, annual_rate_pct: Decimal, emi: Paise) -> int:
    """Number of instalments needed to clear ``balance`` at the given EMI."""
    p = Decimal(int(balance))
    r = _monthly_rate(annual_rate_pct)
    e = Decimal(int(emi))
    if e <= 0:
        raise ValueError("emi must be positive")
    if r == 0:
        return int((p / e).to_integral_value(rounding=ROUND_CEILING))
    if e <= r * p:
        raise ValueError("emi does not cover the interest")
    return int(((e / (e - r * p)).ln() / (1 + r).ln()).to_integral_value(rounding=ROUND_CEILING))


def recast_reduce_tenure(
    balance: Paise, annual_rate_pct: Decimal, emi: Paise, *, first_due_date: date | None = None
) -> list[ScheduleLine]:
    """Rebuild a schedule after a prepayment, keeping the EMI and reducing tenure."""
    if int(balance) <= 0:
        return []
    return build_schedule(
        balance,
        annual_rate_pct,
        remaining_months(balance, annual_rate_pct, emi),
        emi=emi,
        first_due_date=first_due_date,
    )


def recast_reduce_emi(balance: Paise, annual_rate_pct: Decimal, remaining: int) -> Paise:
    """New EMI after a prepayment, keeping the remaining tenure."""
    return emi_amount(balance, annual_rate_pct, remaining)
