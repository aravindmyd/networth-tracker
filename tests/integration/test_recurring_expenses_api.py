"""Integration tests for Recurring Expenses & Bills REST API."""

from __future__ import annotations

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.auth.passwords import hash_password
from wealthtracker.models import ActivityEvent, Expense, Household, User

PASSWORD = "StrongVault#2026"


async def _register_with_csrf(
    client: AsyncClient,
    *,
    household_name: str = "Recurring Test",
    name: str = "Asha",
    email: str = "recurring@example.com",
) -> dict[str, str]:
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": household_name,
            "name": name,
            "email": email,
            "password": PASSWORD,
        },
    )
    assert resp.status_code == 200, resp.text
    token = client.cookies.get("wt_csrf")
    assert token
    return {"X-CSRF-Token": token}


async def _login_with_csrf(client: AsyncClient, email: str, password: str) -> dict[str, str]:
    resp = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert resp.status_code == 200, resp.text
    token = client.cookies.get("wt_csrf")
    assert token
    return {"X-CSRF-Token": token}


async def test_recurring_expenses_crud_log_and_ordering(
    client: AsyncClient, session: AsyncSession
) -> None:
    headers = await _register_with_csrf(client)

    cats = await client.get("/api/v1/expense-categories")
    assert cats.status_code == 200, cats.text
    utilities = next(c for c in cats.json() if c["name"] == "Utilities")

    card = await client.post(
        "/api/v1/credit-cards",
        json={"name": "HDFC Millennia", "due_day": 15},
        headers=headers,
    )
    assert card.status_code == 200, card.text
    card_id = card.json()["id"]

    # Create two recurring items
    internet = await client.post(
        "/api/v1/recurring-expenses",
        json={
            "label": "Fiber Internet",
            "amount_paise": 99_900,
            "category_id": utilities["id"],
            "owner": "Asha",
            "payment_method": "credit_card",
            "credit_card_id": card_id,
            "cadence": "monthly",
            "day_of_month": 31,
            "next_due_date": "2026-01-31",
            "note": "Auto-debit enabled",
        },
        headers=headers,
    )
    assert internet.status_code == 200, internet.text
    internet_id = internet.json()["id"]
    assert internet.json()["active"] is True
    assert internet.json()["last_logged_on"] is None

    rent = await client.post(
        "/api/v1/recurring-expenses",
        json={
            "label": "House Rent",
            "amount_paise": 2_500_000,
            "payment_method": "bank",
            "cadence": "monthly",
            "day_of_month": 5,
            "next_due_date": "2026-01-05",
        },
        headers=headers,
    )
    assert rent.status_code == 200, rent.text
    rent_id = rent.json()["id"]

    # List is ordered active desc, next_due_date asc, id asc
    listed = await client.get("/api/v1/recurring-expenses")
    assert listed.status_code == 200, listed.text
    assert [r["id"] for r in listed.json()] == [rent_id, internet_id]

    # Pause rent -> moves after active internet
    paused = await client.patch(
        f"/api/v1/recurring-expenses/{rent_id}",
        json={"active": False, "note": "Paused temporarily"},
        headers=headers,
    )
    assert paused.status_code == 200, paused.text
    assert paused.json()["active"] is False
    assert paused.json()["note"] == "Paused temporarily"

    listed_after_pause = await client.get("/api/v1/recurring-expenses")
    assert [r["id"] for r in listed_after_pause.json()] == [internet_id, rent_id]

    # Log internet (Jan 31 -> Feb 28)
    logged = await client.post(
        f"/api/v1/recurring-expenses/{internet_id}/log",
        json={},
        headers=headers,
    )
    assert logged.status_code == 200, logged.text
    body = logged.json()
    assert body["recurring_expense"]["last_logged_on"] == "2026-01-31"
    assert body["recurring_expense"]["next_due_date"] == "2026-02-28"
    assert body["expense"]["on"] == "2026-01-31"
    assert body["expense"]["label"] == "Fiber Internet"
    assert body["expense"]["amount_paise"] == 99_900
    assert body["expense"]["category_id"] == utilities["id"]
    assert body["expense"]["credit_card_id"] == card_id
    assert body["expense"]["source"] == "web"

    # Log with explicit date override (Feb 28 -> Mar 31, preserving day_of_month=31)
    logged_2 = await client.post(
        f"/api/v1/recurring-expenses/{internet_id}/log",
        json={"on": "2026-03-01"},
        headers=headers,
    )
    assert logged_2.status_code == 200, logged_2.text
    assert logged_2.json()["recurring_expense"]["last_logged_on"] == "2026-03-01"
    assert logged_2.json()["recurring_expense"]["next_due_date"] == "2026-03-31"
    assert logged_2.json()["expense"]["on"] == "2026-03-01"

    expenses_in_db = (await session.execute(select(Expense))).scalars().all()
    assert len(expenses_in_db) == 2

    actions = (
        await session.execute(
            select(ActivityEvent.action).where(ActivityEvent.entity_type == "recurring_expense")
        )
    ).scalars().all()
    assert "recurring_expense.created" in actions
    assert "recurring_expense.updated" in actions
    assert "recurring_expense.logged" in actions

    # Update nullable fields to null
    cleared = await client.patch(
        f"/api/v1/recurring-expenses/{internet_id}",
        json={"category_id": None, "credit_card_id": None, "note": None, "owner": None},
        headers=headers,
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["category_id"] is None
    assert cleared.json()["credit_card_id"] is None
    assert cleared.json()["note"] is None
    assert cleared.json()["owner"] is None

    # Delete permanently
    deleted = await client.delete(
        f"/api/v1/recurring-expenses/{rent_id}",
        headers=headers,
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json() == {"status": "removed"}

    final_list = await client.get("/api/v1/recurring-expenses")
    assert [r["id"] for r in final_list.json()] == [internet_id]


async def test_recurring_expenses_validation_and_household_isolation(
    client: AsyncClient, session: AsyncSession
) -> None:
    headers_a = await _register_with_csrf(
        client, household_name="Household A", email="house-a@example.com"
    )
    created = await client.post(
        "/api/v1/recurring-expenses",
        json={
            "label": "Water Bill",
            "amount_paise": 50_000,
            "cadence": "monthly",
            "day_of_month": 10,
            "next_due_date": "2026-05-10",
        },
        headers=headers_a,
    )
    assert created.status_code == 200, created.text
    item_id = created.json()["id"]

    # Validation errors
    bad_amount = await client.post(
        "/api/v1/recurring-expenses",
        json={
            "label": "Bad",
            "amount_paise": 0,
            "cadence": "monthly",
            "day_of_month": 10,
            "next_due_date": "2026-05-10",
        },
        headers=headers_a,
    )
    assert bad_amount.status_code == 422

    bad_day = await client.post(
        "/api/v1/recurring-expenses",
        json={
            "label": "Bad",
            "amount_paise": 100,
            "cadence": "monthly",
            "day_of_month": 32,
            "next_due_date": "2026-05-10",
        },
        headers=headers_a,
    )
    assert bad_day.status_code == 422

    bad_cadence = await client.post(
        "/api/v1/recurring-expenses",
        json={
            "label": "Bad",
            "amount_paise": 100,
            "cadence": "weekly",
            "day_of_month": 10,
            "next_due_date": "2026-05-10",
        },
        headers=headers_a,
    )
    assert bad_cadence.status_code == 422

    # Second household cannot see or mutate household A's recurring item
    other_hh = Household(name="Household B")
    session.add(other_hh)
    await session.flush()
    other_user = User(
        household_id=other_hh.id,
        email="house-b@example.com",
        name="Ravi",
        password_hash=hash_password(PASSWORD),
        role="owner",
    )
    session.add(other_user)
    await session.commit()

    await client.post("/api/v1/auth/logout", headers=headers_a)
    headers_b = await _login_with_csrf(client, "house-b@example.com", PASSWORD)

    assert (await client.get("/api/v1/recurring-expenses")).json() == []
    assert (
        await client.patch(
            f"/api/v1/recurring-expenses/{item_id}",
            json={"active": False},
            headers=headers_b,
        )
    ).status_code == 404
    assert (
        await client.post(
            f"/api/v1/recurring-expenses/{item_id}/log",
            headers=headers_b,
        )
    ).status_code == 404
    assert (
        await client.delete(
            f"/api/v1/recurring-expenses/{item_id}",
            headers=headers_b,
        )
    ).status_code == 404
