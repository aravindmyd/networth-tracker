"""Asset class/group taxonomy shared by API summaries and tests.

Mirrors ``apps/web/src/labels.ts`` so the backend can filter by the same high-level
group pills and search terms the Assets page uses client side.
"""

from __future__ import annotations

from collections.abc import Mapping

ASSET_CLASSES: tuple[str, ...] = (
    "business",
    "equity",
    "real_estate",
    "debt",
    "gold",
    "jewellery",
    "cash",
    "other",
)

ASSET_CLASS_LABELS: dict[str, str] = {
    "business": "Business",
    "equity": "Equity",
    "real_estate": "Real Estate",
    "debt": "Debt",
    "gold": "Silver / Gold Coins",
    "jewellery": "Jewellery",
    "cash": "Cash",
    "other": "Other",
}

ASSET_GROUPS: tuple[str, ...] = (
    "all",
    "real_estate",
    "business",
    "equity",
    "debt",
    "coins",
    "jewellery",
    "other",
)

ASSET_GROUP_LABELS: dict[str, str] = {
    "all": "All",
    "real_estate": "Real Estate",
    "business": "Business",
    "equity": "Equity",
    "debt": "Debt",
    "coins": "Silver / Gold Coins",
    "jewellery": "Jewellery",
    "other": "Other",
}

ASSET_CATEGORY_LABELS: dict[str, str] = {
    "business": "Business",
    "real_estate": "Real estate",
    "stocks": "Stocks",
    "mutual_funds": "Mutual funds",
    "nps": "NPS",
    "epf": "EPF",
    "fd": "FD",
    "rd": "RD",
    "gold": "Gold",
    "silver": "Silver",
    "jewellery": "Jewellery",
    "bank": "Bank",
    "cash": "Cash",
    "other": "Other",
}

_ASSET_STATUSES: tuple[str, ...] = ("active", "sold", "archived", "all")

ASSET_STATUS_LABELS: dict[str, str] = {
    "active": "Active",
    "sold": "Sold",
    "archived": "Archived",
    "closed": "Closed",
    "lapsed": "Lapsed",
    "matured": "Matured",
}


def _title_case(value: str) -> str:
    if not value:
        return value
    return value[:1].upper() + value[1:]


def is_asset_class(value: object) -> bool:
    return isinstance(value, str) and value in ASSET_CLASS_LABELS


def default_asset_class(category: str) -> str:
    """High-level class inferred from the asset category (matching labels.ts)."""
    if category == "business":
        return "business"
    if category == "real_estate":
        return "real_estate"
    if category in {"stocks", "mutual_funds"}:
        return "equity"
    if category in {"nps", "epf", "fd", "rd"}:
        return "debt"
    if category in {"gold", "silver"}:
        return "gold"
    if category == "jewellery":
        return "jewellery"
    if category in {"bank", "cash"}:
        return "cash"
    return "other"


def asset_class(category: str, details: Mapping[str, object] | None = None) -> str:
    """High-level class: valid ``details.asset_class`` override, else category default."""
    override = (details or {}).get("asset_class")
    if is_asset_class(override):
        return str(override)
    return default_asset_class(category)


def asset_group_for_class(value: str) -> str:
    """Assets filter group for a high-level class."""
    if value in {"real_estate", "business", "equity", "debt"}:
        return value
    if value == "gold":
        return "coins"
    if value == "jewellery":
        return "jewellery"
    return "other"


def asset_group(category: str, details: Mapping[str, object] | None = None) -> str:
    """Assets filter group for an asset, honoring its class override."""
    return asset_group_for_class(asset_class(category, details))


def category_label(category: str) -> str:
    return ASSET_CATEGORY_LABELS.get(category, _title_case(category.replace("_", " ")))


def asset_class_label(value: str) -> str:
    return ASSET_CLASS_LABELS.get(value, _title_case(value.replace("_", " ")))


def status_label(status: str) -> str:
    return ASSET_STATUS_LABELS.get(status, _title_case(status.replace("_", " ")))


def asset_search_text(
    *,
    name: str,
    category: str,
    details: Mapping[str, object] | None,
    owner_names: list[str] | tuple[str, ...],
    status: str,
) -> str:
    """Searchable text matching the Assets page's client-side search fields.

    Fields (space-joined, case-insensitive substring match): name, category label,
    class label (with valid override), owner allocation names and status label.
    """
    return " ".join(
        (
            name or "",
            category_label(category),
            asset_class_label(asset_class(category, details)),
            " ".join(str(owner) for owner in owner_names),
            status_label(status),
        )
    )


def valid_asset_group(value: str) -> bool:
    return value in ASSET_GROUPS


def valid_asset_status_filter(value: str) -> bool:
    return value in _ASSET_STATUSES
