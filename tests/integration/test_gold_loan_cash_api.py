"""API tests for gold loan dates/rate, closing date and separate Bank/Cash categories."""

from __future__ import annotations

from datetime import date

from wealthtracker.domain.dates import business_today
from wealthtracker.domain.gold_loan import gold_interest_paise

PASSWORD = "WealthLedger#2026"


def gold_remaining(principal: int, rate: str, start: date) -> int:
    days = max((business_today() - start).days, 0)
    return principal + gold_interest_paise(principal, rate, days)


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


async def test_gold_loan_dates_rate_edit_and_close(client):
    await register(client)
    headers = csrf(client)

    created = await client.post(
        "/api/v1/loans",
        json={
            "name": "Muthoot gold loan",
            "type": "gold",
            "principal_paise": 10_000_000,
            "annual_rate_pct": "11.5",
            "tenure_months": 0,
            "start_on": "2026-01-15",
            "collateral": {"loan_id": "8323980030", "gross_weight_g": 82.9},
        },
        headers=headers,
    )
    assert created.status_code == 200, created.text
    loan = created.json()
    loan_id = loan["id"]
    assert loan["type"] == "gold"
    assert loan["annual_rate_pct"] == 11.5
    assert loan["start_on"] == "2026-01-15"
    assert loan["maturity_on"] == "2026-12-15"  # default 11 months after pledging
    assert loan["emi_paise"] == 0
    assert loan["tenure_months"] == 0
    assert loan["first_due_on"] is None
    assert loan["closed_on"] is None
    assert loan["closure_type"] is None
    assert loan["remaining_total_paise"] == gold_remaining(
        10_000_000, "11.5", date(2026, 1, 15)
    )
    assert loan["outstanding_principal_paise"] == 10_000_000
    schedule = await client.get(f"/api/v1/loans/{loan_id}/schedule")
    assert schedule.status_code == 200
    assert schedule.json() == []

    # Edit terms: dates, rate and principal are editable before any payment.
    edited = await client.patch(
        f"/api/v1/loans/{loan_id}",
        json={
            "start_on": "2026-02-10",
            "maturity_on": "2027-01-10",
            "annual_rate_pct": "12",
            "principal_paise": 9_000_000,
        },
        headers=headers,
    )
    assert edited.status_code == 200, edited.text
    body = edited.json()
    assert body["start_on"] == "2026-02-10"
    assert body["maturity_on"] == "2027-01-10"
    assert body["annual_rate_pct"] == 12.0
    assert body["remaining_total_paise"] == gold_remaining(
        9_000_000, "12", date(2026, 2, 10)
    )

    # Changing start date without a closing date re-derives closing = start + 11 months.
    rederived = await client.patch(
        f"/api/v1/loans/{loan_id}",
        json={"start_on": "2026-03-15"},
        headers=headers,
    )
    assert rederived.status_code == 200, rederived.text
    assert rederived.json()["start_on"] == "2026-03-15"
    assert rederived.json()["maturity_on"] == "2027-02-15"

    bad_edit = await client.patch(
        f"/api/v1/loans/{loan_id}",
        json={"start_on": "2026-03-15", "maturity_on": "2026-03-15"},
        headers=headers,
    )
    assert bad_edit.status_code == 400
    assert "closing date must be after start date" in bad_edit.json()["detail"]

    bad_create = await client.post(
        "/api/v1/loans",
        json={
            "name": "Bad gold loan",
            "type": "gold",
            "principal_paise": 1_000_000,
            "annual_rate_pct": "10",
            "start_on": "2026-05-10",
            "maturity_on": "2026-05-01",
        },
        headers=headers,
    )
    assert bad_create.status_code == 400
    negative_rate = await client.post(
        "/api/v1/loans",
        json={
            "name": "Negative rate gold loan",
            "type": "gold",
            "principal_paise": 1_000_000,
            "annual_rate_pct": "-1",
        },
        headers=headers,
    )
    assert negative_rate.status_code == 400

    # Gold loan stays bullet even if a tenure is sent; started at today when omitted.
    bullet = await client.post(
        "/api/v1/loans",
        json={
            "name": "Gold bullet",
            "type": "gold",
            "principal_paise": 2_000_000,
            "annual_rate_pct": "10",
            "tenure_months": 12,
        },
        headers=headers,
    )
    assert bullet.status_code == 200, bullet.text
    assert bullet.json()["tenure_months"] == 0
    assert bullet.json()["emi_paise"] == 0
    assert bullet.json()["start_on"] is not None
    assert bullet.json()["maturity_on"] is not None
    assert bullet.json()["start_on"] < bullet.json()["maturity_on"]

    # Closing with an explicit closing date.
    closed = await client.post(
        f"/api/v1/loans/{loan_id}/close",
        json={"on": "2027-01-05", "closure_type": "foreclosed"},
        headers=headers,
    )
    assert closed.status_code == 200, closed.text
    closed_body = closed.json()
    assert closed_body["status"] == "closed"
    assert closed_body["closed_on"] == "2027-01-05"
    assert closed_body["closure_type"] == "foreclosed"
    assert closed_body["remaining_total_paise"] == 0
    fetched = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    assert fetched["closed_on"] == "2027-01-05"
    assert fetched["start_on"] == "2026-03-15"
    assert fetched["maturity_on"] == "2027-02-15"


