"""API tests for investment ledger accounts, insurance owners and global owner filters."""

from __future__ import annotations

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


async def add_owner(client, headers, name="Jothika"):
    response = await client.post("/api/v1/owners", json={"name": name}, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def create_asset(client, headers, **payload):
    response = await client.post("/api/v1/assets", json=payload, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def add_investment_entry(client, headers, asset_id, **payload):
    return await client.post(
        f"/api/v1/assets/{asset_id}/investment-transactions", json=payload, headers=headers
    )


async def test_investment_ledger_nps_contributions_redemption_and_value_update(client):
    await register(client)
    headers = csrf(client)

    nps = await create_asset(
        client,
        headers,
        category="nps",
        name="NPS Tier 1",
        invested_paise=10_000_000,
        current_value_paise=10_000_000,
        acquired_on="2026-01-10",
        owner_allocations={"Aravindh": 100},
    )
    asset_id = nps["id"]
    assert nps["invested_paise"] == 10_000_000
    assert nps["current_value_paise"] == 10_000_000

    summary = (await client.get(f"/api/v1/assets/{asset_id}/investment")).json()
    assert [row["kind"] for row in summary["transactions"]] == ["investment"]
    assert summary["transactions"][0]["note"] == "Opening investment"
    assert summary["transactions"][0]["amount_delta_paise"] == 10_000_000
    assert summary["transactions"][0]["invested_after_paise"] == 10_000_000
    assert summary["transactions"][0]["value_after_paise"] == 10_000_000
    assert summary["total_contributions_paise"] == 10_000_000
    assert summary["invested_paise"] == 10_000_000
    assert summary["current_value_paise"] == 10_000_000
    assert summary["gain_paise"] == 0
    assert summary["simple_return_pct"] == "0.0%"
    assert summary["xirr_pct"] == "0.0%"

    second = await add_investment_entry(
        client,
        headers,
        asset_id,
        kind="investment",
        amount_paise=5_000_000,
        on="2026-02-10",
        note="Monthly contribution",
    )
    assert second.status_code == 200, second.text
    assert second.json()["kind"] == "investment"
    assert second.json()["amount_delta_paise"] == 5_000_000

    value_update = await add_investment_entry(
        client,
        headers,
        asset_id,
        kind="value_update",
        amount_paise=18_000_000,
        on="2026-06-30",
        note="Annual statement value",
    )
    assert value_update.status_code == 200, value_update.text
    assert value_update.json()["value_after_paise"] == 18_000_000
    assert value_update.json()["invested_after_paise"] == 15_000_000
    value_update_id = value_update.json()["id"]

    summary = (await client.get(f"/api/v1/assets/{asset_id}/investment")).json()
    assert summary["current_value_paise"] == 18_000_000
    assert summary["invested_paise"] == 15_000_000
    assert summary["gain_paise"] == 3_000_000
    assert summary["simple_return_pct"] == "20.0%"
    assert summary["xirr_pct"] is not None and summary["xirr_pct"].endswith("%")
    assert summary["transactions"][-1]["amount_delta_paise"] == 3_000_000  # 18M - 15M growth

    redemption = await add_investment_entry(
        client,
        headers,
        asset_id,
        kind="redemption",
        amount_paise=6_000_000,
        on="2026-10-15",
        note="Partial withdrawal",
    )
    assert redemption.status_code == 200, redemption.text
    assert redemption.json()["amount_delta_paise"] == -6_000_000
    assert redemption.json()["realised_gain_paise"] == 1_000_000
    redemption_id = redemption.json()["id"]

    summary = (await client.get(f"/api/v1/assets/{asset_id}/investment")).json()
    # cost removed = 15M * 6M / 18M = 5M; invested 10M; value 12M; realised gain 1M.
    assert summary["total_contributions_paise"] == 15_000_000
    assert summary["total_redemptions_paise"] == 6_000_000
    assert summary["total_realised_gain_paise"] == 1_000_000
    assert summary["invested_paise"] == 10_000_000
    assert summary["current_value_paise"] == 12_000_000
    assert summary["gain_paise"] == 3_000_000
    assert summary["simple_return_pct"] == "20.0%"

    asset = (await client.get(f"/api/v1/assets/{asset_id}")).json()
    assert asset["invested_paise"] == 10_000_000
    assert asset["current_value_paise"] == 12_000_000
    assert asset["valuation_on"] == "2026-06-30"

    networth = (await client.get("/api/v1/networth")).json()
    assert networth["assets_paise"] == 12_000_000
    assert networth["invested_paise"] == 10_000_000
    owner_nw = (await client.get("/api/v1/networth", params={"owner": "Aravindh"})).json()
    assert owner_nw["assets_paise"] == 12_000_000

    # Validation: over-redemption, future date, zero/negative amounts, wrong category.
    over = await add_investment_entry(
        client,
        headers,
        asset_id,
        kind="redemption",
        amount_paise=13_000_000,
        on="2026-11-01",
    )
    assert over.status_code == 400
    assert "exceeds the account value" in over.json()["detail"]
    future = await add_investment_entry(
        client,
        headers,
        asset_id,
        kind="investment",
        amount_paise=100,
        on="2099-01-01",
    )
    assert future.status_code == 400
    zero = await add_investment_entry(
        client, headers, asset_id, kind="investment", amount_paise=0, on="2026-11-01"
    )
    assert zero.status_code == 400
    negative = await add_investment_entry(
        client, headers, asset_id, kind="value_update", amount_paise=-1, on="2026-11-01"
    )
    assert negative.status_code == 400

    # Generic valuation, disposal, value PATCH and category change are blocked for the ledger.
    valuation = await client.post(
        f"/api/v1/assets/{asset_id}/valuations", json={"value_paise": 19_000_000}, headers=headers
    )
    assert valuation.status_code == 400
    disposal = await client.post(
        f"/api/v1/assets/{asset_id}/disposals",
        json={"proceeds_paise": 19_000_000},
        headers=headers,
    )
    assert disposal.status_code == 400
    patched_value = await client.patch(
        f"/api/v1/assets/{asset_id}", json={"current_value_paise": 19_000_000}, headers=headers
    )
    assert patched_value.status_code == 400
    patched_category = await client.patch(
        f"/api/v1/assets/{asset_id}", json={"category": "other"}, headers=headers
    )
    assert patched_category.status_code == 400

    # Edit value update: 18M -> 20M. Cost removed becomes 15M * 6M / 20M = 4.5M.
    edited = await client.patch(
        f"/api/v1/assets/{asset_id}/investment-transactions/{value_update_id}",
        json={
            "kind": "value_update",
            "amount_paise": 20_000_000,
            "on": "2026-06-30",
            "note": "Revised statement value",
        },
        headers=headers,
    )
    assert edited.status_code == 200, edited.text
    summary = (await client.get(f"/api/v1/assets/{asset_id}/investment")).json()
    assert summary["invested_paise"] == 10_500_000
    assert summary["current_value_paise"] == 14_000_000
    assert summary["total_realised_gain_paise"] == 1_500_000
    assert summary["gain_paise"] == 5_000_000
    assert summary["simple_return_pct"] == "33.3%"

    # An edit that invalidates the later redemption is rejected.
    bad_edit = await client.patch(
        f"/api/v1/assets/{asset_id}/investment-transactions/{value_update_id}",
        json={"kind": "value_update", "amount_paise": 5_000_000, "on": "2026-06-30"},
        headers=headers,
    )
    assert bad_edit.status_code == 400
    bad_redemption = await client.patch(
        f"/api/v1/assets/{asset_id}/investment-transactions/{redemption_id}",
        json={"kind": "redemption", "amount_paise": 20_000_001, "on": "2026-10-15"},
        headers=headers,
    )
    assert bad_redemption.status_code == 400

    # Removing the value update leaves 15M value; redeeming 6M removes 6M cost, leaving 9M/9M.
    removed = await client.delete(
        f"/api/v1/assets/{asset_id}/investment-transactions/{value_update_id}", headers=headers
    )
    assert removed.status_code == 200, removed.text
    summary = (await client.get(f"/api/v1/assets/{asset_id}/investment")).json()
    assert summary["invested_paise"] == 9_000_000
    assert summary["current_value_paise"] == 9_000_000
    assert summary["total_realised_gain_paise"] == 0

    # Removing the first 10M investment would make the later 6M redemption exceed available
    # value (only 5M contributed), so it is rejected.
    first_investment_id = summary["transactions"][0]["id"]
    blocked_remove = await client.delete(
        f"/api/v1/assets/{asset_id}/investment-transactions/{first_investment_id}", headers=headers
    )
    assert blocked_remove.status_code == 400
    assert "exceeds the account value" in blocked_remove.json()["detail"]

    # Non-ledger assets do not expose the investment ledger.
    other = await create_asset(
        client, headers, category="other", name="Jewellery", invested_paise=100, current_value_paise=100
    )
    other_summary = await client.get(f"/api/v1/assets/{other['id']}/investment")
    assert other_summary.status_code == 400


async def test_investment_ledger_categories_and_opening_behaviour(client):
    await register(client)
    headers = csrf(client)

    # EPF with no separate current value -> current = opening investment.
    epf = await create_asset(
        client,
        headers,
        category="epf",
        name="EPF",
        invested_paise=6_000_000,
        acquired_on="2026-01-05",
        owner_allocations={"Aravindh": 100},
    )
    assert epf["current_value_paise"] == 6_000_000
    epf_summary = (await client.get(f"/api/v1/assets/{epf['id']}/investment")).json()
    assert [row["kind"] for row in epf_summary["transactions"]] == ["investment"]
    response = await add_investment_entry(
        client, headers, epf["id"], kind="redemption", amount_paise=1_000_000, on="2026-03-01"
    )
    assert response.status_code == 200, response.text
    epf_summary = (await client.get(f"/api/v1/assets/{epf['id']}/investment")).json()
    assert epf_summary["invested_paise"] == 5_000_000
    assert epf_summary["current_value_paise"] == 5_000_000

    # Stocks/mutual funds: opening investment + opening value update when current differs.
    for category, name in (("stocks", "Index ETFs"), ("mutual_funds", "Equity SIP")):
        asset = await create_asset(
            client,
            headers,
            category=category,
            name=name,
            invested_paise=8_000_000,
            current_value_paise=10_000_000,
            acquired_on="2026-01-01",
        )
        assert asset["invested_paise"] == 8_000_000
        assert asset["current_value_paise"] == 10_000_000
        summary = (await client.get(f"/api/v1/assets/{asset['id']}/investment")).json()
        assert [row["kind"] for row in summary["transactions"]] == ["investment", "value_update"]
        assert summary["transactions"][1]["amount_delta_paise"] == 2_000_000
        assert summary["gain_paise"] == 2_000_000
        assert summary["simple_return_pct"] == "25.0%"

    # Value-update-only opening (gifted holding) works.
    gifted = await create_asset(
        client,
        headers,
        category="stocks",
        name="Gifted shares",
        invested_paise=0,
        current_value_paise=5_000_000,
        acquired_on="2026-01-01",
    )
    gifted_summary = (await client.get(f"/api/v1/assets/{gifted['id']}/investment")).json()
    assert [row["kind"] for row in gifted_summary["transactions"]] == ["value_update"]
    assert gifted_summary["current_value_paise"] == 5_000_000
    assert gifted_summary["simple_return_pct"] is None
    assert gifted_summary["xirr_pct"] is None

    # Retirement category is gone; future opening dates are rejected.
    retired = await client.post(
        "/api/v1/assets",
        json={"category": "retirement", "name": "Old retirement", "invested_paise": 100},
        headers=headers,
    )
    assert retired.status_code == 422
    future = await client.post(
        "/api/v1/assets",
        json={
            "category": "nps",
            "name": "Future NPS",
            "invested_paise": 100,
            "acquired_on": "2099-01-01",
        },
        headers=headers,
    )
    assert future.status_code == 400

    # Archived investment accounts do not accept ledger changes.
    archived = await client.patch(
        f"/api/v1/assets/{epf['id']}", json={"status": "archived"}, headers=headers
    )
    assert archived.status_code == 200
    blocked = await add_investment_entry(
        client, headers, epf["id"], kind="investment", amount_paise=100, on="2026-04-01"
    )
    assert blocked.status_code == 400


async def test_global_owner_filters_assets_loans_and_insurance(client):
    await register(client)
    headers = csrf(client)
    await add_owner(client, headers, "Jothika")

    shared = await create_asset(
        client,
        headers,
        category="other",
        name="Shared plot",
        invested_paise=10_000_000,
        current_value_paise=20_000_000,
        owner_allocations={"Aravindh": 60, "Jothika": 40},
    )
    aravindh_asset = await create_asset(
        client,
        headers,
        category="other",
        name="Aravindh bike",
        invested_paise=3_000_000,
        current_value_paise=3_000_000,
        owner_allocations={"Aravindh": 100},
    )
    jothika_asset = await create_asset(
        client,
        headers,
        category="other",
        name="Jothika gold",
        invested_paise=4_000_000,
        current_value_paise=4_000_000,
        owner_allocations={"Jothika": 100},
    )
    unassigned = await create_asset(
        client,
        headers,
        category="other",
        name="Household cash",
        invested_paise=5_000_000,
        current_value_paise=5_000_000,
    )
    business = await create_asset(
        client,
        headers,
        category="business",
        name="OTK Shop",
        invested_paise=10_000_000,
        acquired_on="2026-01-10",
        owner_allocations={"Aravindh": 100},
    )
    business_id = business["id"]
    # Jothika invests 5M; Aravindh earns 2M profit of which 1M is reinvested.
    assert (
        await client.post(
            f"/api/v1/assets/{business_id}/business-transactions",
            json={
                "kind": "investment",
                "amount_paise": 5_000_000,
                "owner": "Jothika",
                "on": "2026-02-10",
            },
            headers=headers,
        )
    ).status_code == 200
    assert (
        await client.post(
            f"/api/v1/assets/{business_id}/business-transactions",
            json={
                "kind": "profit",
                "amount_paise": 2_000_000,
                "reinvested_paise": 1_000_000,
                "owner": "Aravindh",
                "on": "2026-06-30",
            },
            headers=headers,
        )
    ).status_code == 200

    all_assets = (await client.get("/api/v1/assets")).json()
    assert len(all_assets) == 5
    by_name = {row["name"]: row for row in all_assets}
    assert by_name["Shared plot"]["current_value_paise"] == 20_000_000
    assert by_name["Shared plot"]["invested_paise"] == 10_000_000
    assert by_name["OTK Shop"]["current_value_paise"] == 16_000_000
    assert by_name["OTK Shop"]["invested_paise"] == 15_000_000

    aravindh_assets = (await client.get("/api/v1/assets", params={"owner": "Aravindh"})).json()
    # Aravindh: shared 60% = 12M (invested 6M); OTK capital 10M + 1M reinvested = 11M
    # (contributed 10M); bike 3M. Jothika-only and unassigned assets are excluded.
    assert [(row["name"], row["current_value_paise"], row["invested_paise"]) for row in aravindh_assets] == [
        ("Shared plot", 12_000_000, 6_000_000),
        ("OTK Shop", 11_000_000, 10_000_000),
        ("Aravindh bike", 3_000_000, 3_000_000),
    ]
    jothika_assets = (await client.get("/api/v1/assets", params={"owner": "jothika"})).json()
    assert [(row["name"], row["current_value_paise"], row["invested_paise"]) for row in jothika_assets] == [
        ("Shared plot", 8_000_000, 4_000_000),
        ("OTK Shop", 5_000_000, 5_000_000),
        ("Jothika gold", 4_000_000, 4_000_000),
    ]
    assert (await client.get("/api/v1/assets", params={"owner": "Nobody"})).json() == []

    # Detail endpoints stay full/common regardless of the list filter.
    detail = (await client.get(f"/api/v1/assets/{shared['id']}")).json()
    assert detail["current_value_paise"] == 20_000_000
    assert detail["invested_paise"] == 10_000_000
    business_detail = (await client.get(f"/api/v1/assets/{business_id}")).json()
    assert business_detail["current_value_paise"] == 16_000_000
    assert business_detail["invested_paise"] == 15_000_000
    business_summary = (await client.get(f"/api/v1/assets/{business_id}/business")).json()
    assert {row["owner"] for row in business_summary["transactions"]} == {"Aravindh", "Jothika"}

    # Loans filter by owner (case-insensitive).
    async def create_loan(name, owner=None):
        payload = {
            "name": name,
            "type": "personal",
            "principal_paise": 10_000_000,
            "annual_rate_pct": "10",
            "tenure_months": 12,
        }
        if owner:
            payload["owner"] = owner
        response = await client.post("/api/v1/loans", json=payload, headers=headers)
        assert response.status_code == 200, response.text
        return response.json()

    await create_loan("Aravindh car loan", "Aravindh")
    await create_loan("Jothika education loan", "Jothika")
    await create_loan("Unassigned loan")
    assert len((await client.get("/api/v1/loans", params={"status": "all"})).json()) == 3
    aravindh_loans = (
        await client.get("/api/v1/loans", params={"status": "all", "owner": "Aravindh"})
    ).json()
    assert [loan["name"] for loan in aravindh_loans] == ["Aravindh car loan"]
    jothika_loans = (
        await client.get("/api/v1/loans", params={"status": "all", "owner": "jothika"})
    ).json()
    assert [loan["name"] for loan in jothika_loans] == ["Jothika education loan"]
    assert (
        await client.get("/api/v1/loans", params={"status": "active", "owner": "Nobody"})
    ).json() == []

    # Insurance policies: owner validation, filtering, reassignment and clearing.
    async def create_policy(name, owner=None):
        payload = {
            "name": name,
            "category": "life",
            "premium_paise": 1_000_000,
            "frequency": "annual",
        }
        if owner is not None:
            payload["owner"] = owner
        return await client.post("/api/v1/insurance-policies", json=payload, headers=headers)

    p1 = await create_policy("Aravindh term", "Aravindh")
    p2 = await create_policy("Jothika health", "jothika")
    p3 = await create_policy("Household vehicle")
    assert p1.status_code == 200 and p1.json()["owner"] == "Aravindh"
    assert p2.status_code == 200 and p2.json()["owner"] == "Jothika"
    assert p3.status_code == 200 and p3.json()["owner"] is None
    bad_owner = await create_policy("Bad policy", "Nobody")
    assert bad_owner.status_code == 400
    p2_id = p2.json()["id"]

    assert len(
        (await client.get("/api/v1/insurance-policies", params={"status": "all"})).json()
    ) == 3
    aravindh_policies = (
        await client.get(
            "/api/v1/insurance-policies", params={"status": "all", "owner": "Aravindh"}
        )
    ).json()
    assert [policy["name"] for policy in aravindh_policies] == ["Aravindh term"]
    jothika_policies = (
        await client.get(
            "/api/v1/insurance-policies", params={"status": "all", "owner": "jothika"}
        )
    ).json()
    assert [policy["name"] for policy in jothika_policies] == ["Jothika health"]

    reassigned = await client.patch(
        f"/api/v1/insurance-policies/{p2_id}", json={"owner": "Aravindh"}, headers=headers
    )
    assert reassigned.status_code == 200, reassigned.text
    assert reassigned.json()["owner"] == "Aravindh"
    aravindh_policies = (
        await client.get(
            "/api/v1/insurance-policies", params={"status": "all", "owner": "Aravindh"}
        )
    ).json()
    assert sorted(policy["name"] for policy in aravindh_policies) == ["Aravindh term", "Jothika health"]

    cleared = await client.patch(
        f"/api/v1/insurance-policies/{p2_id}", json={"owner": None}, headers=headers
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["owner"] is None
    aravindh_policies = (
        await client.get(
            "/api/v1/insurance-policies", params={"status": "all", "owner": "Aravindh"}
        )
    ).json()
    assert [policy["name"] for policy in aravindh_policies] == ["Aravindh term"]
    bad_patch = await client.patch(
        f"/api/v1/insurance-policies/{p2_id}", json={"owner": "Nobody"}, headers=headers
    )
    assert bad_patch.status_code == 400

    # Keep these variables used for clarity of the fixture setup.
    assert {shared["id"], aravindh_asset["id"], jothika_asset["id"], unassigned["id"]}
