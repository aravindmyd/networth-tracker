"""Date helpers shared by services."""

from __future__ import annotations

import calendar
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

BUSINESS_TIMEZONE = "Asia/Kolkata"


def add_months(value: date, months: int) -> date:
    """Add months to a date, clamping to the last day of the target month."""
    total = value.year * 12 + (value.month - 1) + months
    year, month0 = divmod(total, 12)
    month = month0 + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(value.day, last_day))


def today_in(timezone_name: str | None = None, *, now: datetime | None = None) -> date:
    """Current calendar date in an IANA timezone (default Asia/Kolkata).

    Unknown/blank timezones fall back to the business timezone so a legacy household row
    never breaks date-based views.
    """
    name = (timezone_name or "").strip() or BUSINESS_TIMEZONE
    try:
        zone = ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        zone = ZoneInfo(BUSINESS_TIMEZONE)
    moment = now or datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(zone).date()
