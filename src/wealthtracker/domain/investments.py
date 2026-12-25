"""Investment-account ledger calculations (pure).

Used for asset categories ``nps``, ``epf``, ``stocks`` and ``mutual_funds``. An investment
account has three entry kinds:

- ``investment``: money contributed. Cost basis (invested) += amount and current value += amount.
  XIRR treats it as an outflow.
- ``redemption``: money withdrawn. The current value decreases by the amount; cost basis is
  reduced proportionally (cost removed = invested × amount ÷ value before redemption, half-up,
  capped at invested). Realised gain = amount − cost removed. XIRR treats it as an inflow.
- ``value_update``: interest/market growth. ``amount_paise`` is the **new total current value**
  as of that date; the statement shows the change from the previous value. Cost basis is
  unchanged. Not a cash flow for XIRR.

Chronological replay (date, then entry id) validates that no redemption exceeds the account
value available at that point. ``asset.invested_paise`` stores the current cost basis and
``asset.current_value_paise`` the latest value; the ledger is the source of truth.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from wealthtracker.domain.formatting import format_date, format_inr, format_percent
from wealthtracker.domain.money import paise, round_paise
from wealthtracker.domain.returns import xirr

KIND_INVESTMENT = "investment"
KIND_REDEMPTION = "redemption"
KIND_VALUE_UPDATE = "value_update"
KINDS = (KIND_INVESTMENT, KIND_REDEMPTION, KIND_VALUE_UPDATE)


@dataclass(frozen=True)
class InvestmentEntry:
    kind: str
    on: date
    amount_paise: int
    note: str | None = None
    id: int | None = None


@dataclass(frozen=True)
class InvestmentRow:
    kind: str
    on: date
    amount_paise: int
    note: str | None
    invested_after_paise: int
    value_after_paise: int
    # investment: +amount; redemption: -amount; value_update: new value - previous value
    amount_delta_paise: int
    realised_gain_paise: int


def replay(entries: Sequence[InvestmentEntry]) -> list[InvestmentRow]:
    """Replay entries in chronological order and return running balances.

    Raises ``ValueError`` with a user-facing message when an entry is invalid (unknown kind,
    non-positive contribution/redemption, negative value update, or a redemption larger than
    the value available at that date).
    """
    invested = 0
    value = 0
    rows: list[InvestmentRow] = []
    for entry in entries:
        amount = int(entry.amount_paise)
        if entry.kind == KIND_INVESTMENT:
            if amount <= 0:
                raise ValueError("investment amount must be positive")
            invested += amount
            value += amount
            delta = amount
            realised = 0
        elif entry.kind == KIND_REDEMPTION:
            if amount <= 0:
                raise ValueError("redemption amount must be positive")
            if amount > value:
                raise ValueError(
                    f"redemption of {format_inr(paise(amount))} exceeds the account value of "
                    f"{format_inr(paise(value))} on {format_date(entry.on)}"
                )
            cost_removed = int(
                round_paise(Decimal(invested) * Decimal(amount) / Decimal(value))
            )
            cost_removed = min(invested, cost_removed)
            invested -= cost_removed
            value -= amount
            delta = -amount
            realised = amount - cost_removed
        elif entry.kind == KIND_VALUE_UPDATE:
            if amount < 0:
                raise ValueError("value update cannot be negative")
            delta = amount - value
            value = amount
            realised = 0
        else:
            raise ValueError(f"unknown investment entry kind: {entry.kind}")
        rows.append(
            InvestmentRow(
                kind=entry.kind,
                on=entry.on,
                amount_paise=amount,
                note=entry.note,
                invested_after_paise=invested,
                value_after_paise=value,
                amount_delta_paise=delta,
                realised_gain_paise=realised,
            )
        )
    return rows


def _percent(numerator: int, denominator: int) -> str | None:
    if denominator <= 0:
        return None
    return format_percent(Decimal(numerator) / Decimal(denominator) * Decimal(100))


def _xirr_percent(entries: Sequence[InvestmentEntry], as_of: date) -> str | None:
    flows: list[tuple[date, int]] = []
    value = 0
    for entry in entries:
        if entry.kind == KIND_INVESTMENT:
            flows.append((entry.on, -int(entry.amount_paise)))
            value += int(entry.amount_paise)
        elif entry.kind == KIND_REDEMPTION:
            flows.append((entry.on, int(entry.amount_paise)))
            value -= int(entry.amount_paise)
        elif entry.kind == KIND_VALUE_UPDATE:
            value = int(entry.amount_paise)
    if value > 0:
        flows.append((as_of, value))
    rate = xirr(flows)
    if rate is None:
        return None
    return format_percent(Decimal(str(rate * 100)))


def summarize_investment(entries: Sequence[InvestmentEntry], as_of: date) -> dict[str, Any]:
    """Replay entries and compute totals, total gain, simple return and XIRR."""
    rows = replay(entries)
    contributions = sum(e.amount_paise for e in entries if e.kind == KIND_INVESTMENT)
    redemptions = sum(e.amount_paise for e in entries if e.kind == KIND_REDEMPTION)
    realised = sum(row.realised_gain_paise for row in rows)
    invested = rows[-1].invested_after_paise if rows else 0
    value = rows[-1].value_after_paise if rows else 0
    gain = value + redemptions - contributions
    return {
        "rows": rows,
        "total_contributions_paise": contributions,
        "total_redemptions_paise": redemptions,
        "total_realised_gain_paise": realised,
        "invested_paise": invested,
        "current_value_paise": value,
        "gain_paise": gain,
        "simple_return_pct": _percent(gain, contributions),
        "xirr_pct": _xirr_percent(entries, as_of),
    }
