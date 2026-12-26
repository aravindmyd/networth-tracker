from __future__ import annotations

from datetime import date, timedelta

import pytest

from wealthtracker.domain.real_estate import (
    RealEstateValidationError,
    normalize_real_estate_details,
    real_estate_value_paise,
    upsert_rate_history,
)

TODAY = date(2026, 12, 26)


def test_area_is_canonicalised_and_preserves_other_fields():
    details = normalize_real_estate_details(
        {
            "area_sqft": "1200.50",
            "base_price_paise": 500_000_000,
            "registration_paise": 15_000_000,
            "brokerage_paise": 5_000_000,
            "custom": {"keep": True},
        },
        today=TODAY,
    )
    assert details["area_sqft"] == 1200.5
    assert details["base_price_paise"] == 500_000_000
    assert details["registration_paise"] == 15_000_000
    assert details["brokerage_paise"] == 5_000_000
    assert details["custom"] == {"keep": True}
    assert "rate_paise_per_sqft" not in details


def test_area_accepts_six_decimals_and_integral_floats():
    assert normalize_real_estate_details({"area_sqft": 1200}, today=TODAY)["area_sqft"] == 1200
    assert normalize_real_estate_details({"area_sqft": 1200.0}, today=TODAY)["area_sqft"] == 1200
    area = normalize_real_estate_details({"area_sqft": "12.123456"}, today=TODAY)["area_sqft"]
    assert area == 12.123456
    assert normalize_real_estate_details({"area_sqft": ""}, today=TODAY) == {}


@pytest.mark.parametrize(
    "value",
    [
        0,
        -1,
        "0",
        -0.5,
        True,
        False,
        "abc",
        "12.1234567",
        10_000_001,
        float("inf"),
        float("nan"),
        [],
        {},
    ],
)
def test_invalid_area_rejected(value):
    with pytest.raises(RealEstateValidationError):
        normalize_real_estate_details({"area_sqft": value}, today=TODAY)


def test_rate_requires_positive_integer_paise_and_an_area():
    details = normalize_real_estate_details(
        {"area_sqft": 100, "rate_paise_per_sqft": "500000"}, today=TODAY
    )
    assert details["rate_paise_per_sqft"] == 500_000
    assert normalize_real_estate_details(
        {"area_sqft": 100, "rate_paise_per_sqft": 5000.0}, today=TODAY
    )["rate_paise_per_sqft"] == 5000
    with pytest.raises(RealEstateValidationError, match="requires details.area_sqft"):
        normalize_real_estate_details({"rate_paise_per_sqft": 500_000}, today=TODAY)
    for value in (0, -1, 1.5, "1.5", True, "abc", 1_000_000_001, float("inf")):
        with pytest.raises(RealEstateValidationError):
            normalize_real_estate_details(
                {"area_sqft": 100, "rate_paise_per_sqft": value}, today=TODAY
            )


def test_value_rounds_half_up_to_paise():
    details = {"area_sqft": 1200, "rate_paise_per_sqft": 500_000}
    assert real_estate_value_paise(details) == 600_000_000

    # 1.5 sq.ft × 1 paise/sq.ft = 1.5 paise -> 2 paise (half-up).
    assert real_estate_value_paise({"area_sqft": 1.5, "rate_paise_per_sqft": 1}) == 2
    assert real_estate_value_paise({"area_sqft": "0.5", "rate_paise_per_sqft": 1}) == 1
    assert real_estate_value_paise({"area_sqft": 1200}) is None
    assert real_estate_value_paise({"area_sqft": -1, "rate_paise_per_sqft": 500}) is None
    assert real_estate_value_paise(None) is None


def test_value_upper_bound_rejected():
    with pytest.raises(RealEstateValidationError, match="exceeds the maximum value"):
        normalize_real_estate_details(
            {"area_sqft": 10_000_000, "rate_paise_per_sqft": 1_000_000_000},
            today=TODAY,
        )


