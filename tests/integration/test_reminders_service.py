"""Daily reminder detection, dedupe, delivery and isolation tests."""

from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from decimal import Decimal

import httpx
from sqlalchemy import select, text
from sqlalchemy.dialects import postgresql

from wealthtracker.config import Settings
from wealthtracker.models import (
    ActivityEvent,
    Asset,
    CreditCard,
    CreditCardBill,
    Household,
    InsurancePolicy,
    Loan,
    LoanScheduleItem,
    User,
)
from wealthtracker.services import assets as assets_service
from wealthtracker.services import reminders as reminders_service
from wealthtracker.services import upcoming as upcoming_service

TODAY = date(2026, 1, 15)


def settings(**overrides) -> Settings:
    return Settings(_env_file=None, **overrides)


async def add_household(
    session, name="Test household", email="owner@example.com", timezone="Asia/Kolkata"
) -> Household:
    household = Household(name=name, timezone=timezone)
    session.add(household)
    await session.flush()
    session.add(
        User(
            household_id=household.id,
            email=email,
            name="Owner",
            password_hash="not-used-in-tests",
            role="owner",
            active=True,
        )
    )
    await session.commit()
    return household


async def add_loan(
    session,
    household_id: int,
    name: str,
    *,
    kind: str = "personal",
    due_on: date | None = None,
    maturity_on: date | None = None,
    start_on: date | None = None,
    principal_paise: int = 1_200_000,
) -> Loan:
    loan = Loan(
        household_id=household_id,
        type=kind,
        name=name,
        principal_paise=principal_paise,
        annual_rate_pct=Decimal("0"),
        tenure_months=0,
        emi_paise=0,
        first_due_on=None if kind == "gold" else due_on,
        start_on=start_on,
        maturity_on=maturity_on,
        opening_paid_instalments=0,
        outstanding_principal_paise=principal_paise,
        remaining_total_paise=principal_paise,
        status="active",
        collateral={},
    )
    session.add(loan)
    await session.flush()
    if due_on is not None and kind != "gold":
        session.add(
            LoanScheduleItem(
                loan_id=loan.id,
                number=1,
                due_on=due_on,
                emi_paise=200_000,
                principal_paise=200_000,
                interest_paise=0,
                balance_paise=principal_paise - 200_000,
            )
        )
    await session.commit()
    return loan


async def add_policy(session, household_id: int, name: str, next_due_on: date) -> InsurancePolicy:
    policy = InsurancePolicy(
        household_id=household_id,
        category="health",
        name=name,
        premium_paise=250_000,
        frequency="annual",
        due_rule={},
        next_due_on=next_due_on,
        status="active",
    )
    session.add(policy)
    await session.commit()
    return policy


async def add_asset(
    session,
    household_id: int,
    name: str,
    valuation_on: date | None,
    *,
    category: str = "other",
    status: str = "active",
) -> Asset:
    asset = Asset(
        household_id=household_id,
        category=category,
        name=name,
        owner_allocations={},
        invested_paise=100_000,
        current_value_paise=100_000,
        valuation_on=valuation_on,
        status=status,
        details={},
    )
    session.add(asset)
    await session.commit()
    return asset


