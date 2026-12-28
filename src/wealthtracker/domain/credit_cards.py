"""Pure credit card billing-cycle, bill-split, and utilization helpers."""

from __future__ import annotations

import calendar
import re
from collections.abc import Sequence
from datetime import date

_BILLING_MONTH_RE = re.compile(r"^\d{4}-\d{2}$")


def clamp_day(year: int, month: int, day: int) -> date:
    """Return ``date(year, month, day)``, clamping days 29..31 to the month end."""
    if month < 1 or month > 12:
        raise ValueError("month must be between 1 and 12")
    if day < 1 or day > 31:
        raise ValueError("day must be between 1 and 31")
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(day, last_day))


def compute_due_date(
    billing_month: str, due_day: int, statement_day: int | None = None
) -> date:
    """Compute a bill due date for ``YYYY-MM``.

    When ``statement_day`` is provided and ``due_day <= statement_day``, the due date
    rolls into the following calendar month (including Dec -> Jan year rollover).
    """
    if not _BILLING_MONTH_RE.match(billing_month):
        raise ValueError("billing_month must be in YYYY-MM format")
    year = int(billing_month[:4])
    month = int(billing_month[5:7])
    if month < 1 or month > 12:
        raise ValueError("billing_month must have a month between 01 and 12")
    if due_day < 1 or due_day > 31:
        raise ValueError("due_day must be between 1 and 31")
    if statement_day is not None and (statement_day < 1 or statement_day > 31):
        raise ValueError("statement_day must be between 1 and 31")

    if statement_day is not None and due_day <= statement_day:
        if month == 12:
            return clamp_day(year + 1, 1, due_day)
        return clamp_day(year, month + 1, due_day)
    return clamp_day(year, month, due_day)


def compute_own_pocket_paise(
    statement_amount_paise: int, split_amounts_paise: Sequence[int]
) -> int:
    """Return ``statement_amount_paise - sum(split_amounts_paise)``.

    Raises ``ValueError`` if ``statement_amount_paise`` or any split is negative, or if
    splits exceed the statement amount.
    """
    if statement_amount_paise < 0:
        raise ValueError("statement_amount_paise cannot be negative")
    total_splits = 0
    for amount in split_amounts_paise:
        if amount < 0:
            raise ValueError("split amount cannot be negative")
        total_splits += amount
    if total_splits > statement_amount_paise:
        raise ValueError("split amounts cannot exceed statement amount")
    return statement_amount_paise - total_splits


def compute_utilization_pct(unpaid_paise: int, limit_paise: int | None) -> float | None:
    """Return credit utilization percentage rounded to 1 decimal place, or ``None``.

    Returns ``None`` when ``limit_paise`` is missing or non-positive. Negative unpaid
    balances (overpayments/credits) return ``0.0``; values above the limit may exceed
    ``100.0``.
    """
    if limit_paise is None or limit_paise <= 0:
        return None
    if unpaid_paise <= 0:
        return 0.0
    return round((unpaid_paise / limit_paise) * 100.0, 1)
