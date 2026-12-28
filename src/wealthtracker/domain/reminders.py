"""Reminder date windows and period markers (pure, no I/O)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

# Loan EMIs: start 3 days before due, catch up on days 0–2 if the job missed day -3,
# and fire once for an overdue unpaid EMI (stable dedupe window = 3).
EMI_REMINDER_WINDOW_DAYS = 3
# Insurance premiums and loan/gold-loan maturities: exact 30, 7 and 1 days before.
PREMIUM_REMINDER_DAYS: tuple[int, ...] = (30, 7, 1)
MATURITY_REMINDER_DAYS: tuple[int, ...] = (30, 7, 1)
# Credit card bills: exact 30, 7 and 1 days before, plus catch-up on/after due date.
CREDIT_CARD_BILL_REMINDER_DAYS: tuple[int, ...] = (30, 7, 1)


def matching_window(days_until: int, windows: Sequence[int]) -> int | None:
    """Return the matching exact days-before window, or ``None`` when outside all windows.

    Overdue (negative) and same-day (zero) obligations do not match exact reminder windows.
    """
    return days_until if days_until in windows else None


def credit_card_bill_reminder_window(days_until: int) -> int | None:
    """Return the reminder window for unpaid credit card bills.

    Fires at 30, 7, and 1 days before the due date, and once on or after the due date
    (stable window ``0``) so due-today and overdue bills stay deduplicated across days.
    """
    if days_until <= 0:
        return 0
    return matching_window(days_until, CREDIT_CARD_BILL_REMINDER_DAYS)


def emi_reminder_window(days_until: int) -> int | None:
    """Return the stable EMI window (3) for due-soon or overdue unpaid EMIs.

    ``days_until`` is positive before the due date, zero on the due date and negative when
    overdue. Any value up to 3 (including overdue) maps to the same window marker so the
    per-entity/period dedupe key stays stable across catch-up days.
    """
    if days_until <= EMI_REMINDER_WINDOW_DAYS:
        return EMI_REMINDER_WINDOW_DAYS
    return None


def month_period(today: date) -> str:
    """Monthly reminder period marker in ``YYYY-MM`` form."""
    return today.strftime("%Y-%m")
