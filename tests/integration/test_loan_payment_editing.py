"""Loan payment edit/reversal coverage: recasts, partial/extra, bullet, gold, audit, tenant."""

from __future__ import annotations

import copy
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from wealthtracker.auth.passwords import hash_password
from wealthtracker.domain.amortization import emi_amount
from wealthtracker.domain.dates import today_in
from wealthtracker.domain.gold_loan import gold_interest_paise
from wealthtracker.models import ActivityEvent, Household, LoanPayment, LoanScheduleItem, User
from wealthtracker.schemas import LoanCreate, LoanUpdate, PaymentCreate, PaymentUpdate, PrepaymentCreate
from wealthtracker.services import loans as loans_service
from wealthtracker.services.errors import DomainError, NotFoundError

PASSWORD = "WealthLedger#2026"


async def register(client, email: str = "edits@example.com"):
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
        "principal_paise": 1_200_000,
        "annual_rate_pct": "0",
        "tenure_months": 12,
        "first_due_on": "2026-01-05",
        "opening_paid_instalments": 0,
    }
    payload.update(overrides)
    response = await client.post("/api/v1/loans", json=payload, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def add_payment(client, headers, loan_id, amount, on, **extra):
    body = {"amount_paise": amount, "on": on, **extra}
    response = await client.post(f"/api/v1/loans/{loan_id}/payments", json=body, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def add_prepayment(client, headers, loan_id, amount, on, mode="reduce_tenure"):
    response = await client.post(
        f"/api/v1/loans/{loan_id}/prepayments",
        json={"amount_paise": amount, "on": on, "mode": mode},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_edit_and_delete_older_regular_payment_api(client):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(client, headers)
    loan_id = loan["id"]
    schedule = (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json()
    first = await add_payment(client, headers, loan_id, 100_000, "2026-01-05")
    second = await add_payment(client, headers, loan_id, 100_000, "2026-02-05", mode="UPI")

    # CSRF is required for PATCH as well.
    no_csrf = await client.patch(
        f"/api/v1/loans/{loan_id}/payments/{first['id']}",
        json={"amount_paise": 150_000},
    )
    assert no_csrf.status_code == 403

    future = (today_in("Asia/Kolkata") + timedelta(days=1)).isoformat()
    for body, detail in [
        ({"on": future}, "future"),
        ({"amount_paise": 0}, "positive"),
        ({"on": "2026-02-06"}, "after the next payment date"),
        ({"principal_paise": 100}, "provided together"),
        (
            {"principal_paise": 100, "interest_paise": 100},
            "must equal amount_paise",
        ),
    ]:
        response = await client.patch(
            f"/api/v1/loans/{loan_id}/payments/{first['id']}", json=body, headers=headers
        )
        assert response.status_code == 400, response.text
        assert detail in response.json()["detail"]

    edited = await client.patch(
        f"/api/v1/loans/{loan_id}/payments/{first['id']}",
        json={
            "amount_paise": 200_000,
            "note": "Corrected amount",
            "mode": "Bank transfer",
        },
        headers=headers,
    )
    assert edited.status_code == 200, edited.text
    edited_body = edited.json()
    assert edited_body["amount_paise"] == 200_000
    assert edited_body["principal_paise"] == 200_000
    assert edited_body["interest_paise"] == 0
    assert edited_body["note"] == "Corrected amount"
    assert edited_body["mode"] == "Bank transfer"

    # Later payment's date can be moved later, but not before the earlier one.
    before_prev = await client.patch(
        f"/api/v1/loans/{loan_id}/payments/{second['id']}",
        json={"on": "2026-01-04"},
        headers=headers,
    )
    assert before_prev.status_code == 400
    assert "before the previous payment date" in before_prev.json()["detail"]
    moved = await client.patch(
        f"/api/v1/loans/{loan_id}/payments/{second['id']}",
        json={"on": "2026-03-05"},
        headers=headers,
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["on"] == "2026-03-05"

    after = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    assert after["outstanding_principal_paise"] == 900_000
    assert after["remaining_total_paise"] == 900_000
    assert (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json() == schedule

    # Deleting an older payment keeps later history and recalculates from baseline.
    removed = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{first['id']}", headers=headers
    )
    assert removed.status_code == 200, removed.text
    restored = removed.json()
    assert restored["outstanding_principal_paise"] == 1_100_000
    assert restored["remaining_total_paise"] == 1_100_000
    payments = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    assert [payment["id"] for payment in payments] == [second["id"]]
    assert (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json() == schedule

    activity = (await client.get("/api/v1/activity?limit=100")).json()
    assert any(
        event["action"] == "loan.payment_updated"
        and "updated" in event["summary"]
        for event in activity
    )
    assert sum(event["action"] == "loan.payment_removed" for event in activity) == 1

    # Patching a payment on another/nonexistent loan is 404.
    missing = await client.patch(
        f"/api/v1/loans/{loan_id}/payments/999999",
        json={"amount_paise": 1_000},
        headers=headers,
    )
    assert missing.status_code == 404


async def test_edit_extra_and_partial_payments_recalculates_split(client):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(
        client,
        headers,
        principal_paise=1_200_000,
        annual_rate_pct="12",
        tenure_months=12,
    )
    loan_id = loan["id"]
    schedule = (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json()
    emi = schedule[0]["emi_paise"]
    partial_amount = emi // 2
    first = await add_payment(client, headers, loan_id, partial_amount, "2026-01-03")
    partial_payments = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    assert partial_payments[0]["principal_paise"] + partial_payments[0]["interest_paise"] == partial_amount
    assert partial_payments[0]["principal_paise"] < schedule[0]["principal_paise"]

    # Edit the partial payment to the full scheduled EMI: split becomes the scheduled split.
    full = await client.patch(
        f"/api/v1/loans/{loan_id}/payments/{first['id']}",
        json={"amount_paise": emi},
        headers=headers,
    )
    assert full.status_code == 200, full.text
    assert full.json()["principal_paise"] == schedule[0]["principal_paise"]
    assert full.json()["interest_paise"] == schedule[0]["interest_paise"]
    after_full = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    assert after_full["outstanding_principal_paise"] == (
        1_200_000 - schedule[0]["principal_paise"]
    )

    # An extra payment above the next scheduled EMI puts the excess into principal.
    second = await add_payment(client, headers, loan_id, schedule[1]["emi_paise"] + 50_000, "2026-02-05")
    extra_payments = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    extra = next(payment for payment in extra_payments if payment["id"] == second["id"])
    assert extra["interest_paise"] == schedule[1]["interest_paise"]
    assert extra["principal_paise"] == schedule[1]["emi_paise"] + 50_000 - schedule[1]["interest_paise"]

    # Re-edit payment 1 to a larger extra payment; payment 2 split is replayed too.
    up = await client.patch(
        f"/api/v1/loans/{loan_id}/payments/{first['id']}",
        json={"amount_paise": emi + 30_000},
        headers=headers,
    )
    assert up.status_code == 200, up.text
    payments_after = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    replayed_first = next(p for p in payments_after if p["id"] == first["id"])
    replayed_second = next(p for p in payments_after if p["id"] == second["id"])
    expected_first_principal = schedule[0]["principal_paise"] + 30_000
    expected_second_principal = schedule[1]["principal_paise"] + 50_000
    assert replayed_first["amount_paise"] == emi + 30_000
    assert replayed_first["principal_paise"] == expected_first_principal
    assert replayed_first["interest_paise"] == schedule[0]["interest_paise"]
    assert replayed_second["principal_paise"] == expected_second_principal
    assert replayed_second["interest_paise"] == schedule[1]["interest_paise"]
    loan_after = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    assert loan_after["outstanding_principal_paise"] == (
        1_200_000 - expected_first_principal - expected_second_principal
    )
    initial_remaining = sum(line["emi_paise"] for line in schedule)
    assert loan_after["remaining_total_paise"] == (
        initial_remaining
        - (emi + 30_000)
        - (schedule[1]["emi_paise"] + 50_000)
    )


async def test_prepayment_recast_snapshot_edit_and_reversal(client, session):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(client, headers)
    loan_id = loan["id"]
    original_schedule = (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json()
    await add_payment(client, headers, loan_id, 100_000, "2026-01-05")
    prepay_a = await add_prepayment(
        client, headers, loan_id, 200_000, "2026-01-10", "reduce_tenure"
    )
    prepay_b = await add_prepayment(
        client, headers, loan_id, 50_000, "2026-01-15", "reduce_emi"
    )
    after_b = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    assert after_b["tenure_months"] == 11
    assert after_b["emi_paise"] == 94_444

    stored_a = await session.get(LoanPayment, prepay_a["id"])
    stored_b = await session.get(LoanPayment, prepay_b["id"])
    assert stored_a is not None and stored_b is not None
    assert stored_a.recast_snapshot is not None
    assert stored_b.recast_snapshot is not None
    assert stored_a.recast_snapshot["tenure_months"] == 12
    assert stored_a.recast_snapshot["emi_paise"] == 100_000
    assert len(stored_a.recast_snapshot["schedule"]) == 12
    assert stored_b.recast_snapshot["tenure_months"] == 10
    assert stored_b.recast_snapshot["emi_paise"] == 100_000

    regular_after = await add_payment(client, headers, loan_id, 94_444, "2026-01-20")

    # Edit the earlier prepayment amount/mode: recast snapshot and schedule are recomputed.
    edited_prepay = await client.patch(
        f"/api/v1/loans/{loan_id}/payments/{prepay_a['id']}",
        json={"amount_paise": 100_000, "mode": "reduce_emi"},
        headers=headers,
    )
    assert edited_prepay.status_code == 200, edited_prepay.text
    edited_body = edited_prepay.json()
    assert edited_body["amount_paise"] == 100_000
    assert edited_body["principal_paise"] == 100_000
    assert edited_body["interest_paise"] == 0
    assert edited_body["mode"] == "reduce_emi"
    await session.refresh(stored_a)
    assert stored_a.recast_snapshot is not None
    assert stored_a.recast_snapshot["tenure_months"] == 12
    assert stored_a.recast_snapshot["schedule"][0]["number"] == 1
    mid = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    # Both prepayments remain: A (100k reduce-EMI) then B (50k reduce-EMI on the new term).
    assert mid["emi_paise"] == int(emi_amount(950_000, Decimal("0"), 12))
    assert mid["tenure_months"] == 13
    assert mid["outstanding_principal_paise"] == 855_556

    # Invalid prepayment edits are rejected without changing stored state.
    for body, detail in [
        ({"amount_paise": 2_000_000}, "cannot exceed outstanding principal"),
        ({"mode": "bogus"}, "prepayment mode"),
        ({"principal_paise": 1}, "cannot be edited directly"),
        ({"fees_paise": 100}, "do not support fees_paise"),
        ({"on": "2026-01-21"}, "after the next payment date"),
    ]:
        bad = await client.patch(
            f"/api/v1/loans/{loan_id}/payments/{prepay_a['id']}",
            json=body,
            headers=headers,
        )
        assert bad.status_code == 400, bad.text
        assert detail in bad.json()["detail"]
    assert (await client.get(f"/api/v1/loans/{loan_id}")).json() == mid

    # Prepayment-only alias edits the prepayment and rejects regular payments.
    alias_edit = await client.patch(
        f"/api/v1/loans/{loan_id}/prepayments/{prepay_a['id']}",
        json={"amount_paise": 100_000, "mode": "reduce_emi"},
        headers=headers,
    )
    assert alias_edit.status_code == 200
    alias_wrong = await client.patch(
        f"/api/v1/loans/{loan_id}/prepayments/{regular_after['id']}",
        json={"amount_paise": 1_000},
        headers=headers,
    )
    assert alias_wrong.status_code == 400
    assert "not a prepayment" in alias_wrong.json()["detail"]

    # Remove the earlier prepayment A: history replays from original terms without A.
    removed_a = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{prepay_a['id']}", headers=headers
    )
    assert removed_a.status_code == 200, removed_a.text
    after_remove_a = removed_a.json()
    expected_emi_without_a = int(emi_amount(1_050_000, Decimal("0"), 11))
    assert after_remove_a["emi_paise"] == expected_emi_without_a
    assert after_remove_a["tenure_months"] == 12
    assert after_remove_a["outstanding_principal_paise"] == 955_556
    assert after_remove_a["remaining_total_paise"] == 955_556
    schedule_without_a = (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json()
    assert [line["number"] for line in schedule_without_a] == list(range(2, 13))
    await session.refresh(stored_b)
    assert stored_b.recast_snapshot is not None
    assert stored_b.recast_snapshot["tenure_months"] == 12
    assert stored_b.recast_snapshot["emi_paise"] == 100_000
    assert stored_b.recast_snapshot["outstanding_principal_paise"] == 1_100_000

    # Remove the remaining prepayment B: original schedule/EMI/tenure return.
    removed_b = await client.delete(
        f"/api/v1/loans/{loan_id}/prepayments/{prepay_b['id']}", headers=headers
    )
    assert removed_b.status_code == 200, removed_b.text
    after_remove_b = removed_b.json()
    assert after_remove_b["emi_paise"] == 100_000
    assert after_remove_b["tenure_months"] == 12
    assert (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json() == original_schedule
    payments = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    assert len(payments) == 2
    expected_outstanding = 1_200_000 - sum(p["principal_paise"] for p in payments)
    assert after_remove_b["outstanding_principal_paise"] == expected_outstanding
    assert after_remove_b["remaining_total_paise"] == 1_200_000 - sum(
        p["amount_paise"] for p in payments
    )

    activity = (await client.get("/api/v1/activity?limit=100")).json()
    assert sum(e["action"] == "loan.payment_updated" for e in activity) >= 2
    assert sum(e["action"] == "loan.payment_removed" for e in activity) == 2
    assert sum(e["action"] == "loan.prepayment_reversed" for e in activity) == 2


async def test_prepayment_full_reversal_keeps_later_payment(client):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(
        client,
        headers,
        principal_paise=100_000,
        tenure_months=2,
        first_due_on="2026-01-05",
    )
    loan_id = loan["id"]
    initial = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    original_schedule = (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json()
    await add_prepayment(client, headers, loan_id, 100_000, "2026-01-05", "reduce_tenure")
    await add_payment(client, headers, loan_id, 50_000, "2026-01-10")
    payments = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    reversed_resp = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{payments[0]['id']}", headers=headers
    )
    assert reversed_resp.status_code == 200, reversed_resp.text
    assert (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json() == original_schedule
    remaining_payments = (
        await client.get(f"/api/v1/loans/{loan_id}/payments")
    ).json()
    assert len(remaining_payments) == 1
    regular = remaining_payments[0]
    # The later 50,000 payment is replayed against the restored first schedule line.
    assert regular["amount_paise"] == 50_000
    assert regular["principal_paise"] + regular["interest_paise"] == 50_000
    restored = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    assert restored["outstanding_principal_paise"] == (
        initial["outstanding_principal_paise"] - regular["principal_paise"]
    )
    assert restored["remaining_total_paise"] == initial["remaining_total_paise"] - 50_000


async def test_bullet_loan_payment_and_prepayment_edit_delete(client):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(
        client,
        headers,
        name="Bullet loan",
        principal_paise=250_000,
        tenure_months=0,
        first_due_on=None,
    )
    loan_id = loan["id"]
    assert (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json() == []
    first = await add_payment(client, headers, loan_id, 50_000, "2026-01-05")
    second = await add_payment(client, headers, loan_id, 60_000, "2026-01-10")
    prepay = await add_prepayment(client, headers, loan_id, 40_000, "2026-01-15")
    after_all = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    assert after_all["outstanding_principal_paise"] == 100_000
    assert after_all["remaining_total_paise"] == 100_000

    edited = await client.patch(
        f"/api/v1/loans/{loan_id}/payments/{prepay['id']}",
        json={"amount_paise": 30_000, "note": "Adjusted prepayment"},
        headers=headers,
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["amount_paise"] == 30_000
    assert edited.json()["principal_paise"] == 30_000
    after_edit = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    assert after_edit["outstanding_principal_paise"] == 110_000
    assert after_edit["remaining_total_paise"] == 110_000

    removed_prepay = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{prepay['id']}", headers=headers
    )
    assert removed_prepay.status_code == 200, removed_prepay.text
    assert removed_prepay.json()["outstanding_principal_paise"] == 140_000
    assert removed_prepay.json()["remaining_total_paise"] == 140_000

    # Remove an older regular payment: only the later payment remains.
    removed_first = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{first['id']}", headers=headers
    )
    assert removed_first.status_code == 200, removed_first.text
    final = removed_first.json()
    assert final["outstanding_principal_paise"] == 190_000
    assert final["remaining_total_paise"] == 190_000
    payments = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    assert [payment["id"] for payment in payments] == [second["id"]]


async def test_gold_loan_edit_and_delete_replays_interest(client):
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
        tenure_months=0,
        first_due_on=None,
        start_on=start.isoformat(),
        maturity_on=(start + timedelta(days=330)).isoformat(),
    )
    loan_id = loan["id"]
    first_on = today - timedelta(days=90)
    second_on = today - timedelta(days=30)
    first = await add_payment(client, headers, loan_id, 100_000, first_on.isoformat())
    await add_payment(client, headers, loan_id, 50_000, second_on.isoformat())
    await add_payment(client, headers, loan_id, 25_000, (today - timedelta(days=10)).isoformat())

    # Delete the earliest gold payment; later payments replay interest from the pledge date.
    removed = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{first['id']}", headers=headers
    )
    assert removed.status_code == 200, removed.text
    payments = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    assert [p["on"] for p in payments] == [
        second_on.isoformat(),
        (today - timedelta(days=10)).isoformat(),
    ]
    # Replay manually: payment on second_on clears 90 days of interest on 500,000.
    interest_due = gold_interest_paise(500_000, "11", 90)
    interest_part = min(50_000, interest_due)
    principal_after = 500_000 - (50_000 - interest_part)
    assert payments[0]["interest_paise"] == interest_part
    assert payments[0]["principal_paise"] == 50_000 - interest_part
    # Then 20 days later, 25,000 clears accrued interest on the remaining principal.
    interest_due -= interest_part
    interest_due += gold_interest_paise(principal_after, "11", 20)
    second_interest = min(25_000, interest_due)
    second_principal = 25_000 - second_interest
    final_principal = principal_after - second_principal
    assert payments[1]["interest_paise"] == second_interest
    assert payments[1]["principal_paise"] == second_principal
    loan_after = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    assert loan_after["outstanding_principal_paise"] == final_principal
    assert loan_after["remaining_total_paise"] == final_principal + gold_interest_paise(
        final_principal, "11", 10
    )

    # Edit the earlier remaining gold payment date/amount; later allocations replay again.
    edited = await client.patch(
        f"/api/v1/loans/{loan_id}/payments/{payments[0]['id']}",
        json={"on": (today - timedelta(days=40)).isoformat(), "amount_paise": 60_000},
        headers=headers,
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["amount_paise"] == 60_000
    assert edited.json()["principal_paise"] + edited.json()["interest_paise"] == 60_000
    assert edited.json()["on"] == (today - timedelta(days=40)).isoformat()
    loan_edited = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    remaining = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    assert loan_edited["outstanding_principal_paise"] == (
        500_000 - sum(p["principal_paise"] for p in remaining)
    )

    # Validation: future dates, dates before start, over-total, direct split edits.
    for body, detail in [
        ({"on": (today + timedelta(days=1)).isoformat()}, "future"),
        ({"on": (start - timedelta(days=1)).isoformat()}, "loan start date"),
        ({"amount_paise": 50_000_000}, "cannot exceed total outstanding"),
        ({"principal_paise": 100}, "cannot be set directly"),
        ({"fees_paise": -1}, "cannot be negative"),
    ]:
        bad = await client.patch(
            f"/api/v1/loans/{loan_id}/payments/{payments[0]['id']}",
            json=body,
            headers=headers,
        )
        assert bad.status_code == 400, bad.text
        assert detail in bad.json()["detail"], bad.json()["detail"]

    # Gold prepayment-flagged payment can be edited/reversed via prepayment alias.
    prepay_on = (today - timedelta(days=5)).isoformat()
    prepay = await add_prepayment(client, headers, loan_id, 10_000, prepay_on)
    alias_edit = await client.patch(
        f"/api/v1/loans/{loan_id}/prepayments/{prepay['id']}",
        json={"amount_paise": 12_000, "note": "Gold part payment"},
        headers=headers,
    )
    assert alias_edit.status_code == 200, alias_edit.text
    assert alias_edit.json()["amount_paise"] == 12_000
    alias_delete = await client.delete(
        f"/api/v1/loans/{loan_id}/prepayments/{prepay['id']}", headers=headers
    )
    assert alias_delete.status_code == 200, alias_delete.text


async def test_payment_edit_eligibility_tenant_and_audit(client, session):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(client, headers, tenure_months=2)
    loan_id = loan["id"]
    payment = await add_payment(client, headers, loan_id, 50_000, "2026-01-05")

    # Closed loans reject edits.
    closed = await create_loan(client, headers, tenure_months=2)
    closed_id = closed["id"]
    await add_payment(client, headers, closed_id, 10_000, "2026-01-05")
    await client.post(
        f"/api/v1/loans/{closed_id}/close",
        json={"on": "2026-01-06", "final_payment_paise": 10_000},
        headers=headers,
    )
    closed_payment = (await client.get(f"/api/v1/loans/{closed_id}/payments")).json()[0]
    closed_edit = await client.patch(
        f"/api/v1/loans/{closed_id}/payments/{closed_payment['id']}",
        json={"note": "no"},
        headers=headers,
    )
    assert closed_edit.status_code == 400
    assert "closed loan" in closed_edit.json()["detail"]

    # Empty body and null financial fields are rejected.
    empty = await client.patch(
        f"/api/v1/loans/{loan_id}/payments/{payment['id']}", json={}, headers=headers
    )
    assert empty.status_code == 400
    null_amount = await client.patch(
        f"/api/v1/loans/{loan_id}/payments/{payment['id']}",
        json={"amount_paise": None},
        headers=headers,
    )
    assert null_amount.status_code == 400

    # Another household receives 404 and cannot change the payment.
    other_household = Household(name="Other household")
    session.add(other_household)
    await session.flush()
    session.add(
        User(
            household_id=other_household.id,
            email="other-edit@example.com",
            name="Other",
            password_hash=hash_password(PASSWORD),
            role="owner",
        )
    )
    await session.commit()
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": "other-edit@example.com", "password": PASSWORD},
    )
    assert login.status_code == 200
    other_headers = csrf(client)
    denied = await client.patch(
        f"/api/v1/loans/{loan_id}/payments/{payment['id']}",
        json={"amount_paise": 1_000},
        headers=other_headers,
    )
    assert denied.status_code == 404
    denied_delete = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{payment['id']}", headers=other_headers
    )
    assert denied_delete.status_code == 404

    await client.post(
        "/api/v1/auth/login",
        json={"email": "edits@example.com", "password": PASSWORD},
    )
    original_headers = csrf(client)
    unchanged = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    assert unchanged[0]["amount_paise"] == 50_000

    # Editing records a loan.payment_updated audit row attributed to the actor/source.
    edited = await client.patch(
        f"/api/v1/loans/{loan_id}/payments/{payment['id']}",
        json={"amount_paise": 60_000, "note": "Updated"},
        headers=original_headers,
    )
    assert edited.status_code == 200, edited.text
    activity = (await client.get("/api/v1/activity?limit=100")).json()
    updated_events = [e for e in activity if e["action"] == "loan.payment_updated"]
    assert len(updated_events) == 1
    assert "updated" in updated_events[0]["summary"].lower()


async def test_editing_terms_after_all_payments_removed_updates_base(client):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(client, headers, tenure_months=4)
    loan_id = loan["id"]
    payment = await add_payment(client, headers, loan_id, 50_000, "2026-01-05")
    removable = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{payment['id']}", headers=headers
    )
    assert removable.status_code == 200
    edited = await client.patch(
        f"/api/v1/loans/{loan_id}",
        json={"principal_paise": 800_000, "tenure_months": 8, "annual_rate_pct": "0"},
        headers=headers,
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["tenure_months"] == 8
    # New payment after the term rewrite must replay against the edited base terms.
    await add_payment(client, headers, loan_id, 100_000, "2026-02-05")
    await add_prepayment(client, headers, loan_id, 100_000, "2026-02-10")
    payments = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    removed = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{payments[1]['id']}", headers=headers
    )
    assert removed.status_code == 200, removed.text
    assert removed.json()["outstanding_principal_paise"] == 700_000


async def test_regular_service_legacy_and_household_scope(session):
    session.add_all([Household(id=1, name="One"), Household(id=2, name="Two")])
    await session.flush()
    loan = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            name="Scoped loan",
            type="personal",
            principal_paise=1_200_000,
            annual_rate_pct="0",
            tenure_months=12,
            first_due_on=date(2026, 1, 5),
            opening_paid_instalments=0,
        ),
    )
    payment = await loans_service.mark_next_emi_paid(
        session, loan.id, on=date(2026, 1, 5), household_id=1
    )
    with pytest.raises(NotFoundError):
        await loans_service.update_loan_payment(
            session, loan.id, payment.id, 2, PaymentUpdate(note="no")
        )
    with pytest.raises(NotFoundError):
        await loans_service.update_loan_payment(
            session, loan.id, 99999, 1, PaymentUpdate(note="no")
        )

    # A prepayment without a recast snapshot is legacy: reversal/edit is blocked safely.
    prepay = await loans_service.record_prepayment(
        session,
        loan.id,
        PrepaymentCreate(
            amount_paise=100_000, on=date(2026, 1, 10), mode="reduce_tenure"
        ),
        household_id=1,
    )
    prepay.recast_snapshot = None
    await session.commit()
    with pytest.raises(DomainError, match="recast snapshots"):
        await loans_service.remove_loan_payment(session, loan.id, prepay.id, 1)
    with pytest.raises(DomainError, match="recast snapshots"):
        await loans_service.update_loan_payment(
            session,
            loan.id,
            payment.id,
            1,
            PaymentUpdate(amount_paise=200_000),
        )
    # Latest regular payment removal still uses the legacy baseline fallback.
    latest_regular = await loans_service.record_payment(
        session,
        loan.id,
        PaymentCreate(amount_paise=100_000, on=date(2026, 1, 20)),
        household_id=1,
    )
    await loans_service.remove_loan_payment(session, loan.id, latest_regular.id, 1)
    remaining = await loans_service.list_payments(session, loan.id, 1)
    assert [entry.id for entry in remaining] == [payment.id, prepay.id]

    # Create a fresh scheduled loan and verify base terms update on term edit.
    fresh = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            name="Fresh",
            type="personal",
            principal_paise=1_200_000,
            annual_rate_pct="0",
            tenure_months=12,
            opening_paid_instalments=0,
        ),
    )
    updated = await loans_service.update_loan(
        session, fresh.id, 1, LoanUpdate(tenure_months=6, principal_paise=600_000)
    )
    assert updated.base_tenure_months == 6
    assert updated.base_emi_paise == 100_000
    rows = list(
        (
            await session.execute(
                select(LoanPayment).where(LoanPayment.loan_id == fresh.id)
            )
        )
        .scalars()
        .all()
    )
    assert rows == []


async def test_export_import_preserves_recast_snapshot_for_reversal(client):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(client, headers)
    loan_id = loan["id"]
    original_schedule = (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json()
    await add_payment(client, headers, loan_id, 100_000, "2026-01-05")
    await add_prepayment(client, headers, loan_id, 200_000, "2026-01-10", "reduce_tenure")

    backup_response = await client.get("/api/v1/export")
    assert backup_response.status_code == 200, backup_response.text
    backup = backup_response.json()
    exported_loan = backup["loans"][0]
    assert exported_loan["base_tenure_months"] == 12
    assert exported_loan["base_emi_paise"] == 100_000
    exported_prepay = next(
        p for p in exported_loan["payments"] if p["is_prepayment"]
    )
    assert exported_prepay["recast_snapshot"]["tenure_months"] == 12
    assert len(exported_prepay["recast_snapshot"]["schedule"]) == 12

    imported = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=backup, headers=headers
    )
    assert imported.status_code == 200, imported.text
    restored_loans = (await client.get("/api/v1/loans?status=all")).json()
    restored_loan = next(item for item in restored_loans if item["name"] == loan["name"])
    restored_payments = (
        await client.get(f"/api/v1/loans/{restored_loan['id']}/payments")
    ).json()
    restored_prepay = next(p for p in restored_payments if p["is_prepayment"])
    removed = await client.delete(
        f"/api/v1/loans/{restored_loan['id']}/payments/{restored_prepay['id']}",
        headers=headers,
    )
    assert removed.status_code == 200, removed.text
    assert (await client.get(f"/api/v1/loans/{restored_loan['id']}/schedule")).json() == original_schedule
    assert removed.json()["tenure_months"] == 12
    assert removed.json()["emi_paise"] == 100_000


async def test_explicit_split_survives_unrelated_replay_and_patch(client, session):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(
        client,
        headers,
        principal_paise=1_200_000,
        annual_rate_pct="12",
        tenure_months=12,
    )
    loan_id = loan["id"]
    schedule = (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json()
    initial_remaining = sum(line["emi_paise"] for line in schedule)

    first_response = await client.post(
        f"/api/v1/loans/{loan_id}/payments",
        json={
            "amount_paise": 100_000,
            "on": "2026-01-03",
            "principal_paise": 80_000,
            "interest_paise": 20_000,
            "note": "Bank-advised split",
        },
        headers=headers,
    )
    assert first_response.status_code == 200, first_response.text
    first = first_response.json()
    stored = await session.get(LoanPayment, first["id"])
    assert stored is not None and stored.split_explicit is True
    first_payments = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    assert first_payments[0]["principal_paise"] == 80_000
    assert first_payments[0]["interest_paise"] == 20_000
    assert first_payments[0]["split_explicit"] is True

    second = await add_payment(client, headers, loan_id, 150_000, "2026-02-03")
    second_payment = next(
        p for p in (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
        if p["id"] == second["id"]
    )
    assert second_payment["split_explicit"] is False

    # Editing the later payment (amount/date/note) must not rewrite the explicit split.
    patched_second = await client.patch(
        f"/api/v1/loans/{loan_id}/payments/{second['id']}",
        json={"amount_paise": 160_000, "on": "2026-02-10", "note": "Later correction"},
        headers=headers,
    )
    assert patched_second.status_code == 200, patched_second.text
    expected_second_principal = 160_000 - schedule[1]["interest_paise"]
    assert patched_second.json()["principal_paise"] == expected_second_principal
    assert patched_second.json()["interest_paise"] == schedule[1]["interest_paise"]
    payments = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    preserved = next(p for p in payments if p["id"] == first["id"])
    assert preserved["principal_paise"] == 80_000
    assert preserved["interest_paise"] == 20_000
    assert preserved["split_explicit"] is True
    loan_mid = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    assert loan_mid["outstanding_principal_paise"] == (
        1_200_000 - 80_000 - expected_second_principal
    )
    assert loan_mid["remaining_total_paise"] == (
        initial_remaining - 100_000 - 160_000
    )

    # Deleting the later payment preserves the untouched explicit split and balances.
    removed = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{second['id']}", headers=headers
    )
    assert removed.status_code == 200, removed.text
    after_delete = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    assert after_delete[0]["principal_paise"] == 80_000
    assert after_delete[0]["interest_paise"] == 20_000
    assert after_delete[0]["split_explicit"] is True
    assert removed.json()["outstanding_principal_paise"] == 1_120_000
    assert removed.json()["remaining_total_paise"] == initial_remaining - 100_000
    assert (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json() == schedule

    # PATCH with a new manual split persists and is marked explicit.
    patch_split = await client.patch(
        f"/api/v1/loans/{loan_id}/payments/{first['id']}",
        json={"principal_paise": 70_000, "interest_paise": 30_000},
        headers=headers,
    )
    assert patch_split.status_code == 200, patch_split.text
    assert patch_split.json()["principal_paise"] == 70_000
    assert patch_split.json()["interest_paise"] == 30_000
    assert patch_split.json()["split_explicit"] is True
    assert (await client.get(f"/api/v1/loans/{loan_id}")).json()[
        "outstanding_principal_paise"
    ] == 1_130_000

    # Date-only edit keeps the explicit split; a later payment edit/delete also keeps it.
    moved = await client.patch(
        f"/api/v1/loans/{loan_id}/payments/{first['id']}",
        json={"on": "2026-01-04"},
        headers=headers,
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["principal_paise"] == 70_000
    assert moved.json()["interest_paise"] == 30_000
    assert moved.json()["split_explicit"] is True
    third = await add_payment(client, headers, loan_id, 50_000, "2026-03-04")
    edited_third = await client.patch(
        f"/api/v1/loans/{loan_id}/payments/{third['id']}",
        json={"note": "unrelated"},
        headers=headers,
    )
    assert edited_third.status_code == 200, edited_third.text
    assert (
        next(
            p
            for p in (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
            if p["id"] == first["id"]
        )["principal_paise"]
        == 70_000
    )
    deleted_third = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{third['id']}", headers=headers
    )
    assert deleted_third.status_code == 200, deleted_third.text
    assert deleted_third.json()["outstanding_principal_paise"] == 1_130_000

    # Changing an explicit payment's amount without a new split clears the marker and
    # deterministically derives a fresh auto split for the schedule line.
    amount_edit = await client.patch(
        f"/api/v1/loans/{loan_id}/payments/{first['id']}",
        json={"amount_paise": 120_000},
        headers=headers,
    )
    assert amount_edit.status_code == 200, amount_edit.text
    assert amount_edit.json()["split_explicit"] is False
    assert amount_edit.json()["interest_paise"] == schedule[0]["interest_paise"]
    assert amount_edit.json()["principal_paise"] == (
        120_000 - schedule[0]["interest_paise"]
    )


async def test_invalid_and_conflicting_explicit_splits_rejected(client):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(
        client,
        headers,
        principal_paise=1_200_000,
        annual_rate_pct="12",
        tenure_months=12,
    )
    loan_id = loan["id"]

    create_cases = [
        (
            {"amount_paise": 100_000, "principal_paise": 90_000, "interest_paise": 20_000},
            "must equal amount_paise",
        ),
        ({"amount_paise": 100_000, "principal_paise": 100_000}, "provided together"),
        (
            {"amount_paise": 100_000, "principal_paise": 90_000, "interest_paise": -10_000},
            "cannot be negative",
        ),
        (
            {
                "amount_paise": 2_000_000,
                "principal_paise": 2_000_000,
                "interest_paise": 0,
            },
            "cannot exceed outstanding principal",
        ),
    ]
    for payload, detail in create_cases:
        response = await client.post(
            f"/api/v1/loans/{loan_id}/payments", json=payload, headers=headers
        )
        assert response.status_code == 400, response.text
        assert detail in response.json()["detail"], response.json()["detail"]

    first = await add_payment(client, headers, loan_id, 10_000, "2026-01-03")
    await add_prepayment(client, headers, loan_id, 50_000, "2026-01-10")
    before = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    payments_before = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()

    patch_cases = [
        (
            {"principal_paise": 9_000},
            "provided together",
        ),
        (
            {"principal_paise": 60_000, "interest_paise": 50_000},
            "must equal amount_paise",
        ),
        (
            {"amount_paise": 100_000, "principal_paise": 90_000, "interest_paise": -10_000},
            "cannot be negative",
        ),
        (
            {
                "amount_paise": 1_200_000,
                "principal_paise": 1_200_000,
                "interest_paise": 0,
            },
            "prepayment cannot exceed outstanding principal",
        ),
    ]
    for payload, detail in patch_cases:
        response = await client.patch(
            f"/api/v1/loans/{loan_id}/payments/{first['id']}",
            json=payload,
            headers=headers,
        )
        assert response.status_code == 400, response.text
        assert detail in response.json()["detail"], response.json()["detail"]

    assert (await client.get(f"/api/v1/loans/{loan_id}")).json() == before
    assert (await client.get(f"/api/v1/loans/{loan_id}/payments")).json() == payments_before


async def test_opening_paid_loan_edit_and_prepayment_reversal(client):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(
        client,
        headers,
        principal_paise=1_200_000,
        annual_rate_pct="0",
        tenure_months=12,
        opening_paid_instalments=9,
    )
    loan_id = loan["id"]
    initial_schedule = (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json()
    assert [line["number"] for line in initial_schedule] == [10, 11, 12]
    assert len(initial_schedule) == 3
    initial = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    assert initial["outstanding_principal_paise"] == 300_000

    first = await add_payment(client, headers, loan_id, 100_000, "2026-01-05")
    prepay = await add_prepayment(client, headers, loan_id, 50_000, "2026-01-10")
    after_prepay = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    assert after_prepay["outstanding_principal_paise"] == 150_000
    assert after_prepay["tenure_months"] == 12

    edited = await client.patch(
        f"/api/v1/loans/{loan_id}/payments/{first['id']}",
        json={"amount_paise": 120_000},
        headers=headers,
    )
    assert edited.status_code == 200, edited.text
    after_edit = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    assert after_edit["outstanding_principal_paise"] == 130_000
    assert after_edit["tenure_months"] == 12
    schedule_after_edit = (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json()
    assert [line["number"] for line in schedule_after_edit] == [11, 12]
    assert after_edit["remaining_total_paise"] == 130_000

    reversed_prepay = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{prepay['id']}", headers=headers
    )
    assert reversed_prepay.status_code == 200, reversed_prepay.text
    restored = reversed_prepay.json()
    assert (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json() == initial_schedule
    assert restored["outstanding_principal_paise"] == 180_000
    assert restored["remaining_total_paise"] == 180_000
    assert restored["emi_paise"] == initial["emi_paise"]
    assert restored["tenure_months"] == initial["tenure_months"]


async def test_payment_note_limits_note_only_fee_edits_and_import(client):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(client, headers)
    loan_id = loan["id"]
    schedule = (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json()

    too_long = "x" * 501
    for response in (
        await client.post(
            f"/api/v1/loans/{loan_id}/payments",
            json={"amount_paise": 100_000, "on": "2026-01-05", "note": too_long},
            headers=headers,
        ),
        await client.post(
            f"/api/v1/loans/{loan_id}/prepayments",
            json={"amount_paise": 50_000, "on": "2026-01-05", "note": too_long},
            headers=headers,
        ),
        await client.post(
            f"/api/v1/loans/{loan_id}/payments",
            json={"amount_paise": 100_000, "on": "2026-01-05", "mode": "m" * 41},
            headers=headers,
        ),
    ):
        assert response.status_code == 422, response.text

    payment = await add_payment(
        client, headers, loan_id, 100_000, "2026-01-05", note="n" * 500, mode="U" * 40
    )
    payments = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    assert len(payments[0]["note"]) == 500
    assert len(payments[0]["mode"]) == 40
    before = (await client.get(f"/api/v1/loans/{loan_id}")).json()

    patch_too_long = await client.patch(
        f"/api/v1/loans/{loan_id}/payments/{payment['id']}",
        json={"note": too_long},
        headers=headers,
    )
    assert patch_too_long.status_code == 422, patch_too_long.text
    patch_mode_too_long = await client.patch(
        f"/api/v1/loans/{loan_id}/payments/{payment['id']}",
        json={"mode": "m" * 41},
        headers=headers,
    )
    assert patch_mode_too_long.status_code == 422, patch_mode_too_long.text

    # Note-only and fee edits do not trigger recalculation/replay.
    note_edit = await client.patch(
        f"/api/v1/loans/{loan_id}/payments/{payment['id']}",
        json={"note": "m" * 500},
        headers=headers,
    )
    assert note_edit.status_code == 200, note_edit.text
    fee_edit = await client.patch(
        f"/api/v1/loans/{loan_id}/payments/{payment['id']}",
        json={"fees_paise": 2_500},
        headers=headers,
    )
    assert fee_edit.status_code == 200, fee_edit.text
    assert fee_edit.json()["fees_paise"] == 2_500
    assert fee_edit.json()["split_explicit"] is False
    after = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    assert after["outstanding_principal_paise"] == before["outstanding_principal_paise"]
    assert after["remaining_total_paise"] == before["remaining_total_paise"]
    assert (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json() == schedule

    # 500-char notes round-trip through JSON export/import validation.
    backup = (await client.get("/api/v1/export")).json()
    exported_payment = backup["loans"][0]["payments"][0]
    assert exported_payment["note"] == "m" * 500
    restored = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=backup, headers=headers
    )
    assert restored.status_code == 200, restored.text


async def test_legacy_prepayment_flag_and_guard(client, session):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(client, headers)
    loan_id = loan["id"]
    first = await add_payment(client, headers, loan_id, 100_000, "2026-01-05")
    prepay = await add_prepayment(client, headers, loan_id, 100_000, "2026-01-10")
    latest_regular = await add_payment(client, headers, loan_id, 50_000, "2026-01-15")

    stored = await session.get(LoanPayment, prepay["id"])
    assert stored is not None
    stored.recast_snapshot = None
    await session.commit()

    detail = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    assert detail["has_legacy_prepayment"] is True
    assert (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()

    rejected_edit = await client.patch(
        f"/api/v1/loans/{loan_id}/payments/{first['id']}",
        json={"amount_paise": 120_000},
        headers=headers,
    )
    assert rejected_edit.status_code == 400
    assert "recast snapshots" in rejected_edit.json()["detail"]
    rejected_reverse = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{prepay['id']}", headers=headers
    )
    assert rejected_reverse.status_code == 400
    assert "recast snapshots" in rejected_reverse.json()["detail"]
    rejected_older = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{first['id']}", headers=headers
    )
    assert rejected_older.status_code == 400
    assert "legacy prepayment" in rejected_older.json()["detail"]

    # Latest regular removal keeps the legacy fallback and the flag remains visible.
    removed_latest = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{latest_regular['id']}", headers=headers
    )
    assert removed_latest.status_code == 200, removed_latest.text
    assert removed_latest.json()["has_legacy_prepayment"] is True


async def test_payment_routes_bearer_scope_and_audit_actor(client, session):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(client, headers)
    loan_id = loan["id"]
    payment = await add_payment(client, headers, loan_id, 100_000, "2026-01-05")

    read_created = await client.post(
        "/api/v1/agent-tokens",
        json={"name": "Loan Reader", "scopes": ["wealth:read"]},
        headers=headers,
    )
    assert read_created.status_code == 200, read_created.text
    write_created = await client.post(
        "/api/v1/agent-tokens",
        json={"name": "Route Writer", "scopes": ["wealth:write"]},
        headers=headers,
    )
    assert write_created.status_code == 200, write_created.text
    read_headers = {"Authorization": f"Bearer {read_created.json()['token']}"}
    write_headers = {"Authorization": f"Bearer {write_created.json()['token']}"}

    denied_patch = await client.patch(
        f"/api/v1/loans/{loan_id}/payments/{payment['id']}",
        json={"amount_paise": 110_000},
        headers=read_headers,
    )
    assert denied_patch.status_code == 403
    assert "wealth:write" in denied_patch.json()["detail"]
    denied_delete = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{payment['id']}", headers=read_headers
    )
    assert denied_delete.status_code == 403
    assert "wealth:write" in denied_delete.json()["detail"]

    # Write-scope bearer calls work without CSRF and attribute audit to the token.
    bearer_patch = await client.patch(
        f"/api/v1/loans/{loan_id}/payments/{payment['id']}",
        json={"amount_paise": 120_000, "note": "Agent correction"},
        headers=write_headers,
    )
    assert bearer_patch.status_code == 200, bearer_patch.text
    assert bearer_patch.json()["amount_paise"] == 120_000
    bearer_delete = await client.delete(
        f"/api/v1/loans/{loan_id}/payments/{payment['id']}", headers=write_headers
    )
    assert bearer_delete.status_code == 200, bearer_delete.text
    assert bearer_delete.json()["outstanding_principal_paise"] == 1_200_000

    events = list(
        (
            await session.execute(
                select(ActivityEvent)
                .where(
                    ActivityEvent.action.in_(
                        ["loan.payment_updated", "loan.payment_removed"]
                    )
                )
                .order_by(ActivityEvent.id)
            )
        )
        .scalars()
        .all()
    )
    assert [event.action for event in events] == [
        "loan.payment_updated",
        "loan.payment_removed",
    ]
    assert all(event.actor == "Route Writer" for event in events)
    assert all(event.source == "agent" for event in events)


async def test_import_validates_base_terms_and_recast_snapshot(client):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(client, headers)
    loan_id = loan["id"]
    await add_payment(client, headers, loan_id, 100_000, "2026-01-05")
    await add_prepayment(client, headers, loan_id, 100_000, "2026-01-10")
    backup = (await client.get("/api/v1/export")).json()
    assert backup["loans"][0]["payments"]

    invalid_payloads: list[tuple[dict, str]] = []
    bad_base = copy.deepcopy(backup)
    bad_base["loans"][0]["base_tenure_months"] = 0
    invalid_payloads.append((bad_base, "base_tenure_months"))

    bad_base_emi = copy.deepcopy(backup)
    bad_base_emi["loans"][0]["base_emi_paise"] = 0
    invalid_payloads.append((bad_base_emi, "base_emi_paise"))

    bad_tenure = copy.deepcopy(backup)
    bad_tenure["loans"][0]["tenure_months"] = 1201
    invalid_payloads.append((bad_tenure, "tenure_months must be at most 1200"))

    bad_base_tenure_cap = copy.deepcopy(backup)
    bad_base_tenure_cap["loans"][0]["base_tenure_months"] = 1201
    invalid_payloads.append(
        (bad_base_tenure_cap, "base_tenure_months must be at most 1200")
    )

    bad_version = copy.deepcopy(backup)
    prepay_payment = next(
        p for p in bad_version["loans"][0]["payments"] if p["is_prepayment"]
    )
    prepay_payment["recast_snapshot"]["version"] = 99
    invalid_payloads.append((bad_version, "version must be 1"))

    bad_line = copy.deepcopy(backup)
    prepay_payment = next(
        p for p in bad_line["loans"][0]["payments"] if p["is_prepayment"]
    )
    prepay_payment["recast_snapshot"]["schedule"][0]["principal_paise"] = -1
    invalid_payloads.append((bad_line, "cannot be negative"))

    bad_snapshot_owner = copy.deepcopy(backup)
    regular_payment = next(
        p for p in bad_snapshot_owner["loans"][0]["payments"] if not p["is_prepayment"]
    )
    regular_payment["recast_snapshot"] = copy.deepcopy(
        prepay_payment["recast_snapshot"]
    )
    invalid_payloads.append((bad_snapshot_owner, "only valid for non-gold prepayments"))

    bad_split = copy.deepcopy(backup)
    regular_payment = next(
        p for p in bad_split["loans"][0]["payments"] if not p["is_prepayment"]
    )
    regular_payment["split_explicit"] = True
    regular_payment["principal_paise"] = 1
    invalid_payloads.append((bad_split, "must equal amount_paise"))

    for payload, detail in invalid_payloads:
        response = await client.post(
            "/api/v1/import?mode=replace&confirm=replace", json=payload, headers=headers
        )
        assert response.status_code == 400, response.text
        assert detail in response.json()["detail"], response.json()["detail"]

    # Failed imports leave the existing ledger intact.
    remaining_payments = (
        await client.get(f"/api/v1/loans/{loan_id}/payments")
    ).json()
    assert len(remaining_payments) == 2


async def test_old_backup_without_base_fields_imports_with_fallback(client, session):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(client, headers)
    loan_id = loan["id"]
    schedule = (await client.get(f"/api/v1/loans/{loan_id}/schedule")).json()
    await add_payment(client, headers, loan_id, 100_000, "2026-01-05")
    backup = copy.deepcopy((await client.get("/api/v1/export")).json())
    backup_loan = backup["loans"][0]
    backup_loan.pop("base_tenure_months", None)
    backup_loan.pop("base_emi_paise", None)
    for exported_payment in backup_loan["payments"]:
        exported_payment.pop("recast_snapshot", None)
        exported_payment.pop("split_explicit", None)

    imported = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=backup, headers=headers
    )
    assert imported.status_code == 200, imported.text
    restored_loans = (await client.get("/api/v1/loans?status=all")).json()
    restored = next(item for item in restored_loans if item["name"] == loan["name"])
    restored_payments = (
        await client.get(f"/api/v1/loans/{restored['id']}/payments")
    ).json()
    assert restored_payments[0]["split_explicit"] is False
    removed = await client.delete(
        f"/api/v1/loans/{restored['id']}/payments/{restored_payments[0]['id']}",
        headers=headers,
    )
    assert removed.status_code == 200, removed.text
    assert removed.json()["outstanding_principal_paise"] == 1_200_000
    assert (await client.get(f"/api/v1/loans/{restored['id']}/schedule")).json() == schedule


async def test_base_state_fallback_when_base_columns_missing(session):
    session.add(Household(id=1, name="Test household"))
    await session.flush()
    loan = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            name="Fallback loan",
            type="personal",
            principal_paise=1_200_000,
            annual_rate_pct="0",
            tenure_months=12,
            first_due_on=date(2026, 1, 5),
            opening_paid_instalments=0,
        ),
    )
    payment = await loans_service.mark_next_emi_paid(
        session, loan.id, on=date(2026, 1, 5), household_id=1
    )
    loan.base_tenure_months = 0
    loan.base_emi_paise = 0
    await session.commit()
    await loans_service.remove_loan_payment(session, loan.id, payment.id, 1)
    rows = list(
        (
            await session.execute(
                select(LoanScheduleItem)
                .where(LoanScheduleItem.loan_id == loan.id)
                .order_by(LoanScheduleItem.number)
            )
        )
        .scalars()
        .all()
    )
    assert [row.number for row in rows] == list(range(1, 13))
    assert loan.tenure_months == 12
    assert loan.emi_paise == 100_000
    assert loan.outstanding_principal_paise == 1_200_000


async def test_patch_loan_returns_consistent_legacy_flag(client, session):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(client, headers)
    loan_id = loan["id"]
    await add_payment(client, headers, loan_id, 100_000, "2026-01-05")
    prepay = await add_prepayment(client, headers, loan_id, 100_000, "2026-01-10")
    stored = await session.get(LoanPayment, prepay["id"])
    assert stored is not None
    stored.recast_snapshot = None
    await session.commit()

    patched = await client.patch(
        f"/api/v1/loans/{loan_id}",
        json={"lender": "Corrected Lender"},
        headers=headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["has_legacy_prepayment"] is True
    assert patched.json()["lender"] == "Corrected Lender"
    assert (await client.get(f"/api/v1/loans/{loan_id}")).json()[
        "has_legacy_prepayment"
    ] is True


async def test_tenure_cap_shared_across_api_create_update_and_import(client):
    await register(client)
    headers = csrf(client)
    at_limit = await client.post(
        "/api/v1/loans",
        json={
            "name": "Max tenure",
            "type": "personal",
            "principal_paise": 1_200_000,
            "annual_rate_pct": "0",
            "tenure_months": 1200,
            "opening_paid_instalments": 0,
        },
        headers=headers,
    )
    assert at_limit.status_code == 200, at_limit.text
    assert at_limit.json()["tenure_months"] == 1200

    over_limit = await client.post(
        "/api/v1/loans",
        json={
            "name": "Too long",
            "type": "personal",
            "principal_paise": 1_200_000,
            "annual_rate_pct": "0",
            "tenure_months": 1201,
            "opening_paid_instalments": 0,
        },
        headers=headers,
    )
    assert over_limit.status_code == 422, over_limit.text

    patched = await client.patch(
        f"/api/v1/loans/{at_limit.json()['id']}",
        json={"name": "Cannot grow past cap", "tenure_months": 1201},
        headers=headers,
    )
    assert patched.status_code == 422, patched.text
    # A metadata-only edit still returns the presented loan shape and leaves tenure capped.
    rename = await client.patch(
        f"/api/v1/loans/{at_limit.json()['id']}",
        json={"name": "Still max tenure"},
        headers=headers,
    )
    assert rename.status_code == 200, rename.text
    assert rename.json()["name"] == "Still max tenure"
    assert rename.json()["tenure_months"] == 1200
    assert rename.json()["has_legacy_prepayment"] is False


async def test_mark_next_emi_paid_after_overpayment_clamps_without_error(client):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(
        client,
        headers,
        principal_paise=100_000,
        tenure_months=2,
        first_due_on="2026-01-05",
    )
    loan_id = loan["id"]
    overpay = await add_payment(client, headers, loan_id, 200_000, "2026-01-05")
    assert overpay["amount_paise"] == 200_000
    after_overpay = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    assert after_overpay["outstanding_principal_paise"] == 0
    assert after_overpay["remaining_total_paise"] == 0

    # Quick "Mark EMI paid" uses scheduled split values but is not an explicit manual split;
    # it should still record/clamp instead of rejecting because outstanding is already zero.
    marked = await client.post(
        f"/api/v1/loans/{loan_id}/emi-paid",
        json={"on": "2026-02-05"},
        headers=headers,
    )
    assert marked.status_code == 200, marked.text
    assert marked.json()["amount_paise"] == 50_000
    assert marked.json()["principal_paise"] == 50_000
    assert marked.json()["interest_paise"] == 0
    after_mark = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    assert after_mark["outstanding_principal_paise"] == 0
    assert after_mark["remaining_total_paise"] == 0
    payments = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    assert payments[-1]["split_explicit"] is False


async def test_old_backup_infers_custom_split_and_preserves_replay(client, session):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(client, headers)
    loan_id = loan["id"]
    first_response = await client.post(
        f"/api/v1/loans/{loan_id}/payments",
        json={
            "amount_paise": 100_000,
            "on": "2026-01-05",
            "principal_paise": 80_000,
            "interest_paise": 20_000,
        },
        headers=headers,
    )
    assert first_response.status_code == 200, first_response.text
    await add_payment(client, headers, loan_id, 100_000, "2026-02-05")

    backup = copy.deepcopy((await client.get("/api/v1/export")).json())
    for exported_payment in backup["loans"][0]["payments"]:
        exported_payment.pop("split_explicit", None)
    backup["loans"][0].pop("base_tenure_months", None)
    backup["loans"][0].pop("base_emi_paise", None)

    imported = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=backup, headers=headers
    )
    assert imported.status_code == 200, imported.text
    restored_loans = (await client.get("/api/v1/loans?status=all")).json()
    restored = next(item for item in restored_loans if item["name"] == loan["name"])
    restored_payments = (
        await client.get(f"/api/v1/loans/{restored['id']}/payments")
    ).json()
    custom = next(p for p in restored_payments if p["amount_paise"] == 100_000 and p["on"] == "2026-01-05")
    auto = next(p for p in restored_payments if p["on"] == "2026-02-05")
    assert custom["principal_paise"] == 80_000
    assert custom["interest_paise"] == 20_000
    assert custom["split_explicit"] is True
    assert auto["split_explicit"] is False
    stored_custom = await session.get(LoanPayment, custom["id"])
    assert stored_custom is not None and stored_custom.split_explicit is True

    # Replaying after deleting the later auto payment must retain the inferred custom split.
    removed = await client.delete(
        f"/api/v1/loans/{restored['id']}/payments/{auto['id']}", headers=headers
    )
    assert removed.status_code == 200, removed.text
    assert removed.json()["outstanding_principal_paise"] == 1_120_000
    remaining = (
        await client.get(f"/api/v1/loans/{restored['id']}/payments")
    ).json()
    assert len(remaining) == 1
    assert remaining[0]["id"] == custom["id"]
    assert remaining[0]["principal_paise"] == 80_000
    assert remaining[0]["interest_paise"] == 20_000
    assert remaining[0]["split_explicit"] is True


async def test_old_backup_with_prepayment_missing_split_marker_is_conservative(
    client, session
):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(client, headers)
    loan_id = loan["id"]
    first = await add_payment(client, headers, loan_id, 100_000, "2026-01-05")
    await add_prepayment(client, headers, loan_id, 100_000, "2026-01-10")
    backup = copy.deepcopy((await client.get("/api/v1/export")).json())
    for exported_payment in backup["loans"][0]["payments"]:
        exported_payment.pop("split_explicit", None)

    imported = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=backup, headers=headers
    )
    assert imported.status_code == 200, imported.text
    restored_loans = (await client.get("/api/v1/loans?status=all")).json()
    restored = next(item for item in restored_loans if item["name"] == loan["name"])
    restored_payments = (
        await client.get(f"/api/v1/loans/{restored['id']}/payments")
    ).json()
    regular = next(p for p in restored_payments if not p["is_prepayment"])
    prepay = next(p for p in restored_payments if p["is_prepayment"])
    # Missing markers on prepayment loans are conservatively preserved as explicit rather
    # than letting a later replay rewrite stored splits.
    assert regular["split_explicit"] is True
    assert prepay["split_explicit"] is False
    assert first["id"] == regular["id"]
