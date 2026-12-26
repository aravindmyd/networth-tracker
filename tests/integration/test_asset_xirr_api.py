"""Asset list XIRR and high-level asset category API checks."""

from __future__ import annotations

from datetime import date, timedelta

PASSWORD = "WealthLedger#2026"


async def register(client, email="xirr@example.com"):
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Our household",
            "name": "Aravindh",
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


async def test_asset_xirr_and_fd_rd_categories(client):
    await register(client)
    headers = csrf(client)

    async def create(payload):
        response = await client.post("/api/v1/assets", json=payload, headers=headers)
        assert response.status_code == 200, response.text
        return response.json()

    flat = await create(
        {
            "category": "real_estate",
            "name": "Flat",
            "invested_paise": 50_000_000,
            "current_value_paise": 100_000_000,
            "acquired_on": "2020-01-01",
            "valuation_on": "2025-01-01",
        }
    )
    await create(
        {
            "category": "stocks",
            "name": "Index stocks",
            "invested_paise": 10_000_000,
            "current_value_paise": 12_000_000,
            "acquired_on": "2024-01-01",
        }
    )
    fd = await create(
        {
            "category": "fd",
            "name": "Bank FD",
            "invested_paise": 5_000_000,
            "current_value_paise": 5_500_000,
        }
    )
    rd = await create(
        {
            "category": "rd",
            "name": "Post office RD",
            "invested_paise": 2_000_000,
            "current_value_paise": 2_200_000,
            "acquired_on": "2025-01-01",
        }
    )
    assert fd["category"] == "fd"
    assert rd["category"] == "rd"

    rows = {row["name"]: row for row in (await client.get("/api/v1/assets")).json()}
    # Doubling in five years is about 14.9% annualised.
    assert rows["Flat"]["xirr_pct"] == "14.9%"
    assert rows["Index stocks"]["xirr_pct"] is not None
    assert rows["Bank FD"]["xirr_pct"] is None  # no purchase date
    assert rows["Post office RD"]["xirr_pct"] is not None

    detail = (await client.get(f"/api/v1/assets/{flat['id']}")).json()
    assert detail["xirr_pct"] == "14.9%"

    networth = (await client.get("/api/v1/networth")).json()
    assert networth["portfolio_xirr_pct"] is not None
    assert networth["asset_count"] == 4
    assert networth["xirr_asset_count"] == 3  # Bank FD has no purchase date


async def test_short_history_hides_one_day_xirr_but_feeds_portfolio(client):
    await register(client, email="short@example.com")
    headers = csrf(client)
    yesterday = (date.today() - timedelta(days=1)).isoformat()

    async def create(payload):
        response = await client.post("/api/v1/assets", json=payload, headers=headers)
        assert response.status_code == 200, response.text
        return response.json()

    await create(
        {
            "category": "nps",
            "name": "NPS corpus",
            "invested_paise": 100_000_000,
            "current_value_paise": 120_000_000,
            "acquired_on": yesterday,
        }
    )
    await create(
        {
            "category": "real_estate",
            "name": "Home",
            "invested_paise": 50_000_000,
            "current_value_paise": 80_000_000,
            "acquired_on": (date.today() - timedelta(days=1825)).isoformat(),
        }
    )
    await create(
        {
            "category": "gold",
            "name": "Gold coins",
            "invested_paise": 10_000_000,
            "current_value_paise": 15_000_000,
            "acquired_on": (date.today() - timedelta(days=1095)).isoformat(),
            "valuation_on": date.today().isoformat(),
        }
    )

    rows = {row["name"]: row for row in (await client.get("/api/v1/assets")).json()}
    # One day of growth must not be annualised into an absurd XIRR.
    assert rows["NPS corpus"]["xirr_pct"] is None
    assert rows["Home"]["xirr_pct"] is not None
    assert rows["Gold coins"]["xirr_pct"] is not None

    networth = (await client.get("/api/v1/networth")).json()
    assert networth["portfolio_xirr_pct"] is not None
    assert networth["asset_count"] == 3
    assert networth["xirr_asset_count"] == 3


async def test_real_estate_xirr_with_legacy_valuation_date_equal_to_acquired(client):
    await register(client, email="realestate@example.com")
    headers = csrf(client)
    acquired = date.today() - timedelta(days=1825)
    created = await client.post(
        "/api/v1/assets",
        json={
            "category": "real_estate",
            "name": "Legacy flat",
            "invested_paise": 50_000_000,
            "current_value_paise": 90_000_000,
            "acquired_on": acquired.isoformat(),
            # Old records often have valuation_on equal to acquired_on (former default).
            "valuation_on": acquired.isoformat(),
        },
        headers=headers,
    )
    assert created.status_code == 200, created.text

    rows = {row["name"]: row for row in (await client.get("/api/v1/assets")).json()}
    assert rows["Legacy flat"]["xirr_pct"] is not None
    detail = (await client.get(f"/api/v1/assets/{created.json()['id']}")).json()
    assert detail["xirr_pct"] == rows["Legacy flat"]["xirr_pct"]
