"""Platinum provider parsing/tolerance, Settings URLs and jewellery revaluation."""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import select

from wealthtracker.config import Settings
from wealthtracker.models import Asset, Household, MetalRate
from wealthtracker.schemas import AssetCreate
from wealthtracker.services import assets as assets_service
from wealthtracker.services import metal_rates as metal_rates_service

GOLD_INTRO = (
    '<section id="gr_top_intro_content"><p>₹12,726 per gram for 24 karat gold, '
    "₹11,665 per gram for 22 karat gold, ₹9,545 per gram for 18 karat gold.</p></section>"
)
SILVER_INTRO = (
    '<section id="gr_top_intro_content"><p>₹165 per gram and ₹1,65,000 per kilogram.</p></section>'
)
PLATINUM_INTRO = (
    '<section id="gr_top_intro_content"><p>Today platinum stands at '
    "₹2,700 per gram for 999 platinum.</p></section>"
)
PLATINUM_LIVE_CITY_INTRO = (
    '<section id="gr_top_intro_content"><p>The price of platinum in Chennai today is '
    "&#8377; 4,117 per gram and &#8377; 41,170 per 10 grams. "
    'Its name, meaning "little silver," comes from the latin word platino.</p></section>'
)
PLATINUM_TABLE = """
<html><body><h2>Today Platinum Price Per Gram in Chennai (INR)</h2>
<table>
<thead><tr><th>Purity</th><th>Price per gram</th></tr></thead>
<tbody><tr><td>999 Platinum</td><td>₹2,700</td></tr></tbody>
</table></body></html>
"""


def test_parse_goodreturns_platinum_intro_table_and_error():
    assert metal_rates_service.parse_goodreturns_platinum_html(PLATINUM_INTRO) == Decimal("2700.00")
    assert metal_rates_service.parse_goodreturns_platinum_html(PLATINUM_LIVE_CITY_INTRO) == (
        Decimal("4117.00")
    )
    assert metal_rates_service.parse_goodreturns_platinum_html(PLATINUM_TABLE) == Decimal("2700.00")
    with pytest.raises(ValueError, match="could not parse 999 platinum"):
        metal_rates_service.parse_goodreturns_platinum_html("<html><body>no rate</body></html>")


def test_platinum_url_derivation_and_override(monkeypatch):
    default = Settings(_env_file=None)
    assert default.metal_goodreturns_platinum_url == (
        "https://www.goodreturns.in/platinum-rate-in-chennai.html"
    )
    mumbai = Settings(_env_file=None, metal_goodreturns_city="Mumbai")
    assert mumbai.metal_goodreturns_platinum_url == (
        "https://www.goodreturns.in/platinum-rate-in-mumbai.html"
    )
    custom = Settings(
        _env_file=None,
        metal_goodreturns_city="pune",
        metal_goodreturns_platinum_url="https://www.goodreturns.in/platinum-rate-in-delhi.html",
    )
    assert custom.metal_goodreturns_platinum_url == (
        "https://www.goodreturns.in/platinum-rate-in-delhi.html"
    )
    monkeypatch.setenv("WT_METAL_GOODRETURNS_PLATINUM_URL", "  ")
    monkeypatch.setenv("WT_METAL_GOODRETURNS_CITY", "pune")
    blank = Settings(_env_file=None)
    assert blank.metal_goodreturns_platinum_url == (
        "https://www.goodreturns.in/platinum-rate-in-pune.html"
    )


class _Response:
    def __init__(self, status_code: int, text: str) -> None:
        self.status_code = status_code
        self.text = text


class _FakeAsyncClient:
    responses: dict[str, _Response | Exception] = {}

    def __init__(self, *args, **kwargs) -> None:
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url: str) -> _Response:
        result = self.responses[url]
        if isinstance(result, Exception):
            raise result
        return result


async def test_goodreturns_platinum_optional_and_tolerated(monkeypatch):
    settings = Settings(_env_file=None, metal_goodreturns_city="chennai")
    _FakeAsyncClient.responses = {
        settings.metal_goodreturns_gold_url: _Response(200, GOLD_INTRO),
        settings.metal_goodreturns_silver_url: _Response(200, SILVER_INTRO),
        settings.metal_goodreturns_platinum_url: _Response(404, "missing"),
    }
    monkeypatch.setattr(metal_rates_service.httpx, "AsyncClient", _FakeAsyncClient)
    rates = await metal_rates_service.fetch_live_rates(settings)
    assert rates["gold24k_per_gram"] == Decimal("12726")
    assert rates["silver999_per_gram"] == Decimal("165")
    assert "platinum999_per_gram" not in rates

    _FakeAsyncClient.responses[settings.metal_goodreturns_platinum_url] = _Response(
        200, PLATINUM_INTRO
    )
    rates = await metal_rates_service.fetch_live_rates(settings)
    assert rates["platinum999_per_gram"] == Decimal("2700.00")

    # Network/request exception for platinum is tolerated like an HTTP 404.
    _FakeAsyncClient.responses[settings.metal_goodreturns_platinum_url] = RuntimeError(
        "network down"
    )
    rates = await metal_rates_service.fetch_live_rates(settings)
    assert rates["gold24k_per_gram"] == Decimal("12726")
    assert "platinum999_per_gram" not in rates


