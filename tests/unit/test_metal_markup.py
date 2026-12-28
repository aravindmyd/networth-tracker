"""Unit tests for optional retail metal spot markup/duty configuration."""

from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from wealthtracker.config import Settings
from wealthtracker.domain.metals import apply_spot_markup
from wealthtracker.services.metal_rates import rate_source


def test_apply_spot_markup_zero_preserves_rates() -> None:
    rates = {
        "gold24k_per_gram": Decimal("8000.00"),
        "gold22k_per_gram": Decimal("7335.34"),
        "silver999_per_gram": Decimal("95.50"),
    }
    result = apply_spot_markup(rates, Decimal("0"))
    assert result == rates
    assert result is not rates


def test_apply_spot_markup_scales_and_rounds() -> None:
    rates = {
        "gold24k_per_gram": Decimal("8000.00"),
        "gold22k_per_gram": Decimal("7335.34"),
        "silver999_per_gram": Decimal("95.50"),
    }
    result = apply_spot_markup(rates, Decimal("12.5"))
    assert result["gold24k_per_gram"] == Decimal("9000.00")
    assert result["gold22k_per_gram"] == Decimal("8252.26")
    assert result["silver999_per_gram"] == Decimal("107.44")


def test_apply_spot_markup_rejects_out_of_range() -> None:
    rates = {"gold24k_per_gram": Decimal("8000.00")}
    for bad in (Decimal("-1"), Decimal("200.01"), Decimal("NaN")):
        with pytest.raises(ValueError):
            apply_spot_markup(rates, bad)


def test_rate_source_includes_spot_markup_only_for_spot() -> None:
    spot_plain = Settings(metal_provider="spot", metal_spot_markup_pct=Decimal("0"))
    assert rate_source(spot_plain) == "gold-api.com spot × USD/INR"

    spot_markup = Settings(metal_provider="spot", metal_spot_markup_pct=Decimal("15"))
    assert rate_source(spot_markup) == "gold-api.com spot × USD/INR (+15%)"

    spot_frac = Settings(metal_provider="spot", metal_spot_markup_pct=Decimal("12.50"))
    assert rate_source(spot_frac) == "gold-api.com spot × USD/INR (+12.5%)"

    goodreturns = Settings(metal_provider="goodreturns", metal_spot_markup_pct=Decimal("15"))
    assert "goodreturns.in" in rate_source(goodreturns)


def test_settings_validates_metal_spot_markup_bounds() -> None:
    with pytest.raises(ValidationError):
        Settings(metal_spot_markup_pct=Decimal("-0.5"))
    with pytest.raises(ValidationError):
        Settings(metal_spot_markup_pct=Decimal("250"))
