from decimal import Decimal

from wealthtracker.config import Settings
from wealthtracker.domain.metals import metal_value_paise, rate_for_purity
from wealthtracker.jobs.scheduler import create_scheduler
from wealthtracker.models import Asset, Household
from wealthtracker.schemas import AssetCreate, MetalRateOverride
from wealthtracker.services import assets as assets_service
from wealthtracker.services import metal_rates as metal_rates_service


async def test_parse_spot_payloads():
    rates = metal_rates_service.parse_spot_payloads(
        {"price": 3100.0}, {"price": 31.0}, {"rates": {"INR": 100.0}}
    )
    assert Decimal("9960") < rates["gold24k_per_gram"] < Decimal("9975")
    assert Decimal("99") < rates["silver999_per_gram"] < Decimal("100")
    assert rates["gold22k_per_gram"] < rates["gold24k_per_gram"]
    assert rates["gold18k_per_gram"] < rates["gold22k_per_gram"]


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
        session, Settings(), fetcher=fake_fetcher
    )
    assert rate.override is False
    assert rate.gold22k_per_gram == Decimal("9500.00")
    assert rate.source and "gold-api.com" in rate.source

    refreshed_asset = await session.get(Asset, gold.id)
    assert refreshed_asset.current_value_paise == 9_500_000
    assert refreshed_asset.valuation_on is not None

    latest = await metal_rates_service.latest_rate(session)
    assert latest is not None
    assert latest.id == rate.id


def test_daily_metal_rate_job_is_scheduled_for_10am_kolkata():
    scheduler = create_scheduler(Settings(metal_rate_refresh_hour=10))
    jobs = scheduler.get_jobs()
    assert len(jobs) == 1
    job = jobs[0]
    assert job.id == "daily_metal_rate_refresh"
    trigger_text = str(job.trigger)
    assert "hour='10'" in trigger_text
    assert "minute='0'" in trigger_text
