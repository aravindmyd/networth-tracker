"""API tests for custom views: saved member groups with combined net worth and filters."""

from __future__ import annotations

from datetime import date

from wealthtracker.domain.dates import business_today
from wealthtracker.domain.gold_loan import gold_interest_paise

PASSWORD = "WealthLedger#2026"


async def register(client, email="a@example.com"):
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


async def test_custom_views_crud_validation_and_combined_views(client):
    await register(client)
    headers = csrf(client)
    for name in ("Jothika", "Joint"):
        added = await client.post("/api/v1/owners", json={"name": name}, headers=headers)
        assert added.status_code == 200, added.text

    async def create_asset(payload):
        response = await client.post("/api/v1/assets", json=payload, headers=headers)
        assert response.status_code == 200, response.text
        return response.json()

    shared = await create_asset(
        {
            "category": "real_estate",
            "name": "Shared plot",
            "invested_paise": 900_000,
            "current_value_paise": 1_000_000,
            "owner_allocations": {"Aravindh": 30, "Jothika": 30, "Joint": 40},
        }
    )
    await create_asset(
        {
            "category": "stocks",
            "name": "A stocks",
            "invested_paise": 150_000,
            "current_value_paise": 200_000,
            "owner_allocations": {"Aravindh": 100},
        }
    )
    await create_asset(
        {
            "category": "mutual_funds",
            "name": "J MF",
            "invested_paise": 80_000,
            "current_value_paise": 100_000,
            "owner_allocations": {"Jothika": 100},
        }
    )
    await create_asset(
        {
            "category": "gold",
            "name": "Joint gold",
            "invested_paise": 50_000,
            "current_value_paise": 50_000,
            "owner_allocations": {"Joint": 100},
        }
    )
    await create_asset(
        {
            "category": "other",
            "name": "Household cash",
            "invested_paise": 10_000,
            "current_value_paise": 10_000,
        }
    )
    business = await create_asset(
        {
            "category": "business",
            "name": "OTK Shop",
            "invested_paise": 1_000_000,
            "acquired_on": "2026-01-10",
            "owner_allocations": {"Aravindh": 100},
        }
    )
    business_id = business["id"]
    for payload in (
        {"kind": "investment", "amount_paise": 500_000, "owner": "Jothika", "on": "2026-02-10"},
        {"kind": "investment", "amount_paise": 300_000, "owner": "Joint", "on": "2026-03-10"},
        {
            "kind": "profit",
            "amount_paise": 200_000,
            "reinvested_paise": 100_000,
            "owner": "Aravindh",
            "on": "2026-06-30",
        },
    ):
        response = await client.post(
            f"/api/v1/assets/{business_id}/business-transactions", json=payload, headers=headers
        )
        assert response.status_code == 200, response.text

    async def create_loan(payload):
        response = await client.post("/api/v1/loans", json=payload, headers=headers)
        assert response.status_code == 200, response.text
        return response.json()

    await create_loan(
        {
            "name": "A personal",
            "type": "personal",
            "owner": "Aravindh",
            "principal_paise": 100_000,
            "annual_rate_pct": "10",
            "tenure_months": 0,
        }
    )
    await create_loan(
        {
            "name": "J shop",
            "type": "shop",
            "owner": "Jothika",
            "principal_paise": 200_000,
            "annual_rate_pct": "12",
            "tenure_months": 0,
        }
    )
    await create_loan(
        {
            "name": "Joint gold loan",
            "type": "gold",
            "owner": "Joint",
            "principal_paise": 50_000,
            "annual_rate_pct": "11",
            "tenure_months": 0,
            "start_on": "2026-01-15",
        }
    )
    await create_loan(
        {
            "name": "Unassigned loan",
            "type": "personal",
            "principal_paise": 25_000,
            "annual_rate_pct": "9",
            "tenure_months": 0,
        }
    )

    for month, owner, amount in (
        ("2026-12", "Aravindh", 5_000_000),
        ("2026-12", "Jothika", 3_000_000),
        ("2026-12", "Joint", 2_000_000),
        ("2026-11", "Jothika", 1_000_000),
    ):
        response = await client.put(
            f"/api/v1/income/{month}",
            json={"take_home_paise": amount, "owner": owner},
            headers=headers,
        )
        assert response.status_code == 200, response.text

    policies = {}
    for name, owner in (
        ("A policy", "Aravindh"),
        ("J policy", "Jothika"),
        ("Joint policy", "Joint"),
        ("Household policy", None),
    ):
        payload = {
            "name": name,
            "category": "life",
            "premium_paise": 100_000,
            "frequency": "annual",
        }
        if owner is not None:
            payload["owner"] = owner
        response = await client.post("/api/v1/insurance-policies", json=payload, headers=headers)
        assert response.status_code == 200, response.text
        policies[name] = response.json()

    # --- Custom view CRUD + validation ---
    assert (await client.get("/api/v1/views")).json() == []
    created = await client.post(
        "/api/v1/views",
        json={"name": "  Me + Spouse  ", "members": ["aravindh", "Jothika", "Aravindh"]},
        headers=headers,
    )
    assert created.status_code == 200, created.text
    view = created.json()
    view_id = view["id"]
    assert view["name"] == "Me + Spouse"
    assert view["members"] == ["Aravindh", "Jothika"]
    assert [row["id"] for row in (await client.get("/api/v1/views")).json()] == [view_id]

    duplicate = await client.post(
        "/api/v1/views",
        json={"name": "me + spouse", "members": ["Aravindh"]},
        headers=headers,
    )
    assert duplicate.status_code == 400
    for bad_payload in (
        {"name": "   ", "members": ["Aravindh"]},
        {"name": "Empty", "members": []},
        {"name": "Unknown", "members": ["Nobody"]},
    ):
        response = await client.post("/api/v1/views", json=bad_payload, headers=headers)
        assert response.status_code == 400, (bad_payload, response.text)

    # Unknown view id and conflicting owner/view params.
    assert (await client.get("/api/v1/networth", params={"view_id": 99999})).status_code == 404
    for path in ("/api/v1/networth", "/api/v1/assets", "/api/v1/loans", "/api/v1/insurance-policies"):
        conflict = await client.get(path, params={"owner": "Aravindh", "view_id": view_id})
        assert conflict.status_code == 400, path

    # --- Combined net worth for Aravindh + Jothika ---
    nw = (await client.get("/api/v1/networth", params={"view_id": view_id})).json()
    assert nw["assets_paise"] == 2_500_000
    assert nw["liabilities_paise"] == 300_000
    assert nw["net_worth_paise"] == 2_200_000
    assert nw["invested_paise"] == 2_270_000
    assert nw["monthly_emi_paise"] == 0
    assert nw["monthly_income_paise"] == 8_000_000  # Aravindh 50k + Jothika 30k (latest each)
    assert nw["emi_ratio_pct"] == "0.0%"
    lines = {line["category"]: line for line in nw["asset_lines"]}
    assert set(lines) == {"business", "real_estate", "stocks", "mutual_funds"}
    assert lines["business"]["value_paise"] == 1_600_000
    assert lines["business"]["invested_paise"] == 1_500_000
    assert lines["business"]["share_pct"] == "64.0%"
    assert lines["real_estate"]["value_paise"] == 600_000
    assert lines["real_estate"]["invested_paise"] == 540_000
    assert lines["real_estate"]["share_pct"] == "24.0%"
    assert lines["stocks"]["value_paise"] == 200_000
    assert lines["mutual_funds"]["value_paise"] == 100_000

    # Household net worth still includes Joint and unassigned records. The Joint gold loan
    # includes simple interest accrued from its pledge date through today.
    joint_gold_total = 50_000 + gold_interest_paise(
        50_000, "11", max((business_today() - date(2026, 1, 15)).days, 0)
    )
    expected_liabilities = 375_000 - 50_000 + joint_gold_total
    household_nw = (await client.get("/api/v1/networth")).json()
    assert household_nw["assets_paise"] == 3_260_000
    assert household_nw["liabilities_paise"] == expected_liabilities
    assert household_nw["net_worth_paise"] == 3_260_000 - expected_liabilities
    assert household_nw["invested_paise"] == 2_990_000
    assert household_nw["monthly_income_paise"] == 10_000_000

    # --- Assets list for the view ---
    assets = (await client.get("/api/v1/assets", params={"view_id": view_id})).json()
    assert [
        (row["name"], row["current_value_paise"], row["invested_paise"]) for row in assets
    ] == [
        ("OTK Shop", 1_600_000, 1_500_000),
        ("Shared plot", 600_000, 540_000),
        ("A stocks", 200_000, 150_000),
        ("J MF", 100_000, 80_000),
    ]
    # Type filter combines with view; detail endpoint stays full/common.
    re_assets = (
        await client.get(
            "/api/v1/assets", params={"view_id": view_id, "category": "real_estate"}
        )
    ).json()
    assert [(row["name"], row["current_value_paise"]) for row in re_assets] == [
        ("Shared plot", 600_000)
    ]
    assert [row["name"] for row in (await client.get("/api/v1/assets")).json()] == [
        "OTK Shop",
        "Shared plot",
        "A stocks",
        "J MF",
        "Joint gold",
        "Household cash",
    ]
    shared_detail = (await client.get(f"/api/v1/assets/{shared['id']}")).json()
    assert shared_detail["current_value_paise"] == 1_000_000
    business_detail = (await client.get(f"/api/v1/assets/{business_id}")).json()
    assert business_detail["current_value_paise"] == 1_900_000

    # --- Loans for the view (combines with type filter) ---
    loans = (
        await client.get("/api/v1/loans", params={"status": "all", "view_id": view_id})
    ).json()
    assert sorted(row["name"] for row in loans) == ["A personal", "J shop"]
    view_personal = (
        await client.get(
            "/api/v1/loans",
            params={"status": "all", "view_id": view_id, "type": "personal"},
        )
    ).json()
    assert [row["name"] for row in view_personal] == ["A personal"]
    assert len((await client.get("/api/v1/loans", params={"status": "all"})).json()) == 4

    # --- Insurance policies for the view ---
    view_policies = (
        await client.get(
            "/api/v1/insurance-policies", params={"status": "all", "view_id": view_id}
        )
    ).json()
    assert sorted(row["name"] for row in view_policies) == ["A policy", "J policy"]
    assert len(
        (await client.get("/api/v1/insurance-policies", params={"status": "all"})).json()
    ) == 4

    # --- Update view members: Jothika only behaves like her owner view ---
    patched = await client.patch(
        f"/api/v1/views/{view_id}",
        json={"name": "Spouse", "members": ["Jothika"]},
        headers=headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["name"] == "Spouse"
    assert patched.json()["members"] == ["Jothika"]
    j_nw = (await client.get("/api/v1/networth", params={"view_id": view_id})).json()
    assert j_nw["assets_paise"] == 900_000  # 30% shared (300k) + J MF 100k + business 500k
    assert j_nw["liabilities_paise"] == 200_000
    assert j_nw["net_worth_paise"] == 700_000
    assert j_nw["monthly_income_paise"] == 3_000_000
    owner_nw = (await client.get("/api/v1/networth", params={"owner": "Jothika"})).json()
    assert j_nw == owner_nw

    bad_patch = await client.patch(
        f"/api/v1/views/{view_id}", json={"members": []}, headers=headers
    )
    assert bad_patch.status_code == 400
    duplicate_patch = await client.patch(
        f"/api/v1/views/{view_id}", json={"name": "spouse"}, headers=headers
    )
    assert duplicate_patch.status_code == 200  # unchanged casing of own name is allowed
    assert (await client.patch("/api/v1/views/99999", json={"name": "X"}, headers=headers)).status_code == 404

    removed = await client.delete(f"/api/v1/views/{view_id}", headers=headers)
    assert removed.status_code == 200, removed.text
    assert (await client.get("/api/v1/views")).json() == []
    assert (await client.get("/api/v1/networth", params={"view_id": view_id})).status_code == 404
    assert (await client.delete(f"/api/v1/views/{view_id}", headers=headers)).status_code == 404
