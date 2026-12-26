"""Real-estate area/rate valuation (pure domain helpers).

Real estate can be valued from its area in square feet and a current rate in paise per
square foot: ``current value = round(area_sqft × rate_paise_per_sqft)`` (half-up to the
nearest paise). Optional dated rate history lives in the same ``details`` JSON object, so
no database migration is required and older assets without a rate keep their manual
current value.
"""

from __future__ import annotations

import math
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from wealthtracker.domain.money import round_paise

MAX_AREA_SQFT = Decimal("10000000")  # 10 million sq.ft
MAX_RATE_PAISE_PER_SQFT = 1_000_000_000  # ₹1 crore per sq.ft in paise
MAX_REAL_ESTATE_VALUE_PAISE = 9_000_000_000_000_000  # stays within JS safe integer
MAX_AREA_DECIMALS = 6
MAX_RATE_HISTORY_ENTRIES = 500
MAX_RATE_NOTE_LENGTH = 200
RATE_HISTORY_KEYS = frozenset({"on", "rate_paise_per_sqft", "note"})


class RealEstateValidationError(ValueError):
    """User-facing validation error for real-estate ``details`` fields."""


def _parse_area(value: object, path: str) -> Decimal:
    if isinstance(value, bool):
        raise RealEstateValidationError(f"{path} must be a positive number of sq.ft")
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            raise RealEstateValidationError(f"{path} must be a finite number of sq.ft")
        raw = str(value)
    elif isinstance(value, Decimal):
        if not value.is_finite():
            raise RealEstateValidationError(f"{path} must be a finite number of sq.ft")
        raw = str(value)
    elif isinstance(value, str):
        raw = value.strip()
        if not raw:
            raise RealEstateValidationError(f"{path} must be a positive number of sq.ft")
    else:
        raise RealEstateValidationError(f"{path} must be a positive number of sq.ft")
    try:
        area = Decimal(raw)
    except InvalidOperation as exc:
        raise RealEstateValidationError(f"{path} must be a positive number of sq.ft") from exc
    if not area.is_finite():
        raise RealEstateValidationError(f"{path} must be a finite number of sq.ft")
    if area <= 0:
        raise RealEstateValidationError(f"{path} must be greater than zero")
    if area > MAX_AREA_SQFT:
        raise RealEstateValidationError(f"{path} must not exceed {MAX_AREA_SQFT} sq.ft")
    normalized = area.normalize()
    exponent = normalized.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -MAX_AREA_DECIMALS:
        raise RealEstateValidationError(
            f"{path} can have at most {MAX_AREA_DECIMALS} decimal places"
        )
    return normalized


def _parse_rate(value: object, path: str) -> int:
    if isinstance(value, bool):
        raise RealEstateValidationError(f"{path} must be a positive integer amount in paise")
    if isinstance(value, int):
        rate = value
    elif isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            raise RealEstateValidationError(
                f"{path} must be a positive integer amount in paise"
            )
        rate = int(value)
    elif isinstance(value, Decimal):
        if not value.is_finite() or value != value.to_integral_value():
            raise RealEstateValidationError(
                f"{path} must be a positive integer amount in paise"
            )
        rate = int(value)
    elif isinstance(value, str):
        raw = value.strip()
        if not raw:
            raise RealEstateValidationError(
                f"{path} must be a positive integer amount in paise"
            )
        try:
            parsed = Decimal(raw)
        except InvalidOperation as exc:
            raise RealEstateValidationError(
                f"{path} must be a positive integer amount in paise"
            ) from exc
        if not parsed.is_finite() or parsed != parsed.to_integral_value():
            raise RealEstateValidationError(
                f"{path} must be a positive integer amount in paise"
            )
        rate = int(parsed)
    else:
        raise RealEstateValidationError(f"{path} must be a positive integer amount in paise")
    if rate <= 0:
        raise RealEstateValidationError(f"{path} must be greater than zero")
    if rate > MAX_RATE_PAISE_PER_SQFT:
        raise RealEstateValidationError(
            f"{path} must not exceed {MAX_RATE_PAISE_PER_SQFT} paise per sq.ft"
        )
    return rate


def _parse_rate_history(value: object, path: str, today: date) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise RealEstateValidationError(f"{path} must be a list of dated rate entries")
    if len(value) > MAX_RATE_HISTORY_ENTRIES:
        raise RealEstateValidationError(
            f"{path} can have at most {MAX_RATE_HISTORY_ENTRIES} entries"
        )
    entries: list[dict[str, Any]] = []
    seen_dates: set[str] = set()
    for index, item in enumerate(value):
        item_path = f"{path}[{index}]"
        if not isinstance(item, dict):
            raise RealEstateValidationError(f"{item_path} must be an object")
        unknown = set(item) - RATE_HISTORY_KEYS
        if unknown:
            names = ", ".join(sorted(str(key) for key in unknown))
            raise RealEstateValidationError(f"{item_path} has unknown field(s): {names}")
        raw_on = item.get("on")
        if isinstance(raw_on, date) and not isinstance(raw_on, str):
            raw_on = raw_on.isoformat()
        if not isinstance(raw_on, str) or not raw_on.strip():
            raise RealEstateValidationError(f"{item_path}.on must be an ISO date (YYYY-MM-DD)")
        try:
            entry_date = date.fromisoformat(raw_on.strip())
        except ValueError as exc:
            raise RealEstateValidationError(
                f"{item_path}.on must be an ISO date (YYYY-MM-DD)"
            ) from exc
        if entry_date > today:
            raise RealEstateValidationError(f"{item_path}.on cannot be in the future")
        iso = entry_date.isoformat()
        if iso in seen_dates:
            raise RealEstateValidationError(f"{path} has duplicate date {iso}")
        seen_dates.add(iso)
        if "rate_paise_per_sqft" not in item:
            raise RealEstateValidationError(
                f"{item_path}.rate_paise_per_sqft is required"
            )
        rate = _parse_rate(item["rate_paise_per_sqft"], f"{item_path}.rate_paise_per_sqft")
        entry: dict[str, Any] = {"on": iso, "rate_paise_per_sqft": rate}
        raw_note = item.get("note")
        if raw_note is not None:
            if not isinstance(raw_note, str):
                raise RealEstateValidationError(f"{item_path}.note must be text")
            note = raw_note.strip()
            if len(note) > MAX_RATE_NOTE_LENGTH:
                raise RealEstateValidationError(
                    f"{item_path}.note must be at most {MAX_RATE_NOTE_LENGTH} characters"
                )
            if note:
                entry["note"] = note
        entries.append(entry)
    entries.sort(key=lambda entry: entry["on"])
    return entries


