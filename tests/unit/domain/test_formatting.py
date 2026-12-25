from datetime import date
from decimal import Decimal

from wealthtracker.domain.formatting import format_compact, format_date, format_inr, format_percent
from wealthtracker.domain.money import paise


def rupees(value: int) -> int:
    return paise(value * 100)


def test_format_inr_indian_grouping():
    cases = {
        10188573: "₹1,01,88,573",
        19997922: "₹1,99,97,922",
        9809349: "₹98,09,349",
        13525593: "₹1,35,25,593",
        188255: "₹1,88,255",
        238434: "₹2,38,434",
        11440000: "₹1,14,40,000",
        6034000: "₹60,34,000",
        1922239: "₹19,22,239",
        359520: "₹3,59,520",
        171700: "₹1,71,700",
        70463: "₹70,463",
        50179: "₹50,179",
        429919: "₹4,29,919",
        1000: "₹1,000",
        100: "₹100",
        5: "₹5",
        0: "₹0",
    }
    for amount, expected in cases.items():
        assert format_inr(rupees(amount)) == expected, amount


def test_format_inr_with_paise():
    assert format_inr(paise(123456)) == "₹1,234.56"
    assert format_inr(paise(5)) == "₹0.05"


def test_format_compact():
    assert format_compact(rupees(11440000)) == "₹1.14 Cr"
    assert format_compact(rupees(19997922)) == "₹2.00 Cr"
    assert format_compact(rupees(6034000)) == "₹60.3 L"
    assert format_compact(rupees(9809349)) == "₹98.1 L"
    assert format_compact(rupees(359520)) == "₹3.6 L"
    assert format_compact(rupees(171700)) == "₹1.7 L"
    assert format_compact(rupees(70463)) == "₹0.7 L"
    assert format_compact(rupees(188255)) == "₹1.9 L"
    # below ₹10,000 falls back to full grouping
    assert format_compact(rupees(4949)) == "₹4,949"
    assert format_compact(rupees(0)) == "₹0"


def test_format_percent():
    assert format_percent(Decimal("78.947")) == "78.9%"
    assert format_percent(Decimal("4.41")) == "4.4%"
    assert format_percent(Decimal("57.19")) == "57.2%"


def test_format_date():
    assert format_date(date(2026, 12, 25)) == "25/12/2026"
    assert format_date(date(2027, 1, 3)) == "03/01/2027"
