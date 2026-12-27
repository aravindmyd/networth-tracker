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

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from wealthtracker.domain.formatting import format_date, format_inr, format_percent
from wealthtracker.domain.money import paise, round_paise
from wealthtracker.domain.returns import xirr
from wealthtracker.domain.units_nav import format_decimal_plain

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
    units: Decimal | None = None
    nav_paise: Decimal | None = None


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


def format_share_pct(value: Decimal) -> str:
    """Format ownership shares without hiding non-zero fractional legacy remainders.

    Normal integer/half/one-decimal values keep the standard one-decimal style (``"100.0%"``).
    Fractional legacy values use up to 3 decimals, adding precision only when rounding would
    otherwise turn a non-zero remainder into ``0.0%`` or turn a partial/over-100 total into
    ``100.0%`` (e.g. ``99.99%``/``0.01%`` or ``100.04%``).
    """
    one_decimal = value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    if one_decimal == value:
        return f"{one_decimal:.1f}%"
    precision = Decimal("0.001")
    for _ in range(4):
        rounded = value.quantize(precision, rounding=ROUND_HALF_UP)
        hides_zero = rounded == 0 and value != 0
        hides_hundred = rounded == Decimal(100) and value != Decimal(100)
        if not hides_zero and not hides_hundred:
            text = format(rounded.normalize(), "f")
            if "." not in text:
                text += ".0"
            return f"{text}%"
        precision = precision / Decimal(10)
    return f"{format(value.normalize(), 'f')}%"


def _xirr_cash_flows(
    entries: Sequence[InvestmentEntry], as_of: date
) -> list[tuple[date, int]]:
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
    return flows


def xirr_with_coverage(
    entries: Sequence[InvestmentEntry], as_of: date
) -> tuple[str | None, int, bool]:
    """Return ``(formatted_xirr_pct, dated_flow_count, has_solution)`` for a ledger."""
    flows = _xirr_cash_flows(entries, as_of)
    flow_count = sum(1 for _, amount in flows if amount != 0)
    rate = xirr(flows)
    if rate is None:
        return None, flow_count, False
    return format_percent(Decimal(str(rate * 100))), flow_count, True


def _xirr_percent(entries: Sequence[InvestmentEntry], as_of: date) -> str | None:
    return xirr_with_coverage(entries, as_of)[0]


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



# --- Per-member sub-ledgers (derived from current ownership shares) ---


@dataclass
class _MemberLedgerState:
    owner: str
    share: Decimal
    invested_paise: int = 0
    value_paise: int = 0
    contributions_paise: int = 0
    redemptions_paise: int = 0
    realised_gain_paise: int = 0
    transactions: list[dict[str, Any]] = field(default_factory=list)
    xirr_entries: list[InvestmentEntry] = field(default_factory=list)


def parse_member_shares(owner_allocations: Mapping[str, Any]) -> list[tuple[str, Decimal]]:
    """Parse stored ownership allocations into sorted positive ``(owner, share_pct)`` pairs.

    Validated allocations are canonical existing-owner names with positive whole-number
    percentages totaling 100. Legacy JSON backups can also contain zero, partial, fractional or
    over-100 totals; positive finite entries are kept as stored and non-positive/invalid entries
    are ignored. Sorting by case-insensitive owner name makes penny tie-breaks deterministic.
    """
    shares: list[tuple[str, Decimal]] = []
    for raw_name, raw_share in owner_allocations.items():
        name = str(raw_name).strip()
        if not name or raw_share is None or isinstance(raw_share, bool) or raw_share == "":
            continue
        try:
            share = Decimal(str(raw_share))
        except (InvalidOperation, ValueError):
            continue
        if not share.is_finite() or share <= 0:
            continue
        shares.append((name, share))
    shares.sort(key=lambda item: (item[0].casefold(), item[0]))
    return shares


