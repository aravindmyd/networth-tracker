from decimal import Decimal

from wealthtracker.domain.money import paise
from wealthtracker.domain.networth import (
    Liability,
    LiabilityBasis,
    emi_ratio,
    liability_total,
    monthly_surplus,
    net_worth,
)


def rupees(value: int) -> int:
    return paise(value * 100)


def test_liability_total_remaining_total():
    liabilities = [
        Liability(principal=rupees(91_40_000), remaining_total=rupees(98_09_349)),
    ]
    assert int(liability_total(liabilities, LiabilityBasis.REMAINING_TOTAL)) == int(
        rupees(98_09_349)
    )


def test_liability_total_principal():
    liabilities = [
        Liability(principal=rupees(91_40_000), remaining_total=rupees(98_09_349)),
    ]
    assert int(liability_total(liabilities, LiabilityBasis.PRINCIPAL)) == int(rupees(91_40_000))


def test_net_worth():
    assets = rupees(199_97_922)
    liabilities = rupees(98_09_349)
    assert int(net_worth(assets, liabilities)) == int(rupees(101_88_573))


def test_emi_ratio():
    ratio = emi_ratio(rupees(188_255), rupees(238_434))
    assert ratio is not None
    assert ratio == Decimal(188_255) / Decimal(238_434) * 100


def test_emi_ratio_unknown_income():
    assert emi_ratio(rupees(188_255), paise(0)) is None


def test_monthly_surplus():
    assert int(monthly_surplus(rupees(238_434), rupees(188_255))) == int(rupees(50_179))
