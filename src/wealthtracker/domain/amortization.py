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
MAX_LOAN_TENURE_MONTHS = 1_200


@dataclass(frozen=True)
class ScheduleLine:
    number: int
    emi: Paise
    principal: Paise
    interest: Paise
    balance: Paise  # closing balance after this instalment
    due_date: date | None = None


@dataclass(frozen=True)
class StoredPaymentSplit:
    """Stored principal/interest allocation for historical split inference."""

    amount_paise: int
    principal_paise: int
    interest_paise: int


def auto_payment_split(
    amount_paise: int,
    *,
    scheduled_emi: int | None = None,
    scheduled_principal: int | None = None,
    scheduled_interest: int | None = None,
    outstanding_principal: int = 0,
) -> tuple[int, int]:
    """Derive the default regular-payment ``(principal, interest)`` split."""
    if (
        scheduled_emi is not None
        and scheduled_principal is not None
        and scheduled_interest is not None
    ):
        if amount_paise == scheduled_emi:
            return scheduled_principal, scheduled_interest
        if amount_paise < scheduled_emi:
            principal = (
                round(scheduled_principal * amount_paise / scheduled_emi)
                if scheduled_emi > 0
                else 0
            )
            return principal, amount_paise - principal
        return amount_paise - scheduled_interest, scheduled_interest
    principal = min(amount_paise, max(outstanding_principal, 0))
    return principal, amount_paise - principal


def infer_legacy_explicit_splits(
    *,
    opening_paid_instalments: int,
    principal_paise: int,
    schedule: list[ScheduleLine],
    payments: list[StoredPaymentSplit],
) -> list[bool]:
    """Infer ``split_explicit`` flags for legacy non-gold, no-prepayment history.

    Replays auto-split rules chronologically. A stored split differing from the auto
    derivation is marked explicit; the simulation then uses the stored split so later
    rows are compared against the same baseline replay will use. Invalid legacy stored
    splits are still marked explicit (no crash here); later replay raises a conflict.
    """
    if schedule:
        outstanding = max(
            int(schedule[0].balance) + int(schedule[0].principal), 0
        )
    else:
        outstanding = max(int(principal_paise), 0)
    flags: list[bool] = []
    for regular_count, payment in enumerate(payments):
        amount = int(payment.amount_paise)
        next_number = max(int(opening_paid_instalments), 0) + regular_count + 1
        item = next((line for line in schedule if line.number == next_number), None)
        if item is not None:
            auto_principal, auto_interest = auto_payment_split(
                amount,
                scheduled_emi=int(item.emi),
                scheduled_principal=int(item.principal),
                scheduled_interest=int(item.interest),
            )
        else:
            auto_principal, auto_interest = auto_payment_split(
                amount, outstanding_principal=outstanding
            )
        stored_principal = int(payment.principal_paise)
        stored_interest = int(payment.interest_paise)
        explicit = (
            stored_principal != auto_principal or stored_interest != auto_interest
        )
        flags.append(explicit)
        applied_principal = stored_principal if explicit else auto_principal
        outstanding = max(outstanding - max(applied_principal, 0), 0)
    return flags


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
