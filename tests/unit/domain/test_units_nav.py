from decimal import Decimal

import pytest

from wealthtracker.domain.units_nav import (
    MAX_NAV_PAISE,
    MAX_UNITS,
    UnitsNavError,
    compute_units_nav_value_paise,
    format_decimal_plain,
    has_units_nav_text,
    is_units_nav_category,
    parse_nav_paise_decimal,
    parse_units_decimal,
    parse_units_nav_pair,
)


def test_parse_units_nav_pair_accepts_optional_pair_and_normalizes_precision():
    assert parse_units_nav_pair(None, None) is None
    assert parse_units_nav_pair("", "   ") is None
    assert has_units_nav_text("") is False
    assert has_units_nav_text(None) is False
    assert has_units_nav_text("0") is True
    assert parse_units_nav_pair("10.5000000", "12345.6789") == (
        Decimal("10.500000"),
        Decimal("12345.6789"),
    )
    assert parse_units_decimal("1000000000000") == MAX_UNITS
    assert parse_nav_paise_decimal("100000000000000") == MAX_NAV_PAISE
    assert parse_units_nav_pair(Decimal("1.25"), Decimal("250.5")) == (
        Decimal("1.250000"),
        Decimal("250.5000"),
    )


def test_units_and_nav_pair_validation_errors():
    with pytest.raises(UnitsNavError, match="provided together"):
        parse_units_nav_pair("10", None)
    with pytest.raises(UnitsNavError, match="provided together"):
        parse_units_nav_pair("", "100")
    with pytest.raises(UnitsNavError, match="units must be positive"):
        parse_units_decimal("0")
    with pytest.raises(UnitsNavError, match="positive"):
        parse_units_decimal("-1")
    with pytest.raises(UnitsNavError, match="units must be a positive decimal"):
        parse_units_decimal("abc")
    with pytest.raises(UnitsNavError, match="units must be a positive decimal"):
        parse_units_decimal("1e3")
    with pytest.raises(UnitsNavError, match="units must be a positive decimal"):
        parse_units_decimal("1,000")
    with pytest.raises(UnitsNavError, match="at most 6 decimal places"):
        parse_units_decimal("1.1234567")
    with pytest.raises(UnitsNavError, match="nav_paise must be positive"):
        parse_nav_paise_decimal("0")
    with pytest.raises(UnitsNavError, match="at most 4 decimal places"):
        parse_nav_paise_decimal("1.12345")
    with pytest.raises(UnitsNavError, match="units must be at most"):
        parse_units_decimal("1000000000000.000001")
    with pytest.raises(UnitsNavError, match="nav_paise must be at most"):
        parse_nav_paise_decimal("100000000000000.0001")
    with pytest.raises(UnitsNavError, match="at least 1 paisa"):
        parse_units_nav_pair("1", "0.4")
    with pytest.raises(UnitsNavError, match="exceeds the maximum supported value"):
        parse_units_nav_pair("1000000000000", "100000000000000")


def test_units_nav_value_rounds_half_up_to_paise():
    assert compute_units_nav_value_paise(Decimal("1"), Decimal("0.5")) == 1
    assert compute_units_nav_value_paise(Decimal("1"), Decimal("0.4999")) == 0
    assert compute_units_nav_value_paise(Decimal("3"), Decimal("0.5")) == 2
    assert compute_units_nav_value_paise(Decimal("10.5"), Decimal("12345.67")) == 129630
    assert parse_units_nav_pair("1", "0.5") is not None


def test_format_decimal_plain_and_category_helper():
    assert format_decimal_plain(None) is None
    assert format_decimal_plain(Decimal("10.500000")) == "10.5"
    assert format_decimal_plain(Decimal("10000.0000")) == "10000"
    assert format_decimal_plain(Decimal("0.0001")) == "0.0001"
    assert is_units_nav_category("stocks")
    assert is_units_nav_category("mutual_funds")
    assert not is_units_nav_category("nps")
    assert not is_units_nav_category("epf")
    assert not is_units_nav_category("gold")
