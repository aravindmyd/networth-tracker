"""API end-to-end tests: auth, CSRF, tenant isolation, core endpoints."""

from __future__ import annotations

from wealthtracker.auth.passwords import hash_password
from wealthtracker.models import Household, User

PASSWORD = "WealthLedger#2026"


async def register(client, email="aravindh@example.com", name="Aravindh"):
    response = await client.post(
        "/api/v1/auth/register",
        json={"household_name": "Our household", "name": name, "email": email, "password": PASSWORD},
    )
    assert response.status_code == 200, response.text
    return response.json()


def csrf(client) -> dict[str, str]:
    token = client.cookies.get("wt_csrf")
    assert token
    return {"X-CSRF-Token": token}


async def test_health(client):
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


async def test_unauthenticated_requests_are_rejected(client):
    for path in ["/api/v1/networth", "/api/v1/assets", "/api/v1/loans", "/api/v1/insurance-policies"]:
        response = await client.get(path)
        assert response.status_code == 401, path


async def test_register_login_me_logout_flow(client):
    data = await register(client)
    assert data["user"]["email"] == "aravindh@example.com"
    assert data["user"]["role"] == "owner"
    assert data["csrf_token"]

    me = await client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["user"]["email"] == "aravindh@example.com"

    # CSRF: write without header is rejected, with header succeeds
    asset_payload = {
        "category": "gold",
        "name": "Gold 22K",
        "invested_paise": 32_846_500,
        "current_value_paise": 35_952_000,
    }
    blocked = await client.post("/api/v1/assets", json=asset_payload)
    assert blocked.status_code == 403

    created = await client.post("/api/v1/assets", json=asset_payload, headers=csrf(client))
    assert created.status_code == 200, created.text

    networth = await client.get("/api/v1/networth")
    assert networth.status_code == 200
    assert networth.json()["assets_paise"] == 35_952_000
    assert networth.json()["net_worth_paise"] == 35_952_000

    logged_out = await client.post("/api/v1/auth/logout", headers=csrf(client))
    assert logged_out.status_code == 200
    assert (await client.get("/api/v1/auth/me")).status_code == 401


async def test_register_only_once(client):
    await register(client)
    second = await client.post(
        "/api/v1/auth/register",
        json={"household_name": "Another", "name": "X", "email": "x@example.com", "password": PASSWORD},
    )
    assert second.status_code == 409


async def test_login_rejects_bad_password(client):
    await register(client)
    response = await client.post(
        "/api/v1/auth/login", json={"email": "aravindh@example.com", "password": "wrong-password"}
    )
    assert response.status_code == 401


async def test_login_works_after_logout(client):
    await register(client)
    await client.post("/api/v1/auth/logout", headers=csrf(client))
    response = await client.post(
        "/api/v1/auth/login", json={"email": "aravindh@example.com", "password": PASSWORD}
    )
    assert response.status_code == 200
    assert (await client.get("/api/v1/auth/me")).status_code == 200


async def test_household_isolation(client, session):
    await register(client)
    created = await client.post(
        "/api/v1/assets",
        json={"category": "business", "name": "CBE Shop", "current_value_paise": 1_144_000_000},
        headers=csrf(client),
    )
    assert created.status_code == 200

    # Seed a second household + user directly.
    other_household = Household(name="Other household")
    session.add(other_household)
    await session.flush()
    session.add(
        User(
            household_id=other_household.id,
            email="other@example.com",
            name="Other",
            password_hash=hash_password(PASSWORD),
            role="owner",
        )
    )
    await session.commit()

    login = await client.post(
        "/api/v1/auth/login", json={"email": "other@example.com", "password": PASSWORD}
    )
    assert login.status_code == 200
    assert login.json()["user"]["household_id"] == other_household.id

    networth = await client.get("/api/v1/networth")
    assert networth.status_code == 200
    assert networth.json()["assets_paise"] == 0
    assets = await client.get("/api/v1/assets")
    assert assets.status_code == 200
    assert assets.json() == []


