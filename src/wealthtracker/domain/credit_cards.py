"""Pure billing-cycle, split, and utilization helpers for credit cards."""

from __future__ import annotations

import calendar
from datetime import date


def clamp_day(year: int, month: int, day: int) -> date:
    """Return ``date(year, month, day)`` clamping days 29..31 to the month's last day."""
    if not 1 <= month <= 12:
        raise ValueError(f"month must be between 1 and 12, got {month}")
    if not 1 <= day <= 31:
        raise ValueError(f"day must be between 1 and 31, got {day}")
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(day, last_day))


def compute_due_date(
    billing_month: str, due_day: int, statement_day: int | None = None
) -> date:
    """Compute a bill's due date from ``billing_month`` (YYYY-MM) and cycle days.

    When ``statement_day`` is provided and ``due_day <= statement_day``, the due date
    rolls over to the following calendar month.
    """
    parts = billing_month.split("-")
    if (
        len(parts) != 2
        or len(parts[0]) != 4
        or len(parts[1]) != 2
        or not parts[0].isdigit()
        or not parts[1].isdigit()
    ):
        raise ValueError(f"billing_month must be in YYYY-MM format, got {billing_month!r}")
    year = int(parts[0])
    month = int(parts[1])
    if not 1 <= month <= 12:
        raise ValueError(f"billing_month month must be between 01 and 12, got {billing_month!r}")
    if not 1 <= due_day <= 31:
        raise ValueError(f"due_day must be between 1 and 31, got {due_day}")
    if statement_day is not None:
        if not 1 <= statement_day <= 31:
            raise ValueError(f"statement_day must be between 1 and 31, got {statement_day}")
        if due_day <= statement_day:
            if month == 12:
                year += 1
                month = 1
            else:
                month += 1
    return clamp_day(year, month, due_day)


def compute_own_pocket_paise(
    statement_amount_paise: int, split_amounts_paise: list[int]
) -> int:
    """Return the statement amount minus reimbursed/shared split amounts."""
    for amount in split_amounts_paise:
        if amount < 0:
            raise ValueError("split amounts must be non-negative")
    total_splits = sum(split_amounts_paise)
    if total_splits > statement_amount_paise:
        raise ValueError("total split amounts cannot exceed statement amount")
    return statement_amount_paise - total_splits


def compute_utilization_pct(unpaid_paise: int, limit_paise: int | None) -> float | None:
    """Return credit utilization percentage rounded to 2 decimals, or ``None`` if no limit."""
    if limit_paise is None or limit_paise <= 0:
        return None
    return round((unpaid_paise / limit_paise) * 100.0, 2)
