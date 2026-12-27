"""API/service tests for correcting accidental loan payments."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from wealthtracker.auth.passwords import hash_password
from wealthtracker.domain.dates import today_in
from wealthtracker.models import Household, User
from wealthtracker.schemas import LoanCreate
from wealthtracker.services import loans as loans_service
from wealthtracker.services.errors import NotFoundError

PASSWORD = "WealthLedger#2026"


async def register(client, email: str = "payments@example.com"):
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


async def create_loan(client, headers: dict[str, str], **overrides):
    payload = {
        "name": "Kotak 7L Loan",
        "type": "personal",
        "principal_paise": 1_000_000,
        "annual_rate_pct": "12",
        "tenure_months": 12,
        "first_due_on": "2026-01-05",
        "opening_paid_instalments": 9,
    }
    payload.update(overrides)
    response = await client.post("/api/v1/loans", json=payload, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def test_remove_latest_payments_restores_loan_and_schedule(client):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(client, headers)
    loan_id = loan["id"]
    schedule = (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json()
    assert [item["number"] for item in schedule] == [10, 11, 12]

    initial = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    first = await client.post(
        f"/api/v1/loans/{loan_id}/emi-paid", json={"on": "2026-01-05"}, headers=headers
    )
    assert first.status_code == 200, first.text
    after_first = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    second = await client.post(
        f"/api/v1/loans/{loan_id}/emi-paid", json={"on": "2026-02-05"}, headers=headers
    )
    assert second.status_code == 200, second.text
    after_second = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    payments = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    assert len(payments) == 2
    latest_id = payments[-1]["id"]

    # CSRF is still required for the new DELETE route.
    no_csrf = await client.delete(f"/api/v1/loans/{loan_id}/payments/{latest_id}")
    assert no_csrf.status_code == 403

    removed = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{latest_id}", headers=headers
    )
    assert removed.status_code == 200, removed.text
    restored = removed.json()
    assert restored["outstanding_principal_paise"] == after_first["outstanding_principal_paise"]
    assert restored["remaining_total_paise"] == after_first["remaining_total_paise"]
    assert restored["last_payment_on"] == "2026-01-05"
    assert restored["outstanding_principal_paise"] != after_second["outstanding_principal_paise"]
    remaining_payments = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    assert len(remaining_payments) == 1

    # The schedule rows are preserved; only payment records and balances change.
    restored_schedule = (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json()
    assert restored_schedule == schedule

    removed_first = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{remaining_payments[0]['id']}", headers=headers
    )
    assert removed_first.status_code == 200, removed_first.text
    restored_initial = removed_first.json()
    assert restored_initial["outstanding_principal_paise"] == initial["outstanding_principal_paise"]
    assert restored_initial["remaining_total_paise"] == initial["remaining_total_paise"]
    assert restored_initial["last_payment_on"] is None
    assert (await client.get(f"/api/v1/loans/{loan_id}/payments")).json() == []

    activity = (await client.get("/api/v1/activity")).json()
    removed_events = [event for event in activity if event["action"] == "loan.payment_removed"]
    assert len(removed_events) == 2
    assert all("Removed payment" in event["summary"] for event in removed_events)

    # With no payments left, term editing (including EMIs already paid) is unlocked again.
    edited = await client.patch(
        f"/api/v1/loans/{loan_id}",
        json={"opening_paid_instalments": 8},
        headers=headers,
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["opening_paid_instalments"] == 8


async def test_remove_final_payment_restores_from_zero_balance(client):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(
        client,
        headers,
        principal_paise=100_000,
        tenure_months=2,
        opening_paid_instalments=0,
    )
    loan_id = loan["id"]
    schedule = (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json()
    initial = (await client.get(f"/api/v1/loans/{loan_id}")).json()

    await client.post(f"/api/v1/loans/{loan_id}/emi-paid", headers=headers)
    after_first = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    await client.post(f"/api/v1/loans/{loan_id}/emi-paid", headers=headers)
    after_second = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    assert after_second["remaining_total_paise"] == 0
    assert after_second["outstanding_principal_paise"] == 0

    payments = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    removed = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{payments[-1]['id']}", headers=headers
    )
    assert removed.status_code == 200, removed.text
    restored = removed.json()
    assert restored["outstanding_principal_paise"] == after_first["outstanding_principal_paise"]
    assert restored["remaining_total_paise"] == after_first["remaining_total_paise"]
    assert restored["remaining_total_paise"] == schedule[1]["emi_paise"]

    removed_first = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{payments[0]['id']}", headers=headers
    )
    assert removed_first.status_code == 200, removed_first.text
    final = removed_first.json()
    assert final["outstanding_principal_paise"] == initial["outstanding_principal_paise"]
    assert final["remaining_total_paise"] == initial["remaining_total_paise"]


async def test_remove_regular_payment_after_prepayment_recast(client):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(
        client,
        headers,
        principal_paise=1_000_000,
        tenure_months=12,
        opening_paid_instalments=0,
    )
    loan_id = loan["id"]
    await client.post(
        f"/api/v1/loans/{loan_id}/payments",
        json={"amount_paise": 100_000, "on": "2026-01-05", "note": "first"},
        headers=headers,
    )
    prepay = await client.post(
        f"/api/v1/loans/{loan_id}/prepayments",
        json={"amount_paise": 200_000, "on": "2026-01-10", "mode": "reduce_tenure"},
        headers=headers,
    )
    assert prepay.status_code == 200, prepay.text
    after_prepay = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    schedule_after_prepay = (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json()
    await client.post(
        f"/api/v1/loans/{loan_id}/emi-paid", json={"on": "2026-02-05"}, headers=headers
    )
    payments = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    assert len(payments) == 3
    assert payments[-2]["is_prepayment"] is True
    assert payments[-1]["is_prepayment"] is False

    removed = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{payments[-1]['id']}", headers=headers
    )
    assert removed.status_code == 200, removed.text
    restored = removed.json()
    assert restored["outstanding_principal_paise"] == after_prepay["outstanding_principal_paise"]
    assert restored["remaining_total_paise"] == after_prepay["remaining_total_paise"]
    assert restored["emi_paise"] == after_prepay["emi_paise"]
    assert restored["tenure_months"] == after_prepay["tenure_months"]
    assert (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json() == schedule_after_prepay


async def test_remove_gold_loan_payment_replays_remaining_total(client):
    await register(client)
    headers = csrf(client)
    today = today_in("Asia/Kolkata")
    start = today - timedelta(days=120)
    loan = await create_loan(
        client,
        headers,
        name="Gold pledge",
        type="gold",
        principal_paise=500_000,
        annual_rate_pct="11",
        start_on=start.isoformat(),
        maturity_on=(start + timedelta(days=330)).isoformat(),
        tenure_months=0,
        opening_paid_instalments=0,
        first_due_on=None,
    )
    loan_id = loan["id"]
    first = await client.post(
        f"/api/v1/loans/{loan_id}/payments",
        json={"amount_paise": 100_000, "on": (today - timedelta(days=30)).isoformat()},
        headers=headers,
    )
    assert first.status_code == 200, first.text
    after_first = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    second = await client.post(
        f"/api/v1/loans/{loan_id}/payments",
        json={"amount_paise": 50_000, "on": (today - timedelta(days=10)).isoformat()},
        headers=headers,
    )
    assert second.status_code == 200, second.text
    after_second = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    assert after_second["outstanding_principal_paise"] != after_first["outstanding_principal_paise"]

    payments = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    removed = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{payments[-1]['id']}", headers=headers
    )
    assert removed.status_code == 200, removed.text
    restored = removed.json()
    assert restored["outstanding_principal_paise"] == after_first["outstanding_principal_paise"]
    assert restored["remaining_total_paise"] == after_first["remaining_total_paise"]
    assert restored["last_payment_on"] == (today - timedelta(days=30)).isoformat()


async def test_payment_removal_rejects_unsafe_cases(client):
    await register(client)
    headers = csrf(client)

    loan = await create_loan(client, headers, tenure_months=4, opening_paid_instalments=0)
    loan_id = loan["id"]
    await client.post(
        f"/api/v1/loans/{loan_id}/payments",
        json={"amount_paise": 100_000, "on": "2026-01-05"},
        headers=headers,
    )
    payments = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()

    # Closed loans reject payment removal.
    closed = await create_loan(client, headers, tenure_months=2, opening_paid_instalments=0)
    closed_id = closed["id"]
    await client.post(
        f"/api/v1/loans/{closed_id}/close",
        json={"on": "2026-01-05", "final_payment_paise": 100_000},
        headers=headers,
    )
    closed_payments = (await client.get(f"/api/v1/loans/{closed_id}/payments")).json()
    assert closed_payments
    closed_delete = await client.delete(
        f"/api/v1/loans/{closed_id}/payments/{closed_payments[0]['id']}", headers=headers
    )
    assert closed_delete.status_code == 400
    assert "closed loan" in closed_delete.json()["detail"]

    # Payment must belong to the loan in the URL.
    wrong_loan = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{closed_payments[0]['id']}", headers=headers
    )
    assert wrong_loan.status_code == 404

    # Prepayment-only alias rejects regular payments.
    alias_wrong = await client.delete(
        f"/api/v1/loans/{loan_id}/prepayments/{payments[0]['id']}", headers=headers
    )
    assert alias_wrong.status_code == 400
    assert "not a prepayment" in alias_wrong.json()["detail"]


async def test_payment_removal_service_is_household_scoped(session):
    session.add_all([Household(id=1, name="One"), Household(id=2, name="Two")])
    await session.flush()
    loan = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            name="Scoped loan",
            type="personal",
            principal_paise=100_000,
            annual_rate_pct="12",
            tenure_months=2,
            first_due_on=date(2026, 1, 5),
            opening_paid_instalments=0,
        ),
    )
    payment = await loans_service.mark_next_emi_paid(session, loan.id, household_id=1)
    with pytest.raises(NotFoundError):
        await loans_service.remove_loan_payment(session, loan.id, payment.id, 2)
    # Still present for the rightful household.
    assert len(await loans_service.list_payments(session, loan.id, 1)) == 1


async def test_remove_payment_after_reduce_emi_and_multiple_prepayments(client):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(
        client,
        headers,
        principal_paise=1_000_000,
        tenure_months=12,
        opening_paid_instalments=0,
    )
    loan_id = loan["id"]
    await client.post(
        f"/api/v1/loans/{loan_id}/payments",
        json={"amount_paise": 100_000, "on": "2026-01-05"},
        headers=headers,
    )
    first_recast = await client.post(
        f"/api/v1/loans/{loan_id}/prepayments",
        json={"amount_paise": 100_000, "on": "2026-01-10", "mode": "reduce_emi"},
        headers=headers,
    )
    assert first_recast.status_code == 200, first_recast.text
    second_recast = await client.post(
        f"/api/v1/loans/{loan_id}/prepayments",
        json={"amount_paise": 50_000, "on": "2026-01-15", "mode": "reduce_tenure"},
        headers=headers,
    )
    assert second_recast.status_code == 200, second_recast.text
    after_recasts = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    schedule_after_recasts = (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json()

    await client.post(
        f"/api/v1/loans/{loan_id}/emi-paid", json={"on": "2026-02-05"}, headers=headers
    )
    payments = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    assert len(payments) == 4
    assert [payment["is_prepayment"] for payment in payments] == [False, True, True, False]
    removed = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{payments[-1]['id']}", headers=headers
    )
    assert removed.status_code == 200, removed.text
    restored = removed.json()
    assert restored["outstanding_principal_paise"] == after_recasts["outstanding_principal_paise"]
    assert restored["remaining_total_paise"] == after_recasts["remaining_total_paise"]
    assert restored["emi_paise"] == after_recasts["emi_paise"]
    assert restored["tenure_months"] == after_recasts["tenure_months"]
    assert (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json() == schedule_after_recasts


async def test_remove_gold_prepayment_flagged_payment(client):
    await register(client)
    headers = csrf(client)
    today = today_in("Asia/Kolkata")
    start = today - timedelta(days=120)
    loan = await create_loan(
        client,
        headers,
        name="Gold prepayment",
        type="gold",
        principal_paise=500_000,
        annual_rate_pct="11",
        start_on=start.isoformat(),
        maturity_on=(start + timedelta(days=330)).isoformat(),
        tenure_months=0,
        first_due_on=None,
        opening_paid_instalments=0,
    )
    loan_id = loan["id"]
    initial = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    prepay = await client.post(
        f"/api/v1/loans/{loan_id}/prepayments",
        json={"amount_paise": 100_000, "on": (today - timedelta(days=30)).isoformat()},
        headers=headers,
    )
    assert prepay.status_code == 200, prepay.text
    payments = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    assert len(payments) == 1
    assert payments[0]["is_prepayment"] is True
    removed = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{payments[0]['id']}", headers=headers
    )
    assert removed.status_code == 200, removed.text
    restored = removed.json()
    assert restored["outstanding_principal_paise"] == initial["outstanding_principal_paise"]
    assert restored["remaining_total_paise"] == initial["remaining_total_paise"]


async def test_remove_bullet_payment_uses_principal_baseline(client):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(
        client,
        headers,
        name="Bullet loan",
        type="personal",
        principal_paise=250_000,
        annual_rate_pct="0",
        tenure_months=0,
        first_due_on=None,
        opening_paid_instalments=0,
    )
    loan_id = loan["id"]
    assert (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json() == []
    initial = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    assert initial["remaining_total_paise"] == 250_000
    paid = await client.post(
        f"/api/v1/loans/{loan_id}/payments",
        json={"amount_paise": 50_000, "on": "2026-01-05"},
        headers=headers,
    )
    assert paid.status_code == 200, paid.text
    after = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    assert after["remaining_total_paise"] == 200_000
    payments = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    removed = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{payments[0]['id']}", headers=headers
    )
    assert removed.status_code == 200, removed.text
    assert removed.json()["remaining_total_paise"] == 250_000
    assert removed.json()["outstanding_principal_paise"] == 250_000


async def test_remove_overpayment_clamped_to_zero_restores_initial(client):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(
        client,
        headers,
        principal_paise=100_000,
        tenure_months=2,
        opening_paid_instalments=0,
    )
    loan_id = loan["id"]
    initial = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    schedule = (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json()
    overpay = await client.post(
        f"/api/v1/loans/{loan_id}/payments",
        json={"amount_paise": 10_000_000, "on": "2026-01-05"},
        headers=headers,
    )
    assert overpay.status_code == 200, overpay.text
    after = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    assert after["outstanding_principal_paise"] == 0
    assert after["remaining_total_paise"] == 0
    payments = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    removed = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{payments[0]['id']}", headers=headers
    )
    assert removed.status_code == 200, removed.text
    restored = removed.json()
    assert restored["outstanding_principal_paise"] == initial["outstanding_principal_paise"]
    assert restored["remaining_total_paise"] == initial["remaining_total_paise"]
    assert (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json() == schedule


async def test_full_prepayment_with_later_regular_payment_can_be_reversed(client):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(
        client,
        headers,
        principal_paise=100_000,
        tenure_months=2,
        opening_paid_instalments=0,
    )
    loan_id = loan["id"]
    initial = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    initial_schedule = (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json()
    full = await client.post(
        f"/api/v1/loans/{loan_id}/prepayments",
        json={"amount_paise": 100_000, "on": "2026-01-05", "mode": "reduce_tenure"},
        headers=headers,
    )
    assert full.status_code == 200, full.text
    assert (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json() == []
    regular = await client.post(
        f"/api/v1/loans/{loan_id}/payments",
        json={"amount_paise": 5_000, "on": "2026-01-10"},
        headers=headers,
    )
    assert regular.status_code == 200, regular.text
    payments = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    assert len(payments) == 2

    # Reversing the full prepayment restores the original schedule and keeps the later payment.
    reversed_prepay = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{payments[0]['id']}", headers=headers
    )
    assert reversed_prepay.status_code == 200, reversed_prepay.text
    restored = reversed_prepay.json()
    assert (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json() == initial_schedule
    remaining_payments = (
        await client.get(f"/api/v1/loans/{loan_id}/payments")
    ).json()
    assert len(remaining_payments) == 1
    regular_after = remaining_payments[0]
    assert restored["outstanding_principal_paise"] == (
        initial["outstanding_principal_paise"] - regular_after["principal_paise"]
    )
    assert restored["remaining_total_paise"] == (
        initial["remaining_total_paise"] - regular_after["amount_paise"]
    )

    # Removing the later regular payment as well returns to the original baseline.
    removed_regular = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{regular_after['id']}", headers=headers
    )
    assert removed_regular.status_code == 200, removed_regular.text
    final = removed_regular.json()
    assert final["outstanding_principal_paise"] == initial["outstanding_principal_paise"]
    assert final["remaining_total_paise"] == initial["remaining_total_paise"]


async def test_payment_removal_http_tenant_isolation(client, session):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(client, headers, tenure_months=2, opening_paid_instalments=0)
    loan_id = loan["id"]
    await client.post(f"/api/v1/loans/{loan_id}/emi-paid", headers=headers)
    payments = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    assert len(payments) == 1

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
    other_headers = csrf(client)
    denied = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{payments[0]['id']}", headers=other_headers
    )
    assert denied.status_code == 404

    # Original household payment is untouched.
    await client.post(
        "/api/v1/auth/login", json={"email": "payments@example.com", "password": PASSWORD}
    )
    assert len((await client.get(f"/api/v1/loans/{loan_id}/payments")).json()) == 1
