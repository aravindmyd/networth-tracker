"""Gold, silver and platinum valuation helpers (pure)."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from wealthtracker.domain.money import round_paise

TROY_OUNCE_GRAMS = Decimal("31.1034768")
_GOLD_PURITIES = {"999": Decimal("999"), "916": Decimal("916"), "750": Decimal("750")}
_SILVER_PURITIES = {"999": Decimal("999"), "925": Decimal("925"), "800": Decimal("800")}
_PLATINUM_PURITIES = {"999": Decimal("999"), "950": Decimal("950"), "900": Decimal("900")}

GOLD_PURITY_OPTIONS: list[tuple[str, str]] = [
    ("999", "999 · 24K"),
    ("916", "916 · 22K"),
    ("750", "750 · 18K"),
]
SILVER_PURITY_OPTIONS: list[tuple[str, str]] = [
    ("999", "999 · fine silver"),
    ("925", "925 · sterling silver"),
    ("800", "800 · 80 touch silver"),
]
PLATINUM_PURITY_OPTIONS: list[tuple[str, str]] = [
    ("999", "999 · fine platinum"),
    ("950", "950 · platinum"),
    ("900", "900 · platinum"),
]

# Jewellery stores the metal type + quality label shown in the UI. Gold qualities map to
# the shared gold purities (24K=999, 22K=916, 18K=750); silver/platinum qualities are the
# purity value itself.
JEWELLERY_METAL_TYPES: tuple[str, ...] = ("gold", "silver", "platinum")
JEWELLERY_QUALITIES: dict[str, tuple[str, ...]] = {
    "gold": ("22K", "24K", "18K"),
    "silver": ("999", "925", "800"),
    "platinum": ("950", "999", "900"),
}
JEWELLERY_DEFAULT_METAL = "gold"
JEWELLERY_DEFAULT_QUALITY: dict[str, str] = {
    "gold": "22K",
    "silver": "999",
    "platinum": "950",
}
_JEWELLERY_GOLD_PURITY = {"24K": "999", "22K": "916", "18K": "750"}


def jewellery_purity(metal_type: str, quality: str) -> str | None:
    """Map a jewellery metal/quality pair to the purity key understood by rate_for_purity."""
    metal = metal_type.strip().lower()
    normalised_quality = quality.strip().upper()
    if metal not in JEWELLERY_QUALITIES:
        return None
    allowed = JEWELLERY_QUALITIES[metal]
    if normalised_quality not in allowed:
        return None
    if metal == "gold":
        return _JEWELLERY_GOLD_PURITY.get(normalised_quality)
    return normalised_quality


def rate_for_purity(
    category: str,
    purity: str,
    *,
    gold24k: Decimal | None,
    gold22k: Decimal | None,
    gold18k: Decimal | None,
    silver999: Decimal | None,
    platinum999: Decimal | None = None,
) -> Decimal | None:
    """Per-gram rate in rupees for a metal category and purity (e.g. gold 916).

    ``category`` accepts ``gold``, ``silver`` or ``platinum``. Silver 925/800 and platinum
    950/900 are derived from the fine (999) rate when no direct rate exists.
    """
    if category == "gold":
        if purity not in _GOLD_PURITIES:
            return None
        if purity == "999":
            return gold24k
        if purity == "916":
            if gold22k is not None:
                return gold22k
            return gold24k * Decimal("916") / Decimal("999") if gold24k is not None else None
        if gold18k is not None:
            return gold18k
        return gold24k * Decimal("750") / Decimal("999") if gold24k is not None else None
    if category == "silver":
        if purity not in _SILVER_PURITIES or silver999 is None:
            return None
        if purity == "999":
            return silver999
        return silver999 * Decimal(purity) / Decimal("999")
    if category == "platinum":
        if purity not in _PLATINUM_PURITIES or platinum999 is None:
            return None
        if purity == "999":
            return platinum999
        return platinum999 * Decimal(purity) / Decimal("999")
    return None


def metal_value_paise(grams: Decimal, rate_per_gram: Decimal) -> int:
    """Value in paise = grams × rupees-per-gram × 100."""
    return int(round_paise(grams * rate_per_gram * Decimal("100")))


def rates_from_spot(
    gold_usd_per_oz: Decimal, silver_usd_per_oz: Decimal, usd_inr: Decimal
) -> dict[str, Decimal]:
    """Convert USD-per-troy-ounce spot prices to rupee per-gram rates (2 decimals)."""
    gold24k = gold_usd_per_oz / TROY_OUNCE_GRAMS * usd_inr
    gold22k = gold24k * Decimal("916") / Decimal("999")
    gold18k = gold24k * Decimal("750") / Decimal("999")
    silver999 = silver_usd_per_oz / TROY_OUNCE_GRAMS * usd_inr
    q = Decimal("0.01")
    return {
        "gold24k_per_gram": gold24k.quantize(q, rounding=ROUND_HALF_UP),
        "gold22k_per_gram": gold22k.quantize(q, rounding=ROUND_HALF_UP),
        "gold18k_per_gram": gold18k.quantize(q, rounding=ROUND_HALF_UP),
        "silver999_per_gram": silver999.quantize(q, rounding=ROUND_HALF_UP),
    }


def apply_spot_markup(rates: dict[str, Decimal], markup_pct: Decimal) -> dict[str, Decimal]:
    """Scale spot per-gram rates by an optional retail markup/duty percentage (0 to 200%)."""
    if not markup_pct.is_finite() or markup_pct < 0 or markup_pct > Decimal("200"):
        raise ValueError("metal spot markup_pct must be between 0 and 200")
    if markup_pct == 0:
        return dict(rates)
    multiplier = Decimal("1") + (markup_pct / Decimal("100"))
    q = Decimal("0.01")
    return {key: (value * multiplier).quantize(q, rounding=ROUND_HALF_UP) for key, value in rates.items()}
