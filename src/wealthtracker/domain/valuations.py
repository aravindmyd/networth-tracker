"""Valuation staleness rules shared by the API and scheduled checks."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

# Business value comes from the capital-account ledger; valuation_on is always None and
# manual valuations are rejected, so a stale-valuation warning would be misleading.
LEDGER_ONLY_CATEGORIES = frozenset({"business"})
# Categories valued automatically from live metal rates; a missing rate must not trigger a
# manual "valuation due" reminder because there is nothing the user can manually value.
LIVE_PRICED_CATEGORIES = frozenset({"gold", "silver", "jewellery"})
DEFAULT_STALE_VALUATION_DAYS = 45


@dataclass(frozen=True)
class ValuationStatus:
    age_days: int | None
    stale: bool


def valuation_status(
    *,
    category: str,
    status: str,
    valuation_on: date | None,
    today: date,
    stale_days: int,
) -> ValuationStatus:
    """Compute valuation age and whether an active asset's valuation is stale.

    Staleness requires a known ``valuation_on`` strictly older than ``stale_days``
    (exactly ``stale_days`` days old is still fresh). Missing valuation dates never
    flag because there is no known valuation date to measure from; future-dated
    valuations clamp to age 0. Sold/archived assets and ledger-only business assets
    are never stale. Investment-account assets are included: their ``valuation_on``
    is synced from the latest ledger ``value_update``.
    """
    if stale_days < 1:
        raise ValueError("stale_days must be positive")
    if valuation_on is None or category in LEDGER_ONLY_CATEGORIES:
        age_days = None
    else:
        age_days = max((today - valuation_on).days, 0)
    stale = (
        status == "active"
        and category not in LEDGER_ONLY_CATEGORIES
        and age_days is not None
        and age_days > stale_days
    )
    return ValuationStatus(age_days=age_days, stale=stale)
