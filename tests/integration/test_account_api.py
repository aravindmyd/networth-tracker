"""API tests for household/owners, PATCH + list endpoints, password and sessions."""

from __future__ import annotations

import httpx
from httpx import ASGITransport

from wealthtracker.main import app

PASSWORD = "password123"


async def register(client, email="a@example.com"):
    response = await client.post(
        "/api/v1/auth/register",
        json={"household_name": "Our household", "name": "Aravindh", "email": email, "password": PASSWORD},
    )
    assert response.status_code == 200, response.text
    return response.json()


def csrf(client) -> dict[str, str]:
    token = client.cookies.get("wt_csrf")
    assert token
    return {"X-CSRF-Token": token}


async def test_household_and_owners(client):
    await register(client)
    headers = csrf(client)

    household = await client.get("/api/v1/household")
    assert household.status_code == 200
    assert household.json()["name"] == "Our household"

    updated = await client.patch(
        "/api/v1/household", json={"name": "Odin family", "financial_year_start_month": 4}, headers=headers
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Odin family"

    owners = await client.get("/api/v1/owners")
    assert owners.status_code == 200
    assert [o["name"] for o in owners.json()] == ["Aravindh"]

    jothika = await client.post("/api/v1/owners", json={"name": "Jothika"}, headers=headers)
    assert jothika.status_code == 200
    owner_id = jothika.json()["id"]

    deactivated = await client.patch(
        f"/api/v1/owners/{owner_id}", json={"active": False}, headers=headers
    )
    assert deactivated.status_code == 200
    assert deactivated.json()["active"] is False


async def test_asset_patch_and_valuations(client):
    await register(client)
    headers = csrf(client)

    created = await client.post(
        "/api/v1/assets",
        json={"category": "gold", "name": "Gold", "current_value_paise": 100_000, "invested_paise": 90_000},
        headers=headers,
    )
    assert created.status_code == 200
    asset_id = created.json()["id"]

    assert (await client.get(f"/api/v1/assets/{asset_id}/valuations")).json() == []

    valued = await client.post(
        f"/api/v1/assets/{asset_id}/valuations",
        json={"value_paise": 110_000, "note": "month-end"},
        headers=headers,
    )
    assert valued.status_code == 200

    valuations = await client.get(f"/api/v1/assets/{asset_id}/valuations")
    assert valuations.status_code == 200
    assert len(valuations.json()) == 1
    assert valuations.json()[0]["value_paise"] == 110_000

    patched = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"name": "Gold 22K", "category": "silver", "notes": "updated"},
        headers=headers,
    )
    assert patched.status_code == 200
    assert patched.json()["name"] == "Gold 22K"
    assert patched.json()["category"] == "silver"
    assert patched.json()["current_value_paise"] == 110_000


async def test_loan_patch_and_payment_list(client):
    await register(client)
    headers = csrf(client)

    loan = await client.post(
        "/api/v1/loans",
        json={"name": "Loan", "principal_paise": 12_000_000, "annual_rate_pct": "0", "tenure_months": 12},
        headers=headers,
    )
    assert loan.status_code == 200
    loan_id = loan.json()["id"]

    assert (await client.get(f"/api/v1/loans/{loan_id}/payments")).json() == []

    paid = await client.post(
        f"/api/v1/loans/{loan_id}/payments", json={"amount_paise": 1_000_000, "mode": "upi"}, headers=headers
    )
    assert paid.status_code == 200

    payments = await client.get(f"/api/v1/loans/{loan_id}/payments")
    assert payments.status_code == 200
    assert len(payments.json()) == 1
    assert payments.json()[0]["amount_paise"] == 1_000_000
    assert payments.json()[0]["principal_paise"] == 1_000_000
    assert payments.json()[0]["mode"] == "upi"

    patched = await client.patch(
        f"/api/v1/loans/{loan_id}",
        json={"name": "Renamed loan", "lender": "HDFC", "owner": "Aravindh"},
        headers=headers,
    )
    assert patched.status_code == 200
    assert patched.json()["name"] == "Renamed loan"
    assert patched.json()["lender"] == "HDFC"


async def test_policy_patch_and_premium_list(client):
    await register(client)
    headers = csrf(client)

    policy = await client.post(
        "/api/v1/insurance-policies",
        json={"name": "LIC Health", "category": "health", "premium_paise": 2_800_000, "next_due_on": "2027-01-03"},
        headers=headers,
    )
    assert policy.status_code == 200
    policy_id = policy.json()["id"]

    assert (await client.get(f"/api/v1/insurance-policies/{policy_id}/premiums")).json() == []
    paid = await client.post(
        f"/api/v1/insurance-policies/{policy_id}/premiums",
        json={"amount_paise": 2_800_000, "on": "2027-01-03"},
        headers=headers,
    )
    assert paid.status_code == 200

    premiums = await client.get(f"/api/v1/insurance-policies/{policy_id}/premiums")
    assert premiums.status_code == 200
    assert len(premiums.json()) == 1
    assert premiums.json()[0]["amount_paise"] == 2_800_000

    patched = await client.patch(
        f"/api/v1/insurance-policies/{policy_id}",
        json={"name": "LIC Health Plus", "covered": "In Law"},
        headers=headers,
    )
    assert patched.status_code == 200
    assert patched.json()["name"] == "LIC Health Plus"
    assert patched.json()["covered"] == "In Law"


async def test_change_password_and_revoke_other_sessions(client, session):
    await register(client)
    headers = csrf(client)

    # second login creates another session; cookie jar now holds session 2
    await client.post("/api/v1/auth/login", json={"email": "a@example.com", "password": PASSWORD})
    headers = csrf(client)

    sessions = await client.get("/api/v1/auth/sessions")
    assert sessions.status_code == 200
    assert len(sessions.json()) == 2
    assert sum(1 for s in sessions.json() if s["current"]) == 1

    wrong = await client.post(
        "/api/v1/auth/password",
        json={"current_password": "nope", "new_password": "newpassword123"},
        headers=headers,
    )
    assert wrong.status_code == 400

    changed = await client.post(
        "/api/v1/auth/password",
        json={"current_password": PASSWORD, "new_password": "newpassword123"},
        headers=headers,
    )
    assert changed.status_code == 200

    after = await client.get("/api/v1/auth/sessions")
    assert sum(1 for s in after.json() if s["revoked_at"] is None) == 1

    old_login = await client.post(
        "/api/v1/auth/login", json={"email": "a@example.com", "password": PASSWORD}
    )
    assert old_login.status_code == 401
    new_login = await client.post(
        "/api/v1/auth/login", json={"email": "a@example.com", "password": "newpassword123"}
    )
    assert new_login.status_code == 200


async def test_revoke_session_invalidates_cookie(client):
    await register(client)
    old_session = client.cookies.get("wt_session")
    assert old_session

    await client.post("/api/v1/auth/login", json={"email": "a@example.com", "password": PASSWORD})
    sessions = (await client.get("/api/v1/auth/sessions")).json()
    other = next(s for s in sessions if not s["current"])

    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test", cookies={"wt_session": old_session}
    ) as old_client:
        assert (await old_client.get("/api/v1/auth/me")).status_code == 200
        revoked = await client.delete(f"/api/v1/auth/sessions/{other['id']}", headers=csrf(client))
        assert revoked.status_code == 200
        assert (await old_client.get("/api/v1/auth/me")).status_code == 401
