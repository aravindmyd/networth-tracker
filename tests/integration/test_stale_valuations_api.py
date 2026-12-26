"""Stale asset-valuation API, staleness refresh and scheduler summary tests."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from wealthtracker.api.routes import core as core_routes
from wealthtracker.auth.passwords import hash_password
from wealthtracker.domain.dates import business_today
from wealthtracker.models import Asset, Household, MetalRate, User
from wealthtracker.services import assets as assets_service
from wealthtracker.services import investments as investments_service

PASSWORD = "WealthLedger#2026"


async def register(client, email="stale@example.com", name="Aravindh"):
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Our household",
            "name": name,
            "email": email,
            "password": PASSWORD,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def csrf(client) -> dict[str, str]:
    token = client.cookies.get("wt_csrf")
    assert token
    return {"X-CSRF-Token": token}


async def create_asset(client, headers, **payload):
    response = await client.post("/api/v1/assets", json=payload, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def raw_asset(
    household_id: int,
    name: str,
    valuation_on,
    *,
    status: str = "active",
    category: str = "other",
) -> Asset:
    return Asset(
        household_id=household_id,
        category=category,
        name=name,
        owner_allocations={},
        invested_paise=100_000,
        current_value_paise=100_000,
        valuation_on=valuation_on,
        status=status,
        details={},
    )


async def test_stale_valuation_metadata_boundaries_and_exclusions(client, session):
    registered = await register(client)
    household_id = registered["user"]["household_id"]
    headers = csrf(client)
    today = business_today()
    old = today - timedelta(days=100)

    fresh = await create_asset(
        client,
        headers,
        category="other",
        name="Fresh asset",
        invested_paise=100_000,
        current_value_paise=100_000,
        valuation_on=today.isoformat(),
    )
    exact = await create_asset(
        client,
        headers,
        category="other",
        name="Exact threshold",
        invested_paise=100_000,
        current_value_paise=100_000,
        valuation_on=(today - timedelta(days=45)).isoformat(),
    )
    stale = await create_asset(
        client,
        headers,
        category="real_estate",
        name="Stale flat",
        invested_paise=100_000,
        current_value_paise=150_000,
        valuation_on=(today - timedelta(days=46)).isoformat(),
        owner_allocations={"Aravindh": 100},
    )
    archived = await create_asset(
        client,
        headers,
        category="other",
        name="Archived old",
        invested_paise=100_000,
        current_value_paise=100_000,
        valuation_on=old.isoformat(),
    )
    archived_response = await client.patch(
        f"/api/v1/assets/{archived['id']}",
        json={"status": "archived"},
        headers=headers,
    )
    assert archived_response.status_code == 200, archived_response.text
    assert archived_response.json()["valuation_stale"] is False
    assert archived_response.json()["valuation_age_days"] == 100

    sold = await create_asset(
        client,
        headers,
        category="other",
        name="Sold old",
        invested_paise=100_000,
        current_value_paise=100_000,
        valuation_on=old.isoformat(),
    )
    disposed = await client.post(
        f"/api/v1/assets/{sold['id']}/disposals",
        json={"proceeds_paise": 120_000},
        headers=headers,
    )
    assert disposed.status_code == 200, disposed.text

    investment = await create_asset(
        client,
        headers,
        category="nps",
        name="Old NPS value update",
        acquired_on=old.isoformat(),
        invested_paise=1_000_000,
        current_value_paise=1_200_000,
    )
    investment_detail = (await client.get(f"/api/v1/assets/{investment['id']}")).json()
    assert investment_detail["valuation_on"] == old.isoformat()
    assert investment_detail["valuation_age_days"] == 100
    assert investment_detail["valuation_stale"] is True
    updated_investment = await client.post(
        f"/api/v1/assets/{investment['id']}/investment-transactions",
        json={
            "kind": "value_update",
            "amount_paise": 1_300_000,
            "on": today.isoformat(),
            "note": "Fresh statement value",
        },
        headers=headers,
    )
    assert updated_investment.status_code == 200, updated_investment.text
    investment_detail = (await client.get(f"/api/v1/assets/{investment['id']}")).json()
    assert investment_detail["valuation_age_days"] == 0
    assert investment_detail["valuation_stale"] is False

    business = await create_asset(
        client,
        headers,
        category="business",
        name="Old business",
        invested_paise=100_000,
    )
    # Even if a legacy/imported row carries an old valuation_on, business stays excluded.
    business_row = await session.get(Asset, business["id"])
    assert business_row is not None
    business_row.valuation_on = old
    await session.commit()

    session.add(raw_asset(household_id, "Missing date", None))
    await session.commit()

    all_assets = (await client.get("/api/v1/assets", params={"status": "all"})).json()
    by_name = {row["name"]: row for row in all_assets}
    assert by_name["Fresh asset"]["valuation_age_days"] == 0
    assert by_name["Fresh asset"]["valuation_stale"] is False
    assert by_name["Exact threshold"]["valuation_age_days"] == 45
    assert by_name["Exact threshold"]["valuation_stale"] is False
    assert by_name["Stale flat"]["valuation_age_days"] == 46
    assert by_name["Stale flat"]["valuation_stale"] is True
    assert by_name["Missing date"]["valuation_age_days"] is None
    assert by_name["Missing date"]["valuation_stale"] is False
    assert by_name["Old business"]["valuation_age_days"] is None
    assert by_name["Old business"]["valuation_stale"] is False
    assert by_name["Archived old"]["valuation_age_days"] == 100
    assert by_name["Archived old"]["valuation_stale"] is False
    assert by_name["Sold old"]["valuation_stale"] is False
    assert by_name["Old NPS value update"]["valuation_age_days"] == 0
    assert by_name["Old NPS value update"]["valuation_stale"] is False

    # Existing fields remain and both new fields appear on detail responses.
    detail = (await client.get(f"/api/v1/assets/{stale['id']}")).json()
    assert detail["id"] == stale["id"]
    assert detail["current_value_paise"] == 150_000
    assert detail["valuation_on"] == (today - timedelta(days=46)).isoformat()
    assert detail["valuation_age_days"] == 46
    assert detail["valuation_stale"] is True
    assert "xirr_pct" in detail

    # Owner-filtered list path also carries computed stale metadata.
    owner_rows = (
        await client.get("/api/v1/assets", params={"owner": "Aravindh"})
    ).json()
    owner_stale = next(row for row in owner_rows if row["name"] == "Stale flat")
    assert owner_stale["current_value_paise"] == 150_000
    assert owner_stale["valuation_age_days"] == 46
    assert owner_stale["valuation_stale"] is True

    view_response = await client.post(
        "/api/v1/views",
        json={"name": "Owner only", "members": ["Aravindh"]},
        headers=headers,
    )
    assert view_response.status_code == 200, view_response.text
    view_rows = (
        await client.get(
            "/api/v1/assets", params={"view_id": view_response.json()["id"]}
        )
    ).json()
    view_stale = next(row for row in view_rows if row["name"] == "Stale flat")
    assert view_stale["valuation_age_days"] == 46
    assert view_stale["valuation_stale"] is True

    # Fresh list/detail for inactive views stays consistent.
    archived_rows = (
        await client.get("/api/v1/assets", params={"status": "archived"})
    ).json()
    assert archived_rows[0]["valuation_stale"] is False
    sold_rows = (await client.get("/api/v1/assets", params={"status": "sold"})).json()
    assert sold_rows[0]["valuation_stale"] is False
    assert fresh["valuation_stale"] is False
    assert exact["valuation_stale"] is False


async def test_recording_valuation_and_editing_current_value_refresh_staleness(client):
    await register(client)
    headers = csrf(client)
    today = business_today()
    old = today - timedelta(days=100)

    manual = await create_asset(
        client,
        headers,
        category="real_estate",
        name="Old flat",
        invested_paise=1_000_000,
        current_value_paise=1_200_000,
        valuation_on=old.isoformat(),
    )
    detail = (await client.get(f"/api/v1/assets/{manual['id']}")).json()
    assert detail["valuation_stale"] is True
    assert detail["valuation_age_days"] == 100

    valued = await client.post(
        f"/api/v1/assets/{manual['id']}/valuations",
        json={"value_paise": 1_300_000, "note": "Fresh valuation"},
        headers=headers,
    )
    assert valued.status_code == 200, valued.text
    detail = (await client.get(f"/api/v1/assets/{manual['id']}")).json()
    assert detail["valuation_on"] == today.isoformat()
    assert detail["valuation_age_days"] == 0
    assert detail["valuation_stale"] is False
    assert detail["current_value_paise"] == 1_300_000

    stale_edit = await create_asset(
        client,
        headers,
        category="other",
        name="Edit me",
        invested_paise=100_000,
        current_value_paise=100_000,
        valuation_on=old.isoformat(),
    )
    renamed = await client.patch(
        f"/api/v1/assets/{stale_edit['id']}",
        json={"name": "Renamed only", "notes": "metadata edit"},
        headers=headers,
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["valuation_on"] == old.isoformat()
    assert renamed.json()["valuation_stale"] is True

    unchanged_value = await client.patch(
        f"/api/v1/assets/{stale_edit['id']}",
        json={"current_value_paise": 100_000},
        headers=headers,
    )
    assert unchanged_value.status_code == 200, unchanged_value.text
    assert unchanged_value.json()["valuation_stale"] is True

    revalued = await client.patch(
        f"/api/v1/assets/{stale_edit['id']}",
        json={"current_value_paise": 125_000},
        headers=headers,
    )
    assert revalued.status_code == 200, revalued.text
    assert revalued.json()["valuation_on"] == today.isoformat()
    assert revalued.json()["valuation_age_days"] == 0
    assert revalued.json()["valuation_stale"] is False


async def test_stale_threshold_setting_is_used_by_api(client, monkeypatch):
    await register(client)
    headers = csrf(client)
    today = business_today()
    asset = await create_asset(
        client,
        headers,
        category="other",
        name="Ten days old",
        invested_paise=100_000,
        current_value_paise=100_000,
        valuation_on=(today - timedelta(days=10)).isoformat(),
    )

    detail = (await client.get(f"/api/v1/assets/{asset['id']}")).json()
    assert detail["valuation_age_days"] == 10
    assert detail["valuation_stale"] is False

    monkeypatch.setattr(core_routes.settings, "stale_valuation_days", 10)
    detail = (await client.get(f"/api/v1/assets/{asset['id']}")).json()
    assert detail["valuation_stale"] is False

    monkeypatch.setattr(core_routes.settings, "stale_valuation_days", 9)
    detail = (await client.get(f"/api/v1/assets/{asset['id']}")).json()
    assert detail["valuation_stale"] is True
    rows = (await client.get("/api/v1/assets")).json()
    assert rows[0]["valuation_stale"] is True


async def test_stale_metadata_tenant_isolation(client, session):
    await register(client, email="first@example.com")
    headers = csrf(client)
    old = (business_today() - timedelta(days=100)).isoformat()
    created = await create_asset(
        client,
        headers,
        category="other",
        name="Private stale asset",
        invested_paise=100_000,
        current_value_paise=100_000,
        valuation_on=old,
    )
    assert created["valuation_stale"] is True

    other_household = Household(name="Other household")
    session.add(other_household)
    await session.flush()
    session.add(
        User(
            household_id=other_household.id,
            email="second@example.com",
            name="Jothika",
            password_hash=hash_password(PASSWORD),
            role="owner",
        )
    )
    await session.commit()

    logout = await client.post("/api/v1/auth/logout", headers=headers)
    assert logout.status_code == 200
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": "second@example.com", "password": PASSWORD},
    )
    assert login.status_code == 200, login.text

    assert (await client.get("/api/v1/assets", params={"status": "all"})).json() == []
    missing = await client.get(f"/api/v1/assets/{created['id']}")
    assert missing.status_code == 404



async def test_future_dated_valuation_on_clamps_age_to_zero(client):
    await register(client)
    headers = csrf(client)
    today = business_today()
    future = today + timedelta(days=5)
    asset = await create_asset(
        client,
        headers,
        category="other",
        name="Future valued",
        invested_paise=100_000,
        current_value_paise=100_000,
        valuation_on=future.isoformat(),
    )
    assert asset["valuation_on"] == future.isoformat()
    assert asset["valuation_age_days"] == 0
    assert asset["valuation_stale"] is False
    detail = (await client.get(f"/api/v1/assets/{asset['id']}")).json()
    assert detail["valuation_age_days"] == 0
    assert detail["valuation_stale"] is False


async def test_metal_metadata_patch_preserves_staleness_and_value_edit_uses_rate_date(
    client, session
):
    await register(client)
    headers = csrf(client)
    today = business_today()
    rate_day = today - timedelta(days=100)
    # 18:30 UTC is 00:00 IST the next day: valuation_on must use the IST date.
    old_rate = MetalRate(
        fetched_at=datetime.combine(rate_day, time(18, 30), tzinfo=UTC),
        gold24k_per_gram=Decimal("6000"),
        gold22k_per_gram=Decimal("5500"),
        gold18k_per_gram=Decimal("4500"),
        silver999_per_gram=Decimal("80"),
        source="test old",
    )
    session.add(old_rate)
    await session.commit()
    old_effective = rate_day + timedelta(days=1)
    acquired = today - timedelta(days=200)

    created = await create_asset(
        client,
        headers,
        category="gold",
        name="Old gold",
        invested_paise=5_000_000,
        acquired_on=acquired.isoformat(),
        details={"grams": 10, "purity": "999"},
    )
    assert created["valuation_on"] == old_effective.isoformat()
    assert created["valuation_age_days"] == 99
    assert created["valuation_stale"] is True
    assert created["current_value_paise"] == 6_000_000

    metadata_only = await client.patch(
        f"/api/v1/assets/{created['id']}",
        json={"name": "Renamed gold", "notes": "Metadata only"},
        headers=headers,
    )
    assert metadata_only.status_code == 200, metadata_only.text
    body = metadata_only.json()
    assert body["name"] == "Renamed gold"
    assert body["valuation_on"] == old_effective.isoformat()
    assert body["valuation_age_days"] == 99
    assert body["valuation_stale"] is True
    assert body["current_value_paise"] == 6_000_000

    # The Edit asset form repeats unchanged value fields; they must not refresh staleness.
    repeated = await client.patch(
        f"/api/v1/assets/{created['id']}",
        json={
            "name": "Renamed again",
            "details": {"grams": 10, "purity": "999"},
            "invested_paise": 5_000_000,
            "acquired_on": acquired.isoformat(),
        },
        headers=headers,
    )
    assert repeated.status_code == 200, repeated.text
    assert repeated.json()["valuation_on"] == old_effective.isoformat()
    assert repeated.json()["valuation_stale"] is True

    new_rate_day = today - timedelta(days=2)
    new_rate = MetalRate(
        fetched_at=datetime.combine(new_rate_day, time(18, 30), tzinfo=UTC),
        gold24k_per_gram=Decimal("7000"),
        gold22k_per_gram=Decimal("6400"),
        gold18k_per_gram=Decimal("5250"),
        silver999_per_gram=Decimal("85"),
        source="test new",
    )
    session.add(new_rate)
    await session.commit()
    new_effective = new_rate_day + timedelta(days=1)

    revalued = await client.patch(
        f"/api/v1/assets/{created['id']}",
        json={"details": {"grams": 20, "purity": "999"}},
        headers=headers,
    )
    assert revalued.status_code == 200, revalued.text
    body = revalued.json()
    assert body["current_value_paise"] == 14_000_000
    assert body["valuation_on"] == new_effective.isoformat()
    assert body["valuation_age_days"] == 1
    assert body["valuation_stale"] is False


async def test_ist_business_date_drives_investment_and_metal_dates(client, monkeypatch):
    # Simulate a server clock at 2026-12-26 18:30 UTC = 2026-12-27 00:00 IST.
    frozen_day = business_today(datetime(2026, 12, 26, 18, 30, tzinfo=UTC))
    assert frozen_day == date(2026, 12, 27)
    monkeypatch.setattr(assets_service, "business_today", lambda: frozen_day)
    monkeypatch.setattr(investments_service, "business_today", lambda: frozen_day)
    await register(client)
    headers = csrf(client)

    nps = await create_asset(
        client,
        headers,
        category="nps",
        name="Boundary NPS",
        invested_paise=1_000_000,
        current_value_paise=1_200_000,
        acquired_on=frozen_day.isoformat(),
    )
    assert nps["valuation_on"] == frozen_day.isoformat()
    assert nps["valuation_age_days"] == 0
    assert nps["valuation_stale"] is False

    future_investment = await client.post(
        f"/api/v1/assets/{nps['id']}/investment-transactions",
        json={
            "kind": "investment",
            "amount_paise": 100_000,
            "on": (frozen_day + timedelta(days=1)).isoformat(),
        },
        headers=headers,
    )
    assert future_investment.status_code == 400
    default_investment = await client.post(
        f"/api/v1/assets/{nps['id']}/investment-transactions",
        json={"kind": "investment", "amount_paise": 100_000},
        headers=headers,
    )
    assert default_investment.status_code == 200, default_investment.text
    assert default_investment.json()["on"] == frozen_day.isoformat()

    future_opening = await client.post(
        "/api/v1/assets",
        json={
            "category": "nps",
            "name": "Future NPS",
            "invested_paise": 1_000_000,
            "acquired_on": (frozen_day + timedelta(days=1)).isoformat(),
        },
        headers=headers,
    )
    assert future_opening.status_code == 400

    manual = await create_asset(
        client,
        headers,
        category="other",
        name="Boundary manual",
        invested_paise=100_000,
        current_value_paise=100_000,
        valuation_on=(frozen_day - timedelta(days=100)).isoformat(),
    )
    valued = await client.post(
        f"/api/v1/assets/{manual['id']}/valuations",
        json={"value_paise": 120_000},
        headers=headers,
    )
    assert valued.status_code == 200, valued.text
    detail = (await client.get(f"/api/v1/assets/{manual['id']}")).json()
    assert detail["valuation_on"] == frozen_day.isoformat()
    assert detail["valuation_age_days"] == 0
    assert detail["valuation_stale"] is False

    gold = await create_asset(
        client,
        headers,
        category="gold",
        name="Boundary gold",
        invested_paise=5_000_000,
        acquired_on=(frozen_day - timedelta(days=100)).isoformat(),
        details={"grams": 10, "purity": "999"},
    )
    future_purchase = await client.post(
        f"/api/v1/assets/{gold['id']}/metal-purchases",
        json={
            "grams": "1",
            "amount_paise": 100_000,
            "on": (frozen_day + timedelta(days=1)).isoformat(),
        },
        headers=headers,
    )
    assert future_purchase.status_code == 400
    default_purchase = await client.post(
        f"/api/v1/assets/{gold['id']}/metal-purchases",
        json={"grams": "1", "amount_paise": 100_000},
        headers=headers,
    )
    assert default_purchase.status_code == 200, default_purchase.text
    lots = default_purchase.json()["details"]["metal_purchases"]
    assert lots[-1]["on"] == frozen_day.isoformat()
