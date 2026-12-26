"""Asset list XIRR and high-level asset category API checks."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from wealthtracker.domain.dates import business_today
from wealthtracker.models import MetalRate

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
    yesterday = (business_today() - timedelta(days=1)).isoformat()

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
            "acquired_on": (business_today() - timedelta(days=1825)).isoformat(),
        }
    )
    await create(
        {
            "category": "gold",
            "name": "Gold coins",
            "invested_paise": 10_000_000,
            "current_value_paise": 15_000_000,
            "acquired_on": (business_today() - timedelta(days=1095)).isoformat(),
            "valuation_on": business_today().isoformat(),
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
    acquired = business_today() - timedelta(days=1825)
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


async def test_gold_purchase_lots_update_value_and_xirr(client, session):
    await register(client, email="gold@example.com")
    headers = csrf(client)
    session.add(
        MetalRate(
            gold24k_per_gram=Decimal("6545"),
            gold22k_per_gram=Decimal("6000"),
            gold18k_per_gram=Decimal("4910"),
            silver999_per_gram=Decimal("80"),
            source="test",
        )
    )
    await session.commit()

    acquired = business_today() - timedelta(days=365)
    created = await client.post(
        "/api/v1/assets",
        json={
            "category": "gold",
            "name": "Gold SIP",
            "invested_paise": 5_000_000,  # ₹50,000 for 10 g
            "acquired_on": acquired.isoformat(),
            "details": {"grams": 10, "purity": "916"},
        },
        headers=headers,
    )
    assert created.status_code == 200, created.text
    asset = created.json()
    assert asset["current_value_paise"] == 6_000_000  # 10 g × ₹6,000
    assert len(asset["details"]["metal_purchases"]) == 1

    added = await client.post(
        f"/api/v1/assets/{asset['id']}/metal-purchases",
        json={
            "grams": "5",
            "amount_paise": 2_750_000,  # ₹27,500 for 5 g
            "on": (business_today() - timedelta(days=180)).isoformat(),
            "note": "Monthly gold buy",
        },
        headers=headers,
    )
    assert added.status_code == 200, added.text
    body = added.json()
    assert body["invested_paise"] == 7_750_000
    assert body["current_value_paise"] == 9_000_000  # 15 g × ₹6,000
    assert body["details"]["grams"] == 15.0
    assert len(body["details"]["metal_purchases"]) == 2
    assert body["xirr_pct"] is not None

    rows = {row["name"]: row for row in (await client.get("/api/v1/assets")).json()}
    assert rows["Gold SIP"]["xirr_pct"] == body["xirr_pct"]

    networth = (await client.get("/api/v1/networth")).json()
    assert networth["portfolio_xirr_pct"] is not None
    assert networth["xirr_asset_count"] == 1

    purchase_id = next(
        p["id"] for p in body["details"]["metal_purchases"] if p["note"] == "Monthly gold buy"
    )
    removed = await client.delete(
        f"/api/v1/assets/{asset['id']}/metal-purchases/{purchase_id}", headers=headers
    )
    assert removed.status_code == 200, removed.text
    assert removed.json()["current_value_paise"] == 6_000_000
    assert len(removed.json()["details"]["metal_purchases"]) == 1

    last_id = removed.json()["details"]["metal_purchases"][0]["id"]
    cannot_remove_last = await client.delete(
        f"/api/v1/assets/{asset['id']}/metal-purchases/{last_id}", headers=headers
    )
    assert cannot_remove_last.status_code == 400