async def test_asset_cannot_be_read_across_households(client, session):
    await register(client)
    created = await client.post(
        "/api/v1/assets",
        json={"category": "gold", "name": "Gold", "current_value_paise": 100_000},
        headers=csrf(client),
    )
    asset_id = created.json()["id"]

    other_household = Household(name="Other household")
    session.add(other_household)
    await session.flush()
    session.add(
        User(
            household_id=other_household.id,
            email="other@example.com",
            name="Other",
            password_hash=hash_password(PASSWORD),
            role="owner",
        )
    )
    await session.commit()
    await client.post("/api/v1/auth/login", json={"email": "other@example.com", "password": PASSWORD})

    response = await client.get(f"/api/v1/assets/{asset_id}")
    assert response.status_code == 404


async def test_loan_api_flow(client):
    await register(client)
    headers = csrf(client)

    loan = await client.post(
        "/api/v1/loans",
        json={
            "name": "Personal 1.2L",
            "type": "personal",
            "principal_paise": 12_000_000,
            "annual_rate_pct": "0",
            "tenure_months": 12,
        },
        headers=headers,
    )
    assert loan.status_code == 200, loan.text
    loan_id = loan.json()["id"]
    assert loan.json()["emi_paise"] == 1_000_000
    assert loan.json()["remaining_total_paise"] == 12_000_000

    schedule = await client.get(f"/api/v1/loans/{loan_id}/schedule")
    assert schedule.status_code == 200
    assert len(schedule.json()) == 12

    paid = await client.post(
        f"/api/v1/loans/{loan_id}/payments", json={"amount_paise": 1_000_000}, headers=headers
    )
    assert paid.status_code == 200, paid.text

    refreshed = await client.get(f"/api/v1/loans/{loan_id}")
    assert refreshed.json()["outstanding_principal_paise"] == 11_000_000

    closed = await client.post(f"/api/v1/loans/{loan_id}/close", json={}, headers=headers)
    assert closed.status_code == 200
    assert closed.json()["status"] == "closed"
    assert closed.json()["remaining_total_paise"] == 0


async def test_in_progress_loan_api_only_counts_unpaid_instalments(client):
    await register(client)
    headers = csrf(client)

    created = await client.post(
        "/api/v1/loans",
        json={
            "name": "Loan from Feb 2022",
            "type": "personal",
            "principal_paise": 190_000_000,
            "annual_rate_pct": "12",
            "tenure_months": 60,
            "first_due_on": "2022-02-05",
            "opening_paid_instalments": 57,
        },
        headers=headers,
    )
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["opening_paid_instalments"] == 57
    assert 0 < body["outstanding_principal_paise"] < 30_000_000
    assert 0 < body["remaining_total_paise"] < 30_000_000

    schedule = (await client.get(f"/api/v1/loans/{body['id']}/schedule")).json()
    assert [item["number"] for item in schedule] == [58, 59, 60]
    assert body["remaining_total_paise"] == sum(item["emi_paise"] for item in schedule)


