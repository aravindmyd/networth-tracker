"""API tests for insurance, income, history/activity and metal rates."""

from __future__ import annotations

from wealthtracker.domain.dates import add_months, business_today

PASSWORD = "WealthLedger#2026"


async def register(client):
    response = await client.post(
        "/api/v1/auth/register",
        json={"household_name": "Our household", "name": "Asha", "email": "a@example.com", "password": PASSWORD},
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
    today = business_today()
    due = today.isoformat()
    next_year = add_months(today, 12).isoformat()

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
            "next_due_on": due,
        },
        headers=headers,
    )
    assert policy.status_code == 200, policy.text
    policy_id = policy.json()["id"]
    assert policy.json()["next_due_on"] == due

    premium = await client.post(
        f"/api/v1/insurance-policies/{policy_id}/premiums",
        json={"amount_paise": 5_261_200, "on": due, "period_covered": next_year[:4]},
        headers=headers,
    )
    assert premium.status_code == 200, premium.text

    refreshed = await client.get(f"/api/v1/insurance-policies/{policy_id}")
    assert refreshed.status_code == 200
    assert refreshed.json()["next_due_on"] == next_year

    policies = await client.get("/api/v1/insurance-policies")
    assert policies.status_code == 200
    assert len(policies.json()) == 1


async def test_insurance_multiyear_premium_advances_schedule(client):
    await register(client)
    headers = csrf(client)
    today = business_today()
    due = today.isoformat()

    for frequency, months, amount in (("biennial", 24, 2_000_000), ("triennial", 36, 3_000_000)):
        policy = await client.post(
            "/api/v1/insurance-policies",
            json={
                "name": f"Multiyear {frequency}",
                "category": "health",
                "premium_paise": amount,
                "frequency": frequency,
                "next_due_on": due,
            },
            headers=headers,
        )
        assert policy.status_code == 200, policy.text
        policy_id = policy.json()["id"]
        assert policy.json()["frequency"] == frequency

        premium = await client.post(
            f"/api/v1/insurance-policies/{policy_id}/premiums",
            json={"amount_paise": amount, "on": due},
            headers=headers,
        )
        assert premium.status_code == 200, premium.text

        refreshed = await client.get(f"/api/v1/insurance-policies/{policy_id}")
        assert refreshed.status_code == 200
        assert refreshed.json()["next_due_on"] == add_months(today, months).isoformat()


async def test_insurance_endpoints_require_auth(client):
    assert (await client.get("/api/v1/insurance-policies")).status_code == 401


