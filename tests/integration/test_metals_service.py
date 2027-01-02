import os
from decimal import Decimal

import pytest
from pydantic import ValidationError

from wealthtracker.config import Settings
from wealthtracker.domain.metals import metal_value_paise, rate_for_purity
from wealthtracker.jobs.scheduler import create_scheduler
from wealthtracker.models import Asset, Household
from wealthtracker.schemas import AssetCreate, MetalRateOverride
from wealthtracker.services import assets as assets_service
from wealthtracker.services import metal_rates as metal_rates_service


@pytest.fixture(autouse=True)
def _isolate_metal_settings(monkeypatch):
    for key in list(os.environ):
        if key.startswith("WT_METAL_"):
            monkeypatch.delenv(key, raising=False)

GOLD_INTRO_HTML = """
<html><body>
<section id="gr_top_intro_content">
  <div><div class="gr-intro-content"><p>Today's gold price in Chennai stands at
  <strong>&#x20b9;12,726</strong> per gram for 24 karat gold (99.9&percnt; purity),
  <strong>&#x20b9;11,665</strong> per gram for 22 karat gold (91.6&percnt; purity), and
  <strong>&#x20b9;9,545</strong> per gram for 18 karat gold (75&percnt; purity).</p></div></div>
</section>
</body></html>
"""

GOLD_TABLE_HTML = """
<html><body>
<h2>Today Gold Price Per Gram in Chennai (INR)</h2>
<table class="gr-table"><tbody>
  <tr><td>1</td><td>₹12,726 (+28)</td><td>₹11,665 (+25)</td><td>₹9,545 (+20)</td></tr>
  <tr><td>10</td><td>₹1,27,260</td><td>₹1,16,650</td><td>₹95,450</td></tr>
</tbody></table>
</body></html>
"""

SILVER_INTRO_HTML = """
<html><body>
<section id="gr_top_intro_content">
  <p>The price of silver in Chennai today is <strong>&#x20b9;165</strong> per gram and
  <strong>&#x20b9;1,65,000</strong> per kilogram.</p>
</section>
</body></html>
"""

SILVER_TABLE_HTML = """
<html><body>
<h2>Today Silver Price Per Gram/Kg in Chennai (INR)</h2>
<table class="gr-table"><tbody>
  <tr><td>1</td><td>₹165</td><td>₹160</td><td>+ ₹5</td></tr>
  <tr><td>1000</td><td>₹1,65,000</td><td>₹1,60,000</td><td>+ ₹5,000</td></tr>
</tbody></table>
</body></html>
"""


async def test_parse_spot_payloads():
    rates = metal_rates_service.parse_spot_payloads(
        {"price": 3100.0}, {"price": 31.0}, {"rates": {"INR": 100.0}}
    )
    assert Decimal("9960") < rates["gold24k_per_gram"] < Decimal("9975")
    assert Decimal("99") < rates["silver999_per_gram"] < Decimal("100")
    assert rates["gold22k_per_gram"] < rates["gold24k_per_gram"]
    assert rates["gold18k_per_gram"] < rates["gold22k_per_gram"]


def test_parse_goodreturns_pages_from_intro():
    gold = metal_rates_service.parse_goodreturns_gold_html(GOLD_INTRO_HTML)
    assert gold == {
        "gold24k_per_gram": Decimal("12726.00"),
        "gold22k_per_gram": Decimal("11665.00"),
        "gold18k_per_gram": Decimal("9545.00"),
    }
    assert metal_rates_service.parse_goodreturns_silver_html(SILVER_INTRO_HTML) == Decimal("165.00")


def test_parse_goodreturns_pages_from_table_and_kg_fallback():
    gold = metal_rates_service.parse_goodreturns_gold_html(GOLD_TABLE_HTML)
    assert gold["gold24k_per_gram"] == Decimal("12726.00")
    assert gold["gold22k_per_gram"] == Decimal("11665.00")
    assert gold["gold18k_per_gram"] == Decimal("9545.00")
    assert metal_rates_service.parse_goodreturns_silver_html(SILVER_TABLE_HTML) == Decimal("165.00")

    # Silver intro with only the per-kilogram price converts to per-gram.
    kg_only = (
        '<section id="gr_top_intro_content"><p>Silver today is '
        "<strong>₹1,65,000</strong> per kilogram.</p></section>"
    )
    assert metal_rates_service.parse_goodreturns_silver_html(kg_only) == Decimal("165.00")

    # If 22K/18K are absent from the page they are derived from 24K.
    only_24k = (
        '<section id="gr_top_intro_content"><p>Today gold stands at '
        "<strong>₹12,726</strong> per gram for 24 karat gold.</p></section>"
    )
    derived = metal_rates_service.parse_goodreturns_gold_html(only_24k)
    assert derived["gold24k_per_gram"] == Decimal("12726.00")
    assert derived["gold22k_per_gram"] == Decimal("11668.68")  # 12726 × 916 ÷ 999
    assert derived["gold18k_per_gram"] == Decimal("9554.05")  # 12726 × 750 ÷ 999

    with pytest.raises(ValueError, match="could not parse 24K gold rate"):
        metal_rates_service.parse_goodreturns_gold_html("<html><body>blocked</body></html>")
    with pytest.raises(ValueError, match="could not parse silver rate"):
        metal_rates_service.parse_goodreturns_silver_html("<html><body>blocked</body></html>")


