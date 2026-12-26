"""Gold-loan interest accrual (simple interest, actual days / 365).

Gold loans are bullet loans: the borrower pays interest for the days the principal has been
outstanding. A payment first clears interest accrued since the previous payment (or pledge
date); only the remainder reduces principal. Future interest is then calculated on the lower
principal from the payment date.

The helpers here are pure so the service layer and tests share one convention.
"""

from __future__ import annotations

from decimal import Decimal

from wealthtracker.domain.money import round_paise

GOLD_DAYS_PER_YEAR = 365


def gold_interest_paise(
    principal_paise: int, annual_rate_pct: Decimal | str | int | float, days: int
) -> int:
    """Simple interest on ``principal_paise`` for ``days`` at ``annual_rate_pct`` (% p.a.)."""
    principal = int(principal_paise)
    if principal <= 0 or days <= 0:
        return 0
    rate = Decimal(str(annual_rate_pct))
    if rate <= 0:
        return 0
    interest = (
        Decimal(principal) * rate / Decimal(100) * Decimal(days) / Decimal(GOLD_DAYS_PER_YEAR)
    )
    return int(round_paise(interest))
