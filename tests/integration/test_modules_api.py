"""API tests for insurance, income, history/activity and metal rates."""

from __future__ import annotations

PASSWORD = "password123"


async def register(client):
    response = await client.post(
        "/api/v1/auth/register",
        json={"household_name": "Our household", "name": "Aravindh", "email": "a@example.com", "password": PASSWORD},
    )
    assert response.status_code == 200, response.text
    return response.json()


def csrf(client) -> dict[str, str]:
    token = client.cookies.get("wt_csrf")
    assert token
    return {"X-CSRF-Token": token}


async def test_insurance_policy_and_premium(client):
    await register(client)
    headers = csrf(client)

    policy = await client.post(
        "/api/v1/insurance-policies",
        json={
            "name": "Tata AIA Life",
            "category": "life",
            "insurer": "Tata AIA",
            "policy_no": "C198819378",
            "covered": "AV",
            "premium_paise": 5_261_200,
            "frequency": "annual",
            "next_due_on": "2027-01-10",
        },
        headers=headers,
    )
    assert policy.status_code == 200, policy.text
    policy_id = policy.json()["id"]
    assert policy.json()["next_due_on"] == "2027-01-10"

    premium = await client.post(
        f"/api/v1/insurance-policies/{policy_id}/premiums",
        json={"amount_paise": 5_261_200, "on": "2027-01-10", "period_covered": "2027"},
        headers=headers,
    )
    assert premium.status_code == 200, premium.text

    refreshed = await client.get(f"/api/v1/insurance-policies/{policy_id}")
    assert refreshed.status_code == 200
    assert refreshed.json()["next_due_on"] == "2028-01-10"

    policies = await client.get("/api/v1/insurance-policies")
    assert policies.status_code == 200
    assert len(policies.json()) == 1


async def test_insurance_endpoints_require_auth(client):
    assert (await client.get("/api/v1/insurance-policies")).status_code == 401


async def test_income_upsert_and_emi_ratio(client):
    await register(client)
    headers = csrf(client)

    loan = await client.post(
        "/api/v1/loans",
        json={"name": "Loan", "principal_paise": 12_000_000, "annual_rate_pct": "0", "tenure_months": 12},
        headers=headers,
    )
    assert loan.status_code == 200, loan.text

    missing = await client.get("/api/v1/income/latest")
    assert missing.status_code == 404

    income = await client.put(
        "/api/v1/income/2026-12", json={"take_home_paise": 4_000_000}, headers=headers
    )
    assert income.status_code == 200, income.text
    assert income.json() == {"month": "2026-12", "take_home_paise": 4_000_000}

    # Upsert replaces the value for the same month
    income2 = await client.put(
        "/api/v1/income/2026-12", json={"take_home_paise": 5_000_000}, headers=headers
    )
    assert income2.status_code == 200
    latest = await client.get("/api/v1/income/latest")
    assert latest.json()["take_home_paise"] == 5_000_000

    networth = await client.get("/api/v1/networth")
    assert networth.status_code == 200
    data = networth.json()
    assert data["monthly_emi_paise"] == 1_000_000
    assert data["monthly_income_paise"] == 5_000_000
    assert data["emi_ratio_pct"] == "20.0%"

    bad_month = await client.put(
        "/api/v1/income/2026-13", json={"take_home_paise": 1}, headers=headers
    )
    assert bad_month.status_code == 400


async def test_history_snapshot_and_activity(client):
    await register(client)
    headers = csrf(client)

    await client.post(
        "/api/v1/assets",
        json={"category": "gold", "name": "Gold 22K", "current_value_paise": 35_952_000},
        headers=headers,
    )
    snapshot = await client.post(
        "/api/v1/history/snapshots", json={"month": "2026-12", "note": "first month"}, headers=headers
    )
    assert snapshot.status_code == 200, snapshot.text
    body = snapshot.json()
    assert body["month"] == "2026-12"
    assert body["assets_paise"] == 35_952_000
    assert body["net_worth_paise"] == 35_952_000
    assert body["source"] == "manual"

    history = await client.get("/api/v1/history")
    assert history.status_code == 200
    assert [row["month"] for row in history.json()] == ["2026-12"]

    activity = await client.get("/api/v1/activity")
    assert activity.status_code == 200
    actions = [row["action"] for row in activity.json()]
    assert "asset.created" in actions
    assert "snapshot.generated" in actions

    filtered = await client.get("/api/v1/activity", params={"entity_type": "asset"})
    assert filtered.status_code == 200
    assert all(row["entity_type"] == "asset" for row in filtered.json())


