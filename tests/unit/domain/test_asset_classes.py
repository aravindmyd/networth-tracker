"""Asset class/group taxonomy mirrors the SPA Assets filters and search fields."""

from __future__ import annotations

import json
from pathlib import Path

from wealthtracker.domain.asset_classes import (
    ASSET_CATEGORY_LABELS,
    ASSET_CLASS_LABELS,
    ASSET_CLASSES,
    ASSET_GROUP_LABELS,
    ASSET_GROUPS,
    ASSET_STATUS_LABELS,
    asset_class,
    asset_class_label,
    asset_group,
    asset_group_for_class,
    asset_search_text,
    category_label,
    default_asset_class,
    is_asset_class,
    status_label,
    valid_asset_group,
    valid_asset_status_filter,
)


def test_default_asset_class_maps_every_category_and_separates_jewellery_from_coins():
    expected = {
        "business": "business",
        "real_estate": "real_estate",
        "stocks": "equity",
        "mutual_funds": "equity",
        "nps": "debt",
        "epf": "debt",
        "fd": "debt",
        "rd": "debt",
        "gold": "gold",
        "silver": "gold",
        "jewellery": "jewellery",
        "bank": "cash",
        "cash": "cash",
        "other": "other",
        "unknown_category": "other",
    }
    for category, expected_class in expected.items():
        assert default_asset_class(category) == expected_class, category


def test_asset_class_honours_valid_overrides_and_ignores_invalid_values():
    assert asset_class("jewellery") == "jewellery"
    assert asset_class("jewellery", {"asset_class": "gold"}) == "gold"
    assert asset_class("gold", {"asset_class": "jewellery"}) == "jewellery"
    assert asset_class("jewellery", {"asset_class": "bogus"}) == "jewellery"
    for prototype_key in ("constructor", "toString", "__proto__", "hasOwnProperty"):
        assert asset_class("jewellery", {"asset_class": prototype_key}) == "jewellery"
        assert not is_asset_class(prototype_key)
    assert asset_class("stocks", {"asset_class": None}) == "equity"
    assert asset_class("stocks", {"asset_class": 1}) == "equity"
    assert asset_class("cash", {"asset_class": "equity"}) == "equity"
    assert is_asset_class("gold")
    assert not is_asset_class("bogus")
    assert not is_asset_class(None)
    assert asset_class_label("constructor") == "Constructor"
    assert category_label("toString") == "ToString"
    assert status_label("constructor") == "Constructor"


def test_asset_group_mapping_matches_frontend_and_honours_overrides():
    class_groups = {
        "business": "business",
        "equity": "equity",
        "real_estate": "real_estate",
        "debt": "debt",
        "gold": "coins",
        "jewellery": "jewellery",
        "cash": "other",
        "other": "other",
    }
    for value, expected_group in class_groups.items():
        assert asset_group_for_class(value) == expected_group, value

    assert asset_group("gold") == "coins"
    assert asset_group("silver") == "coins"
    assert asset_group("jewellery") == "jewellery"
    assert asset_group("stocks") == "equity"
    assert asset_group("mutual_funds") == "equity"
    assert asset_group("fd") == "debt"
    assert asset_group("cash") == "other"
    assert asset_group("bank") == "other"
    # Explicit overrides move an asset into that class's group.
    assert asset_group("jewellery", {"asset_class": "gold"}) == "coins"
    assert asset_group("gold", {"asset_class": "jewellery"}) == "jewellery"
    assert asset_group("cash", {"asset_class": "debt"}) == "debt"
    assert asset_group("stocks", {"asset_class": "bogus"}) == "equity"


def test_labels_and_group_validation_match_frontend_copy():
    assert asset_class_label("gold") == "Silver / Gold Coins"
    assert asset_class_label("jewellery") == "Jewellery"
    assert category_label("real_estate") == "Real estate"
    assert category_label("unknown_thing") == "Unknown thing"
    assert status_label("active") == "Active"
    assert status_label("archived") == "Archived"
    assert status_label("unknown_status") == "Unknown status"
    assert "jewellery" in ASSET_GROUPS and "coins" in ASSET_GROUPS
    assert "gold" in ASSET_CLASSES and "gold" not in ASSET_GROUPS
    assert valid_asset_group("all")
    assert valid_asset_group("coins")
    assert not valid_asset_group("gold")
    for status in ("active", "sold", "archived", "all"):
        assert valid_asset_status_filter(status)
    assert not valid_asset_status_filter("deleted")


def test_asset_search_text_mirrors_assets_page_fields():
    text = asset_search_text(
        name="Wedding chain",
        category="jewellery",
        details={"asset_class": "gold"},
        owner_names=["Aravindh", "Meera"],
        status="active",
    ).lower()
    for term in (
        "wedding chain",
        "jewellery",
        "silver / gold coins",
        "aravindh",
        "meera",
        "active",
    ):
        assert term in text, term
    # Invalid override falls back to the default class label for search too.
    fallback = asset_search_text(
        name="Chain",
        category="jewellery",
        details={"asset_class": "bogus"},
        owner_names=[],
        status="sold",
    ).lower()
    assert "jewellery" in fallback
    assert "sold" in fallback
    assert "bogus" not in fallback


def test_asset_taxonomy_matches_shared_fixture():
    fixture_path = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "asset_taxonomy.json"
    fixture = json.loads(fixture_path.read_text())
    assert list(ASSET_CLASSES) == [item["value"] for item in fixture["asset_classes"]]
    assert list(ASSET_CLASS_LABELS.items()) == [
        (item["value"], item["label"]) for item in fixture["asset_classes"]
    ]
    assert list(ASSET_GROUPS) == [item["value"] for item in fixture["asset_groups"]]
    assert list(ASSET_GROUP_LABELS.items()) == [
        (item["value"], item["label"]) for item in fixture["asset_groups"]
    ]
    assert list(ASSET_CATEGORY_LABELS.items()) == [
        (item["value"], item["label"]) for item in fixture["asset_categories"]
    ]
    assert fixture["status_labels"] == ASSET_STATUS_LABELS
    for category, expected in fixture["default_class_by_category"].items():
        assert default_asset_class(category) == expected, category
    for value, expected in fixture["class_groups"].items():
        assert asset_group_for_class(value) == expected, value
    for category, expected in fixture["category_groups"].items():
        assert asset_group(category) == expected, category
