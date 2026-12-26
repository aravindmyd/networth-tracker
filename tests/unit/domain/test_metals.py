"""Pure metal-rate/purity and jewellery mapping tests."""

from decimal import Decimal

from wealthtracker.domain.metals import (
    JEWELLERY_DEFAULT_QUALITY,
    JEWELLERY_QUALITIES,
    jewellery_purity,
    metal_value_paise,
    rate_for_purity,
)


def test_gold_rates_direct_and_derived():
    assert rate_for_purity(
        "gold",
        "999",
        gold24k=Decimal("10000"),
        gold22k=Decimal("9160"),
        gold18k=Decimal("7500"),
        silver999=Decimal("120"),
    ) == Decimal("10000")
    assert rate_for_purity(
        "gold",
        "916",
        gold24k=Decimal("10000"),
        gold22k=Decimal("9160"),
        gold18k=Decimal("7500"),
        silver999=Decimal("120"),
    ) == Decimal("9160")
    assert rate_for_purity(
        "gold",
        "750",
        gold24k=Decimal("10000"),
        gold22k=None,
        gold18k=None,
        silver999=None,
    ) == Decimal("10000") * Decimal("750") / Decimal("999")
    assert rate_for_purity(
        "gold",
        "916",
        gold24k=Decimal("10000"),
        gold22k=None,
        gold18k=None,
        silver999=None,
    ) == Decimal("10000") * Decimal("916") / Decimal("999")


def test_silver_925_and_800_and_platinum_purities():
    silver = rate_for_purity(
        "silver",
        "800",
        gold24k=None,
        gold22k=None,
        gold18k=None,
        silver999=Decimal("999"),
    )
    assert silver == Decimal("800")
    assert rate_for_purity(
        "silver",
        "925",
        gold24k=None,
        gold22k=None,
        gold18k=None,
        silver999=Decimal("999"),
    ) == Decimal("925")
    for purity, expected in (
        ("999", Decimal("2700")),
        ("950", Decimal("2700") * Decimal("950") / Decimal("999")),
        ("900", Decimal("2700") * Decimal("900") / Decimal("999")),
    ):
        assert rate_for_purity(
            "platinum",
            purity,
            gold24k=None,
            gold22k=None,
            gold18k=None,
            silver999=None,
            platinum999=Decimal("2700"),
        ) == expected
    assert (
        rate_for_purity(
            "platinum",
            "950",
            gold24k=None,
            gold22k=None,
            gold18k=None,
            silver999=None,
            platinum999=None,
        )
        is None
    )


def test_jewellery_quality_mapping_and_defaults():
    assert JEWELLERY_QUALITIES["gold"] == ("22K", "24K", "18K")
    assert JEWELLERY_QUALITIES["silver"] == ("999", "925", "800")
    assert JEWELLERY_QUALITIES["platinum"] == ("950", "999", "900")
    assert JEWELLERY_DEFAULT_QUALITY == {"gold": "22K", "silver": "999", "platinum": "950"}
    assert jewellery_purity("gold", "22K") == "916"
    assert jewellery_purity("gold", "24K") == "999"
    assert jewellery_purity("gold", "18K") == "750"
    assert jewellery_purity("silver", "800") == "800"
    assert jewellery_purity("platinum", "950") == "950"
    assert jewellery_purity("gold", "999") is None
    assert jewellery_purity("silver", "22K") is None


def test_metal_value_paise_rounds():
    assert metal_value_paise(Decimal("10"), Decimal("9160")) == 9_160_000
