"""Money primitives.

All monetary values are stored and computed as integer paise (1/100 rupee).
Floating point is never used for money: rates and divisions use
:mod:`decimal` and round half-up to the nearest paise.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import NewType

Paise = NewType("Paise", int)

ZERO: Paise = Paise(0)
MAX_MONEY_PAISE = 2**63 - 1

_RUPEE_SCALE = Decimal("100")
_ONE = Decimal("1")


def paise(value: int) -> Paise:
    """Coerce an integer amount of paise to the :class:`Paise` newtype."""
    return Paise(int(value))


def round_paise(value: Decimal) -> Paise:
    """Round a Decimal amount of paise to the nearest integer paise (half-up)."""
    return Paise(int(value.quantize(_ONE, rounding=ROUND_HALF_UP)))


def from_rupees(value: Decimal | int | float | str) -> Paise:
    """Convert a rupee amount (e.g. ``"1000.50"``) to integer paise (half-up)."""
    return round_paise(Decimal(str(value)) * _RUPEE_SCALE)


def to_rupees(value: Paise) -> Decimal:
    """Convert integer paise to a Decimal rupee amount."""
    return Decimal(int(value)) / _RUPEE_SCALE