def _apportion_exact(exact: Sequence[tuple[str, Decimal]], target: int) -> dict[str, int]:
    """Largest-remainder apportionment of non-negative exact shares to an integer total.

    Floors are assigned first; remaining paise go one each to the largest fractional
    remainders, with ties broken by the input order (owners are pre-sorted alphabetically).
    The result always sums to ``target`` when ``0 <= target <= sum(exact) + len(exact)``.
    """
    if target <= 0 or not exact:
        return {name: 0 for name, _ in exact}
    floors = {name: int(amount) for name, amount in exact}
    remaining = target - sum(floors.values())
    if remaining > 0:
        order = sorted(
            range(len(exact)),
            key=lambda index: (-(exact[index][1] - floors[exact[index][0]]), index),
        )
        for index in order[:remaining]:
            floors[exact[index][0]] += 1
    elif remaining < 0:
        order = sorted(
            range(len(exact)),
            key=lambda index: (exact[index][1] - floors[exact[index][0]], index),
        )
        for index in order:
            if remaining == 0:
                break
            name = exact[index][0]
            if floors[name] > 0:
                floors[name] -= 1
                remaining += 1
    return floors


def allocate_by_shares(
    amount_paise: int, shares: Sequence[tuple[str, Decimal]]
) -> dict[str, int]:
    """Allocate a household paise amount across owners by their current percentage shares.

    Valid 100% allocations always sum exactly to ``amount_paise``. For legacy allocations whose
    positive shares total less than 100%, only ``round_half_up(amount × total / 100)`` is
    attributed and the remainder stays unallocated. Legacy totals above 100% are normalised
    proportionally so member allocations never exceed the household amount.
    """
    if amount_paise <= 0 or not shares:
        return {name: 0 for name, _ in shares}
    total = sum((share for _, share in shares), Decimal(0))
    if total <= 0:
        return {name: 0 for name, _ in shares}
    if total > 100:
        denominator = total
        target = amount_paise
    else:
        denominator = Decimal(100)
        target = (
            amount_paise
            if total == 100
            else int(round_paise(Decimal(amount_paise) * total / Decimal(100)))
        )
    exact = [
        (name, Decimal(amount_paise) * share / denominator) for name, share in shares
    ]
    return _apportion_exact(exact, target)


def _allocate_shares_bounded(
    amount_paise: int,
    shares: Sequence[tuple[str, Decimal]],
    caps: Mapping[str, int],
) -> dict[str, int]:
    """Share-based allocation capped per owner (used for redemptions and value losses).

    Starts from the same share-target as :func:`allocate_by_shares` and redistributes any
    overflow caused by a cap among uncapped owners in proportion to their shares. This keeps
    allocations non-negative, never above an owner's available balance, and still reconciles
    exactly to the household amount for valid 100% splits.
    """
    result = {name: 0 for name, _ in shares}
    if amount_paise <= 0 or not shares:
        return result
    total = sum((share for _, share in shares), Decimal(0))
    if total <= 0:
        return result
    if total > 100:
        denominator = total
        target = amount_paise
    else:
        denominator = Decimal(100)
        target = (
            amount_paise
            if total == 100
            else int(round_paise(Decimal(amount_paise) * total / Decimal(100)))
        )
    remaining = target
    active = [name for name, _ in shares]
    share_map = dict(shares)
    first_pass = True
    while remaining > 0 and active:
        if first_pass:
            exact = [
                (name, Decimal(amount_paise) * share_map[name] / denominator)
                for name in active
            ]
        else:
            active_total = sum((share_map[name] for name in active), Decimal(0))
            if active_total <= 0:
                break
            exact = [
                (name, Decimal(remaining) * share_map[name] / active_total)
                for name in active
            ]
        allocated = _apportion_exact(exact, remaining)
        overflow = 0
        next_active: list[str] = []
        for name in active:
            given = allocated.get(name, 0)
            cap = max(0, int(caps.get(name, 0)))
            allowed = max(0, cap - result[name])
            applied = min(given, allowed)
            overflow += given - applied
            result[name] += applied
            if result[name] < cap:
                next_active.append(name)
        first_pass = False
        remaining = overflow
        active = next_active
    return result


