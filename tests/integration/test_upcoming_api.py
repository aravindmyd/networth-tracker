"""API tests for GET /api/v1/upcoming."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest

from wealthtracker.auth.passwords import hash_password
from wealthtracker.domain.dates import business_today
from wealthtracker.domain.gold_loan import gold_interest_paise
from wealthtracker.models import Household, Loan, User
from wealthtracker.services import loans as loans_service
from wealthtracker.services import upcoming as upcoming_service

PASSWORD = "WealthLedger#2026"
TODAY = date(2026, 1, 15)


async def register(client, email="a@example.com"):
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Our household",
            "name": "Asha",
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


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    calls: list[str | None] = []

    def fake_today(timezone_name: str | None = None) -> date:
        calls.append(timezone_name)
        return TODAY

    monkeypatch.setattr(upcoming_service, "today_in", fake_today)
    monkeypatch.setattr(loans_service, "today_in", fake_today)
    return calls


async def create_loan(client, headers, **overrides):
    payload = {
        "name": "Car loan",
        "type": "personal",
        "principal_paise": 1_200_000,
        "annual_rate_pct": "0",
        "tenure_months": 6,
        "first_due_on": "2025-12-15",
        "opening_paid_instalments": 0,
    }
    payload.update(overrides)
    response = await client.post("/api/v1/loans", json=payload, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def create_policy(client, headers, **overrides):
    payload = {
        "name": "Health policy",
        "category": "health",
        "premium_paise": 250_000,
        "frequency": "annual",
        "next_due_on": "2026-01-20",
    }
    payload.update(overrides)
    response = await client.post("/api/v1/insurance-policies", json=payload, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def test_upcoming_requires_auth(client):
    response = await client.get("/api/v1/upcoming")
    assert response.status_code == 401


async def test_upcoming_empty_days_validation_and_household_timezone(client, fixed_today):
    await register(client)
    headers = csrf(client)

    assert (await client.get("/api/v1/upcoming")).json() == []
    assert (await client.get("/api/v1/upcoming", params={"days": 1})).json() == []
    assert (await client.get("/api/v1/upcoming", params={"days": 365})).json() == []
    assert fixed_today[-1] == "Asia/Kolkata"

    for bad in (0, -1, 366, "abc", "1.5"):
        response = await client.get("/api/v1/upcoming", params={"days": bad})
        assert response.status_code == 422, bad

    updated = await client.patch(
        "/api/v1/household", json={"timezone": "Pacific/Kiritimati"}, headers=headers
    )
    assert updated.status_code == 200, updated.text
    assert (await client.get("/api/v1/upcoming")).status_code == 200
    assert fixed_today[-1] == "Pacific/Kiritimati"


async def test_upcoming_loan_emis_overdue_horizon_and_maturity(client):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(client, headers)

    default_items = (await client.get("/api/v1/upcoming")).json()
    # Dec 15 (overdue -31), Jan 15 (today 0), Feb 15 (+31) and Mar 15 (+59).
    assert [item["due_date"] for item in default_items] == [
        "2025-12-15",
        "2026-01-15",
        "2026-02-15",
        "2026-03-15",
    ]
    assert [item["days_until"] for item in default_items] == [-31, 0, 31, 59]
    assert [item["overdue"] for item in default_items] == [True, False, False, False]
    assert [item["title"] for item in default_items] == [
        "Car loan: EMI #1",
        "Car loan: EMI #2",
        "Car loan: EMI #3",
        "Car loan: EMI #4",
    ]
    for item in default_items:
        assert item["kind"] == "emi"
        assert item["amount_paise"] == 200_000
        assert item["source_type"] == "loan"
        assert item["source_id"] == loan["id"]
        assert item["loan_id"] == loan["id"]
        assert item["policy_id"] is None

    days_90 = (await client.get("/api/v1/upcoming", params={"days": 90})).json()
    assert [item["due_date"] for item in days_90] == [
        "2025-12-15",
        "2026-01-15",
        "2026-02-15",
        "2026-03-15",
        "2026-04-15",
    ]

    days_120 = (await client.get("/api/v1/upcoming", params={"days": 120})).json()
    assert len(days_120) == 7
    maturity = days_120[-1]
    assert maturity["kind"] == "loan_maturity"
    assert maturity["title"] == "Car loan matures"
    assert maturity["due_date"] == "2026-05-15"
    assert maturity["days_until"] == 120
    assert maturity["overdue"] is False
    assert maturity["amount_paise"] == 1_200_000
    assert maturity["source_type"] == "loan"
    assert maturity["source_id"] == loan["id"]
    assert maturity["loan_id"] == loan["id"]
    # Same-day ordering is by kind: emi sorts before loan_maturity.
    assert [item["kind"] for item in days_120[-2:]] == ["emi", "loan_maturity"]


async def test_upcoming_excludes_paid_closed_and_uses_recast_schedule(client):
    await register(client)
    headers = csrf(client)

    # Paid EMI is excluded; closing removes the loan's remaining EMIs and maturity.
    paid_loan = await create_loan(
        client,
        headers,
        name="Paid loan",
        first_due_on="2026-01-20",
        tenure_months=3,
        principal_paise=300_000,
    )
    first_paid = await client.post(
        f"/api/v1/loans/{paid_loan['id']}/emi-paid",
        json={"on": "2026-01-20"},
        headers=headers,
    )
    assert first_paid.status_code == 200, first_paid.text
    items = (await client.get("/api/v1/upcoming", params={"days": 90})).json()
    paid_titles = [item["title"] for item in items if item["loan_id"] == paid_loan["id"]]
    assert paid_titles == [
        "Paid loan: EMI #2",
        "Paid loan: EMI #3",
        "Paid loan matures",
    ]
    closed = await client.post(
        f"/api/v1/loans/{paid_loan['id']}/close",
        json={"on": "2026-01-15"},
        headers=headers,
    )
    assert closed.status_code == 200, closed.text
    assert not any(
        item["loan_id"] == paid_loan["id"]
        for item in (await client.get("/api/v1/upcoming", params={"days": 365})).json()
    )

    # A prepayment recasts the remaining schedule and moves the derived maturity.
    prepaid = await create_loan(
        client,
        headers,
        name="Prepaid loan",
        first_due_on="2026-01-20",
        tenure_months=12,
        principal_paise=1_200_000,
    )
    assert prepaid["emi_paise"] == 100_000
    prepay = await client.post(
        f"/api/v1/loans/{prepaid['id']}/prepayments",
        json={"amount_paise": 600_000, "mode": "reduce_tenure", "on": "2026-01-10"},
        headers=headers,
    )
    assert prepay.status_code == 200, prepay.text
    year_items = (await client.get("/api/v1/upcoming", params={"days": 365})).json()
    prepaid_items = [item for item in year_items if item["loan_id"] == prepaid["id"]]
    assert [item["due_date"] for item in prepaid_items] == [
        "2026-01-20",
        "2026-02-20",
        "2026-03-20",
        "2026-04-20",
        "2026-05-20",
        "2026-06-20",
        "2026-06-20",
    ]
    assert [item["title"] for item in prepaid_items[-2:]] == [
        "Prepaid loan: EMI #6",
        "Prepaid loan matures",
    ]
    assert prepaid_items[-1]["amount_paise"] == 600_000


async def test_upcoming_respects_explicit_and_auto_opening_paid_instalments(client, monkeypatch):
    await register(client)
    headers = csrf(client)

    explicit = await create_loan(
        client,
        headers,
        name="Mid-life car",
        first_due_on="2025-12-15",
        tenure_months=6,
        principal_paise=1_200_000,
        opening_paid_instalments=2,
    )
    default_items = (await client.get("/api/v1/upcoming")).json()
    assert [item["title"] for item in default_items] == [
        "Mid-life car: EMI #3",
        "Mid-life car: EMI #4",
    ]
    assert [item["due_date"] for item in default_items] == ["2026-02-15", "2026-03-15"]
    assert [item["days_until"] for item in default_items] == [31, 59]
    assert all(item["source_id"] == explicit["id"] for item in default_items)
    wide = (await client.get("/api/v1/upcoming", params={"days": 120})).json()
    assert [item["title"] for item in wide] == [
        "Mid-life car: EMI #3",
        "Mid-life car: EMI #4",
        "Mid-life car: EMI #5",
        "Mid-life car: EMI #6",
        "Mid-life car matures",
    ]
    assert wide[-1]["due_date"] == "2026-05-15"
    assert wide[-1]["amount_paise"] == 800_000

    # Omitted opening_paid_instalments auto-counts instalments due on/before server today.
    actual_today = business_today()
    monkeypatch.setattr(upcoming_service, "today_in", lambda timezone_name=None: actual_today)
    monkeypatch.setattr(loans_service, "today_in", lambda timezone_name=None: actual_today)
    first_due = actual_today - timedelta(days=75)
    auto = await create_loan(
        client,
        headers,
        name="Auto paid",
        first_due_on=first_due.isoformat(),
        tenure_months=6,
        principal_paise=1_200_000,
        opening_paid_instalments=None,
    )
    paid = auto["opening_paid_instalments"]
    assert paid > 0
    schedule = (await client.get(f"/api/v1/loans/{auto['id']}/schedule")).json()
    assert [row["number"] for row in schedule] == list(range(paid + 1, 7))
    auto_items = [
        item
        for item in (await client.get("/api/v1/upcoming", params={"days": 365})).json()
        if item["loan_id"] == auto["id"]
    ]
    assert [item["title"] for item in auto_items if item["kind"] == "emi"] == [
        f"Auto paid: EMI #{number}" for number in range(paid + 1, 7)
    ]
    maturity = [item for item in auto_items if item["kind"] == "loan_maturity"]
    assert len(maturity) == 1
    assert maturity[0]["due_date"] == schedule[-1]["due_on"]
    assert maturity[0]["amount_paise"] == sum(row["emi_paise"] for row in schedule)


async def test_upcoming_reduce_emi_prepayment_recast(client):
    await register(client)
    headers = csrf(client)
    loan = await create_loan(
        client,
        headers,
        name="Reduced EMI",
        first_due_on="2026-01-20",
        tenure_months=12,
        principal_paise=1_200_000,
    )
    assert loan["emi_paise"] == 100_000
    prepay = await client.post(
        f"/api/v1/loans/{loan['id']}/prepayments",
        json={"amount_paise": 600_000, "mode": "reduce_emi", "on": "2026-01-10"},
        headers=headers,
    )
    assert prepay.status_code == 200, prepay.text
    refreshed = (await client.get(f"/api/v1/loans/{loan['id']}")).json()
    assert refreshed["emi_paise"] == 50_000
    assert refreshed["remaining_total_paise"] == 600_000

    items = [
        item
        for item in (await client.get("/api/v1/upcoming", params={"days": 365})).json()
        if item["loan_id"] == loan["id"]
    ]
    emis = [item for item in items if item["kind"] == "emi"]
    assert len(emis) == 12
    assert all(item["amount_paise"] == 50_000 for item in emis)
    assert [item["due_date"] for item in emis] == [
        "2026-01-20",
        "2026-02-20",
        "2026-03-20",
        "2026-04-20",
        "2026-05-20",
        "2026-06-20",
        "2026-07-20",
        "2026-08-20",
        "2026-09-20",
        "2026-10-20",
        "2026-11-20",
        "2026-12-20",
    ]
    maturity = [item for item in items if item["kind"] == "loan_maturity"]
    assert len(maturity) == 1
    assert maturity[0]["due_date"] == "2026-12-20"
    assert maturity[0]["amount_paise"] == 600_000


async def test_upcoming_gold_loan_payment_replay_matches_loan_detail(client):
    await register(client)
    headers = csrf(client)
    start = date(2025, 3, 15)
    gold = await create_loan(
        client,
        headers,
        name="Paid gold",
        type="gold",
        principal_paise=1_000_000,
        annual_rate_pct="10",
        tenure_months=0,
        first_due_on=None,
        start_on=start.isoformat(),
    )
    first_date = date(2025, 9, 15)
    second_date = date(2025, 11, 15)
    first_payment = await client.post(
        f"/api/v1/loans/{gold['id']}/payments",
        json={"amount_paise": 500_000, "on": first_date.isoformat()},
        headers=headers,
    )
    assert first_payment.status_code == 200, first_payment.text
    second_payment = await client.post(
        f"/api/v1/loans/{gold['id']}/payments",
        json={"amount_paise": 5_000, "on": second_date.isoformat()},
        headers=headers,
    )
    assert second_payment.status_code == 200, second_payment.text

    first_interest = gold_interest_paise(1_000_000, "10", (first_date - start).days)
    principal_after_first = 1_000_000 - (500_000 - first_interest)
    second_interest = gold_interest_paise(
        principal_after_first, "10", (second_date - first_date).days
    )
    assert second_interest > 5_000  # second payment is interest-only
    third_interest = gold_interest_paise(
        principal_after_first, "10", (TODAY - second_date).days
    )
    expected_remaining = (
        principal_after_first + (second_interest - 5_000) + third_interest
    )

    detail = (await client.get(f"/api/v1/loans/{gold['id']}")).json()
    assert detail["outstanding_principal_paise"] == principal_after_first
    assert detail["remaining_total_paise"] == expected_remaining
    items = (await client.get("/api/v1/upcoming")).json()
    item = next(
        row
        for row in items
        if row["loan_id"] == gold["id"] and row["kind"] == "gold_loan_maturity"
    )
    assert item["amount_paise"] == detail["remaining_total_paise"] == expected_remaining


async def test_upcoming_legacy_gold_loan_maturity_fallback(client, session):
    data = await register(client)
    household_id = data["user"]["household_id"]
    session.add_all(
        [
            Loan(
                household_id=household_id,
                type="gold",
                name="Legacy gold",
                principal_paise=300_000,
                annual_rate_pct=Decimal("0"),
                tenure_months=0,
                emi_paise=0,
                start_on=date(2025, 3, 15),
                maturity_on=None,
                opening_paid_instalments=0,
                outstanding_principal_paise=300_000,
                remaining_total_paise=300_000,
                status="active",
                collateral={},
            ),
            Loan(
                household_id=household_id,
                type="gold",
                name="Dataless gold",
                principal_paise=100_000,
                annual_rate_pct=Decimal("0"),
                tenure_months=0,
                emi_paise=0,
                start_on=None,
                maturity_on=None,
                opening_paid_instalments=0,
                outstanding_principal_paise=100_000,
                remaining_total_paise=100_000,
                status="active",
                collateral={},
            ),
        ]
    )
    await session.commit()

    items = (await client.get("/api/v1/upcoming")).json()
    assert len(items) == 1
    item = items[0]
    assert item["kind"] == "gold_loan_maturity"
    assert item["title"] == "Legacy gold closes"
    assert item["due_date"] == "2026-02-15"
    assert item["days_until"] == 31
    assert item["amount_paise"] == 300_000


async def test_upcoming_and_loan_detail_agree_on_household_timezone_today(
    client, monkeypatch
):
    await register(client)
    headers = csrf(client)
    updated = await client.patch(
        "/api/v1/household", json={"timezone": "Pacific/Kiritimati"}, headers=headers
    )
    assert updated.status_code == 200, updated.text

    household_today = date(2030, 1, 15)
    calls: list[str | None] = []

    def zoned_today(timezone_name: str | None = None) -> date:
        calls.append(timezone_name)
        if timezone_name == "Pacific/Kiritimati":
            return household_today
        return date(2030, 1, 14)

    monkeypatch.setattr(upcoming_service, "today_in", zoned_today)
    monkeypatch.setattr(loans_service, "today_in", zoned_today)

    start = date(2025, 3, 15)
    gold = await create_loan(
        client,
        headers,
        name="Zoned gold",
        type="gold",
        principal_paise=1_000_000,
        annual_rate_pct="10",
        tenure_months=0,
        first_due_on=None,
        start_on=start.isoformat(),
        maturity_on="2026-02-15",
    )
    detail = (await client.get(f"/api/v1/loans/{gold['id']}")).json()
    items = (await client.get("/api/v1/upcoming")).json()
    expected = 1_000_000 + gold_interest_paise(
        1_000_000, "10", (household_today - start).days
    )
    assert detail["remaining_total_paise"] == expected
    item = next(row for row in items if row["loan_id"] == gold["id"])
    assert item["amount_paise"] == expected
    assert calls
    assert all(name == "Pacific/Kiritimati" for name in calls)


async def test_upcoming_gold_loan_maturity_and_overdue(client):
    await register(client)
    headers = csrf(client)
    gold = await create_loan(
        client,
        headers,
        name="Muthoot gold",
        type="gold",
        principal_paise=1_000_000,
        annual_rate_pct="10",
        tenure_months=0,
        first_due_on=None,
        start_on="2025-03-15",
    )
    assert gold["maturity_on"] == "2026-02-15"
    items = (await client.get("/api/v1/upcoming")).json()
    assert len(items) == 1
    item = items[0]
    assert item["kind"] == "gold_loan_maturity"
    assert item["title"] == "Muthoot gold closes"
    assert item["due_date"] == "2026-02-15"
    assert item["days_until"] == 31
    assert item["overdue"] is False
    days = (TODAY - date(2025, 3, 15)).days
    assert item["amount_paise"] == 1_000_000 + gold_interest_paise(1_000_000, "10", days)
    assert item["source_type"] == "loan"
    assert item["loan_id"] == gold["id"]

    # A beyond-horizon gold loan is excluded by default but appears for a wider window.
    later = await create_loan(
        client,
        headers,
        name="Later gold",
        type="gold",
        principal_paise=500_000,
        annual_rate_pct="0",
        tenure_months=0,
        first_due_on=None,
        start_on="2026-01-01",
        maturity_on="2026-05-01",
    )
    assert [row["loan_id"] for row in (await client.get("/api/v1/upcoming")).json()] == [
        gold["id"]
    ]
    wide = (await client.get("/api/v1/upcoming", params={"days": 365})).json()
    later_item = next(row for row in wide if row["loan_id"] == later["id"])
    assert later_item["due_date"] == "2026-05-01"
    assert later_item["amount_paise"] == 500_000  # 0% rate, no interest accrued

    # An active gold loan past its closing date appears as overdue.
    overdue = await create_loan(
        client,
        headers,
        name="Overdue gold",
        type="gold",
        principal_paise=200_000,
        annual_rate_pct="0",
        tenure_months=0,
        first_due_on=None,
        start_on="2024-11-15",
        maturity_on="2025-10-15",
    )
    overdue_items = (await client.get("/api/v1/upcoming")).json()
    overdue_item = next(row for row in overdue_items if row["loan_id"] == overdue["id"])
    assert overdue_item["overdue"] is True
    assert overdue_item["days_until"] == -92

    closed = await client.post(
        f"/api/v1/loans/{gold['id']}/close",
        json={"on": "2026-01-15"},
        headers=headers,
    )
    assert closed.status_code == 200
    remaining = (await client.get("/api/v1/upcoming")).json()
    assert all(row["loan_id"] != gold["id"] for row in remaining)


async def test_upcoming_insurance_premium_frequency_overdue_and_closed(client):
    await register(client)
    headers = csrf(client)

    monthly = await create_policy(
        client,
        headers,
        name="Health monthly",
        premium_paise=125_000,
        frequency="monthly",
        next_due_on="2026-01-10",
    )
    items = (await client.get("/api/v1/upcoming")).json()
    assert len(items) == 1
    first = items[0]
    assert first["kind"] == "insurance_premium"
    assert first["title"] == "Health monthly"
    assert first["due_date"] == "2026-01-10"
    assert first["days_until"] == -5
    assert first["overdue"] is True
    assert first["amount_paise"] == 125_000
    assert first["source_type"] == "insurance_policy"
    assert first["source_id"] == monthly["id"]
    assert first["policy_id"] == monthly["id"]
    assert first["loan_id"] is None

    paid = await client.post(
        f"/api/v1/insurance-policies/{monthly['id']}/premiums",
        json={"amount_paise": 125_000, "on": "2026-01-10"},
        headers=headers,
    )
    assert paid.status_code == 200, paid.text
    refreshed_policy = (await client.get(f"/api/v1/insurance-policies/{monthly['id']}")).json()
    assert refreshed_policy["next_due_on"] == "2026-02-10"
    items = (await client.get("/api/v1/upcoming")).json()
    assert len(items) == 1
    assert items[0]["due_date"] == "2026-02-10"
    assert items[0]["days_until"] == 26
    assert items[0]["overdue"] is False

    # Quarterly advances with month-end clamping; 105 days away needs a wider horizon.
    quarterly = await create_policy(
        client,
        headers,
        name="Car quarterly",
        premium_paise=800_000,
        frequency="quarterly",
        next_due_on="2026-01-31",
    )
    paid_quarterly = await client.post(
        f"/api/v1/insurance-policies/{quarterly['id']}/premiums",
        json={"amount_paise": 800_000, "on": "2026-01-31"},
        headers=headers,
    )
    assert paid_quarterly.status_code == 200
    assert (
        await client.get(f"/api/v1/insurance-policies/{quarterly['id']}")
    ).json()["next_due_on"] == "2026-04-30"
    assert quarterly["id"] not in {
        item["policy_id"] for item in (await client.get("/api/v1/upcoming")).json()
    }
    wide = (await client.get("/api/v1/upcoming", params={"days": 120})).json()
    quarterly_item = next(item for item in wide if item["policy_id"] == quarterly["id"])
    assert quarterly_item["due_date"] == "2026-04-30"
    assert quarterly_item["days_until"] == 105

    # Closed/inactive policies and policies without a next due date are excluded.
    closed = await create_policy(
        client,
        headers,
        name="Closed policy",
        next_due_on="2026-01-18",
    )
    patched = await client.patch(
        f"/api/v1/insurance-policies/{closed['id']}",
        json={"status": "closed"},
        headers=headers,
    )
    assert patched.status_code == 200, patched.text
    no_due = await create_policy(
        client,
        headers,
        name="No due date",
        next_due_on=None,
    )
    assert no_due["next_due_on"] is None
    far = await create_policy(
        client,
        headers,
        name="Far annual",
        next_due_on="2027-01-20",
    )
    visible = (await client.get("/api/v1/upcoming")).json()
    policy_ids = {item["policy_id"] for item in visible}
    assert closed["id"] not in policy_ids
    assert no_due["id"] not in policy_ids
    assert far["id"] not in policy_ids
    assert policy_ids == {monthly["id"]}


async def test_upcoming_sorted_by_date_then_kind_then_source_id(client):
    await register(client)
    headers = csrf(client)

    loan_a = await create_loan(
        client,
        headers,
        name="Home loan",
        principal_paise=400_000,
        tenure_months=4,
        first_due_on="2026-01-25",
    )
    loan_b = await create_loan(
        client,
        headers,
        name="Shop loan",
        principal_paise=400_000,
        tenure_months=4,
        first_due_on="2026-01-25",
    )
    gold = await create_loan(
        client,
        headers,
        name="Gold pledge",
        type="gold",
        principal_paise=200_000,
        annual_rate_pct="0",
        tenure_months=0,
        first_due_on=None,
        start_on="2025-02-25",  # default maturity 2026-01-25
    )
    policy_late = await create_policy(
        client, headers, name="Policy same day", next_due_on="2026-01-25"
    )
    policy_overdue = await create_policy(
        client, headers, name="Policy overdue", next_due_on="2026-01-10"
    )

    items = (await client.get("/api/v1/upcoming")).json()
    assert [(item["due_date"], item["kind"], item["source_id"]) for item in items] == [
        ("2026-01-10", "insurance_premium", policy_overdue["id"]),
        ("2026-01-25", "emi", loan_a["id"]),
        ("2026-01-25", "emi", loan_b["id"]),
        ("2026-01-25", "gold_loan_maturity", gold["id"]),
        ("2026-01-25", "insurance_premium", policy_late["id"]),
        ("2026-02-25", "emi", loan_a["id"]),
        ("2026-02-25", "emi", loan_b["id"]),
    ]
    assert all(set(item) == {
        "kind",
        "title",
        "due_date",
        "days_until",
        "overdue",
        "amount_paise",
        "source_type",
        "source_id",
        "loan_id",
        "policy_id",
        "credit_card_id",
    } for item in items)


async def test_upcoming_household_isolation(client, session):
    await register(client)
    headers = csrf(client)
    await create_policy(client, headers, name="My policy", next_due_on="2026-01-20")
    await create_loan(client, headers, name="My loan", first_due_on="2026-01-20")
    mine = (await client.get("/api/v1/upcoming")).json()
    assert {item["title"] for item in mine} == {
        "My policy",
        "My loan: EMI #1",
        "My loan: EMI #2",
    }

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
    await create_policy(
        client, other_headers, name="Other policy", next_due_on="2026-01-20"
    )
    await create_loan(client, other_headers, name="Other loan", first_due_on="2026-01-20")
    other_items = (await client.get("/api/v1/upcoming")).json()
    assert {item["title"] for item in other_items} == {
        "Other policy",
        "Other loan: EMI #1",
        "Other loan: EMI #2",
    }

    # Log back in as the first household; the other household's items stay absent.
    login_back = await client.post(
        "/api/v1/auth/login", json={"email": "a@example.com", "password": PASSWORD}
    )
    assert login_back.status_code == 200
    mine_again = (await client.get("/api/v1/upcoming")).json()
    assert {item["title"] for item in mine_again} == {
        "My policy",
        "My loan: EMI #1",
        "My loan: EMI #2",
    }


async def test_upcoming_credit_card_bills_status_amount_and_clearing(client, session):
    await register(client)
    headers = csrf(client)

    card_resp = await client.post(
        "/api/v1/credit-cards",
        json={"name": "Travel card", "due_day": 15, "credit_limit_paise": 5_000_000},
        headers=headers,
    )
    assert card_resp.status_code == 200, card_resp.text
    card_id = card_resp.json()["id"]

    closed_card_resp = await client.post(
        "/api/v1/credit-cards",
        json={"name": "Closed card", "due_day": 15, "status": "closed"},
        headers=headers,
    )
    assert closed_card_resp.status_code == 200, closed_card_resp.text
    closed_card_id = closed_card_resp.json()["id"]

    async def upsert_bill(cid: int, month: str, due: str, amount: int, paid: int = 0):
        resp = await client.put(
            f"/api/v1/credit-cards/{cid}/bills/{month}",
            json={
                "due_date": due,
                "statement_amount_paise": amount,
                "paid_amount_paise": paid,
            },
            headers=headers,
        )
        assert resp.status_code == 200, resp.text
        return resp.json()

    overdue_bill = await upsert_bill(card_id, "2025-12", "2026-01-10", 500_000)
    due_today_bill = await upsert_bill(card_id, "2026-01", "2026-01-15", 800_000, paid=300_000)
    upcoming_bill = await upsert_bill(card_id, "2026-02", "2026-01-22", 400_000)
    await upsert_bill(card_id, "2025-11", "2026-01-05", 0)  # zero statement amount
    await upsert_bill(card_id, "2025-10", "2026-01-02", 250_000, paid=250_000)  # paid
    await upsert_bill(card_id, "2026-05", "2026-05-15", 100_000)  # beyond 60d horizon
    await upsert_bill(closed_card_id, "2026-01", "2026-01-16", 300_000)  # closed card

    items = (await client.get("/api/v1/upcoming")).json()
    assert [
        (item["kind"], item["source_type"], item["source_id"], item["credit_card_id"])
        for item in items
    ] == [
        ("credit_card_bill", "credit_card_bill", overdue_bill["id"], card_id),
        ("credit_card_bill", "credit_card_bill", due_today_bill["id"], card_id),
        ("credit_card_bill", "credit_card_bill", upcoming_bill["id"], card_id),
    ]
    assert [item["title"] for item in items] == [
        "Travel card: Bill 2025-12",
        "Travel card: Bill 2026-01",
        "Travel card: Bill 2026-02",
    ]
    assert [item["days_until"] for item in items] == [-5, 0, 7]
    assert [item["overdue"] for item in items] == [True, False, False]
    assert [item["amount_paise"] for item in items] == [500_000, 500_000, 400_000]
    assert all(item["loan_id"] is None and item["policy_id"] is None for item in items)

    # Marking a bill paid clears it immediately.
    mark_paid = await client.post(
        f"/api/v1/credit-card-bills/{overdue_bill['id']}/pay",
        json={"paid_amount_paise": 500_000, "paid_on": "2026-01-15"},
        headers=headers,
    )
    assert mark_paid.status_code == 200, mark_paid.text
    after = (await client.get("/api/v1/upcoming")).json()
    assert [item["source_id"] for item in after] == [due_today_bill["id"], upcoming_bill["id"]]

    # Cross-household isolation: another household cannot see this card's bills.
    other_household = Household(name="Other household")
    session.add(other_household)
    await session.flush()
    session.add(
        User(
            household_id=other_household.id,
            email="other-cc@example.com",
            name="Other",
            password_hash=hash_password(PASSWORD),
            role="owner",
        )
    )
    await session.commit()
    login_other = await client.post(
        "/api/v1/auth/login", json={"email": "other-cc@example.com", "password": PASSWORD}
    )
    assert login_other.status_code == 200
    assert (await client.get("/api/v1/upcoming")).json() == []