def test_rate_source_labels():
    assert metal_rates_service.rate_source(Settings(_env_file=None)) == "goodreturns.in Chennai"
    assert metal_rates_service.rate_source(Settings(_env_file=None, metal_provider="spot")) == (
        "gold-api.com spot × USD/INR"
    )
    custom = Settings(
        _env_file=None,
        metal_goodreturns_gold_url="https://www.goodreturns.in/gold-rates/mumbai.html",
    )
    assert metal_rates_service.rate_source(custom) == "goodreturns.in Mumbai"
    configured_city = Settings(_env_file=None, metal_goodreturns_city="New Delhi")
    assert metal_rates_service.rate_source(configured_city) == "goodreturns.in New Delhi"
    custom_host = Settings(
        _env_file=None,
        metal_goodreturns_city="mumbai",
        metal_goodreturns_gold_url="https://rates.example.test/custom.html",
    )
    assert metal_rates_service.rate_source(custom_host) == "rates.example.test"
    silver_only = Settings(
        _env_file=None,
        metal_goodreturns_city="pune",
        metal_goodreturns_silver_url="https://www.goodreturns.in/silver-rates/mumbai.html",
    )
    assert metal_rates_service.rate_source(silver_only) == "goodreturns.in Pune"


def test_goodreturns_city_defaults_and_url_derivation():
    default = Settings(_env_file=None)
    assert default.metal_goodreturns_city == "chennai"
    assert default.metal_goodreturns_gold_url == (
        "https://www.goodreturns.in/gold-rates/chennai.html"
    )
    assert default.metal_goodreturns_silver_url == (
        "https://www.goodreturns.in/silver-rates/chennai.html"
    )

    mumbai = Settings(_env_file=None, metal_goodreturns_city="  Navi__Mumbai ")
    assert mumbai.metal_goodreturns_city == "navi-mumbai"
    assert mumbai.metal_goodreturns_gold_url == (
        "https://www.goodreturns.in/gold-rates/navi-mumbai.html"
    )
    assert mumbai.metal_goodreturns_silver_url == (
        "https://www.goodreturns.in/silver-rates/navi-mumbai.html"
    )
    assert metal_rates_service.rate_source(mumbai) == "goodreturns.in Navi Mumbai"

    hyphens = Settings(_env_file=None, metal_goodreturns_city="--New--Delhi--")
    assert hyphens.metal_goodreturns_city == "new-delhi"
    assert hyphens.metal_goodreturns_gold_url == (
        "https://www.goodreturns.in/gold-rates/new-delhi.html"
    )

    blank = Settings(_env_file=None, metal_goodreturns_city="   ")
    assert blank.metal_goodreturns_city == "chennai"
    assert blank.metal_goodreturns_gold_url == (
        "https://www.goodreturns.in/gold-rates/chennai.html"
    )
    assert blank.metal_goodreturns_silver_url == (
        "https://www.goodreturns.in/silver-rates/chennai.html"
    )


@pytest.mark.parametrize(
    "bad_city",
    [
        "../chennai",
        "chennai/other",
        "chennai.html",
        "chennai?x=1",
        "chennai@evil",
        "a/b",
        "---",
        "a" * 65,
    ],
)
def test_goodreturns_city_rejects_unsafe_slugs(bad_city):
    with pytest.raises(ValidationError, match="WT_METAL_GOODRETURNS_CITY"):
        Settings(_env_file=None, metal_goodreturns_city=bad_city)