def _allocate_weights_bounded(
    total: int,
    weights: Sequence[tuple[str, int]],
    caps: Mapping[str, int],
) -> dict[str, int]:
    """Proportional integer allocation of ``total`` by non-negative integer weights with caps."""
    result = {name: 0 for name, _ in weights}
    if total <= 0 or not weights:
        return result
    remaining = total
    active = [name for name, _ in weights]
    weight_map = dict(weights)
    while remaining > 0 and active:
        active_total = sum(weight_map[name] for name in active)
        if active_total <= 0:
            break
        exact = [
            (name, Decimal(remaining) * Decimal(weight_map[name]) / Decimal(active_total))
            for name in active
        ]
        allocated = _apportion_exact(exact, remaining)
        overflow = 0
        next_active: list[str] = []
        for name in active:
            given = allocated.get(name, 0)
            cap = max(0, int(caps.get(name, 0)))
            allowed = max(0, cap - result[name])
            applied = min(given, allowed)
            overflow += given - applied
            result[name] += applied
            if result[name] < cap:
                next_active.append(name)
        remaining = overflow
        active = next_active
    return result


def _member_transaction(
    entry: InvestmentEntry,
    *,
    amount_paise: int,
    delta_paise: int,
    invested_after_paise: int,
    value_after_paise: int,
    realised_gain_paise: int,
) -> dict[str, Any]:
    return {
        "id": entry.id,
        "kind": entry.kind,
        "on": entry.on,
        "amount_paise": amount_paise,
        "units": format_decimal_plain(entry.units),
        "nav_paise": format_decimal_plain(entry.nav_paise),
        "note": entry.note,
        "invested_after_paise": invested_after_paise,
        "value_after_paise": value_after_paise,
        "amount_delta_paise": delta_paise,
        "realised_gain_paise": realised_gain_paise,
    }


