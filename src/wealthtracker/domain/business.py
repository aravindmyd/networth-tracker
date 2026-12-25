"""Business capital-account ledger calculations (pure).

Each business is a set of member capital accounts. Ledger entry kinds:

- ``investment``: out-of-pocket capital in. Capital +amount; XIRR outflow -amount.
- ``profit``: profit earned for a member. ``amount_paise`` is the total profit;
  ``reinvested_paise`` stays in the business (capital +reinvested). The remainder
  (``profit_taken_paise``) is paid out (XIRR inflow +taken). Profit total +amount.
- ``capital_withdrawal``: member takes capital out. Capital -amount; XIRR inflow +amount.

Business value = total capital balance = investments + reinvested profits - capital withdrawals.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from wealthtracker.domain.formatting import format_percent
from wealthtracker.domain.returns import xirr

KIND_INVESTMENT = "investment"
KIND_PROFIT = "profit"
KIND_WITHDRAWAL = "capital_withdrawal"
KINDS = (KIND_INVESTMENT, KIND_PROFIT, KIND_WITHDRAWAL)


@dataclass(frozen=True)
class BusinessEntry:
    kind: str
    owner: str | None
    on: date
    amount_paise: int
    reinvested_paise: int = 0

    @property
    def profit_taken_paise(self) -> int:
        if self.kind != KIND_PROFIT:
            return 0
        return self.amount_paise - self.reinvested_paise

    @property
    def capital_effect(self) -> int:
        if self.kind == KIND_INVESTMENT:
            return self.amount_paise
        if self.kind == KIND_PROFIT:
            return self.reinvested_paise
        if self.kind == KIND_WITHDRAWAL:
            return -self.amount_paise
        return 0


def owner_key(owner: str | None) -> str | None:
    return owner.lower() if owner else None


def member_balances(entries: Sequence[BusinessEntry]) -> dict[str | None, int]:
    """Capital balance per member key (owner lower-case, or None for unassigned)."""
    balances: dict[str | None, int] = {}
    for entry in entries:
        key = owner_key(entry.owner)
        balances[key] = balances.get(key, 0) + entry.capital_effect
    return balances


def _totals(entries: Sequence[BusinessEntry]) -> dict[str, int]:
    invested = sum(e.amount_paise for e in entries if e.kind == KIND_INVESTMENT)
    profit = sum(e.amount_paise for e in entries if e.kind == KIND_PROFIT)
    reinvested = sum(e.reinvested_paise for e in entries if e.kind == KIND_PROFIT)
    withdrawn = sum(e.amount_paise for e in entries if e.kind == KIND_WITHDRAWAL)
    return {
        "total_invested_paise": invested,
        "total_profit_paise": profit,
        "total_reinvested_paise": reinvested,
        "total_profit_taken_paise": profit - reinvested,
        "total_withdrawn_paise": withdrawn,
        "capital_balance_paise": invested + reinvested - withdrawn,
    }


def _cash_flows(entries: Sequence[BusinessEntry], as_of: date) -> list[tuple[date, int]]:
    flows: list[tuple[date, int]] = []
    capital = 0
    for entry in entries:
        if entry.kind == KIND_INVESTMENT:
            flows.append((entry.on, -entry.amount_paise))
            capital += entry.amount_paise
        elif entry.kind == KIND_PROFIT:
            taken = entry.profit_taken_paise
            if taken > 0:
                flows.append((entry.on, taken))
            capital += entry.reinvested_paise
        elif entry.kind == KIND_WITHDRAWAL:
            flows.append((entry.on, entry.amount_paise))
            capital -= entry.amount_paise
    if capital > 0:
        flows.append((as_of, capital))
    return flows


def _percent(numerator: int, denominator: int) -> str | None:
    if denominator <= 0:
        return None
    return format_percent(Decimal(numerator) / Decimal(denominator) * Decimal(100))


def _xirr_percent(entries: Sequence[BusinessEntry], as_of: date) -> str | None:
    rate = xirr(_cash_flows(entries, as_of))
    if rate is None:
        return None
    return format_percent(Decimal(str(rate * 100)))


def summarize_business(entries: Sequence[BusinessEntry], as_of: date) -> dict[str, Any]:
    """Totals, XIRR, per-member breakdown and month-by-month summary."""
    totals = _totals(entries)
    overall = {
        "total_invested_paise": totals["total_invested_paise"],
        "total_profit_paise": totals["total_profit_paise"],
        "total_reinvested_paise": totals["total_reinvested_paise"],
        "total_profit_taken_paise": totals["total_profit_taken_paise"],
        "total_withdrawn_paise": totals["total_withdrawn_paise"],
        "capital_balance_paise": totals["capital_balance_paise"],
        "xirr_pct": _xirr_percent(entries, as_of),
        "simple_return_pct": _percent(totals["total_profit_paise"], totals["total_invested_paise"]),
    }

    # Per-member groups (owner key -> entries, display name).
    groups: dict[str | None, list[BusinessEntry]] = {}
    display: dict[str | None, str | None] = {}
    for entry in entries:
        key = owner_key(entry.owner)
        groups.setdefault(key, []).append(entry)
        if key not in display or display[key] is None:
            display[key] = entry.owner

    by_owner: list[dict[str, Any]] = []
    for key, group in groups.items():
        group_totals = _totals(group)
        by_owner.append(
            {
                "owner": display[key],
                "invested_paise": group_totals["total_invested_paise"],
                "profit_paise": group_totals["total_profit_paise"],
                "reinvested_paise": group_totals["total_reinvested_paise"],
                "profit_taken_paise": group_totals["total_profit_taken_paise"],
                "withdrawn_paise": group_totals["total_withdrawn_paise"],
                "capital_balance_paise": group_totals["capital_balance_paise"],
                "xirr_pct": _xirr_percent(group, as_of),
                "simple_return_pct": _percent(
                    group_totals["total_profit_paise"], group_totals["total_invested_paise"]
                ),
            }
        )
    by_owner.sort(key=lambda row: (row["owner"] is None, str(row["owner"] or "").lower()))

    # Month-by-month summary, only months with at least one entry.
    months: dict[str, list[BusinessEntry]] = {}
    for entry in entries:
        months.setdefault(entry.on.strftime("%Y-%m"), []).append(entry)
    monthly = []
    running = 0
    for month in sorted(months):
        group_totals = _totals(months[month])
        opening = running
        closing = (
            opening
            + group_totals["total_invested_paise"]
            + group_totals["total_reinvested_paise"]
            - group_totals["total_withdrawn_paise"]
        )
        monthly.append(
            {
                "month": month,
                "opening_capital_paise": opening,
                "invested_paise": group_totals["total_invested_paise"],
                "profit_paise": group_totals["total_profit_paise"],
                "reinvested_paise": group_totals["total_reinvested_paise"],
                "profit_taken_paise": group_totals["total_profit_taken_paise"],
                "withdrawn_paise": group_totals["total_withdrawn_paise"],
                "closing_capital_paise": closing,
                "return_pct": _percent(group_totals["total_profit_paise"], opening),
            }
        )
        running = closing

    return {**overall, "by_owner": by_owner, "monthly": monthly}