async def test_metal_rate_override(client):
    await register(client)
    headers = csrf(client)

    missing = await client.get("/api/v1/metal-rates/latest")
    assert missing.status_code == 404

    override = await client.put(
        "/api/v1/metal-rates/override",
        json={
            "gold24k_per_gram": "13750.00",
            "gold22k_per_gram": "12604.17",
            "gold18k_per_gram": "10312.50",
            "silver999_per_gram": "170.00",
        },
        headers=headers,
    )
    assert override.status_code == 200, override.text
    assert override.json()["override"] is True

    latest = await client.get("/api/v1/metal-rates/latest")
    assert latest.status_code == 200
    assert latest.json()["gold24k_per_gram"] == 13750.0
    assert latest.json()["silver999_per_gram"] == 170.0


async def test_business_investments_profits_and_return(client):
    await register(client)
    headers = csrf(client)

    created = await client.post(
        "/api/v1/assets",
        json={
            "category": "business",
            "name": "OTK Shop",
            "invested_paise": 100_000_000,
            "current_value_paise": 100_000_000,
            "acquired_on": "2026-01-10",
        },
        headers=headers,
    )
    assert created.status_code == 200, created.text
    business_id = created.json()["id"]

    summary = (await client.get(f"/api/v1/assets/{business_id}/business")).json()
    assert len(summary["transactions"]) == 1
    assert summary["transactions"][0]["kind"] == "investment"
    assert summary["transactions"][0]["amount_paise"] == 100_000_000
    assert summary["total_invested_paise"] == 100_000_000
    assert summary["total_profit_paise"] == 0
    assert summary["return_pct"] == "0.0%"

    invest = await client.post(
        f"/api/v1/assets/{business_id}/business-transactions",
        json={"kind": "investment", "amount_paise": 250_000_000, "on": "2026-06-15", "note": "Second capital"},
        headers=headers,
    )
    assert invest.status_code == 200, invest.text

    profit = await client.post(
        f"/api/v1/assets/{business_id}/business-transactions",
        json={"kind": "profit", "amount_paise": 35_000_000, "on": "2026-09-30", "note": "Quarterly profit"},
        headers=headers,
    )
    assert profit.status_code == 200, profit.text

    asset = (await client.get(f"/api/v1/assets/{business_id}")).json()
    assert asset["invested_paise"] == 350_000_000
    assert asset["current_value_paise"] == 350_000_000

    summary = (await client.get(f"/api/v1/assets/{business_id}/business")).json()
    assert [item["kind"] for item in summary["transactions"]] == ["investment", "investment", "profit"]
    assert summary["total_invested_paise"] == 350_000_000
    assert summary["total_profit_paise"] == 35_000_000
    assert summary["return_pct"] == "10.0%"

    networth = (await client.get("/api/v1/networth")).json()
    assert networth["assets_paise"] == 350_000_000


async def test_business_transactions_are_only_for_business_assets(client):
    await register(client)
    headers = csrf(client)

    gold = await client.post(
        "/api/v1/assets",
        json={"category": "gold", "name": "Gold", "current_value_paise": 1_000_000},
        headers=headers,
    )
    gold_id = gold.json()["id"]
    bad = await client.post(
        f"/api/v1/assets/{gold_id}/business-transactions",
        json={"kind": "investment", "amount_paise": 1_000_000},
        headers=headers,
    )
    assert bad.status_code == 400
    bad_summary = await client.get(f"/api/v1/assets/{gold_id}/business")
    assert bad_summary.status_code == 400

    business = await client.post(
        "/api/v1/assets",
        json={
            "category": "business",
            "name": "Shop",
            "invested_paise": 100_000_000,
            "current_value_paise": 100_000_000,
        },
        headers=headers,
    )
    business_id = business.json()["id"]
    zero = await client.post(
        f"/api/v1/assets/{business_id}/business-transactions",
        json={"kind": "profit", "amount_paise": 0},
        headers=headers,
    )
    assert zero.status_code == 400
    negative = await client.post(
        f"/api/v1/assets/{business_id}/business-transactions",
        json={"kind": "investment", "amount_paise": -500},
        headers=headers,
    )
    assert negative.status_code == 400


