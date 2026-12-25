"""Money-weighted return (XIRR) helper."""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date


def xirr(cash_flows: Sequence[tuple[date, int | float]]) -> float | None:
    """Annualized XIRR (ACT/365) for dated signed cash flows.

    Negative amounts are outflows (money invested), positive amounts are inflows
    (profit taken out, capital withdrawn, terminal capital value). Returns ``None``
    when no solution exists (no sign change, empty flows, etc.).
    """
    flows = [(day, float(amount)) for day, amount in cash_flows if amount != 0]
    if not flows:
        return None
    if not (any(a < 0 for _, a in flows) and any(a > 0 for _, a in flows)):
        return None

    days = {day for day, _ in flows}
    if len(days) == 1:
        # Same-day inflows/outflows: neutral only if they cancel exactly.
        return 0.0 if abs(sum(a for _, a in flows)) < 1e-9 else None

    start = min(days)

    def npv(rate: float) -> float:
        total = 0.0
        base = 1.0 + rate
        for day, amount in flows:
            years = (day - start).days / 365.0
            try:
                total += amount / (base**years)
            except (OverflowError, ZeroDivisionError):
                if rate > 0:
                    # Later, heavily discounted flows vanish; keep earlier terms.
                    continue
                return math.inf
        return total

    low, high = -0.999999, 1.0
    low_value = npv(low)
    if abs(low_value) < 1e-9:
        return low
    high_value = npv(high)
    if low_value * high_value > 0:
        for _ in range(80):
            high *= 2.0
            high_value = npv(high)
            if low_value * high_value <= 0:
                break
        else:
            return None

    for _ in range(200):
        mid = (low + high) / 2.0
        value = npv(mid)
        if abs(value) < 1e-6:
            return 0.0 if abs(mid) < 1e-9 else mid
        if (low_value < 0) == (value < 0):
            low, low_value = mid, value
        else:
            high = mid
    rate = (low + high) / 2.0
    return 0.0 if abs(rate) < 1e-9 else rate
