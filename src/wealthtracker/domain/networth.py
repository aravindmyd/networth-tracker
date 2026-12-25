"""Net-worth and cash-flow calculations."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from wealthtracker.domain.money import Paise, paise


class LiabilityBasis(StrEnum):
    """How liabilities are measured in net worth (decision 1A)."""

    REMAINING_TOTAL = "remaining_total"  # principal + remaining scheduled interest
    PRINCIPAL = "principal"


@dataclass(frozen=True)
class Liability:
    principal: Paise
    remaining_total: Paise


def liability_total(liabilities: list[Liability], basis: LiabilityBasis) -> Paise:
    """Sum liabilities on the chosen basis."""
    if basis is LiabilityBasis.PRINCIPAL:
        return paise(sum(int(liability.principal) for liability in liabilities))
    return paise(sum(int(liability.remaining_total) for liability in liabilities))


def net_worth(assets_total: Paise, liabilities_total: Paise) -> Paise:
    """Net worth = total assets less total liabilities."""
    return paise(int(assets_total) - int(liabilities_total))


def emi_ratio(monthly_emi: Paise, monthly_income: Paise) -> Decimal | None:
    """EMI as a percentage of take-home income; None when income is unknown/zero."""
    if int(monthly_income) <= 0:
        return None
    return Decimal(int(monthly_emi)) / Decimal(int(monthly_income)) * 100


def monthly_surplus(monthly_income: Paise, monthly_emi: Paise) -> Paise:
    """Take-home income left after monthly EMI."""
    return paise(int(monthly_income) - int(monthly_emi))