async def test_real_estate_details_roundtrip(client):
    await register(client)
    headers = csrf(client)

    details = {
        "area_sqft": 3017,
        "base_price_paise": 450_000_000,
        "registration_paise": 15_000_000,
        "brokerage_paise": 5_000_000,
    }
    created = await client.post(
        "/api/v1/assets",
        json={
            "category": "real_estate",
            "name": "OTK Ram Nagar",
            "invested_paise": 470_000_000,
            "current_value_paise": 603_400_000,
            "details": details,
        },
        headers=headers,
    )
    assert created.status_code == 200, created.text
    assert created.json()["invested_paise"] == 470_000_000
    assert created.json()["details"] == details

    fetched = await client.get(f"/api/v1/assets/{created.json()['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["details"] == details
    assert fetched.json()["current_value_paise"] == 603_400_000


async def test_update_and_remove_business_transactions(client):
    await register(client)
    headers = csrf(client)
    created = await client.post(
        "/api/v1/assets",
        json={
            "category": "business",
            "name": "OTK Shop",
            "invested_paise": 100_000_000,
            "current_value_paise": 100_000_000,
            "acquired_on": "2026-01-10",
        },
        headers=headers,
    )
    business_id = created.json()["id"]
    summary = (await client.get(f"/api/v1/assets/{business_id}/business")).json()
    opening_id = summary["transactions"][0]["id"]

    invest = (
        await client.post(
            f"/api/v1/assets/{business_id}/business-transactions",
            json={"kind": "investment", "amount_paise": 250_000_000, "on": "2026-06-15"},
            headers=headers,
        )
    ).json()
    profit = (
        await client.post(
            f"/api/v1/assets/{business_id}/business-transactions",
            json={"kind": "profit", "amount_paise": 35_000_000, "on": "2026-09-30", "note": "Q3"},
            headers=headers,
        )
    ).json()

    # Edit the profit amount: capital unchanged, return rises to 20%.
    edited = await client.patch(
        f"/api/v1/assets/{business_id}/business-transactions/{profit['id']}",
        json={"kind": "profit", "amount_paise": 70_000_000, "on": "2026-09-30", "note": "Q3 restated"},
        headers=headers,
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["amount_paise"] == 70_000_000
    assert edited.json()["note"] == "Q3 restated"
    summary = (await client.get(f"/api/v1/assets/{business_id}/business")).json()
    assert summary["total_invested_paise"] == 350_000_000
    assert summary["total_profit_paise"] == 70_000_000
    assert summary["return_pct"] == "20.0%"

    # Reclassify the 250M investment as profit: asset returns to the 100M opening capital.
    converted = await client.patch(
        f"/api/v1/assets/{business_id}/business-transactions/{invest['id']}",
        json={"kind": "profit", "amount_paise": 250_000_000, "on": "2026-06-15", "note": "Reclassified"},
        headers=headers,
    )
    assert converted.status_code == 200, converted.text
    asset = (await client.get(f"/api/v1/assets/{business_id}")).json()
    assert asset["invested_paise"] == 100_000_000
    assert asset["current_value_paise"] == 100_000_000
    summary = (await client.get(f"/api/v1/assets/{business_id}/business")).json()
    assert summary["total_profit_paise"] == 320_000_000

    # Delete the 70M profit.
    removed = await client.delete(
        f"/api/v1/assets/{business_id}/business-transactions/{profit['id']}", headers=headers
    )
    assert removed.status_code == 200
    summary = (await client.get(f"/api/v1/assets/{business_id}/business")).json()
    assert [item["id"] for item in summary["transactions"]] == [opening_id, invest["id"]]
    assert summary["total_profit_paise"] == 250_000_000

    # Deleting the reclassified (now profit) entry does not change asset capital.
    await client.delete(
        f"/api/v1/assets/{business_id}/business-transactions/{invest['id']}", headers=headers
    )
    asset = (await client.get(f"/api/v1/assets/{business_id}")).json()
    assert asset["invested_paise"] == 100_000_000
    summary = (await client.get(f"/api/v1/assets/{business_id}/business")).json()
    assert summary["total_profit_paise"] == 0

    # Removing the only investment leaves zero capital and no return percentage.
    await client.delete(
        f"/api/v1/assets/{business_id}/business-transactions/{opening_id}", headers=headers
    )
    asset = (await client.get(f"/api/v1/assets/{business_id}")).json()
    assert asset["invested_paise"] == 0
    assert asset["current_value_paise"] == 0
    summary = (await client.get(f"/api/v1/assets/{business_id}/business")).json()
    assert summary["return_pct"] is None

    missing = await client.delete(
        f"/api/v1/assets/{business_id}/business-transactions/99999", headers=headers
    )
    assert missing.status_code == 404


async def test_remove_insurance_policy(client):
    await register(client)
    headers = csrf(client)
    policy = await client.post(
        "/api/v1/insurance-policies",
        json={
            "name": "LIC Health",
            "category": "health",
            "premium_paise": 2_800_000,
            "next_due_on": "2027-01-03",
        },
        headers=headers,
    )
    policy_id = policy.json()["id"]
    paid = await client.post(
        f"/api/v1/insurance-policies/{policy_id}/premiums",
        json={"amount_paise": 2_800_000, "on": "2027-01-03"},
        headers=headers,
    )
    assert paid.status_code == 200

    removed = await client.delete(f"/api/v1/insurance-policies/{policy_id}", headers=headers)
    assert removed.status_code == 200
    assert removed.json() == {"status": "removed"}
    assert (await client.get(f"/api/v1/insurance-policies/{policy_id}")).status_code == 404
    assert (await client.get(f"/api/v1/insurance-policies/{policy_id}/premiums")).status_code == 404
    assert (await client.get("/api/v1/insurance-policies", params={"status": "all"})).json() == []
    activity = (await client.get("/api/v1/activity")).json()
    assert any(event["action"] == "policy.removed" for event in activity)
