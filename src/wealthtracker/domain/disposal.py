"""Disposal / realised gain calculations for sold assets."""

from __future__ import annotations

from decimal import Decimal

from wealthtracker.domain.money import Paise, paise, round_paise


def realised_gain(proceeds: Paise, selling_expenses: Paise, cost_basis: Paise) -> Paise:
    """Realised gain (positive) or loss (negative) on a disposal."""
    return paise(int(proceeds) - int(selling_expenses) - int(cost_basis))


def cost_basis_of_portion(
    total_cost: Paise, total_quantity: Decimal, sold_quantity: Decimal
) -> Paise:
    """Proportional cost basis for a partial disposal (e.g. 3 g of 10 g)."""
    if total_quantity <= 0 or sold_quantity <= 0:
        return paise(0)
    return round_paise(Decimal(int(total_cost)) * sold_quantity / total_quantity)
