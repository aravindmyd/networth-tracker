"""Units and NAV tracking for stocks and mutual funds (pure).

Stocks and mutual funds may optionally be tracked by a number of ``units`` and a per-unit
NAV in paise (``nav_paise``), stored as Decimals. The holding value is::

    value_paise = round_half_up(units × nav_paise)

The result is integer paise, rounded half-up with :func:`domain.money.round_paise`. Legacy
rupee-only investment assets keep ``units`` and ``nav_paise`` unset and continue to use the
rupee investment ledger unchanged.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation, localcontext

from wealthtracker.domain.money import round_paise

UNITS_NAV_CATEGORIES = ("stocks", "mutual_funds")
UNITS_SCALE = Decimal("0.000001")  # 6 decimal places
NAV_PAISE_SCALE = Decimal("0.0001")  # 4 decimal places of paise (= 6 decimal rupees)
MAX_UNITS = Decimal("1000000000000")  # 1 trillion units
MAX_NAV_PAISE = Decimal("100000000000000")  # 1e14 paise (₹1e12) per unit
MAX_VALUE_PAISE = 2**63 - 1  # assets.current_value_paise BigInteger ceiling
_DECIMAL_TEXT_RE = re.compile(r"^[0-9]+(?:\.[0-9]+)?$", re.ASCII)


class UnitsNavError(ValueError):
    """User-facing validation error for units/NAV inputs."""


def is_units_nav_category(category: str) -> bool:
    return category in UNITS_NAV_CATEGORIES


def has_units_nav_text(value: object) -> bool:
    """Whether a raw field was supplied (non-None and, for strings, non-blank)."""
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    return True


def _parse_positive_decimal(
    raw: object,
    *,
    label: str,
    max_value: Decimal,
    scale: Decimal,
    places: int,
) -> Decimal:
    if isinstance(raw, bool):
        raise UnitsNavError(f"{label} must be a positive decimal number")
    if isinstance(raw, Decimal):
        text = format(raw, "f")
    elif isinstance(raw, int):
        text = str(raw)
    elif isinstance(raw, str):
        text = raw.strip()
    else:
        raise UnitsNavError(f"{label} must be a positive decimal number")
    if not _DECIMAL_TEXT_RE.fullmatch(text):
        raise UnitsNavError(f"{label} must be a positive decimal number")
    try:
        value = Decimal(text)
    except InvalidOperation as exc:  # pragma: no cover - regex guards this
        raise UnitsNavError(f"{label} must be a positive decimal number") from exc
    if not value.is_finite():
        raise UnitsNavError(f"{label} must be a finite decimal number")
    if value <= 0:
        raise UnitsNavError(f"{label} must be positive")
    if value > max_value:
        raise UnitsNavError(
            f"{label} must be at most {format_decimal_plain(max_value)}"
        )
    quantized = value.quantize(scale)
    if quantized != value:
        raise UnitsNavError(
            f"{label} can have at most {places} decimal place"
            f"{'' if places == 1 else 's'}"
        )
    return quantized


def parse_units_decimal(raw: object) -> Decimal:
    """Validate one units value (positive, <= 6 decimal places, bounded)."""
    return _parse_positive_decimal(
        raw, label="units", max_value=MAX_UNITS, scale=UNITS_SCALE, places=6
    )


def parse_nav_paise_decimal(raw: object) -> Decimal:
    """Validate one nav_paise value (positive Decimal paise, <= 4 decimal places)."""
    return _parse_positive_decimal(
        raw, label="nav_paise", max_value=MAX_NAV_PAISE, scale=NAV_PAISE_SCALE, places=4
    )


CALCULATION_PRECISION = 60


def compute_units_nav_value_paise(units: Decimal, nav_paise: Decimal) -> int:
    """Return ``round_half_up(units × nav_paise)`` in integer paise.

    Inputs have up to 19 significant digits each (product up to 38 digits); the default
    Decimal context (28 digits) rounds the product before half-up quantization, so use an
    explicit wider context to keep the multiplication and final rounding exact.
    """
    with localcontext() as context:
        context.prec = CALCULATION_PRECISION
        return int(round_paise(Decimal(units) * Decimal(nav_paise)))


def parse_units_nav_pair(
    units_raw: object, nav_raw: object
) -> tuple[Decimal, Decimal] | None:
    """Parse an optional ``(units, nav_paise)`` pair.

    Both fields must be omitted/blank together or both supplied as positive, bounded
    decimals respecting the column precision. Returns normalized Decimals or ``None``.
    """
    units_supplied = has_units_nav_text(units_raw)
    nav_supplied = has_units_nav_text(nav_raw)
    if not units_supplied and not nav_supplied:
        return None
    if units_supplied != nav_supplied:
        raise UnitsNavError("units and nav_paise must be provided together")
    units = parse_units_decimal(units_raw)
    nav_paise = parse_nav_paise_decimal(nav_raw)
    value = compute_units_nav_value_paise(units, nav_paise)
    if value <= 0:
        raise UnitsNavError("units × nav_paise must be at least 1 paisa")
    if value > MAX_VALUE_PAISE:
        raise UnitsNavError(
            f"units × nav_paise ({value} paise) exceeds the maximum supported value"
        )
    return units, nav_paise


def format_decimal_plain(value: Decimal | None) -> str | None:
    """Canonical plain decimal string without trailing fractional zeros or exponent."""
    if value is None:
        return None
    decimal_value = Decimal(value)
    text = format(decimal_value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in ("", "-0"):
        return "0"
    return text
