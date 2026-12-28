"""API tests for GET /api/v1/notifications: auth, mapping and tenant isolation."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from wealthtracker.auth.passwords import hash_password
from wealthtracker.domain.dates import business_today
from wealthtracker.models import (
    ActivityEvent,
    Asset,
    Household,
    InsurancePolicy,
    Loan,
    LoanScheduleItem,
    User,
)

PASSWORD = "WealthLedger#2026"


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


def reminder_event(
    household_id: int,
    *,
    action: str,
    kind: str,
    title: str,
    summary: str,
    due_date: date | None = None,
    amount_paise: int | None = None,
    source_type: str = "loan",
    source_id: int = 10,
    loan_id: int | None = 10,
    policy_id: int | None = None,
    asset_id: int | None = None,
    period: str = "2026-01-18",
) -> ActivityEvent:
    return ActivityEvent(
        household_id=household_id,
        occurred_at=datetime(2026, 1, 15, 2, 30, tzinfo=UTC),
        actor="scheduler",
        source="system",
        entity_type=source_type,
        entity_id=source_id,
        action=action,
        summary=summary,
        after_json={
            "dedupe_key": f"{kind}:{source_type}:{source_id}:{period}:3d",
            "kind": kind,
            "title": title,
            "due_date": due_date.isoformat() if due_date else None,
            "window_days": 3,
            "amount_paise": amount_paise,
            "source_type": source_type,
            "source_id": source_id,
            "loan_id": loan_id,
            "policy_id": policy_id,
            "asset_id": asset_id,
            "period": period,
        },
    )


async def test_notifications_require_auth_and_validate_limit(client):
    assert (await client.get("/api/v1/notifications")).status_code == 401

    await register(client)
    assert (await client.get("/api/v1/notifications")).json() == []
    for bad in (0, -1, 201, "abc"):
        response = await client.get("/api/v1/notifications", params={"limit": bad})
        assert response.status_code == 422, bad


async def test_notifications_mapping_order_and_tenant_isolation(client, session):
    registered = await register(client, email="first@example.com")
    household_id = registered["user"]["household_id"]
    today = business_today()
    due = today + timedelta(days=3)

    loan = Loan(
        household_id=household_id,
        type="personal",
        name="Car loan",
        principal_paise=1_200_000,
        annual_rate_pct=Decimal("0"),
        tenure_months=0,
        emi_paise=0,
        first_due_on=due,
        maturity_on=today + timedelta(days=200),
        opening_paid_instalments=0,
        outstanding_principal_paise=1_200_000,
        remaining_total_paise=1_200_000,
        status="active",
        collateral={},
    )
    session.add(loan)
    await session.flush()
    session.add(
        LoanScheduleItem(
            loan_id=loan.id,
            number=1,
            due_on=due,
            emi_paise=200_000,
            principal_paise=200_000,
            interest_paise=0,
            balance_paise=1_000_000,
        )
    )
    asset = Asset(
        household_id=household_id,
        category="other",
        name="Flat",
        owner_allocations={},
        invested_paise=100_000,
        current_value_paise=100_000,
        valuation_on=today - timedelta(days=100),
        status="active",
        details={},
    )
    session.add(asset)
    await session.flush()
    session.add(
        reminder_event(
            household_id,
            action="reminder.emi",
            kind="emi",
            title="Car loan: EMI #4",
            summary="Car loan: EMI #4 due in 3 days (₹2,000)",
            due_date=due,
            amount_paise=200_000,
            source_type="loan",
            source_id=loan.id,
            loan_id=loan.id,
            period=due.isoformat(),
        )
    )
    session.add(
        reminder_event(
            household_id,
            action="reminder.stale_valuation",
            kind="stale_valuation",
            title="Valuation stale: Flat",
            summary="Flat valuation is stale (90 days old)",
            source_type="asset",
            source_id=asset.id,
            loan_id=None,
            asset_id=asset.id,
            period=today.strftime("%Y-%m"),
        )
    )
    # A run summary is not a notification.
    session.add(
        ActivityEvent(
            household_id=household_id,
            actor="scheduler",
            source="system",
            action="reminders.run",
            summary="2 reminder(s) recorded; email skipped",
            after_json={"reminders": 2, "email_status": "skipped"},
        )
    )

    other = Household(name="Other household")
    session.add(other)
    await session.flush()
    session.add(
        User(
            household_id=other.id,
            email="second@example.com",
            name="Other",
            password_hash=hash_password(PASSWORD),
            role="owner",
        )
    )
    other_policy = InsurancePolicy(
        household_id=other.id,
        category="health",
        name="Other policy",
        premium_paise=250_000,
        frequency="annual",
        due_rule={},
        next_due_on=today + timedelta(days=7),
        status="active",
    )
    session.add(other_policy)
    await session.flush()
    session.add(
        reminder_event(
            other.id,
            action="reminder.insurance_premium",
            kind="insurance_premium",
            title="Other policy",
            summary="Other policy due in 7 days",
            due_date=today + timedelta(days=7),
            source_type="insurance_policy",
            source_id=other_policy.id,
            loan_id=None,
            policy_id=other_policy.id,
            period=(today + timedelta(days=7)).isoformat(),
        )
    )
    await session.commit()

    response = await client.get("/api/v1/notifications")
    assert response.status_code == 200, response.text
    rows = response.json()
    assert [row["kind"] for row in rows] == ["stale_valuation", "emi"]
    by_kind = {row["kind"]: row for row in rows}
    emi = by_kind["emi"]
    assert emi["title"] == "Car loan: EMI #4"
    assert emi["summary"] == "Car loan: EMI #4 due in 3 days (₹2,000)"
    assert emi["due_date"] == due.isoformat()
    assert emi["days_until"] == 3
    assert emi["overdue"] is False
    assert emi["amount_paise"] == 200_000
    assert emi["source_type"] == "loan"
    assert emi["source_id"] == loan.id
    assert emi["loan_id"] == loan.id
    assert emi["policy_id"] is None
    assert emi["asset_id"] is None
    assert emi["period"] == due.isoformat()

    stale = by_kind["stale_valuation"]
    assert stale["due_date"] is None
    assert stale["days_until"] is None
    assert stale["overdue"] is False
    assert stale["source_type"] == "asset"
    assert stale["asset_id"] == asset.id
    assert stale["period"] == today.strftime("%Y-%m")

    limited = await client.get("/api/v1/notifications", params={"limit": 1})
    assert limited.status_code == 200
    assert len(limited.json()) == 1

    # Switch to the other household: only its own reminder is visible.
    logout = await client.post(
        "/api/v1/auth/logout",
        headers={"X-CSRF-Token": client.cookies.get("wt_csrf") or ""},
    )
    assert logout.status_code == 200
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": "second@example.com", "password": PASSWORD},
    )
    assert login.status_code == 200, login.text
    other_rows = (await client.get("/api/v1/notifications")).json()
    assert [row["title"] for row in other_rows] == ["Other policy"]
    assert other_rows[0]["source_type"] == "insurance_policy"
    assert other_rows[0]["policy_id"] == other_policy.id


async def test_activity_feed_hides_system_reminder_events(client, session):
    registered = await register(client, email="activity@example.com")
    household_id = registered["user"]["household_id"]
    session.add(
        ActivityEvent(
            household_id=household_id,
            actor="Asha",
            source="web",
            action="asset.created",
            summary="Flat added",
            entity_type="asset",
            entity_id=1,
        )
    )
    session.add(
        ActivityEvent(
            household_id=household_id,
            actor="scheduler",
            source="system",
            action="reminder.emi",
            summary="Car loan: EMI #4 due in 3 days",
            entity_type="loan",
            entity_id=12,
            after_json={"kind": "emi"},
        )
    )
    session.add(
        ActivityEvent(
            household_id=household_id,
            actor="scheduler",
            source="system",
            action="reminders.run",
            summary="1 reminder(s) recorded; email skipped",
            after_json={"email_status": "skipped"},
        )
    )
    await session.commit()

    activity = await client.get("/api/v1/activity")
    assert activity.status_code == 200, activity.text
    assert [row["summary"] for row in activity.json()] == ["Flat added"]
    notifications = await client.get("/api/v1/notifications")
    assert notifications.status_code == 200


async def _csrf_headers(client) -> dict[str, str]:
    token = client.cookies.get("wt_csrf") or ""
    return {"X-CSRF-Token": token}


async def test_notification_dismiss_restore_and_dismiss_all(client, session):
    registered = await register(client, email="dismiss@example.com")
    household_id = registered["user"]["household_id"]
    today = business_today()
    due = today + timedelta(days=3)

    loan = Loan(
        household_id=household_id,
        type="personal",
        name="Car loan",
        principal_paise=1_200_000,
        annual_rate_pct=Decimal("0"),
        tenure_months=0,
        emi_paise=0,
        first_due_on=due,
        maturity_on=today + timedelta(days=200),
        opening_paid_instalments=0,
        outstanding_principal_paise=1_200_000,
        remaining_total_paise=1_200_000,
        status="active",
        collateral={},
    )
    session.add(loan)
    await session.flush()
    session.add(
        LoanScheduleItem(
            loan_id=loan.id,
            number=1,
            due_on=due,
            emi_paise=200_000,
            principal_paise=200_000,
            interest_paise=0,
            balance_paise=1_000_000,
        )
    )
    asset = Asset(
        household_id=household_id,
        category="other",
        name="Flat",
        owner_allocations={},
        invested_paise=100_000,
        current_value_paise=100_000,
        valuation_on=today - timedelta(days=100),
        status="active",
        details={},
    )
    session.add(asset)
    await session.flush()
    session.add(
        reminder_event(
            household_id,
            action="reminder.emi",
            kind="emi",
            title="Car loan: EMI #1",
            summary="Car loan: EMI #1 due in 3 days",
            due_date=due,
            amount_paise=200_000,
            source_type="loan",
            source_id=loan.id,
            loan_id=loan.id,
            period=due.isoformat(),
        )
    )
    session.add(
        reminder_event(
            household_id,
            action="reminder.stale_valuation",
            kind="stale_valuation",
            title="Valuation stale: Flat",
            summary="Flat valuation is stale",
            source_type="asset",
            source_id=asset.id,
            loan_id=None,
            asset_id=asset.id,
            period=today.strftime("%Y-%m"),
        )
    )
    await session.commit()

    headers = await _csrf_headers(client)
    rows = (await client.get("/api/v1/notifications")).json()
    assert len(rows) == 2
    by_kind = {row["kind"]: row for row in rows}
    emi_key = f"emi:loan:{loan.id}:{due.isoformat()}"
    stale_key = f"stale_valuation:asset:{asset.id}:{today.strftime('%Y-%m')}"
    assert by_kind["emi"]["item_key"] == emi_key
    assert by_kind["emi"]["dismissed"] is False
    assert by_kind["emi"]["dismissed_at"] is None
    assert by_kind["stale_valuation"]["item_key"] == stale_key

    # Dismiss one notification (idempotent).
    dismiss_resp = await client.post(
        f"/api/v1/notifications/{emi_key}/dismiss",
        headers=headers,
    )
    assert dismiss_resp.status_code == 200, dismiss_resp.text
    assert dismiss_resp.json()["item_key"] == emi_key
    assert dismiss_resp.json()["dismissed"] is True
    assert dismiss_resp.json()["dismissed_at"] is not None

    dismiss_again = await client.post(
        f"/api/v1/notifications/{emi_key}/dismiss",
        headers=headers,
    )
    assert dismiss_again.status_code == 200
    assert dismiss_again.json()["dismissed_at"] == dismiss_resp.json()["dismissed_at"]

    # Active list hides dismissed item; include_dismissed exposes it.
    active = (await client.get("/api/v1/notifications")).json()
    assert [row["item_key"] for row in active] == [stale_key]

    history = (
        await client.get("/api/v1/notifications", params={"include_dismissed": True})
    ).json()
    assert {row["item_key"]: row["dismissed"] for row in history} == {
        emi_key: True,
        stale_key: False,
    }

    # Undo / restore brings the item back.
    restore_resp = await client.delete(
        f"/api/v1/notifications/{emi_key}/dismiss",
        headers=headers,
    )
    assert restore_resp.status_code == 200, restore_resp.text
    assert restore_resp.json() == {
        "item_key": emi_key,
        "dismissed": False,
        "dismissed_at": None,
    }
    restored = (await client.get("/api/v1/notifications")).json()
    assert {row["item_key"] for row in restored} == {emi_key, stale_key}

    # Dismiss-all hides all active items.
    dismiss_all_resp = await client.post(
        "/api/v1/notifications/dismiss-all",
        headers=headers,
    )
    assert dismiss_all_resp.status_code == 200, dismiss_all_resp.text
    assert dismiss_all_resp.json()["dismissed_count"] == 2
    assert set(dismiss_all_resp.json()["item_keys"]) == {emi_key, stale_key}
    assert (await client.get("/api/v1/notifications")).json() == []

    # Invalid key is rejected.
    bad_key = await client.post(
        "/api/v1/notifications/%20%20/dismiss",
        headers=headers,
    )
    assert bad_key.status_code == 400


async def test_notification_key_change_resurfaces_item(client, session):
    registered = await register(client, email="resurface@example.com")
    household_id = registered["user"]["household_id"]
    today = business_today()
    old_due = today + timedelta(days=3)
    new_due = today + timedelta(days=10)

    loan = Loan(
        household_id=household_id,
        type="personal",
        name="Home loan",
        principal_paise=5_000_000,
        annual_rate_pct=Decimal("0"),
        tenure_months=0,
        emi_paise=0,
        first_due_on=old_due,
        maturity_on=today + timedelta(days=365),
        opening_paid_instalments=0,
        outstanding_principal_paise=5_000_000,
        remaining_total_paise=5_000_000,
        status="active",
        collateral={},
    )
    session.add(loan)
    await session.flush()
    schedule_item = LoanScheduleItem(
        loan_id=loan.id,
        number=1,
        due_on=old_due,
        emi_paise=250_000,
        principal_paise=250_000,
        interest_paise=0,
        balance_paise=4_750_000,
    )
    session.add(schedule_item)
    session.add(
        reminder_event(
            household_id,
            action="reminder.emi",
            kind="emi",
            title="Home loan: EMI #1",
            summary="Home loan: EMI #1 due soon",
            due_date=old_due,
            amount_paise=250_000,
            source_type="loan",
            source_id=loan.id,
            loan_id=loan.id,
            period=old_due.isoformat(),
        )
    )
    await session.commit()

    headers = await _csrf_headers(client)
    old_key = f"emi:loan:{loan.id}:{old_due.isoformat()}"
    assert (
        await client.post(f"/api/v1/notifications/{old_key}/dismiss", headers=headers)
    ).status_code == 200
    assert (await client.get("/api/v1/notifications")).json() == []

    # Changing the due date produces a new item_key and re-surfaces the reminder.
    schedule_item.due_on = new_due
    session.add(
        reminder_event(
            household_id,
            action="reminder.emi",
            kind="emi",
            title="Home loan: EMI #1",
            summary="Home loan: EMI #1 rescheduled",
            due_date=new_due,
            amount_paise=250_000,
            source_type="loan",
            source_id=loan.id,
            loan_id=loan.id,
            period=new_due.isoformat(),
        )
    )
    await session.commit()

    rows = (await client.get("/api/v1/notifications")).json()
    new_key = f"emi:loan:{loan.id}:{new_due.isoformat()}"
    assert [row["item_key"] for row in rows] == [new_key]
    assert rows[0]["dismissed"] is False


async def test_notification_dismissals_are_isolated_per_user(client, session):
    registered = await register(client, email="usera@example.com")
    household_id = registered["user"]["household_id"]
    today = business_today()
    due = today + timedelta(days=5)

    # Create a second user in the same household.
    session.add(
        User(
            household_id=household_id,
            email="userb@example.com",
            name="Bina",
            password_hash=hash_password(PASSWORD),
            role="member",
        )
    )
    loan = Loan(
        household_id=household_id,
        type="personal",
        name="Bike loan",
        principal_paise=800_000,
        annual_rate_pct=Decimal("0"),
        tenure_months=0,
        emi_paise=0,
        first_due_on=due,
        maturity_on=today + timedelta(days=180),
        opening_paid_instalments=0,
        outstanding_principal_paise=800_000,
        remaining_total_paise=800_000,
        status="active",
        collateral={},
    )
    session.add(loan)
    await session.flush()
    session.add(
        LoanScheduleItem(
            loan_id=loan.id,
            number=1,
            due_on=due,
            emi_paise=100_000,
            principal_paise=100_000,
            interest_paise=0,
            balance_paise=700_000,
        )
    )
    session.add(
        reminder_event(
            household_id,
            action="reminder.emi",
            kind="emi",
            title="Bike loan: EMI #1",
            summary="Bike loan: EMI #1 due in 5 days",
            due_date=due,
            amount_paise=100_000,
            source_type="loan",
            source_id=loan.id,
            loan_id=loan.id,
            period=due.isoformat(),
        )
    )
    await session.commit()

    key = f"emi:loan:{loan.id}:{due.isoformat()}"
    headers_a = await _csrf_headers(client)
    assert (
        await client.post(f"/api/v1/notifications/{key}/dismiss", headers=headers_a)
    ).status_code == 200
    assert (await client.get("/api/v1/notifications")).json() == []

    # Switch to user B in the same household: notification must still be active.
    assert (await client.post("/api/v1/auth/logout", headers=headers_a)).status_code == 200
    assert (
        await client.post(
            "/api/v1/auth/login",
            json={"email": "userb@example.com", "password": PASSWORD},
        )
    ).status_code == 200
    rows_b = (await client.get("/api/v1/notifications")).json()
    assert [row["item_key"] for row in rows_b] == [key]
    assert rows_b[0]["dismissed"] is False

    # User B restoring does not affect user A's dismissal.
    headers_b = await _csrf_headers(client)
    assert (
        await client.delete(f"/api/v1/notifications/{key}/dismiss", headers=headers_b)
    ).status_code == 200
    assert (await client.post("/api/v1/auth/logout", headers=headers_b)).status_code == 200
    assert (
        await client.post(
            "/api/v1/auth/login",
            json={"email": "usera@example.com", "password": PASSWORD},
        )
    ).status_code == 200
    assert (await client.get("/api/v1/notifications")).json() == []


async def test_notification_dismiss_requires_auth(client):
    assert (await client.post("/api/v1/notifications/emi:loan:1:2027-01-05/dismiss")).status_code == 401
    assert (await client.delete("/api/v1/notifications/emi:loan:1:2027-01-05/dismiss")).status_code == 401
    assert (await client.post("/api/v1/notifications/dismiss-all")).status_code == 401
