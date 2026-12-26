"""API tests for quick EMI-paid action and monthly investment settings."""

from __future__ import annotations

from wealthtracker.domain.dates import business_today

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


async def test_mark_emi_paid_quick_action(client):
    await register(client)
    headers = csrf(client)
    today = business_today().isoformat()
    created = await client.post(
        "/api/v1/loans",
        json={
            "name": "Car loan",
            "type": "personal",
            "principal_paise": 100_000,
            "annual_rate_pct": "12",
            "tenure_months": 2,
            "first_due_on": today,
            "opening_paid_instalments": 0,
        },
        headers=headers,
    )
    assert created.status_code == 200, created.text
    loan = created.json()
    loan_id = loan["id"]
    schedule = (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json()
    assert len(schedule) == 2

    # No body needed; records the next unpaid EMI with the scheduled split.
    first = await client.post(f"/api/v1/loans/{loan_id}/emi-paid", headers=headers)
    assert first.status_code == 200, first.text
    first_body = first.json()
    assert first_body["amount_paise"] == schedule[0]["emi_paise"]
    assert first_body["principal_paise"] == schedule[0]["principal_paise"]
    assert first_body["interest_paise"] == schedule[0]["interest_paise"]
    assert first_body["on"]

    after_first = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    assert after_first["outstanding_principal_paise"] == (
        100_000 - schedule[0]["principal_paise"]
    )
    assert after_first["remaining_total_paise"] == schedule[1]["emi_paise"]
    payments = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    assert len(payments) == 1
    assert payments[0]["amount_paise"] == schedule[0]["emi_paise"]
    assert payments[0]["principal_paise"] == schedule[0]["principal_paise"]
    assert payments[0]["interest_paise"] == schedule[0]["interest_paise"]

    second = await client.post(
        f"/api/v1/loans/{loan_id}/emi-paid", json={"on": today}, headers=headers
    )
    assert second.status_code == 200, second.text
    second_body = second.json()
    assert second_body["amount_paise"] == schedule[1]["emi_paise"]
    assert second_body["principal_paise"] == schedule[1]["principal_paise"]
    assert second_body["on"] == today
    after_second = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    assert after_second["outstanding_principal_paise"] == 0
    assert after_second["remaining_total_paise"] == 0
    assert after_second["last_payment_on"] == today
    listed = (await client.get("/api/v1/loans", params={"status": "all"})).json()
    listed_loan = next(row for row in listed if row["id"] == loan_id)
    assert listed_loan["last_payment_on"] == today

    no_pending = await client.post(f"/api/v1/loans/{loan_id}/emi-paid", headers=headers)
    assert no_pending.status_code == 400
    assert "no pending EMI" in no_pending.json()["detail"]

    # Gold/bullet loans have no EMI schedule; closed loans reject the quick action.
    gold = await client.post(
        "/api/v1/loans",
        json={
            "name": "Gold loan",
            "type": "gold",
            "principal_paise": 500_000,
            "annual_rate_pct": "11",
            "start_on": today,
        },
        headers=headers,
    )
    assert gold.status_code == 200, gold.text
    gold_quick = await client.post(
        f"/api/v1/loans/{gold.json()['id']}/emi-paid", headers=headers
    )
    assert gold_quick.status_code == 400
    assert "no EMI schedule" in gold_quick.json()["detail"]

    closed_loan = await client.post(
        "/api/v1/loans",
        json={
            "name": "Closed loan",
            "type": "shop",
            "principal_paise": 50_000,
            "annual_rate_pct": "10",
            "tenure_months": 1,
            "first_due_on": today,
            "opening_paid_instalments": 0,
        },
        headers=headers,
    )
    assert closed_loan.status_code == 200, closed_loan.text
    closed_id = closed_loan.json()["id"]
    closed = await client.post(
        f"/api/v1/loans/{closed_id}/close",
        json={"on": today, "final_payment_paise": 50_000},
        headers=headers,
    )
    assert closed.status_code == 200, closed.text
    closed_body = closed.json()
    assert closed_body["closed_on"] == today
    assert closed_body["last_payment_on"] == today
    closed_quick = await client.post(f"/api/v1/loans/{closed_id}/emi-paid", headers=headers)
    assert closed_quick.status_code == 400
    assert "loan is closed" in closed_quick.json()["detail"]


async def test_monthly_investment_setting_and_contribution(client):
    await register(client)
    headers = csrf(client)

    nps = await client.post(
        "/api/v1/assets",
        json={
            "category": "nps",
            "name": "NPS Tier 1",
            "invested_paise": 1_000_000,
            "current_value_paise": 1_000_000,
            "acquired_on": "2026-01-05",
        },
        headers=headers,
    )
    assert nps.status_code == 200, nps.text
    nps_body = nps.json()
    assert nps_body["monthly_investment_paise"] == 0
    nps_id = nps_body["id"]

    updated = await client.patch(
        f"/api/v1/assets/{nps_id}",
        json={"monthly_investment_paise": 500_000},
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["monthly_investment_paise"] == 500_000

    negative = await client.patch(
        f"/api/v1/assets/{nps_id}",
        json={"monthly_investment_paise": -1},
        headers=headers,
    )
    assert negative.status_code == 400

    epf = await client.post(
        "/api/v1/assets",
        json={
            "category": "epf",
            "name": "EPF",
            "invested_paise": 600_000,
            "monthly_investment_paise": 250_000,
            "acquired_on": "2026-01-05",
        },
        headers=headers,
    )
    assert epf.status_code == 200, epf.text
    assert epf.json()["monthly_investment_paise"] == 250_000

    # Non-ledger categories cannot have a monthly investment amount.
    plot = await client.post(
        "/api/v1/assets",
        json={"category": "real_estate", "name": "Plot", "invested_paise": 100_000},
        headers=headers,
    )
    assert plot.status_code == 200, plot.text
    plot_monthly = await client.patch(
        f"/api/v1/assets/{plot.json()['id']}",
        json={"monthly_investment_paise": 100_000},
        headers=headers,
    )
    assert plot_monthly.status_code == 400
    plot_zero = await client.patch(
        f"/api/v1/assets/{plot.json()['id']}",
        json={"monthly_investment_paise": 0},
        headers=headers,
    )
    assert plot_zero.status_code == 200
    plot_create_monthly = await client.post(
        "/api/v1/assets",
        json={
            "category": "other",
            "name": "Other with monthly",
            "invested_paise": 100,
            "monthly_investment_paise": 500,
        },
        headers=headers,
    )
    assert plot_create_monthly.status_code == 400

    # The UI quick action simply posts a normal investment transaction for the fixed amount.
    contribution = await client.post(
        f"/api/v1/assets/{nps_id}/investment-transactions",
        json={
            "kind": "investment",
            "amount_paise": 500_000,
            "on": "2026-12-25",
            "note": "Monthly investment",
        },
        headers=headers,
    )
    assert contribution.status_code == 200, contribution.text
    summary = (await client.get(f"/api/v1/assets/{nps_id}/investment")).json()
    assert summary["total_contributions_paise"] == 1_500_000
    assert summary["current_value_paise"] == 1_500_000
    assert summary["transactions"][-1]["note"] == "Monthly investment"
    asset = (await client.get(f"/api/v1/assets/{nps_id}")).json()
    assert asset["monthly_investment_paise"] == 500_000