async def test_income_upsert_and_emi_ratio(client):
    await register(client)
    headers = csrf(client)

    priya = await client.post("/api/v1/owners", json={"name": "Priya"}, headers=headers)
    assert priya.status_code == 200

    loan = await client.post(
        "/api/v1/loans",
        json={
            "name": "Asha loan",
            "principal_paise": 12_000_000,
            "annual_rate_pct": "0",
            "tenure_months": 12,
            "owner": "Asha",
            "opening_paid_instalments": 0,
        },
        headers=headers,
    )
    assert loan.status_code == 200, loan.text

    empty_latest = await client.get("/api/v1/income/latest")
    assert empty_latest.status_code == 200
    assert empty_latest.json() == []

    asha = await client.put(
        "/api/v1/income/2026-12", json={"take_home_paise": 4_000_000, "owner": "Asha"}, headers=headers
    )
    assert asha.status_code == 200, asha.text
    assert asha.json() == {"month": "2026-12", "owner": "Asha", "take_home_paise": 4_000_000}

    priya_income = await client.put(
        "/api/v1/income/2026-12", json={"take_home_paise": 3_000_000, "owner": "Priya"}, headers=headers
    )
    assert priya_income.status_code == 200, priya_income.text

    # Upsert replaces only that member's value for the month.
    asha2 = await client.put(
        "/api/v1/income/2026-12", json={"take_home_paise": 5_000_000, "owner": "Asha"}, headers=headers
    )
    assert asha2.status_code == 200

    listed = (await client.get("/api/v1/income")).json()
    assert len(listed) == 2
    latest = {row["owner"]: row["take_home_paise"] for row in (await client.get("/api/v1/income/latest")).json()}
    assert latest == {"Asha": 5_000_000, "Priya": 3_000_000}

    household = (await client.get("/api/v1/networth")).json()
    assert household["monthly_emi_paise"] == 1_000_000
    assert household["monthly_income_paise"] == 8_000_000
    assert household["emi_ratio_pct"] == "12.5%"

    asha_view = (await client.get("/api/v1/networth", params={"owner": "Asha"})).json()
    assert asha_view["monthly_income_paise"] == 5_000_000
    assert asha_view["monthly_emi_paise"] == 1_000_000
    assert asha_view["emi_ratio_pct"] == "20.0%"

    priya_view = (await client.get("/api/v1/networth", params={"owner": "Priya"})).json()
    assert priya_view["monthly_income_paise"] == 3_000_000
    assert priya_view["monthly_emi_paise"] == 0

    bad_month = await client.put(
        "/api/v1/income/2026-13", json={"take_home_paise": 1, "owner": "Asha"}, headers=headers
    )
    assert bad_month.status_code == 400

    unknown_owner = await client.put(
        "/api/v1/income/2026-12", json={"take_home_paise": 1, "owner": "Nobody"}, headers=headers
    )
    assert unknown_owner.status_code == 400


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
            "name": "Demo Shop",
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
    assert summary["simple_return_pct"] == "0.0%"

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
    assert summary["simple_return_pct"] == "10.0%"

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
            "name": "Demo Shop",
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
    assert summary["simple_return_pct"] == "20.0%"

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
    assert summary["simple_return_pct"] is None

    missing = await client.delete(
        f"/api/v1/assets/{business_id}/business-transactions/99999", headers=headers
    )
    assert missing.status_code == 404