async def test_edit_loan_details_and_terms(client):
    await register(client)
    headers = csrf(client)

    created = await client.post(
        "/api/v1/loans",
        json={
            "name": "Typo loan",
            "type": "personal",
            "principal_paise": 10_000_000,
            "annual_rate_pct": "0",
            "tenure_months": 10,
            "opening_paid_instalments": 0,
        },
        headers=headers,
    )
    assert created.status_code == 200, created.text
    loan_id = created.json()["id"]

    # Terms can be corrected while no payment has been recorded.
    patched = await client.patch(
        f"/api/v1/loans/{loan_id}",
        json={
            "name": "Corrected loan",
            "lender": "HDFC",
            "owner": "Aravindh",
            "principal_paise": 12_000_000,
            "annual_rate_pct": "0",
            "tenure_months": 12,
            "first_due_on": "2022-02-05",
            "opening_paid_instalments": 2,
            "emi_paise": None,
        },
        headers=headers,
    )
    assert patched.status_code == 200, patched.text
    body = patched.json()
    assert body["name"] == "Corrected loan"
    assert body["lender"] == "HDFC"
    assert body["owner"] == "Aravindh"
    assert body["principal_paise"] == 12_000_000
    assert body["tenure_months"] == 12
    assert body["opening_paid_instalments"] == 2
    assert body["outstanding_principal_paise"] == 10_000_000
    assert body["remaining_total_paise"] == 10_000_000
    schedule = (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json()
    assert [item["number"] for item in schedule] == list(range(3, 13))

    # After a payment, terms are locked; name/lender/owner stay editable.
    paid = await client.post(
        f"/api/v1/loans/{loan_id}/payments", json={"amount_paise": 1_000_000}, headers=headers
    )
    assert paid.status_code == 200
    blocked = await client.patch(
        f"/api/v1/loans/{loan_id}", json={"tenure_months": 24}, headers=headers
    )
    assert blocked.status_code == 400
    renamed = await client.patch(
        f"/api/v1/loans/{loan_id}", json={"name": "Final name"}, headers=headers
    )
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Final name"
    assert renamed.json()["tenure_months"] == 12


async def test_remove_loan_deletes_schedule_and_payments(client):
    await register(client)
    headers = csrf(client)

    created = await client.post(
        "/api/v1/loans",
        json={
            "name": "Mistake loan",
            "type": "personal",
            "principal_paise": 12_000_000,
            "annual_rate_pct": "0",
            "tenure_months": 12,
            "opening_paid_instalments": 0,
        },
        headers=headers,
    )
    assert created.status_code == 200, created.text
    loan_id = created.json()["id"]
    paid = await client.post(
        f"/api/v1/loans/{loan_id}/payments", json={"amount_paise": 1_000_000}, headers=headers
    )
    assert paid.status_code == 200

    removed = await client.delete(f"/api/v1/loans/{loan_id}", headers=headers)
    assert removed.status_code == 200
    assert removed.json() == {"status": "removed"}

    assert (await client.get(f"/api/v1/loans/{loan_id}")).status_code == 404
    assert (await client.get(f"/api/v1/loans/{loan_id}/schedule")).status_code == 404
    assert (await client.get(f"/api/v1/loans/{loan_id}/payments")).status_code == 404
    assert (await client.get("/api/v1/loans")).json() == []

    activity = (await client.get("/api/v1/activity")).json()
    assert any(event["action"] == "loan.removed" for event in activity)

    # Removing an already-removed loan is a 404.
    again = await client.delete(f"/api/v1/loans/{loan_id}", headers=headers)
    assert again.status_code == 404


async def test_edit_archive_and_restore_asset(client):
    await register(client)
    headers = csrf(client)

    created = await client.post(
        "/api/v1/assets",
        json={
            "category": "gold",
            "name": "Gold",
            "invested_paise": 100_000,
            "current_value_paise": 100_000,
        },
        headers=headers,
    )
    asset_id = created.json()["id"]

    edited = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={
            "name": "Gold 22K",
            "invested_paise": 110_000,
            "current_value_paise": 120_000,
            "owner_allocations": {"Aravindh": 100},
            "notes": "edited",
        },
        headers=headers,
    )
    assert edited.status_code == 200, edited.text
    body = edited.json()
    assert body["name"] == "Gold 22K"
    assert body["invested_paise"] == 110_000
    assert body["current_value_paise"] == 120_000
    assert body["owner_allocations"] == {"Aravindh": 100}
    assert body["notes"] == "edited"

    archived = await client.patch(
        f"/api/v1/assets/{asset_id}", json={"status": "archived"}, headers=headers
    )
    assert archived.status_code == 200
    assert archived.json()["status"] == "archived"
    assert (await client.get("/api/v1/networth")).json()["assets_paise"] == 0
    active = (await client.get("/api/v1/assets", params={"status": "active"})).json()
    assert active == []
    archived_list = (await client.get("/api/v1/assets", params={"status": "archived"})).json()
    assert [item["id"] for item in archived_list] == [asset_id]

    restored = await client.patch(
        f"/api/v1/assets/{asset_id}", json={"status": "active"}, headers=headers
    )
    assert restored.status_code == 200
    assert restored.json()["status"] == "active"
    assert (await client.get("/api/v1/networth")).json()["assets_paise"] == 120_000

    # Sold is only reachable through a disposal, not a status edit.
    sold = await client.patch(
        f"/api/v1/assets/{asset_id}", json={"status": "sold"}, headers=headers
    )
    assert sold.status_code == 400
