"""Display formatting: Indian grouping, compact money, percentages, dates."""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from wealthtracker.domain.money import Paise

_CRORE_PAISE = 10_000_000 * 100  # paise in one crore
_LAKH_PAISE = 100_000 * 100  # paise in one lakh
_MIN_LAKH_PAISE = 10_000 * 100  # compact lakh form starts at ₹10,000


def _group_indian(integer_part: str) -> str:
    """Group digits in Indian style: rightmost 3, then groups of 2."""
    if len(integer_part) <= 3:
        return integer_part
    head, tail = integer_part[:-3], integer_part[-3:]
    groups: list[str] = []
    while head:
        groups.append(head[-2:])
        head = head[:-2]
    groups.reverse()
    return ",".join(groups + [tail])


def format_inr(value: Paise) -> str:
    """Format paise as Indian-grouped rupees, e.g. ``₹1,01,88,573``."""
    amount = int(value)
    sign = "-" if amount < 0 else ""
    amount = abs(amount)
    rupees, paise_part = divmod(amount, 100)
    grouped = _group_indian(str(rupees))
    if paise_part:
        return f"{sign}₹{grouped}.{paise_part:02d}"
    return f"{sign}₹{grouped}"


def format_compact(value: Paise) -> str:
    """Compact Indian money for dense screens, e.g. ``₹1.14 Cr``, ``₹60.3 L``.

    Crore uses two decimals, lakh one. Below ₹10,000 falls back to full grouping.
    """
    amount = int(value)
    sign = "-" if amount < 0 else ""
    a = abs(amount)
    if a >= _CRORE_PAISE:
        return f"{sign}₹{a / _CRORE_PAISE:.2f} Cr"
    if a >= _MIN_LAKH_PAISE:
        return f"{sign}₹{a / _LAKH_PAISE:.1f} L"
    return format_inr(value)


def format_percent(value: Decimal) -> str:
    """Format a 0–100 scale percentage to one decimal, e.g. ``78.9%``."""
    rounded = value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return f"{rounded:.1f}%"


def format_date(value: date) -> str:
    """Format a date as ``DD/MM/YYYY``."""
    return value.strftime("%d/%m/%Y")
