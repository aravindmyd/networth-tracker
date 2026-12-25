from datetime import date
from decimal import Decimal

from wealthtracker.domain.amortization import (
    build_schedule,
    emi_amount,
    recast_reduce_emi,
    recast_reduce_tenure,
    remaining_months,
)
from wealthtracker.domain.money import paise


def test_emi_amount_zero_rate():
    principal = paise(120_000 * 100)  # ₹1,20,000
    assert int(emi_amount(principal, Decimal("0"), 12)) == 10_000 * 100


def test_emi_amount_positive_rate_is_positive():
    principal = paise(1_000_000 * 100)  # ₹10,00,000
    emi = emi_amount(principal, Decimal("12"), 12)
    assert int(emi) > 0


def test_schedule_zero_rate_splits_principal_evenly():
    principal = paise(120_000 * 100)
    lines = build_schedule(principal, Decimal("0"), 12)
    assert len(lines) == 12
    for line in lines:
        assert int(line.interest) == 0
        assert int(line.principal) == 10_000 * 100
    assert int(lines[-1].balance) == 0


def test_schedule_invariants():
    principal = paise(1_000_000 * 100)  # ₹10,00,000 @ 12% / 12 months
    lines = build_schedule(principal, Decimal("12"), 12)
    # principal parts sum exactly to the original principal
    assert sum(int(line.principal) for line in lines) == int(principal)
    # balance ends at zero and never goes negative
    assert int(lines[-1].balance) == 0
    assert all(int(line.balance) >= 0 for line in lines)
    # interest is round(balance_before * monthly_rate) for every non-final line
    r = Decimal("12") / Decimal("12") / Decimal("100")
    balance_before = int(principal)
    for line in lines[:-1]:
        expected_interest = int((Decimal(balance_before) * r).quantize(Decimal("1")))
        assert int(line.interest) == expected_interest
        balance_before = int(line.balance)


def test_schedule_accepts_emi_override():
    principal = paise(1_000_000 * 100)
    emi = emi_amount(principal, Decimal("12"), 12)
    lines = build_schedule(principal, Decimal("12"), 12, emi=emi)
    # all non-final instalments honour the override
    assert all(int(line.emi) == int(emi) for line in lines[:-1])
    assert int(lines[-1].balance) == 0
    assert sum(int(line.principal) for line in lines) == int(principal)


def test_schedule_due_dates():
    lines = build_schedule(paise(120_000 * 100), Decimal("0"), 3, first_due_date=date(2026, 1, 31))
    assert [line.due_date for line in lines] == [
        date(2026, 1, 31),
        date(2026, 2, 28),
        date(2026, 3, 31),
    ]


def test_remaining_months_and_recast():
    balance = paise(500_000 * 100)  # ₹5,00,000
    emi = paise(50_000 * 100)  # ₹50,000
    months = remaining_months(balance, Decimal("12"), emi)
    assert months >= 11
    lines = recast_reduce_tenure(balance, Decimal("12"), emi)
    assert int(lines[-1].balance) == 0
    new_emi = recast_reduce_emi(balance, Decimal("12"), 12)
    assert int(new_emi) > 0