async def test_cash_and_bank_are_separate_asset_categories(client):
    await register(client)
    headers = csrf(client)

    cash = await client.post(
        "/api/v1/assets",
        json={
            "category": "cash",
            "name": "Cash in hand",
            "invested_paise": 500_000,
            # current value omitted/zero means the same as the cash balance
        },
        headers=headers,
    )
    assert cash.status_code == 200, cash.text
    cash_body = cash.json()
    assert cash_body["category"] == "cash"
    assert cash_body["invested_paise"] == 500_000
    assert cash_body["current_value_paise"] == 500_000

    bank = await client.post(
        "/api/v1/assets",
        json={
            "category": "bank",
            "name": "HDFC savings",
            "invested_paise": 2_000_000,
            "current_value_paise": 2_500_000,
        },
        headers=headers,
    )
    assert bank.status_code == 200, bank.text
    assert bank.json()["category"] == "bank"

    old_category = await client.post(
        "/api/v1/assets",
        json={"category": "bank_cash", "name": "Old combined", "invested_paise": 100},
        headers=headers,
    )
    assert old_category.status_code == 422

    networth = (await client.get("/api/v1/networth")).json()
    lines = {line["category"]: line for line in networth["asset_lines"]}
    assert set(lines) == {"cash", "bank"}
    assert lines["cash"]["value_paise"] == 500_000
    assert lines["bank"]["value_paise"] == 2_500_000

    # Cash asset edit updates the single balance (both invested and current value).
    updated = await client.patch(
        f"/api/v1/assets/{cash_body['id']}",
        json={"invested_paise": 650_000, "current_value_paise": 650_000},
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["current_value_paise"] == 650_000


async def test_asset_category_and_loan_type_filters(client):
    await register(client)
    headers = csrf(client)
    added = await client.post("/api/v1/owners", json={"name": "Jothika"}, headers=headers)
    assert added.status_code == 200

    async def create_asset(payload):
        response = await client.post("/api/v1/assets", json=payload, headers=headers)
        assert response.status_code == 200, response.text
        return response.json()

    flat = await create_asset(
        {
            "category": "real_estate",
            "name": "Flat",
            "invested_paise": 5_000_000,
            "current_value_paise": 6_000_000,
            "owner_allocations": {"Aravindh": 100},
        }
    )
    await create_asset(
        {
            "category": "gold",
            "name": "Gold coin",
            "invested_paise": 900_000,
            "current_value_paise": 1_000_000,
            "owner_allocations": {"Jothika": 100},
        }
    )
    cash = await create_asset(
        {
            "category": "cash",
            "name": "Cash",
            "invested_paise": 500_000,
            "owner_allocations": {"Aravindh": 100},
        }
    )
    await create_asset(
        {
            "category": "business",
            "name": "Shop",
            "invested_paise": 2_000_000,
            "owner_allocations": {"Aravindh": 100},
        }
    )
    shared = await create_asset(
        {
            "category": "real_estate",
            "name": "Shared plot",
            "invested_paise": 3_000_000,
            "current_value_paise": 4_000_000,
            "owner_allocations": {"Aravindh": 50, "Jothika": 50},
        }
    )

    # Category filter (household).
    real_estate = (await client.get("/api/v1/assets", params={"category": "real_estate"})).json()
    assert {(row["name"], row["current_value_paise"]) for row in real_estate} == {
        ("Flat", 6_000_000),
        ("Shared plot", 4_000_000),
    }
    assert {row["id"] for row in real_estate} == {flat["id"], shared["id"]}
    cash_rows = (await client.get("/api/v1/assets", params={"category": "cash"})).json()
    assert [row["id"] for row in cash_rows] == [cash["id"]]
    assert (await client.get("/api/v1/assets", params={"category": "nope"})).json() == []
    assert len((await client.get("/api/v1/assets", params={"status": "all"})).json()) == 5

    # Category + owner: owner's share of only that category.
    aravindh_re = (
        await client.get(
            "/api/v1/assets", params={"category": "real_estate", "owner": "Aravindh"}
        )
    ).json()
    assert [(row["name"], row["current_value_paise"], row["invested_paise"]) for row in aravindh_re] == [
        ("Flat", 6_000_000, 5_000_000),
        ("Shared plot", 2_000_000, 1_500_000),
    ]
    jothika_re = (
        await client.get(
            "/api/v1/assets", params={"category": "real_estate", "owner": "Jothika"}
        )
    ).json()
    assert [(row["name"], row["current_value_paise"]) for row in jothika_re] == [
        ("Shared plot", 2_000_000)
    ]
    assert (
        await client.get(
            "/api/v1/assets", params={"category": "real_estate", "owner": "Aravindh", "status": "sold"}
        )
    ).json() == []

    async def create_loan(name, loan_type, owner, principal=1_000_000):
        payload = {
            "name": name,
            "type": loan_type,
            "owner": owner,
            "principal_paise": principal,
            "annual_rate_pct": "10",
            "tenure_months": 0 if loan_type == "gold" else 12,
        }
        if loan_type == "gold":
            payload["start_on"] = "2026-01-15"
        response = await client.post("/api/v1/loans", json=payload, headers=headers)
        assert response.status_code == 200, response.text
        return response.json()

    await create_loan("Aravindh personal", "personal", "Aravindh", 1_000_000)
    await create_loan("Jothika personal", "personal", "Jothika", 2_000_000)
    await create_loan("Aravindh shop", "shop", "Aravindh", 3_000_000)
    await create_loan("Jothika gold", "gold", "Jothika", 4_000_000)

    all_loans = (await client.get("/api/v1/loans", params={"status": "all"})).json()
    assert len(all_loans) == 4
    personal = (
        await client.get("/api/v1/loans", params={"status": "all", "type": "personal"})
    ).json()
    assert {row["name"] for row in personal} == {"Aravindh personal", "Jothika personal"}
    assert sum(row["outstanding_principal_paise"] for row in personal) == 3_000_000
    shop = (await client.get("/api/v1/loans", params={"status": "all", "type": "shop"})).json()
    assert [row["name"] for row in shop] == ["Aravindh shop"]
    gold = (await client.get("/api/v1/loans", params={"status": "all", "type": "gold"})).json()
    assert [row["name"] for row in gold] == ["Jothika gold"]
    gold_owner = (
        await client.get(
            "/api/v1/loans", params={"status": "all", "type": "gold", "owner": "Aravindh"}
        )
    ).json()
    assert gold_owner == []
    personal_owner = (
        await client.get(
            "/api/v1/loans", params={"status": "active", "type": "personal", "owner": "Aravindh"}
        )
    ).json()
    assert [row["name"] for row in personal_owner] == ["Aravindh personal"]
    assert (
        await client.get("/api/v1/loans", params={"status": "all", "type": "other"})
    ).json() == []
