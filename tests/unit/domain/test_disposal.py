from decimal import Decimal

from wealthtracker.domain.disposal import cost_basis_of_portion, realised_gain
from wealthtracker.domain.money import paise


def rupees(value: int) -> int:
    return paise(value * 100)


def test_realised_gain_positive():
    gain = realised_gain(rupees(12_00_000), rupees(0), rupees(8_80_000))
    assert int(gain) == int(rupees(3_20_000))


def test_realised_gain_after_expenses():
    gain = realised_gain(rupees(12_00_000), rupees(50_000), rupees(8_80_000))
    assert int(gain) == int(rupees(2_70_000))


def test_realised_loss():
    gain = realised_gain(rupees(7_00_000), rupees(0), rupees(8_80_000))
    assert int(gain) == int(rupees(-1_80_000))


def test_cost_basis_of_portion():
    # total cost ₹10,000 for 10 g; sold 3 g -> ₹3,000
    basis = cost_basis_of_portion(rupees(10_000), Decimal("10"), Decimal("3"))
    assert int(basis) == int(rupees(3_000))


def test_cost_basis_of_portion_rounds():
    basis = cost_basis_of_portion(rupees(10_001), Decimal("3"), Decimal("1"))
    assert int(basis) == int(paise(333_367))  # 10,001 / 3 ≈ 3,333.666... -> ₹3,333.67