def _canonical_area(area: Decimal) -> int | float:
    if area == area.to_integral_value():
        return int(area)
    return float(area)


def normalize_real_estate_details(details: object, *, today: date) -> dict[str, Any]:
    """Validate and canonicalise real-estate ``details`` JSON.

    Known fields: ``area_sqft`` (> 0, finite, ≤ 6 decimals, ≤ max), ``rate_paise_per_sqft``
    (positive integer paise, requires an area) and optional ``rate_history`` (dated entries,
    unique ascending dates, not in the future). Other existing detail keys are preserved.
    """
    if details is None:
        return {}
    if not isinstance(details, dict):
        raise RealEstateValidationError("details must be a JSON object")
    result = dict(details)
    area: Decimal | None = None
    if "area_sqft" in result:
        raw_area = result["area_sqft"]
        if raw_area is None or (isinstance(raw_area, str) and not raw_area.strip()):
            result.pop("area_sqft", None)
        else:
            area = _parse_area(raw_area, "details.area_sqft")
            result["area_sqft"] = _canonical_area(area)
    rate: int | None = None
    if "rate_paise_per_sqft" in result:
        raw_rate = result["rate_paise_per_sqft"]
        if raw_rate is None or (isinstance(raw_rate, str) and not raw_rate.strip()):
            result.pop("rate_paise_per_sqft", None)
        else:
            rate = _parse_rate(raw_rate, "details.rate_paise_per_sqft")
            result["rate_paise_per_sqft"] = rate
    if "rate_history" in result:
        raw_history = result["rate_history"]
        if raw_history is None:
            result.pop("rate_history", None)
        else:
            result["rate_history"] = _parse_rate_history(
                raw_history, "details.rate_history", today
            )
    if rate is not None and area is None:
        raise RealEstateValidationError(
            "details.rate_paise_per_sqft requires details.area_sqft to calculate current value"
        )
    if rate is not None and area is not None:
        value = real_estate_value_from_inputs(area, rate)
        if value > MAX_REAL_ESTATE_VALUE_PAISE:
            raise RealEstateValidationError(
                "details.area_sqft × details.rate_paise_per_sqft exceeds the maximum value"
            )
    return result


def real_estate_value_from_inputs(area_sqft: Decimal, rate_paise_per_sqft: int) -> int:
    return int(round_paise(area_sqft * Decimal(rate_paise_per_sqft)))


def real_estate_value_paise(details: dict[str, Any] | None) -> int | None:
    """Return area × rate in paise when both are present, else ``None`` (manual value)."""
    if not isinstance(details, dict):
        return None
    raw_area = details.get("area_sqft")
    raw_rate = details.get("rate_paise_per_sqft")
    if raw_area is None or raw_rate is None:
        return None
    try:
        area = _parse_area(raw_area, "details.area_sqft")
        rate = _parse_rate(raw_rate, "details.rate_paise_per_sqft")
    except RealEstateValidationError:
        return None
    return real_estate_value_from_inputs(area, rate)


def upsert_rate_history(
    details: dict[str, Any],
    *,
    on: date,
    rate_paise_per_sqft: int,
    note: str | None = None,
) -> dict[str, Any]:
    """Return a copy of details with a dated rate entry added/replaced for ``on``."""
    result = dict(details)
    existing = result.get("rate_history")
    entries: list[dict[str, Any]] = []
    if isinstance(existing, list):
        for item in existing:
            if isinstance(item, dict):
                entries.append(dict(item))
    iso = on.isoformat()
    replaced = False
    for entry in entries:
        if entry.get("on") == iso:
            entry["rate_paise_per_sqft"] = int(rate_paise_per_sqft)
            if note is not None and note.strip():
                entry["note"] = note.strip()[:MAX_RATE_NOTE_LENGTH]
            replaced = True
            break
    if not replaced:
        entry = {"on": iso, "rate_paise_per_sqft": int(rate_paise_per_sqft)}
        if note is not None and note.strip():
            entry["note"] = note.strip()[:MAX_RATE_NOTE_LENGTH]
        entries.append(entry)
    entries.sort(key=lambda item: str(item.get("on", "")))
    result["rate_history"] = entries
    return result