def summarize_member_investments(
    entries: Sequence[InvestmentEntry],
    shares: Sequence[tuple[str, Decimal]],
    as_of: date,
) -> list[dict[str, Any]]:
    """Derive each owner's sub-ledger from the household ledger using current shares.

    Historical contributions, redemptions and value changes are scaled retrospectively by the
    current ownership split (matching owner-filtered net worth and asset lists). Member totals
    reconcile to the household ledger for validated 100% splits: each amount is apportioned by
    largest remainder, redemption cost basis is apportioned by member cost, and redemptions /
    value losses are capped at each member's available balance before overflow is redistributed.
    Value-update gains/losses are allocated as the change in household value; member cost basis
    is unchanged. XIRR uses each member's scaled dated flows and terminal member value as of
    ``as_of``, with no solution reported as ``None``.
    """
    rows = replay(entries)
    states = {
        name: _MemberLedgerState(owner=name, share=share)
        for name, share in shares
    }
    if not states:
        return []
    share_total = sum((share for _, share in shares), Decimal(0))
    for entry, row in zip(entries, rows, strict=True):
        if entry.kind == KIND_INVESTMENT:
            allocated = allocate_by_shares(entry.amount_paise, shares)
            for name, state in states.items():
                amount = allocated.get(name, 0)
                state.invested_paise += amount
                state.value_paise += amount
                state.contributions_paise += amount
                state.transactions.append(
                    _member_transaction(
                        entry,
                        amount_paise=amount,
                        delta_paise=amount,
                        invested_after_paise=state.invested_paise,
                        value_after_paise=state.value_paise,
                        realised_gain_paise=0,
                    )
                )
                if amount > 0:
                    state.xirr_entries.append(
                        InvestmentEntry(
                            KIND_INVESTMENT,
                            entry.on,
                            amount,
                            entry.note,
                            entry.id,
                        )
                    )
        elif entry.kind == KIND_REDEMPTION:
            caps = {name: state.value_paise for name, state in states.items()}
            allocated = _allocate_shares_bounded(entry.amount_paise, shares, caps)
            cost_removed_total = entry.amount_paise - row.realised_gain_paise
            if share_total < Decimal(100):
                # Partial legacy splits attribute only the allocated ownership fraction of
                # flows, so cost-basis removal must be scaled by the same factor.
                cost_removed_target = int(
                    round_paise(
                        Decimal(cost_removed_total) * share_total / Decimal(100)
                    )
                )
            else:
                cost_removed_target = cost_removed_total
            weights = [(name, state.invested_paise) for name, state in states.items()]
            cost_caps = {name: state.invested_paise for name, state in states.items()}
            cost_allocated = _allocate_weights_bounded(
                cost_removed_target, weights, cost_caps
            )
            for name, state in states.items():
                amount = allocated.get(name, 0)
                cost_removed = min(state.invested_paise, cost_allocated.get(name, 0))
                state.invested_paise -= cost_removed
                state.value_paise -= amount
                state.redemptions_paise += amount
                realised = amount - cost_removed
                state.realised_gain_paise += realised
                state.transactions.append(
                    _member_transaction(
                        entry,
                        amount_paise=amount,
                        delta_paise=-amount,
                        invested_after_paise=state.invested_paise,
                        value_after_paise=state.value_paise,
                        realised_gain_paise=realised,
                    )
                )
                if amount > 0:
                    state.xirr_entries.append(
                        InvestmentEntry(
                            KIND_REDEMPTION,
                            entry.on,
                            amount,
                            entry.note,
                            entry.id,
                        )
                    )
        elif entry.kind == KIND_VALUE_UPDATE:
            delta_total = row.amount_delta_paise
            if delta_total >= 0:
                allocated = allocate_by_shares(delta_total, shares)
                for name, state in states.items():
                    delta = allocated.get(name, 0)
                    state.value_paise += delta
                    state.transactions.append(
                        _member_transaction(
                            entry,
                            amount_paise=state.value_paise,
                            delta_paise=delta,
                            invested_after_paise=state.invested_paise,
                            value_after_paise=state.value_paise,
                            realised_gain_paise=0,
                        )
                    )
                    state.xirr_entries.append(
                        InvestmentEntry(
                            KIND_VALUE_UPDATE,
                            entry.on,
                            state.value_paise,
                            entry.note,
                            entry.id,
                        )
                    )
            else:
                loss = -delta_total
                caps = {name: state.value_paise for name, state in states.items()}
                allocated = _allocate_shares_bounded(loss, shares, caps)
                for name, state in states.items():
                    lost = allocated.get(name, 0)
                    state.value_paise -= lost
                    state.transactions.append(
                        _member_transaction(
                            entry,
                            amount_paise=state.value_paise,
                            delta_paise=-lost,
                            invested_after_paise=state.invested_paise,
                            value_after_paise=state.value_paise,
                            realised_gain_paise=0,
                        )
                    )
                    state.xirr_entries.append(
                        InvestmentEntry(
                            KIND_VALUE_UPDATE,
                            entry.on,
                            state.value_paise,
                            entry.note,
                            entry.id,
                        )
                    )
        else:
            raise ValueError(f"unknown investment entry kind: {entry.kind}")

    members: list[dict[str, Any]] = []
    for name, share in shares:
        state = states[name]
        xirr_pct, flow_count, covered = xirr_with_coverage(
            state.xirr_entries, as_of
        )
        gain = (
            state.value_paise
            + state.redemptions_paise
            - state.contributions_paise
        )
        members.append(
            {
                "owner": name,
                "share_pct": format_share_pct(share),
                "total_contributions_paise": state.contributions_paise,
                "total_redemptions_paise": state.redemptions_paise,
                "total_realised_gain_paise": state.realised_gain_paise,
                "invested_paise": state.invested_paise,
                "current_value_paise": state.value_paise,
                "gain_paise": gain,
                "simple_return_pct": _percent(gain, state.contributions_paise),
                "xirr_pct": xirr_pct,
                "xirr_cash_flow_count": flow_count,
                "xirr_covered": covered,
                "transactions": state.transactions,
            }
        )
    return members