async def test_remove_insurance_policy(client):
    await register(client)
    headers = csrf(client)
    today = business_today().isoformat()
    policy = await client.post(
        "/api/v1/insurance-policies",
        json={
            "name": "LIC Health",
            "category": "health",
            "premium_paise": 2_800_000,
            "next_due_on": today,
        },
        headers=headers,
    )
    policy_id = policy.json()["id"]
    paid = await client.post(
        f"/api/v1/insurance-policies/{policy_id}/premiums",
        json={"amount_paise": 2_800_000, "on": today},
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


async def test_business_transactions_per_family_member(client):
    await register(client)
    headers = csrf(client)
    added = await client.post("/api/v1/owners", json={"name": "Priya"}, headers=headers)
    assert added.status_code == 200

    created = await client.post(
        "/api/v1/assets",
        json={
            "category": "business",
            "name": "Demo Shop",
            "invested_paise": 100_000_000,
            "current_value_paise": 100_000_000,
            "owner_allocations": {"Asha": 100},
        },
        headers=headers,
    )
    business_id = created.json()["id"]

    def owner_fields(summary_obj):
        return [
            {
                key: row[key]
                for key in (
                    "owner",
                    "invested_paise",
                    "profit_paise",
                    "reinvested_paise",
                    "profit_taken_paise",
                    "withdrawn_paise",
                    "capital_balance_paise",
                    "simple_return_pct",
                )
            }
            for row in summary_obj["by_owner"]
        ]

    summary = (await client.get(f"/api/v1/assets/{business_id}/business")).json()
    assert summary["transactions"][0]["owner"] == "Asha"
    assert owner_fields(summary) == [
        {
            "owner": "Asha",
            "invested_paise": 100_000_000,
            "profit_paise": 0,
            "reinvested_paise": 0,
            "profit_taken_paise": 0,
            "withdrawn_paise": 0,
            "capital_balance_paise": 100_000_000,
            "simple_return_pct": "0.0%",
        }
    ]

    async def add_txn(kind, amount, owner, on, note=None):
        payload = {"kind": kind, "amount_paise": amount, "owner": owner, "on": on}
        if note:
            payload["note"] = note
        response = await client.post(
            f"/api/v1/assets/{business_id}/business-transactions", json=payload, headers=headers
        )
        assert response.status_code == 200, response.text
        return response.json()

    await add_txn("investment", 100_000_000, "Priya", "2026-02-10", "Priya capital")
    await add_txn("investment", 50_000_000, "Asha", "2026-03-10", "Asha top-up")
    await add_txn("profit", 30_000_000, "Asha", "2026-09-30")
    priya_profit = await add_txn("profit", 20_000_000, "Priya", "2026-09-30")

    summary = (await client.get(f"/api/v1/assets/{business_id}/business")).json()
    assert summary["total_invested_paise"] == 250_000_000
    assert summary["total_profit_paise"] == 50_000_000
    assert summary["simple_return_pct"] == "20.0%"
    assert owner_fields(summary) == [
        {
            "owner": "Asha",
            "invested_paise": 150_000_000,
            "profit_paise": 30_000_000,
            "reinvested_paise": 0,
            "profit_taken_paise": 30_000_000,
            "withdrawn_paise": 0,
            "capital_balance_paise": 150_000_000,
            "simple_return_pct": "20.0%",
        },
        {
            "owner": "Priya",
            "invested_paise": 100_000_000,
            "profit_paise": 20_000_000,
            "reinvested_paise": 0,
            "profit_taken_paise": 20_000_000,
            "withdrawn_paise": 0,
            "capital_balance_paise": 100_000_000,
            "simple_return_pct": "20.0%",
        },
    ]

    # Reassign Priya's 20M profit to Asha.
    patched = await client.patch(
        f"/api/v1/assets/{business_id}/business-transactions/{priya_profit['id']}",
        json={
            "kind": "profit",
            "amount_paise": 20_000_000,
            "owner": "Asha",
            "on": "2026-09-30",
        },
        headers=headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["owner"] == "Asha"
    summary = (await client.get(f"/api/v1/assets/{business_id}/business")).json()
    assert owner_fields(summary) == [
        {
            "owner": "Asha",
            "invested_paise": 150_000_000,
            "profit_paise": 50_000_000,
            "reinvested_paise": 0,
            "profit_taken_paise": 50_000_000,
            "withdrawn_paise": 0,
            "capital_balance_paise": 150_000_000,
            "simple_return_pct": "33.3%",
        },
        {
            "owner": "Priya",
            "invested_paise": 100_000_000,
            "profit_paise": 0,
            "reinvested_paise": 0,
            "profit_taken_paise": 0,
            "withdrawn_paise": 0,
            "capital_balance_paise": 100_000_000,
            "simple_return_pct": "0.0%",
        },
    ]

    unknown = await client.post(
        f"/api/v1/assets/{business_id}/business-transactions",
        json={"kind": "investment", "amount_paise": 1_000_000, "owner": "Nobody"},
        headers=headers,
    )
    assert unknown.status_code == 400


async def test_metal_asset_auto_valuation_and_revalue_on_override(client):
    await register(client)
    headers = csrf(client)

    override = await client.put(
        "/api/v1/metal-rates/override",
        json={
            "gold24k_per_gram": "10000.00",
            "gold22k_per_gram": "9160.00",
            "gold18k_per_gram": "7500.00",
            "silver999_per_gram": "120.00",
        },
        headers=headers,
    )
    assert override.status_code == 200, override.text

    gold = await client.post(
        "/api/v1/assets",
        json={
            "category": "gold",
            "name": "Gold 22K",
            "invested_paise": 5_000_000,
            "details": {"grams": 10, "purity": "916"},
        },
        headers=headers,
    )
    assert gold.status_code == 200, gold.text
    assert gold.json()["current_value_paise"] == 9_160_000

    silver = await client.post(
        "/api/v1/assets",
        json={
            "category": "silver",
            "name": "Silver 999",
            "invested_paise": 1_000_000,
            "details": {"grams": 100, "purity": "999"},
        },
        headers=headers,
    )
    assert silver.json()["current_value_paise"] == 1_200_000

    sterling = await client.post(
        "/api/v1/assets",
        json={
            "category": "silver",
            "name": "Silver 925",
            "invested_paise": 1_000_000,
            "details": {"grams": 100, "purity": "925"},
        },
        headers=headers,
    )
    assert sterling.json()["current_value_paise"] == 1_111_111

    # A manual metal asset without grams/purity keeps its entered value.
    manual = await client.post(
        "/api/v1/assets",
        json={
            "category": "gold",
            "name": "Old gold",
            "invested_paise": 1_000_000,
            "current_value_paise": 1_500_000,
        },
        headers=headers,
    )
    assert manual.json()["current_value_paise"] == 1_500_000

    # A new rate revalues every metal asset that has grams + purity.
    revalued = await client.put(
        "/api/v1/metal-rates/override",
        json={
            "gold24k_per_gram": "10000.00",
            "gold22k_per_gram": "9500.00",
            "gold18k_per_gram": "7500.00",
            "silver999_per_gram": "120.00",
        },
        headers=headers,
    )
    assert revalued.status_code == 200
    gold_after = (await client.get(f"/api/v1/assets/{gold.json()['id']}")).json()
    assert gold_after["current_value_paise"] == 9_500_000
    manual_after = (await client.get(f"/api/v1/assets/{manual.json()['id']}")).json()
    assert manual_after["current_value_paise"] == 1_500_000

    networth = (await client.get("/api/v1/networth")).json()
    assert networth["assets_paise"] == 9_500_000 + 1_200_000 + 1_111_111 + 1_500_000

    # Editing grams/purity recomputes the value from the latest rate.
    patched = await client.patch(
        f"/api/v1/assets/{gold.json()['id']}",
        json={"details": {"grams": 12, "purity": "916"}},
        headers=headers,
    )
    assert patched.status_code == 200
    assert patched.json()["current_value_paise"] == 11_400_000


async def test_business_capital_account_ledger(client):
    await register(client)
    headers = csrf(client)
    added = await client.post("/api/v1/owners", json={"name": "Priya"}, headers=headers)
    assert added.status_code == 200

    created = await client.post(
        "/api/v1/assets",
        json={
            "category": "business",
            "name": "Demo Shop",
            "invested_paise": 100_000_000,
            "current_value_paise": 999_000_000,
            "acquired_on": "2026-01-10",
            "owner_allocations": {"Asha": 100},
        },
        headers=headers,
    )
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["invested_paise"] == 100_000_000
    assert body["current_value_paise"] == 100_000_000  # manual value ignored; derived from capital
    business_id = body["id"]

    # Business valuation is not allowed.
    valued = await client.post(
        f"/api/v1/assets/{business_id}/valuations", json={"value_paise": 500_000_000}, headers=headers
    )
    assert valued.status_code == 400
    patched_value = await client.patch(
        f"/api/v1/assets/{business_id}", json={"current_value_paise": 500_000_000}, headers=headers
    )
    assert patched_value.status_code == 400
    disposed = await client.post(
        f"/api/v1/assets/{business_id}/disposals",
        json={"proceeds_paise": 200_000_000},
        headers=headers,
    )
    assert disposed.status_code == 400

    async def add(payload):
        return await client.post(
            f"/api/v1/assets/{business_id}/business-transactions", json=payload, headers=headers
        )

    assert (
        await add(
            {"kind": "investment", "amount_paise": 100_000_000, "owner": "Priya", "on": "2026-02-10"}
        )
    ).status_code == 200

    profit = await add(
        {
            "kind": "profit",
            "amount_paise": 20_000_000,
            "reinvested_paise": 12_000_000,
            "owner": "Asha",
            "on": "2026-06-30",
        }
    )
    assert profit.status_code == 200, profit.text
    assert profit.json()["reinvested_paise"] == 12_000_000

    assert (
        await add({"kind": "profit", "amount_paise": 20_000_000, "owner": "Priya", "on": "2026-06-30"})
    ).status_code == 200
    assert (
        await add(
            {
                "kind": "capital_withdrawal",
                "amount_paise": 30_000_000,
                "owner": "Asha",
                "on": "2026-10-15",
            }
        )
    ).status_code == 200

    asset = (await client.get(f"/api/v1/assets/{business_id}")).json()
    assert asset["invested_paise"] == 200_000_000
    assert asset["current_value_paise"] == 182_000_000
    assert asset["valuation_on"] is None

    networth = (await client.get("/api/v1/networth")).json()
    assert networth["assets_paise"] == 182_000_000
    asha = (await client.get("/api/v1/networth", params={"owner": "Asha"})).json()
    assert asha["assets_paise"] == 82_000_000
    assert asha["asset_lines"] == [
        {
            "category": "business",
            "value_paise": 82_000_000,
            "invested_paise": 100_000_000,
            "share_pct": "100.0%",
        }
    ]
    priya = (await client.get("/api/v1/networth", params={"owner": "Priya"})).json()
    assert priya["assets_paise"] == 100_000_000

    summary = (await client.get(f"/api/v1/assets/{business_id}/business")).json()
    assert summary["capital_balance_paise"] == 182_000_000
    assert summary["total_invested_paise"] == 200_000_000
    assert summary["total_profit_paise"] == 40_000_000
    assert summary["total_reinvested_paise"] == 12_000_000
    assert summary["total_profit_taken_paise"] == 28_000_000
    assert summary["total_withdrawn_paise"] == 30_000_000
    assert summary["simple_return_pct"] == "20.0%"
    assert summary["xirr_pct"] is not None and summary["xirr_pct"].endswith("%")

    months = {row["month"]: row for row in summary["monthly"]}
    assert list(months) == ["2026-01", "2026-02", "2026-06", "2026-10"]
    assert months["2026-06"]["profit_paise"] == 40_000_000
    assert months["2026-06"]["return_pct"] == "20.0%"
    assert months["2026-10"]["closing_capital_paise"] == 182_000_000
    members = {row["owner"]: row for row in summary["by_owner"]}
    assert members["Asha"]["capital_balance_paise"] == 82_000_000
    assert members["Priya"]["capital_balance_paise"] == 100_000_000

    # Validation: over-withdrawal, reinvested > profit, reinvested on investment, future date.
    over = await add(
        {
            "kind": "capital_withdrawal",
            "amount_paise": 90_000_000,
            "owner": "Asha",
            "on": "2026-12-01",
        }
    )
    assert over.status_code == 400
    bad_reinvest = await add(
        {
            "kind": "profit",
            "amount_paise": 10_000_000,
            "reinvested_paise": 12_000_000,
            "owner": "Asha",
            "on": "2026-12-01",
        }
    )
    assert bad_reinvest.status_code == 400
    bad_kind = await add(
        {
            "kind": "investment",
            "amount_paise": 10_000_000,
            "reinvested_paise": 5_000_000,
            "owner": "Asha",
            "on": "2026-12-01",
        }
    )
    assert bad_kind.status_code == 400
    future = await add(
        {"kind": "investment", "amount_paise": 10_000_000, "owner": "Asha", "on": "2099-01-01"}
    )
    assert future.status_code == 400

    # Removing Asha's opening investment would take his capital below zero.
    opening = summary["transactions"][0]
    assert opening["owner"] == "Asha"
    blocked = await client.delete(
        f"/api/v1/assets/{business_id}/business-transactions/{opening['id']}", headers=headers
    )
    assert blocked.status_code == 400
