"""Business-timezone date helpers."""

from __future__ import annotations

from datetime import UTC, date, datetime

from wealthtracker.domain.dates import business_date, business_today


def test_business_date_converts_utc_to_kolkata_boundary():
    before_midnight_ist = datetime(2026, 12, 26, 18, 29, tzinfo=UTC)
    at_midnight_ist = datetime(2026, 12, 26, 18, 30, tzinfo=UTC)
    assert business_date(before_midnight_ist) == date(2026, 12, 26)
    assert business_date(at_midnight_ist) == date(2026, 12, 27)
    assert business_today(before_midnight_ist) == date(2026, 12, 26)
    assert business_today(at_midnight_ist) == date(2026, 12, 27)
    # SQLite may return naive timestamps; they are treated as UTC.
    assert business_date(datetime(2026, 12, 26, 18, 30)) == date(2026, 12, 27)