def test_rate_history_is_validated_sorted_and_deduplicated():
    details = normalize_real_estate_details(
        {
            "area_sqft": 100,
            "rate_paise_per_sqft": 500_000,
            "rate_history": [
                {"on": "2025-01-01", "rate_paise_per_sqft": 450_000, "note": " Revaluation "},
                {"on": "2024-01-01", "rate_paise_per_sqft": 400_000},
            ],
        },
        today=TODAY,
    )
    assert details["rate_history"] == [
        {"on": "2024-01-01", "rate_paise_per_sqft": 400_000},
        {"on": "2025-01-01", "rate_paise_per_sqft": 450_000, "note": "Revaluation"},
    ]


@pytest.mark.parametrize(
    "history,match",
    [
        ("not-a-list", "must be a list"),
        ([{"on": "2024-01-01"}], "rate_paise_per_sqft is required"),
        ([{"on": "bad", "rate_paise_per_sqft": 1}], "ISO date"),
        (
            [{"on": (TODAY + timedelta(days=1)).isoformat(), "rate_paise_per_sqft": 1}],
            "future",
        ),
        (
            [
                {"on": "2024-01-01", "rate_paise_per_sqft": 1},
                {"on": "2024-01-01", "rate_paise_per_sqft": 2},
            ],
            "duplicate date",
        ),
        ([{"on": "2024-01-01", "rate_paise_per_sqft": 0}], "greater than zero"),
        (
            [{"on": "2024-01-01", "rate_paise_per_sqft": 1, "note": "x" * 201}],
            "at most 200",
        ),
        (
            [{"on": "2024-01-01", "rate_paise_per_sqft": 1, "extra": 1}],
            "unknown field",
        ),
        ([{"on": "2024-01-01", "rate_paise_per_sqft": 1, "note": 5}], "note must be text"),
        (["bad"], "must be an object"),
    ],
)
def test_invalid_rate_history(history, match):
    with pytest.raises(RealEstateValidationError, match=match):
        normalize_real_estate_details(
            {"area_sqft": 100, "rate_history": history}, today=TODAY
        )


def test_rate_history_entry_limit():
    entries = [
        {"on": (TODAY - timedelta(days=index + 1)).isoformat(), "rate_paise_per_sqft": 1}
        for index in range(501)
    ]
    with pytest.raises(RealEstateValidationError, match="at most 500"):
        normalize_real_estate_details(
            {"area_sqft": 100, "rate_history": entries}, today=TODAY
        )


def test_upsert_rate_history_replaces_same_date_and_preserves_note_by_default():
    details = {
        "area_sqft": 100,
        "rate_history": [{"on": "2025-01-01", "rate_paise_per_sqft": 400_000, "note": "Old"}],
    }
    updated = upsert_rate_history(
        details, on=date(2025, 1, 1), rate_paise_per_sqft=425_000
    )
    assert updated["rate_history"] == [
        {"on": "2025-01-01", "rate_paise_per_sqft": 425_000, "note": "Old"}
    ]
    assert details["rate_history"][0]["rate_paise_per_sqft"] == 400_000

    added = upsert_rate_history(
        updated, on=date(2026, 1, 1), rate_paise_per_sqft=500_000, note="Broker"
    )
    assert [entry["on"] for entry in added["rate_history"]] == ["2025-01-01", "2026-01-01"]
    assert added["rate_history"][-1] == {
        "on": "2026-01-01",
        "rate_paise_per_sqft": 500_000,
        "note": "Broker",
    }


def test_normalize_none_and_non_object_details():
    assert normalize_real_estate_details(None, today=TODAY) == {}
    with pytest.raises(RealEstateValidationError, match="JSON object"):
        normalize_real_estate_details([], today=TODAY)


def test_large_decimal_area_value_uses_decimal_math():
    value = real_estate_value_paise(
        {"area_sqft": 1234.567891, "rate_paise_per_sqft": 123_456_789}
    )
    assert value == 152_415_787_625
