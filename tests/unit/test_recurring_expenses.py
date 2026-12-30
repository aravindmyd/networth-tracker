"""Unit tests for recurring expenses helpers."""

from __future__ import annotations

from datetime import date

import pytest

from wealthtracker.services.errors import DomainError
from wealthtracker.services.recurring_expenses import advance_due_date


@pytest.mark.parametrize(
    ("current_date", "cadence", "day_of_month", "expected"),
    [
        # Monthly basic & year rollover
        (date(2026, 5, 15), "monthly", 15, date(2026, 6, 15)),
        (date(2026, 12, 10), "monthly", 10, date(2027, 1, 10)),
        # Month-end clamping (non-leap year)
        (date(2026, 1, 31), "monthly", 31, date(2026, 2, 28)),
        (date(2026, 2, 28), "monthly", 31, date(2026, 3, 31)),
        (date(2026, 3, 31), "monthly", 31, date(2026, 4, 30)),
        (date(2026, 4, 30), "monthly", 31, date(2026, 5, 31)),
        # Month-end clamping (leap year)
        (date(2024, 1, 31), "monthly", 31, date(2024, 2, 29)),
        (date(2024, 2, 29), "monthly", 31, date(2024, 3, 31)),
        (date(2024, 1, 30), "monthly", 30, date(2024, 2, 29)),
        # Quarterly
        (date(2026, 1, 15), "quarterly", 15, date(2026, 4, 15)),
        (date(2026, 11, 30), "quarterly", 31, date(2027, 2, 28)),
        (date(2023, 11, 30), "quarterly", 31, date(2024, 2, 29)),
        (date(2026, 10, 31), "quarterly", 31, date(2027, 1, 31)),
        # Yearly
        (date(2026, 6, 1), "yearly", 1, date(2027, 6, 1)),
        (date(2024, 2, 29), "yearly", 29, date(2025, 2, 28)),
        (date(2025, 2, 28), "yearly", 29, date(2026, 2, 28)),
        (date(2027, 2, 28), "yearly", 29, date(2028, 2, 29)),
    ],
)
def test_advance_due_date(
    current_date: date, cadence: str, day_of_month: int, expected: date
) -> None:
    assert advance_due_date(current_date, cadence, day_of_month) == expected


def test_advance_due_date_rejects_invalid_cadence() -> None:
    with pytest.raises(DomainError, match="Invalid cadence"):
        advance_due_date(date(2026, 1, 1), "weekly", 1)


@pytest.mark.parametrize("bad_day", [0, -1, 32, 100])
def test_advance_due_date_rejects_invalid_day_of_month(bad_day: int) -> None:
    with pytest.raises(DomainError, match="day_of_month"):
        advance_due_date(date(2026, 1, 1), "monthly", bad_day)
