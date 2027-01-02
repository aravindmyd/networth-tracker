from datetime import UTC, date, datetime

import pytest

from wealthtracker.domain.dates import today_in
from wealthtracker.domain.upcoming import (
    days_until,
    horizon_end,
    is_within_horizon,
    next_premium_due_on,
)


def test_days_until_and_horizon_boundaries():
    today = date(2026, 1, 15)
    assert days_until(date(2026, 1, 15), today) == 0
    assert days_until(date(2026, 1, 25), today) == 10
    assert days_until(date(2026, 1, 5), today) == -10

    assert horizon_end(today, 1) == date(2026, 1, 16)
    assert horizon_end(today, 60) == date(2026, 3, 16)
    assert is_within_horizon(date(2025, 12, 1), today, 60)  # overdue included
    assert is_within_horizon(today, today, 60)
    assert is_within_horizon(date(2026, 3, 16), today, 60)  # inclusive end
    assert not is_within_horizon(date(2026, 3, 17), today, 60)


@pytest.mark.parametrize("days", [0, -1, 366])
def test_horizon_rejects_out_of_range_days(days):
    with pytest.raises(ValueError, match="days must be between 1 and 365"):
        horizon_end(date(2026, 1, 15), days)


def test_next_premium_due_on_frequencies_and_leap_months():
    assert next_premium_due_on(date(2026, 1, 31), "monthly") == date(2026, 2, 28)
    assert next_premium_due_on(date(2028, 1, 31), "monthly") == date(2028, 2, 29)
    assert next_premium_due_on(date(2026, 11, 30), "quarterly") == date(2027, 2, 28)
    assert next_premium_due_on(date(2026, 8, 31), "half_yearly") == date(2027, 2, 28)
    assert next_premium_due_on(date(2026, 3, 15), "semi_annual") == date(2026, 9, 15)
    assert next_premium_due_on(date(2026, 12, 31), "yearly") == date(2027, 12, 31)
    assert next_premium_due_on(date(2024, 2, 29), "annual") == date(2025, 2, 28)
    assert next_premium_due_on(date(2026, 1, 15), "biennial") == date(2028, 1, 15)
    assert next_premium_due_on(date(2024, 2, 29), "biennial") == date(2026, 2, 28)
    assert next_premium_due_on(date(2026, 1, 15), "triennial") == date(2029, 1, 15)
    assert next_premium_due_on(date(2024, 2, 29), "triennial") == date(2027, 2, 28)
    # Unknown frequency keeps the existing insurance-service annual fallback.
    assert next_premium_due_on(date(2026, 1, 10), "weekly") == date(2027, 1, 10)


def test_today_in_uses_household_timezone_and_falls_back():
    # 20:00 UTC on 31 Mar is already 01:30 IST on 1 Apr.
    moment = datetime(2026, 3, 31, 20, 0, tzinfo=UTC)
    assert today_in("Asia/Kolkata", now=moment) == date(2026, 4, 1)
    assert today_in("UTC", now=moment) == date(2026, 3, 31)
    assert today_in("Pacific/Kiritimati", now=moment) == date(2026, 4, 1)
    assert today_in("America/Los_Angeles", now=moment) == date(2026, 3, 31)
    assert today_in("Not/AZone", now=moment) == date(2026, 4, 1)
    assert today_in(None, now=moment) == date(2026, 4, 1)
    assert today_in("", now=moment) == date(2026, 4, 1)
    # Naive datetimes are treated as UTC.
    assert today_in("Asia/Kolkata", now=datetime(2026, 3, 31, 20, 0)) == date(2026, 4, 1)