def test_platinum_parser_rejects_ambiguous_or_non_999_pages():
    fixtures = [
        # 950-only page must not be stored as 999.
        '<section id="gr_top_intro_content"><p>₹2,500 per gram for 950 platinum.</p></section>',
        # Generic mixed-metal intro with no explicit 999 platinum context.
        '<section id="gr_top_intro_content"><p>Gold is ₹10,000 per gram, silver '
        "₹1,000 per gram and platinum is ₹2,600 per gram in Chennai.</p></section>",
        # Per-10-gram price must not be treated as per gram.
        '<section id="gr_top_intro_content"><p>999 platinum is ₹27,000 per 10 gram '
        "in Chennai.</p></section>",
        '<section id="gr_top_intro_content"><p>999 platinum: ₹27,000 per 10g.</p></section>',
        # Ambiguous table without a 999-platinum label (column 2 could be 950).
        """<html><body><h2>Today Platinum Price Per Gram</h2><table><tbody>
        <tr><td>1</td><td>₹2,500</td></tr></tbody></table></body></html>""",
        # Table explicitly per-10g even if labelled 999 platinum.
        """<html><body><h2>Today Platinum Price Per Gram</h2><table><tbody>
        <tr><td>999 Platinum (per 10 gram)</td><td>₹27,000</td></tr></tbody></table></body></html>""",
        # City-page phrasing with 950/900/gold/silver in the same sentence must be rejected.
        '<section id="gr_top_intro_content"><p>The price of platinum in Chennai today is '
        "₹ 4,117 per gram for 950 platinum.</p></section>",
        '<section id="gr_top_intro_content"><p>Gold is ₹10,000 and the price of platinum in '
        "Chennai today is ₹ 4,117 per gram.</p></section>",
    ]
    for html in fixtures:
        with pytest.raises(ValueError, match="could not parse 999 platinum"):
            metal_rates_service.parse_goodreturns_platinum_html(html)


async def test_refresh_revalues_jewellery_and_clears_missing_platinum(session):
    session.add(Household(id=1, name="Test household"))
    await session.flush()
    platinum = await assets_service.create_asset(
        session,
        AssetCreate(
            household_id=1,
            category="jewellery",
            name="Platinum ring",
            invested_paise=1_000_000,
            details={"metal_type": "platinum", "quality": "950", "weight_gms": 4},
        ),
    )
    assert platinum.current_value_paise == 0
    await assets_service.create_asset(
        session,
        AssetCreate(
            household_id=1,
            category="jewellery",
            name="Silver bangle",
            details={"metal_type": "silver", "quality": "800", "weight_gms": 10},
        ),
    )

    async def fake_fetcher(_settings):
        return {
            "gold24k_per_gram": Decimal("10000"),
            "gold22k_per_gram": Decimal("9160"),
            "gold18k_per_gram": Decimal("7500"),
            "silver999_per_gram": Decimal("999"),
            "platinum999_per_gram": Decimal("2700"),
        }

    rate = await metal_rates_service.refresh_metal_rates(
        session, Settings(_env_file=None), fetcher=fake_fetcher
    )
    assert rate.platinum999_per_gram == Decimal("2700")
    refreshed = await session.get(Asset, platinum.id)
    assert refreshed is not None
    assert refreshed.current_value_paise == int(round(4 * 2700 * 950 / 999 * 100))
    silver = await session.scalar(
        select(Asset).where(Asset.name == "Silver bangle")
    )
    assert silver is not None and silver.current_value_paise == 800_000

    # A later refresh without platinum explicitly clears the platinum value.
    async def fake_without_platinum(_settings):
        return {
            "gold24k_per_gram": Decimal("10000"),
            "gold22k_per_gram": Decimal("9160"),
            "gold18k_per_gram": Decimal("7500"),
            "silver999_per_gram": Decimal("999"),
        }

    await metal_rates_service.refresh_metal_rates(
        session, Settings(_env_file=None), fetcher=fake_without_platinum
    )
    latest = await session.scalar(
        select(MetalRate).order_by(MetalRate.id.desc()).limit(1)
    )
    assert latest is not None and latest.platinum999_per_gram is None
    cleared = await session.get(Asset, platinum.id)
    assert cleared is not None
    assert cleared.current_value_paise == 0
    assert cleared.valuation_on is None
