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