def test_goodreturns_city_from_env_and_override_precedence(monkeypatch):
    monkeypatch.setenv("WT_METAL_PROVIDER", "goodreturns")
    monkeypatch.setenv("WT_METAL_GOODRETURNS_CITY", "New Delhi")

    settings = Settings(_env_file=None)
    assert settings.metal_goodreturns_city == "new-delhi"
    assert settings.metal_goodreturns_gold_url == (
        "https://www.goodreturns.in/gold-rates/new-delhi.html"
    )
    assert settings.metal_goodreturns_silver_url == (
        "https://www.goodreturns.in/silver-rates/new-delhi.html"
    )
    assert metal_rates_service.rate_source(settings) == "goodreturns.in New Delhi"

    monkeypatch.setenv(
        "WT_METAL_GOODRETURNS_GOLD_URL",
        "https://www.goodreturns.in/gold-rates/kolkata.html",
    )
    gold_override = Settings(_env_file=None)
    assert gold_override.metal_goodreturns_gold_url == (
        "https://www.goodreturns.in/gold-rates/kolkata.html"
    )
    assert gold_override.metal_goodreturns_silver_url == (
        "https://www.goodreturns.in/silver-rates/new-delhi.html"
    )
    assert metal_rates_service.rate_source(gold_override) == "goodreturns.in Kolkata"

    monkeypatch.setenv(
        "WT_METAL_GOODRETURNS_SILVER_URL",
        "https://www.goodreturns.in/silver-rates/mumbai.html",
    )
    both_overrides = Settings(_env_file=None)
    assert both_overrides.metal_goodreturns_gold_url == (
        "https://www.goodreturns.in/gold-rates/kolkata.html"
    )
    assert both_overrides.metal_goodreturns_silver_url == (
        "https://www.goodreturns.in/silver-rates/mumbai.html"
    )


def test_goodreturns_blank_env_urls_fall_back_to_city(monkeypatch):
    monkeypatch.setenv("WT_METAL_GOODRETURNS_CITY", "mumbai")
    monkeypatch.setenv("WT_METAL_GOODRETURNS_GOLD_URL", "")
    monkeypatch.setenv("WT_METAL_GOODRETURNS_SILVER_URL", "  ")

    settings = Settings(_env_file=None)
    assert settings.metal_goodreturns_gold_url == (
        "https://www.goodreturns.in/gold-rates/mumbai.html"
    )
    assert settings.metal_goodreturns_silver_url == (
        "https://www.goodreturns.in/silver-rates/mumbai.html"
    )


def test_goodreturns_override_url_is_trimmed(monkeypatch):
    monkeypatch.setenv("WT_METAL_GOODRETURNS_CITY", "pune")
    monkeypatch.setenv(
        "WT_METAL_GOODRETURNS_GOLD_URL",
        "  https://www.goodreturns.in/gold-rates/kolkata.html  ",
    )

    settings = Settings(_env_file=None)
    assert settings.metal_goodreturns_gold_url == (
        "https://www.goodreturns.in/gold-rates/kolkata.html"
    )


@pytest.mark.parametrize(
    "bad_city",
    ["../mumbai", "mumbai/other", "mumbai?x=1", "mumbai@evil"],
)
def test_goodreturns_city_from_env_rejects_unsafe_slugs(monkeypatch, bad_city):
    monkeypatch.setenv("WT_METAL_GOODRETURNS_CITY", bad_city)
    with pytest.raises(ValidationError, match="WT_METAL_GOODRETURNS_CITY"):
        Settings(_env_file=None)


def test_goodreturns_legacy_chennai_urls_override_configured_city(monkeypatch):
    monkeypatch.setenv("WT_METAL_GOODRETURNS_CITY", "mumbai")
    monkeypatch.setenv(
        "WT_METAL_GOODRETURNS_GOLD_URL",
        "https://www.goodreturns.in/gold-rates/chennai.html",
    )
    monkeypatch.setenv(
        "WT_METAL_GOODRETURNS_SILVER_URL",
        "https://www.goodreturns.in/silver-rates/chennai.html",
    )

    settings = Settings(_env_file=None)
    assert settings.metal_goodreturns_city == "mumbai"
    assert settings.metal_goodreturns_gold_url == (
        "https://www.goodreturns.in/gold-rates/chennai.html"
    )
    assert settings.metal_goodreturns_silver_url == (
        "https://www.goodreturns.in/silver-rates/chennai.html"
    )
    assert metal_rates_service.rate_source(settings) == "goodreturns.in Chennai"


def test_goodreturns_blank_url_override_falls_back_to_city():
    settings = Settings(
        _env_file=None,
        metal_goodreturns_city="pune",
        metal_goodreturns_gold_url="   ",
        metal_goodreturns_silver_url="https://www.goodreturns.in/silver-rates/mumbai.html",
    )
    assert settings.metal_goodreturns_gold_url == (
        "https://www.goodreturns.in/gold-rates/pune.html"
    )
    assert settings.metal_goodreturns_silver_url == (
        "https://www.goodreturns.in/silver-rates/mumbai.html"
    )


