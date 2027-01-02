"""Upcoming-obligations date helpers (pure, no I/O)."""

from __future__ import annotations

from datetime import date, timedelta

from wealthtracker.domain.dates import add_months

DEFAULT_UPCOMING_DAYS = 60
MAX_UPCOMING_DAYS = 365

PREMIUM_FREQUENCY_MONTHS: dict[str, int] = {
    "monthly": 1,
    "quarterly": 3,
    "semi_annual": 6,
    "half_yearly": 6,
    "annual": 12,
    "yearly": 12,
    "biennial": 24,
    "triennial": 36,
}


def days_until(due_on: date, today: date) -> int:
    """Signed calendar days from ``today`` to ``due_on`` (negative when overdue)."""
    return (due_on - today).days


def horizon_end(today: date, days: int) -> date:
    """Latest due date included in an upcoming window (inclusive)."""
    if days < 1 or days > MAX_UPCOMING_DAYS:
        raise ValueError(f"days must be between 1 and {MAX_UPCOMING_DAYS}")
    return today + timedelta(days=days)


def is_within_horizon(due_on: date, today: date, days: int) -> bool:
    """True for overdue/today/future dates up to ``days`` ahead (inclusive)."""
    return due_on <= horizon_end(today, days)


def next_premium_due_on(due_on: date, frequency: str) -> date:
    """Advance a policy's next premium due date by its payment frequency.

    Unknown frequencies fall back to annual, matching the existing insurance service rule.
    """
    return add_months(due_on, PREMIUM_FREQUENCY_MONTHS.get(frequency, 12))