async def test_reminder_windows_due_dates_and_kinds(session, monkeypatch):
    today = TODAY
    monkeypatch.setattr(upcoming_service, "today_in", lambda timezone_name=None, **_: today)
    household = await add_household(session)

    await add_loan(session, household.id, "EMI in 3 days", due_on=today + timedelta(days=3))
    await add_loan(session, household.id, "EMI in 4 days", due_on=today + timedelta(days=4))
    await add_loan(
        session,
        household.id,
        "Maturity in 7 days",
        maturity_on=today + timedelta(days=7),
    )
    await add_loan(
        session,
        household.id,
        "Gold maturity in 30 days",
        kind="gold",
        start_on=date(2025, 3, 14),
        maturity_on=today + timedelta(days=30),
    )
    await add_loan(
        session,
        household.id,
        "Maturity in 15 days",
        maturity_on=today + timedelta(days=15),
    )
    await add_policy(session, household.id, "Premium 30", today + timedelta(days=30))
    await add_policy(session, household.id, "Premium 7", today + timedelta(days=7))
    await add_policy(session, household.id, "Premium 1", today + timedelta(days=1))
    await add_policy(session, household.id, "Premium 5", today + timedelta(days=5))

    await add_asset(session, household.id, "Stale flat", today - timedelta(days=100))
    await add_asset(session, household.id, "December valued", date(2025, 12, 20))
    await add_asset(session, household.id, "January valued", date(2026, 1, 5))
    await add_asset(session, household.id, "Never valued", None)
    await add_asset(
        session,
        household.id,
        "Business ledger",
        today - timedelta(days=100),
        category="business",
    )
    await add_asset(
        session,
        household.id,
        "Sold old",
        today - timedelta(days=100),
        status="sold",
    )

    summary = await reminders_service.run_daily_reminders(
        session, settings(), today=today
    )
    assert summary.households == 1
    assert summary.reminders_created == 9
    assert summary.emails_skipped == 1
    assert summary.emails_failed == 0
    assert summary.errors == 0

    notifications = await reminders_service.list_notifications(
        session, household.id, today=today
    )
    assert len(notifications) == 9
    by_kind: dict[str, list] = {}
    for item in notifications:
        by_kind.setdefault(item.kind.value, []).append(item)
    assert len(by_kind["emi"]) == 1
    emi = by_kind["emi"][0]
    assert emi.title == "EMI in 3 days: EMI #1"
    assert emi.due_date == today + timedelta(days=3)
    assert emi.days_until == 3
    assert emi.amount_paise == 200_000
    assert emi.loan_id is not None
    assert emi.overdue is False

    premiums = sorted(by_kind["insurance_premium"], key=lambda item: item.days_until or 0)
    assert [item.days_until for item in premiums] == [1, 7, 30]
    assert {item.policy_id for item in premiums} == {
        item.policy_id for item in premiums if item.policy_id is not None
    }
    assert [item.title for item in premiums] == ["Premium 1", "Premium 7", "Premium 30"]

    maturities = by_kind["loan_maturity"]
    assert len(maturities) == 1
    assert maturities[0].title == "Maturity in 7 days matures"
    assert maturities[0].days_until == 7
    assert maturities[0].amount_paise == 1_200_000
    assert len(by_kind["gold_loan_maturity"]) == 1
    gold = by_kind["gold_loan_maturity"][0]
    assert gold.title == "Gold maturity in 30 days closes"
    assert gold.days_until == 30
    assert gold.amount_paise == 1_200_000

    stale = by_kind["stale_valuation"]
    assert len(stale) == 1
    assert stale[0].title == "Valuation stale: Stale flat"
    assert "100 days old" in stale[0].summary
    assert stale[0].asset_id is not None
    assert stale[0].due_date is None

    valuations = by_kind["valuation"]
    assert {item.title for item in valuations} == {
        "Valuation due: December valued",
        "Valuation due: Never valued",
    }
    assert all(item.period == "2026-01" for item in valuations)

    # The run writes a descriptive audit summary that is not itself a notification.
    run_events = list(
        (
            await session.execute(
                select(ActivityEvent).where(
                    ActivityEvent.household_id == household.id,
                    ActivityEvent.action == "reminders.run",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(run_events) == 1
    assert "9 reminder(s) recorded" in run_events[0].summary
    assert "email skipped" in run_events[0].summary
    assert run_events[0].after_json["email_status"] == "skipped"


async def test_period_dedupe_reruns_and_new_windows(session):
    household = await add_household(session, email="dedupe@example.com")
    policy = await add_policy(
        session, household.id, "Annual health", date(2026, 2, 14)
    )
    asset = await add_asset(session, household.id, "Flat", date(2025, 12, 20))
    config = settings(stale_valuation_days=60)

    first = await reminders_service.run_daily_reminders(
        session, config, today=date(2026, 1, 15)
    )
    assert first.reminders_created == 2
    events_after_first = list(
        (
            await session.execute(
                select(ActivityEvent).where(
                    ActivityEvent.household_id == household.id,
                    ActivityEvent.action.like("reminder.%"),
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(events_after_first) == 2

    rerun = await reminders_service.run_daily_reminders(
        session, config, today=date(2026, 1, 15)
    )
    assert rerun.reminders_created == 0
    assert rerun.emails_skipped == 0
    assert len(
        list(
            (
                await session.execute(
                    select(ActivityEvent).where(
                        ActivityEvent.household_id == household.id,
                        ActivityEvent.action.like("reminder.%"),
                    )
                )
            )
            .scalars()
            .all()
        )
    ) == 2

    next_day = await reminders_service.run_daily_reminders(
        session, config, today=date(2026, 1, 16)
    )
    assert next_day.reminders_created == 0

    # A new month starts a new valuation period for the still-unvalued asset.
    february = await reminders_service.run_daily_reminders(
        session, config, today=date(2026, 2, 1)
    )
    assert february.reminders_created == 1

    # A different reminder window for the same premium due date is a new period.
    seven_day = await reminders_service.run_daily_reminders(
        session, config, today=date(2026, 2, 7)
    )
    assert seven_day.reminders_created == 1
    one_day = await reminders_service.run_daily_reminders(
        session, config, today=date(2026, 2, 13)
    )
    assert one_day.reminders_created == 1
    rerun_one_day = await reminders_service.run_daily_reminders(
        session, config, today=date(2026, 2, 13)
    )
    assert rerun_one_day.reminders_created == 0

    notifications = await reminders_service.list_notifications(
        session, household.id, limit=50, today=date(2026, 2, 13)
    )
    premium_items = [item for item in notifications if item.kind.value == "insurance_premium"]
    assert len(premium_items) == 3
    assert {item.period for item in premium_items} == {"2026-02-14"}
    valuation_items = [item for item in notifications if item.kind.value == "valuation"]
    assert len(valuation_items) == 2
    assert {item.period for item in valuation_items} == {"2026-01", "2026-02"}
    assert asset.id in {item.asset_id for item in valuation_items}
    assert policy.id in {item.policy_id for item in premium_items}


async def test_unconfigured_email_skips_without_calling_sender(session):
    household = await add_household(session, email="no-email@example.com")
    await add_policy(session, household.id, "Premium", TODAY + timedelta(days=7))

    async def unexpected_sender(*args, **kwargs):
        raise AssertionError("Sender must not be called when email is unconfigured")

    summary = await reminders_service.run_daily_reminders(
        session,
        settings(email_api_key=""),
        today=TODAY,
        email_sender=unexpected_sender,
    )
    assert summary.reminders_created == 1
    assert summary.emails_skipped == 1
    assert summary.emails_sent == 0
    assert summary.emails_failed == 0

    notifications = await reminders_service.list_notifications(
        session, household.id, today=TODAY
    )
    assert len(notifications) == 1
    run_event = await session.scalar(
        select(ActivityEvent).where(
            ActivityEvent.household_id == household.id,
            ActivityEvent.action == "reminders.run",
        )
    )
    assert run_event is not None
    assert "email skipped" in run_event.summary
    assert run_event.after_json["email_status"] == "skipped"


async def test_mocked_email_success_and_failure_never_block_notifications(session, caplog):
    success_requests: list[httpx.Request] = []

    def success_handler(request: httpx.Request) -> httpx.Response:
        success_requests.append(request)
        return httpx.Response(200, json={"id": "email_1"})

    configured = settings(
        email_from="Reminders <reminders@example.test>",
        email_api_url="https://mail.example.test/emails",
        email_api_key="re_secret_value",
    )
    household = await add_household(session, email="paid@example.com")
    await add_policy(session, household.id, "Annual health", TODAY + timedelta(days=7))

    caplog.set_level(logging.INFO)
    first = await reminders_service.run_daily_reminders(
        session,
        configured,
        today=TODAY,
        transport=httpx.MockTransport(success_handler),
    )
    assert first.reminders_created == 1
    assert first.emails_sent == 1
    assert len(success_requests) == 1
    request = success_requests[0]
    assert request.headers["Authorization"] == "Bearer re_secret_value"
    payload = json.loads(request.content)
    assert payload["from"] == "Reminders <reminders@example.test>"
    assert payload["to"] == ["paid@example.com"]
    assert payload["subject"] == "Wealth Tracker reminders for 2026-01-15"
    assert "Annual health due in 7 days" in payload["text"]
    assert "re_secret_value" not in caplog.text
    assert "Annual health due in 7 days" not in caplog.text

    # Rerun same period: no duplicate notification and no duplicate email.
    rerun = await reminders_service.run_daily_reminders(
        session,
        configured,
        today=TODAY,
        transport=httpx.MockTransport(success_handler),
    )
    assert rerun.reminders_created == 0
    assert rerun.emails_sent == 0
    assert len(success_requests) == 1

    # A new household whose provider send fails still keeps its in-app notification.
    failed_household = await add_household(
        session, name="Second household", email="failed@example.com"
    )
    await add_policy(
        session, failed_household.id, "Home insurance", TODAY + timedelta(days=30)
    )

    def failure_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"message": "provider down secret"})

    failed = await reminders_service.run_daily_reminders(
        session,
        configured,
        today=TODAY,
        transport=httpx.MockTransport(failure_handler),
    )
    assert failed.reminders_created == 1
    assert failed.emails_failed == 1
    assert "re_secret_value" not in caplog.text
    assert "provider down secret" not in caplog.text
    failed_notifications = await reminders_service.list_notifications(
        session, failed_household.id, today=TODAY
    )
    assert len(failed_notifications) == 1
    assert failed_notifications[0].title == "Home insurance"
    failed_run = await session.scalar(
        select(ActivityEvent).where(
            ActivityEvent.household_id == failed_household.id,
            ActivityEvent.action == "reminders.run",
        )
    )
    assert failed_run is not None
    assert "email failed" in failed_run.summary
    assert "provider down" not in failed_run.summary


async def test_household_and_entity_failure_isolation(session, monkeypatch):
    first = await add_household(session, name="First", email="first@example.com")
    second = await add_household(session, name="Second", email="second@example.com")
    await add_policy(session, first.id, "First premium", TODAY + timedelta(days=7))
    await add_policy(session, second.id, "Second premium", TODAY + timedelta(days=7))

    original_collect = reminders_service.collect_household_reminders
    first_id = first.id
    second_id = second.id

    async def flaky_collect(session_arg, household_id, settings_arg, today_arg):
        if household_id == first_id:
            raise RuntimeError("simulated household failure")
        return await original_collect(session_arg, household_id, settings_arg, today_arg)

    monkeypatch.setattr(reminders_service, "collect_household_reminders", flaky_collect)
    summary = await reminders_service.run_daily_reminders(
        session, settings(), today=TODAY
    )
    assert summary.errors == 1
    assert summary.reminders_created == 1
    assert await reminders_service.list_notifications(session, first_id, today=TODAY) == []
    assert len(await reminders_service.list_notifications(session, second_id, today=TODAY)) == 1

    monkeypatch.setattr(reminders_service, "collect_household_reminders", original_collect)

    # One broken asset does not prevent other assets in the same household from reminding.
    third = await add_household(session, name="Third", email="third@example.com")
    third_id = third.id
    await add_asset(session, third_id, "Broken asset", TODAY - timedelta(days=100))
    await add_asset(session, third_id, "Stale asset", TODAY - timedelta(days=100))

    original_staleness = assets_service.asset_staleness

    def flaky_staleness(asset, **kwargs):
        if asset.name == "Broken asset":
            raise ValueError("simulated asset failure")
        return original_staleness(asset, **kwargs)

    monkeypatch.setattr(assets_service, "asset_staleness", flaky_staleness)
    entity_summary = await reminders_service.run_daily_reminders(
        session, settings(), today=TODAY
    )
    assert entity_summary.reminders_created == 2  # first household + healthy third asset
    notifications = await reminders_service.list_notifications(
        session, third_id, today=TODAY
    )
    assert [item.title for item in notifications] == ["Valuation stale: Stale asset"]


async def test_emi_catch_up_missed_window_and_overdue_once(session):
    household = await add_household(session, email="catchup@example.com")
    await add_loan(
        session,
        household.id,
        "Soon",
        due_on=TODAY + timedelta(days=2),
        maturity_on=TODAY + timedelta(days=200),
    )
    await add_loan(
        session,
        household.id,
        "Overdue",
        due_on=TODAY - timedelta(days=2),
        maturity_on=TODAY + timedelta(days=200),
    )

    first = await reminders_service.run_daily_reminders(
        session, settings(), today=TODAY
    )
    assert first.reminders_created == 2
    notes = await reminders_service.list_notifications(
        session, household.id, today=TODAY
    )
    by_title = {item.title: item for item in notes}
    assert set(by_title) == {"Soon: EMI #1", "Overdue: EMI #1"}
    soon = by_title["Soon: EMI #1"]
    assert soon.days_until == 2
    assert soon.overdue is False
    assert "due in 2 days" in soon.summary
    overdue = by_title["Overdue: EMI #1"]
    assert overdue.days_until == -2
    assert overdue.overdue is True
    assert "overdue by 2 days" in overdue.summary

    events = list(
        (
            await session.execute(
                select(ActivityEvent).where(
                    ActivityEvent.household_id == household.id,
                    ActivityEvent.action == "reminder.emi",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(events) == 2
    assert all(event.after_json["window_days"] == 3 for event in events)
    assert all(event.after_json["dedupe_key"].endswith(":3d") for event in events)

    # Catch-up days and later overdue days reuse the same stable 3-day dedupe key.
    rerun = await reminders_service.run_daily_reminders(
        session, settings(), today=TODAY + timedelta(days=1)
    )
    assert rerun.reminders_created == 0
    updated = await reminders_service.list_notifications(
        session, household.id, today=TODAY + timedelta(days=1)
    )
    assert sorted(item.days_until for item in updated if item.days_until is not None) == [
        -3,
        1,
    ]
    assert len(updated) == 2


async def test_list_notifications_hides_resolved_obligations_and_scopes_household(session):
    household = await add_household(session, name="Main", email="main@example.com")
    other = await add_household(session, name="Other", email="other@example.com")

    emi_loan = await add_loan(
        session,
        household.id,
        "EMI loan",
        due_on=TODAY + timedelta(days=3),
        maturity_on=TODAY + timedelta(days=200),
    )
    maturity_loan = await add_loan(
        session,
        household.id,
        "Maturity loan",
        maturity_on=TODAY + timedelta(days=7),
    )
    advance_policy = await add_policy(
        session, household.id, "Advance premium", TODAY + timedelta(days=7)
    )
    close_policy = await add_policy(
        session, household.id, "Close policy", TODAY + timedelta(days=30)
    )
    stale_asset = await add_asset(
        session, household.id, "Stale asset", TODAY - timedelta(days=100)
    )
    valued_asset = await add_asset(
        session, household.id, "Valued asset", date(2025, 12, 20)
    )
    still_policy = await add_policy(
        session, household.id, "Still due", TODAY + timedelta(days=7)
    )
    other_policy = await add_policy(
        session, other.id, "Other household policy", TODAY + timedelta(days=7)
    )

    summary = await reminders_service.run_daily_reminders(
        session, settings(), today=TODAY
    )
    assert summary.reminders_created == 8
    main_notes = await reminders_service.list_notifications(
        session, household.id, today=TODAY
    )
    assert len(main_notes) == 7
    assert all(item.title != "Other household policy" for item in main_notes)
    other_notes = await reminders_service.list_notifications(
        session, other.id, today=TODAY
    )
    assert [item.title for item in other_notes] == ["Other household policy"]

    emi_loan.opening_paid_instalments = 1
    maturity_loan.status = "closed"
    advance_policy.next_due_on = TODAY + timedelta(days=400)
    close_policy.status = "closed"
    stale_asset.valuation_on = TODAY
    valued_asset.valuation_on = TODAY
    await session.commit()

    remaining = await reminders_service.list_notifications(
        session, household.id, today=TODAY
    )
    assert [item.title for item in remaining] == [still_policy.name]
    assert remaining[0].policy_id == still_policy.id
    assert still_policy.id not in {advance_policy.id, close_policy.id}
    # Other household's reminder stays isolated and resolved-filtered independently.
    assert [
        item.title
        for item in await reminders_service.list_notifications(
            session, other.id, today=TODAY
        )
    ] == [other_policy.name]
    assert emi_loan.id != maturity_loan.id


async def test_failed_email_is_retried_without_duplicate_in_app_notification(session):
    requests: list[httpx.Request] = []

    def flaky_handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(500, json={"message": "transient down"})
        return httpx.Response(200, json={"id": "email_retry"})

    config = settings(
        email_from="Reminders <reminders@example.test>",
        email_api_url="https://mail.example.test/emails",
        email_api_key="re_retry_secret",
    )
    household = await add_household(session, email="retry@example.com")
    await add_policy(session, household.id, "Annual health", TODAY + timedelta(days=7))

    first = await reminders_service.run_daily_reminders(
        session,
        config,
        today=TODAY,
        transport=httpx.MockTransport(flaky_handler),
    )
    assert first.reminders_created == 1
    assert first.emails_failed == 1
    events = list(
        (
            await session.execute(
                select(ActivityEvent).where(
                    ActivityEvent.household_id == household.id,
                    ActivityEvent.action.like("reminder.%"),
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(events) == 1
    assert events[0].after_json["email_status"] == "failed"
    assert events[0].after_json["email_attempts"] == 1
    assert events[0].after_json["email_error"] == "http_500"
    assert len(await reminders_service.list_notifications(session, household.id, today=TODAY)) == 1

    retry = await reminders_service.run_daily_reminders(
        session,
        config,
        today=TODAY,
        transport=httpx.MockTransport(flaky_handler),
    )
    assert retry.reminders_created == 0
    assert retry.emails_sent == 1
    assert retry.emails_failed == 0
    assert len(requests) == 2
    assert "Annual health due in 7 days" in json.loads(requests[1].content)["text"]
    events = list(
        (
            await session.execute(
                select(ActivityEvent).where(
                    ActivityEvent.household_id == household.id,
                    ActivityEvent.action.like("reminder.%"),
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(events) == 1
    assert events[0].after_json["email_status"] == "sent"
    assert events[0].after_json["email_attempts"] == 2
    assert "email_error" not in events[0].after_json
    assert len(await reminders_service.list_notifications(session, household.id, today=TODAY)) == 1

    final = await reminders_service.run_daily_reminders(
        session,
        config,
        today=TODAY,
        transport=httpx.MockTransport(flaky_handler),
    )
    assert final.reminders_created == 0
    assert final.emails_sent == 0
    assert len(requests) == 2


async def test_failed_email_for_resolved_reminder_is_not_retried(session):
    requests: list[httpx.Request] = []

    def failure_handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(500)

    config = settings(
        email_api_url="https://mail.example.test/emails",
        email_api_key="re_secret",
    )
    household = await add_household(session, email="resolved@example.com")
    policy = await add_policy(
        session, household.id, "Policy", TODAY + timedelta(days=7)
    )
    first = await reminders_service.run_daily_reminders(
        session,
        config,
        today=TODAY,
        transport=httpx.MockTransport(failure_handler),
    )
    assert first.emails_failed == 1
    policy.status = "closed"
    await session.commit()

    second = await reminders_service.run_daily_reminders(
        session,
        config,
        today=TODAY,
        transport=httpx.MockTransport(failure_handler),
    )
    assert second.emails_failed == 0
    assert second.emails_sent == 0
    assert len(requests) == 1
    assert await reminders_service.list_notifications(session, household.id, today=TODAY) == []


async def test_upcoming_query_failure_rolls_back_savepoint_and_keeps_assets(
    session, monkeypatch
):
    household = await add_household(session, email="savepoint@example.com")
    await add_asset(session, household.id, "Stale asset", TODAY - timedelta(days=100))

    async def broken_upcoming(session_arg, household_id, *, days=60, today=None):
        await session_arg.execute(text("SELECT * FROM missing_reminder_table"))
        return []

    monkeypatch.setattr(upcoming_service, "list_upcoming", broken_upcoming)
    summary = await reminders_service.run_daily_reminders(
        session, settings(), today=TODAY
    )
    assert summary.errors == 0
    assert summary.reminders_created == 1
    notifications = await reminders_service.list_notifications(
        session, household.id, today=TODAY
    )
    assert [item.title for item in notifications] == ["Valuation stale: Stale asset"]



async def test_term_driven_deposits_skip_valuation_reminders_and_resolve_existing(session):
    household = await add_household(session, email="deposit-reminders@example.com")
    term_details = {
        "principal_paise": 1_000_000,
        "annual_rate_pct": "7",
        "start_on": "2025-01-01",
        "tenure_months": 12,
    }
    term_fd = await add_asset(session, household.id, "Term FD", None, category="fd")
    term_fd.details = dict(term_details)
    legacy_fd = await add_asset(session, household.id, "Legacy FD", None, category="fd")
    legacy_rd = await add_asset(
        session, household.id, "Legacy RD", None, category="rd"
    )
    converted_fd = await add_asset(
        session, household.id, "Converted FD", None, category="fd"
    )
    await session.commit()

    first = await reminders_service.run_daily_reminders(
        session, settings(), today=TODAY
    )
    assert first.reminders_created == 3
    notifications = await reminders_service.list_notifications(
        session, household.id, today=TODAY
    )
    titles = {item.title for item in notifications}
    assert "Valuation due: Term FD" not in titles
    assert "Valuation due: Legacy FD" in titles
    assert "Valuation due: Legacy RD" in titles
    assert "Valuation due: Converted FD" in titles
    assert all(item.kind.value == "valuation" for item in notifications)
    assert {item.asset_id for item in notifications} == {
        legacy_fd.id,
        legacy_rd.id,
        converted_fd.id,
    }

    # Converting an asset to term-driven mode resolves a previously persisted valuation
    # reminder in GET /notifications and stops future monthly reminders.
    converted_fd.details = dict(term_details)
    await session.commit()
    reconciled = await reminders_service.list_notifications(
        session, household.id, today=TODAY
    )
    assert {item.title for item in reconciled} == {
        "Valuation due: Legacy FD",
        "Valuation due: Legacy RD",
    }
    rerun = await reminders_service.run_daily_reminders(
        session, settings(), today=TODAY
    )
    assert rerun.reminders_created == 0
    after_rerun = await reminders_service.list_notifications(
        session, household.id, today=TODAY
    )
    assert {item.title for item in after_rerun} == {
        "Valuation due: Legacy FD",
        "Valuation due: Legacy RD",
    }


def test_household_lock_uses_select_for_update_on_postgres():
    statement = reminders_service._household_lock_statement(42)
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "FOR UPDATE" in sql
    assert "households.id" in sql


async def test_reminder_job_wrapper_never_raises(session, monkeypatch):
    from wealthtracker.jobs import scheduler as scheduler_module

    async def failing_runner(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(
        scheduler_module.reminders_service, "run_daily_reminders", failing_runner
    )
    await scheduler_module.run_reminders(settings())

    class BrokenSettings:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("invalid settings")

    monkeypatch.setattr(scheduler_module, "Settings", BrokenSettings)
    await scheduler_module.run_reminders()


async def test_credit_card_bill_reminders_notifications_digest_and_clearing(session):
    household = await add_household(session, name="Card household", email="cards@example.com")
    other_household = await add_household(session, name="Other household", email="other@example.com")

    card = CreditCard(
        household_id=household.id,
        name="Everyday card",
        due_day=15,
        status="active",
    )
    session.add(card)
    await session.flush()

    overdue_bill = CreditCardBill(
        household_id=household.id,
        credit_card_id=card.id,
        billing_month="2025-12",
        due_date=TODAY - timedelta(days=2),
        statement_amount_paise=600_000,
        paid_amount_paise=200_000,
        status="partial",
    )
    due_today_bill = CreditCardBill(
        household_id=household.id,
        credit_card_id=card.id,
        billing_month="2026-01",
        due_date=TODAY,
        statement_amount_paise=350_000,
        paid_amount_paise=0,
        status="unpaid",
    )
    week_bill = CreditCardBill(
        household_id=household.id,
        credit_card_id=card.id,
        billing_month="2026-02",
        due_date=TODAY + timedelta(days=7),
        statement_amount_paise=450_000,
        paid_amount_paise=0,
        status="unpaid",
    )
    month_bill = CreditCardBill(
        household_id=household.id,
        credit_card_id=card.id,
        billing_month="2026-03",
        due_date=TODAY + timedelta(days=30),
        statement_amount_paise=250_000,
        paid_amount_paise=0,
        status="unpaid",
    )
    zero_bill = CreditCardBill(
        household_id=household.id,
        credit_card_id=card.id,
        billing_month="2025-11",
        due_date=TODAY - timedelta(days=5),
        statement_amount_paise=0,
        paid_amount_paise=0,
        status="unpaid",
    )
    paid_bill = CreditCardBill(
        household_id=household.id,
        credit_card_id=card.id,
        billing_month="2025-10",
        due_date=TODAY - timedelta(days=10),
        statement_amount_paise=500_000,
        paid_amount_paise=500_000,
        status="paid",
    )
    session.add_all([overdue_bill, due_today_bill, week_bill, month_bill, zero_bill, paid_bill])
    await session.commit()

    captured_emails: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_emails.append(json.loads(request.content.decode()))
        return httpx.Response(200, json={"id": "msg_cc"})

    email_settings = settings(
        email_api_key="test-key",
        email_api_url="https://example.test/emails",
        email_from="alerts@example.test",
    )
    summary = await reminders_service.run_daily_reminders(
        session,
        email_settings,
        today=TODAY,
        transport=httpx.MockTransport(handler),
    )
    assert summary.reminders_created == 4
    assert summary.emails_sent == 1
    assert len(captured_emails) == 1
    assert captured_emails[0]["to"] == ["cards@example.com"]
    digest_body = captured_emails[0]["text"]
    assert "Everyday card: Bill 2025-12 overdue by 2 days" in digest_body
    assert "₹4,000" in digest_body  # remaining amount 600_000 - 200_000
    assert "Everyday card: Bill 2026-01 due today" in digest_body
    assert "Everyday card: Bill 2026-02 due in 7 days" in digest_body
    assert "Everyday card: Bill 2026-03 due in 30 days" in digest_body
    assert "2025-11" not in digest_body
    assert "2025-10" not in digest_body

    # Dedupe: running again on the same day creates no duplicate reminders or emails.
    rerun = await reminders_service.run_daily_reminders(
        session,
        email_settings,
        today=TODAY,
        transport=httpx.MockTransport(handler),
    )
    assert rerun.reminders_created == 0
    assert rerun.emails_sent == 0

    # Notifications surface all 4 active bills for this household and none for the other.
    notifs = await reminders_service.list_notifications(session, household.id, today=TODAY)
    assert {n.source_id for n in notifs} == {
        overdue_bill.id,
        due_today_bill.id,
        week_bill.id,
        month_bill.id,
    }
    assert all(n.kind.value == "credit_card_bill" and n.credit_card_id == card.id for n in notifs)
    assert await reminders_service.list_notifications(session, other_household.id, today=TODAY) == []

    # Marking a bill paid clears it immediately from notifications.
    overdue_bill.status = "paid"
    overdue_bill.paid_amount_paise = overdue_bill.statement_amount_paise
    await session.commit()
    after_paid = await reminders_service.list_notifications(session, household.id, today=TODAY)
    assert {n.source_id for n in after_paid} == {
        due_today_bill.id,
        week_bill.id,
        month_bill.id,
    }
