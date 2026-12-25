from decimal import Decimal

from wealthtracker.domain.money import ZERO, from_rupees, paise, round_paise, to_rupees


def test_paise_coerces_int():
    assert int(paise(123)) == 123


def test_zero():
    assert int(ZERO) == 0


def test_from_rupees_rounds_half_up():
    assert int(from_rupees("10.005")) == 1001
    assert int(from_rupees("10.004")) == 1000
    assert int(from_rupees("10.006")) == 1001


def test_from_rupees_whole_amount():
    assert int(from_rupees("1000")) == 100_000
    assert int(from_rupees(1000)) == 100_000


def test_to_rupees():
    assert to_rupees(paise(100050)) == Decimal("1000.50")
    assert to_rupees(paise(0)) == Decimal("0")


def test_round_paise():
    assert int(round_paise(Decimal("1000.5"))) == 1001
    assert int(round_paise(Decimal("1000.4"))) == 1000
