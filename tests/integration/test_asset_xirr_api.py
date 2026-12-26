"""Asset list XIRR and high-level asset category API checks."""

from __future__ import annotations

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