async def test_unknown_metal_provider_is_rejected():
    with pytest.raises(RuntimeError, match="unknown metal rate provider"):
        await metal_rates_service.fetch_live_rates(Settings(_env_file=None, metal_provider="bogus"))


def test_metal_value_helpers():
    assert metal_value_paise(Decimal("10"), Decimal("9160")) == 9_160_000
    derived_22k = rate_for_purity(
        "gold", "916", gold24k=Decimal("10000"), gold22k=None, gold18k=None, silver999=None
    )
    assert derived_22k == Decimal("10000") * Decimal("916") / Decimal("999")
    sterling = rate_for_purity(
        "silver", "925", gold24k=None, gold22k=None, gold18k=None, silver999=Decimal("120")
    )
    assert sterling == Decimal("120") * Decimal("925") / Decimal("999")
    assert (
        rate_for_purity(
            "gold", "999", gold24k=None, gold22k=None, gold18k=None, silver999=None
        )
        is None
    )


async def test_refresh_metal_rates_stores_rate_and_revalues(session):
    session.add(Household(id=1, name="Test household"))
    await session.flush()

    override = await metal_rates_service.set_override(
        session,
        MetalRateOverride(
            gold24k_per_gram="10000.00",
            gold22k_per_gram="9160.00",
            gold18k_per_gram="7500.00",
            silver999_per_gram="120.00",
        ),
    )
    assert override.override is True

    gold = await assets_service.create_asset(
        session,
        AssetCreate(
            household_id=1,
            category="gold",
            name="Gold 22K",
            invested_paise=5_000_000,
            details={"grams": 10, "purity": "916"},
        ),
    )
    assert gold.current_value_paise == 9_160_000

    async def fake_fetcher(_settings):
        return {
            "gold24k_per_gram": Decimal("10000.00"),
            "gold22k_per_gram": Decimal("9500.00"),
            "gold18k_per_gram": Decimal("7800.00"),
            "silver999_per_gram": Decimal("130.00"),
        }

    rate = await metal_rates_service.refresh_metal_rates(
        session, Settings(_env_file=None), fetcher=fake_fetcher
    )
    assert rate.override is False
    assert rate.gold22k_per_gram == Decimal("9500.00")
    assert rate.source == "goodreturns.in Chennai"

    refreshed_asset = await session.get(Asset, gold.id)
    assert refreshed_asset.current_value_paise == 9_500_000
    assert refreshed_asset.valuation_on is not None

    latest = await metal_rates_service.latest_rate(session)
    assert latest is not None
    assert latest.id == rate.id


async def test_refresh_metal_rates_source_reflects_configured_city(session):
    session.add(Household(id=1, name="Test household"))
    await session.flush()

    async def fake_fetcher(_settings):
        return {
            "gold24k_per_gram": Decimal("10000.00"),
            "gold22k_per_gram": Decimal("9160.00"),
            "gold18k_per_gram": Decimal("7500.00"),
            "silver999_per_gram": Decimal("120.00"),
        }

    rate = await metal_rates_service.refresh_metal_rates(
        session, Settings(_env_file=None, metal_goodreturns_city="mumbai"), fetcher=fake_fetcher
    )
    assert rate.override is False
    assert rate.source == "goodreturns.in Mumbai"


def test_background_jobs_are_scheduled_in_kolkata_time():
    scheduler = create_scheduler(Settings(_env_file=None, metal_rate_refresh_hour=10))
    jobs = {job.id: job for job in scheduler.get_jobs()}
    assert set(jobs) == {
        "daily_metal_rate_refresh",
        "month_end_snapshot",
        "send_reminders",
        "monthly_investments",
        "daily_remote_backup",
        "imap_ingest_poll",
    }

    metal_trigger = str(jobs["daily_metal_rate_refresh"].trigger)
    assert "hour='10'" in metal_trigger
    assert "minute='0'" in metal_trigger

    snapshot_trigger = str(jobs["month_end_snapshot"].trigger)
    assert "day='last'" in snapshot_trigger
    assert "hour='23'" in snapshot_trigger
    assert "minute='55'" in snapshot_trigger

    reminder_trigger = str(jobs["send_reminders"].trigger)
    assert "hour='8'" in reminder_trigger
    assert "minute='0'" in reminder_trigger
    assert str(jobs["send_reminders"].trigger.timezone) == "Asia/Kolkata"

    monthly_trigger = str(jobs["monthly_investments"].trigger)
    assert "hour='9'" in monthly_trigger
    assert "minute='0'" in monthly_trigger
    assert str(jobs["monthly_investments"].trigger.timezone) == "Asia/Kolkata"
