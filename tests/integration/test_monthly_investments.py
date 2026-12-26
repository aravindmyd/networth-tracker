"""Recurring monthly investment plan: job, idempotency, API state and scheduler tests."""

from __future__ import annotations

from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from wealthtracker.db import session_factory
from wealthtracker.domain.dates import business_today
from wealthtracker.models import ActivityEvent, Asset, Household, InvestmentTransaction
from wealthtracker.schemas import AssetCreate, InvestmentTransactionCreate
from wealthtracker.services import assets as assets_service
from wealthtracker.services import investments as investments_service

TODAY = date(2026, 2, 10)
PASSWORD = "WealthLedger#2026"


async def add_household(session, name="Test household", timezone="Asia/Kolkata") -> Household:
    household = Household(name=name, timezone=timezone)
    session.add(household)
    await session.commit()
    return household


async def add_investment_asset(
    session,
    household_id: int,
    name: str = "NPS Tier 1",
    *,
    category: str = "nps",
    monthly_paise: int = 50_000,
    invested_paise: int = 100_000,
    acquired_on: date = date(2025, 1, 1),
) -> Asset:
    return await assets_service.create_asset(
        session,
        AssetCreate(
            household_id=household_id,
            category=category,  # type: ignore[arg-type]
            name=name,
            invested_paise=invested_paise,
            current_value_paise=invested_paise,
            monthly_investment_paise=monthly_paise,
            acquired_on=acquired_on,
        ),
    )


async def monthly_transactions(session, asset_id: int) -> list[InvestmentTransaction]:
    return list(
        (
            await session.execute(
                select(InvestmentTransaction)
                .where(
                    InvestmentTransaction.asset_id == asset_id,
                    InvestmentTransaction.kind == "investment",
                    InvestmentTransaction.note == investments_service.MONTHLY_INVESTMENT_NOTE,
                )
                .order_by(InvestmentTransaction.on, InvestmentTransaction.id)
            )
        )
        .scalars()
        .all()
    )


async def auto_events(session, asset_id: int) -> list[ActivityEvent]:
    return list(
        (
            await session.execute(
                select(ActivityEvent)
                .where(
                    ActivityEvent.entity_type == "asset",
                    ActivityEvent.entity_id == asset_id,
                    ActivityEvent.action == "asset.investment",
                    ActivityEvent.source == "system",
                )
                .order_by(ActivityEvent.id)
            )
        )
        .scalars()
        .all()
    )


async def register(client, email="monthly@example.com"):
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


def test_business_today_kolkata_month_boundary():
    # 18:29 UTC on 31 Jan is 23:59 IST; 18:30 UTC is 00:00 IST on 1 Feb.
    assert business_today(datetime(2026, 1, 31, 18, 29, tzinfo=UTC)) == date(2026, 1, 31)
    assert business_today(datetime(2026, 1, 31, 18, 30, tzinfo=UTC)) == date(2026, 2, 1)


async def test_monthly_job_creates_once_per_month_and_audits(session):
    household = await add_household(session)
    asset = await add_investment_asset(session, household.id, monthly_paise=50_000)

    first = await investments_service.run_monthly_investments(session, today=TODAY)
    assert first.households == 1
    assert first.assets_checked == 1
    assert first.created == 1
    assert first.skipped == 0
    assert first.errors == 0

    rows = await monthly_transactions(session, asset.id)
    assert len(rows) == 1
    row = rows[0]
    assert row.on == TODAY
    assert row.amount_paise == 50_000
    assert row.note == "Monthly investment"

    await session.refresh(asset)
    assert asset.invested_paise == 150_000
    assert asset.current_value_paise == 150_000

    summary = await investments_service.get_investment_summary(
        session, asset.id, household.id, today=TODAY
    )
    assert summary["total_contributions_paise"] == 150_000
    assert summary["monthly_plan"] == {
        "amount_paise": 50_000,
        "month": "2026-02",
        "status": "recorded",
        "source": "auto",
        "recorded_transaction_id": row.id,
        "recorded_paise": 50_000,
        "recorded_on": TODAY,
    }

    events = await auto_events(session, asset.id)
    assert len(events) == 1
    event = events[0]
    assert event.actor == "scheduler"
    assert event.after_json is not None
    assert event.after_json["monthly_investment"] is True
    assert event.after_json["month"] == "2026-02"
    assert event.after_json["transaction_id"] == row.id
    assert event.after_json["dedupe_key"] == f"monthly_investment:asset:{asset.id}:2026-02"
    fingerprint = event.after_json["transaction_fingerprint"]
    assert fingerprint["id"] == row.id
    assert fingerprint["asset_id"] == asset.id
    assert fingerprint["kind"] == "investment"
    assert fingerprint["note"] == "Monthly investment"
    assert fingerprint["created_at"]
    assert "Monthly investment" in event.summary

    # Reruns on the same or another day in the same month do not duplicate.
    second = await investments_service.run_monthly_investments(session, today=TODAY)
    assert second.created == 0
    assert second.skipped == 1
    third = await investments_service.run_monthly_investments(
        session, today=date(2026, 2, 28)
    )
    assert third.created == 0
    assert third.skipped == 1
    assert len(await monthly_transactions(session, asset.id)) == 1
    assert len(await auto_events(session, asset.id)) == 1

    # A new business month creates a new contribution.
    march = await investments_service.run_monthly_investments(
        session, today=date(2026, 3, 1)
    )
    assert march.created == 1
    rows = await monthly_transactions(session, asset.id)
    assert [r.on for r in rows] == [TODAY, date(2026, 3, 1)]
    march_summary = await investments_service.get_investment_summary(
        session, asset.id, household.id, today=date(2026, 3, 1)
    )
    assert march_summary["monthly_plan"]["status"] == "recorded"
    assert march_summary["monthly_plan"]["source"] == "auto"


async def test_monthly_job_uses_default_business_today(session, monkeypatch):
    household = await add_household(session)
    asset = await add_investment_asset(session, household.id, monthly_paise=25_000)
    monkeypatch.setattr(investments_service, "business_today", lambda: date(2026, 2, 1))
    summary = await investments_service.run_monthly_investments(session)
    assert summary.created == 1
    rows = await monthly_transactions(session, asset.id)
    assert [row.on for row in rows] == [date(2026, 2, 1)]


async def test_monthly_job_respects_manual_one_click_contribution(session):
    household = await add_household(session)
    asset = await add_investment_asset(session, household.id, monthly_paise=40_000)
    manual = await investments_service.add_investment_transaction(
        session,
        asset.id,
        household.id,
        InvestmentTransactionCreate(
            kind="investment",
            amount_paise=40_000,
            on=TODAY,
            note="Monthly investment",
        ),
    )
    summary = await investments_service.run_monthly_investments(session, today=TODAY)
    assert summary.created == 0
    assert summary.skipped == 1
    rows = await monthly_transactions(session, asset.id)
    assert [row.id for row in rows] == [manual.id]
    assert await auto_events(session, asset.id) == []

    state = await investments_service.get_investment_summary(
        session, asset.id, household.id, today=TODAY
    )
    assert state["monthly_plan"]["status"] == "recorded"
    assert state["monthly_plan"]["source"] == "manual"
    assert state["monthly_plan"]["recorded_transaction_id"] == manual.id


async def test_monthly_job_catches_up_current_month_and_skips_missed_closed_month(session):
    household = await add_household(session)
    asset = await add_investment_asset(session, household.id, monthly_paise=60_000)

    # Missed the 1st: a later daily run still records the current month dated that day.
    feb = await investments_service.run_monthly_investments(
        session, today=date(2026, 2, 5)
    )
    assert feb.created == 1
    row = (await monthly_transactions(session, asset.id))[0]
    assert row.on == date(2026, 2, 5)

    # No run at all in March: April only records April, never backfills March.
    april = await investments_service.run_monthly_investments(
        session, today=date(2026, 4, 1)
    )
    assert april.created == 1
    rows = await monthly_transactions(session, asset.id)
    assert [r.on for r in rows] == [date(2026, 2, 5), date(2026, 4, 1)]


async def test_monthly_job_skips_month_when_auto_entry_removed_then_resumes(session):
    household = await add_household(session)
    asset = await add_investment_asset(session, household.id, monthly_paise=30_000)
    await investments_service.run_monthly_investments(session, today=TODAY)
    row = (await monthly_transactions(session, asset.id))[0]
    await investments_service.remove_investment_transaction(
        session, asset.id, row.id, household.id
    )

    state = await investments_service.get_investment_summary(
        session, asset.id, household.id, today=TODAY
    )
    assert state["monthly_plan"]["status"] == "skipped"
    assert state["monthly_plan"]["recorded_transaction_id"] is None

    rerun = await investments_service.run_monthly_investments(
        session, today=date(2026, 2, 12)
    )
    assert rerun.created == 0
    assert rerun.skipped == 1
    assert await monthly_transactions(session, asset.id) == []

    next_month = await investments_service.run_monthly_investments(
        session, today=date(2026, 3, 1)
    )
    assert next_month.created == 1
    rows = await monthly_transactions(session, asset.id)
    assert [row.on for row in rows] == [date(2026, 3, 1)]


async def test_edit_auto_entry_note_away_from_marker_skips_month(session):
    household = await add_household(session)
    asset = await add_investment_asset(session, household.id, monthly_paise=30_000)
    await investments_service.run_monthly_investments(session, today=TODAY)
    row = (await monthly_transactions(session, asset.id))[0]
    await investments_service.update_investment_transaction(
        session,
        asset.id,
        row.id,
        household.id,
        InvestmentTransactionCreate(
            kind="investment",
            amount_paise=row.amount_paise,
            on=row.on,
            note="Staff contribution",
        ),
    )
    state = await investments_service.get_investment_summary(
        session, asset.id, household.id, today=TODAY
    )
    assert state["monthly_plan"]["status"] == "skipped"
    assert state["monthly_plan"]["recorded_transaction_id"] is None

    rerun = await investments_service.run_monthly_investments(
        session, today=date(2026, 2, 12)
    )
    assert rerun.created == 0
    assert rerun.skipped == 1
    assert await monthly_transactions(session, asset.id) == []
    all_rows = list(
        (
            await session.execute(
                select(InvestmentTransaction)
                .where(InvestmentTransaction.asset_id == asset.id)
                .order_by(InvestmentTransaction.id)
            )
        )
        .scalars()
        .all()
    )
    assert [r.note for r in all_rows] == ["Opening investment", "Staff contribution"]


async def test_edit_auto_entry_amount_keeps_recorded_auto_without_duplicate(session):
    household = await add_household(session)
    asset = await add_investment_asset(session, household.id, monthly_paise=30_000)
    await investments_service.run_monthly_investments(session, today=TODAY)
    row = (await monthly_transactions(session, asset.id))[0]
    await investments_service.update_investment_transaction(
        session,
        asset.id,
        row.id,
        household.id,
        InvestmentTransactionCreate(
            kind="investment",
            amount_paise=45_000,
            on=row.on,
            note="Monthly investment",
        ),
    )
    state = await investments_service.get_investment_summary(
        session, asset.id, household.id, today=TODAY
    )
    assert state["monthly_plan"]["status"] == "recorded"
    assert state["monthly_plan"]["source"] == "auto"
    assert state["monthly_plan"]["recorded_paise"] == 45_000

    rerun = await investments_service.run_monthly_investments(
        session, today=date(2026, 2, 12)
    )
    assert rerun.created == 0
    assert rerun.skipped == 1
    rows = await monthly_transactions(session, asset.id)
    assert len(rows) == 1
    assert rows[0].amount_paise == 45_000


async def test_manual_one_click_removal_returns_pending_then_auto_creates(session):
    household = await add_household(session)
    asset = await add_investment_asset(session, household.id, monthly_paise=30_000)
    manual = await investments_service.add_investment_transaction(
        session,
        asset.id,
        household.id,
        InvestmentTransactionCreate(
            kind="investment",
            amount_paise=30_000,
            on=TODAY,
            note="Monthly investment",
        ),
    )
    await investments_service.remove_investment_transaction(
        session, asset.id, manual.id, household.id
    )
    pending = await investments_service.get_investment_summary(
        session, asset.id, household.id, today=TODAY
    )
    assert pending["monthly_plan"]["status"] == "pending"

    rerun = await investments_service.run_monthly_investments(session, today=TODAY)
    assert rerun.created == 1
    recorded = await investments_service.get_investment_summary(
        session, asset.id, household.id, today=TODAY
    )
    assert recorded["monthly_plan"]["status"] == "recorded"
    assert recorded["monthly_plan"]["source"] == "auto"
    rows = await monthly_transactions(session, asset.id)
    assert len(rows) == 1
    assert rows[0].amount_paise == 30_000


async def test_manual_replacement_after_deleting_auto_is_not_marked_auto_on_sqlite(session):
    household = await add_household(session)
    asset = await add_investment_asset(session, household.id, monthly_paise=50_000)
    await investments_service.run_monthly_investments(session, today=TODAY)
    auto = (await monthly_transactions(session, asset.id))[0]
    await investments_service.remove_investment_transaction(
        session, asset.id, auto.id, household.id
    )
    replacement = await investments_service.add_investment_transaction(
        session,
        asset.id,
        household.id,
        InvestmentTransactionCreate(
            kind="investment",
            amount_paise=50_000,
            on=TODAY,
            note="Monthly investment",
        ),
    )
    # SQLite reuses the deleted rowid; the creation-time fingerprint must still prevent the
    # replacement manual row from being mislabelled as the old auto entry.
    assert replacement.id == auto.id
    state = await investments_service.get_investment_summary(
        session, asset.id, household.id, today=TODAY
    )
    assert state["monthly_plan"]["status"] == "recorded"
    assert state["monthly_plan"]["source"] == "manual"
    assert state["monthly_plan"]["recorded_transaction_id"] == replacement.id

    rerun = await investments_service.run_monthly_investments(session, today=TODAY)
    assert rerun.created == 0
    assert rerun.skipped == 1
    still_manual = await investments_service.get_investment_summary(
        session, asset.id, household.id, today=TODAY
    )
    assert still_manual["monthly_plan"]["source"] == "manual"


async def test_monthly_catch_up_after_same_month_value_update(session):
    household = await add_household(session)
    asset = await add_investment_asset(session, household.id, monthly_paise=50_000)
    await investments_service.add_investment_transaction(
        session,
        asset.id,
        household.id,
        InvestmentTransactionCreate(
            kind="value_update",
            amount_paise=120_000,
            on=date(2026, 2, 2),
            note="Interest credited",
        ),
    )
    run = await investments_service.run_monthly_investments(
        session, today=date(2026, 2, 5)
    )
    assert run.created == 1
    state = await investments_service.get_investment_summary(
        session, asset.id, household.id, today=date(2026, 2, 5)
    )
    assert state["total_contributions_paise"] == 150_000
    assert state["invested_paise"] == 150_000
    assert state["current_value_paise"] == 170_000
    assert state["gain_paise"] == 20_000
    assert state["monthly_plan"]["status"] == "recorded"
    assert state["monthly_plan"]["source"] == "auto"
    assert state["transactions"][-1]["kind"] == "investment"
    assert state["transactions"][-1]["on"] == date(2026, 2, 5)
    assert state["transactions"][-1]["value_after_paise"] == 170_000


async def test_unrelated_note_investment_does_not_suppress_monthly_plan(session):
    household = await add_household(session)
    asset = await add_investment_asset(session, household.id, monthly_paise=50_000)
    await investments_service.add_investment_transaction(
        session,
        asset.id,
        household.id,
        InvestmentTransactionCreate(
            kind="investment",
            amount_paise=30_000,
            on=date(2026, 2, 3),
            note="Bonus top-up",
        ),
    )
    pending = await investments_service.get_investment_summary(
        session, asset.id, household.id, today=TODAY
    )
    assert pending["monthly_plan"]["status"] == "pending"
    run = await investments_service.run_monthly_investments(session, today=TODAY)
    assert run.created == 1
    recorded = await investments_service.get_investment_summary(
        session, asset.id, household.id, today=TODAY
    )
    assert recorded["monthly_plan"]["status"] == "recorded"
    assert recorded["monthly_plan"]["source"] == "auto"
    assert recorded["total_contributions_paise"] == 180_000
    rows = await monthly_transactions(session, asset.id)
    assert len(rows) == 1
    assert rows[0].amount_paise == 50_000


async def test_monthly_job_skips_unset_zero_non_ledger_and_inactive(session):
    household = await add_household(session)
    unset = await add_investment_asset(session, household.id, "EPF", category="epf", monthly_paise=0)
    plot = await assets_service.create_asset(
        session,
        AssetCreate(
            household_id=household.id,
            category="real_estate",  # type: ignore[arg-type]
            name="Plot",
            invested_paise=100_000,
            current_value_paise=100_000,
            acquired_on=date(2025, 1, 1),
        ),
    )
    plot.monthly_investment_paise = 50_000  # defensive: stale/imported non-ledger row
    archived = await add_investment_asset(
        session, household.id, "Archived stocks", category="stocks", monthly_paise=20_000
    )
    archived.status = "archived"
    sold = await add_investment_asset(
        session, household.id, "Sold funds", category="mutual_funds", monthly_paise=20_000
    )
    sold.status = "sold"
    await session.commit()

    summary = await investments_service.run_monthly_investments(session, today=TODAY)
    assert summary.created == 0
    assert summary.assets_checked == 0
    assert await monthly_transactions(session, unset.id) == []
    assert await monthly_transactions(session, plot.id) == []
    assert await monthly_transactions(session, archived.id) == []
    assert await monthly_transactions(session, sold.id) == []

    unset_state = await investments_service.get_investment_summary(
        session, unset.id, household.id, today=TODAY
    )
    assert unset_state["monthly_plan"]["status"] == "unset"
    archived_state = await investments_service.get_investment_summary(
        session, archived.id, household.id, today=TODAY
    )
    assert archived_state["monthly_plan"]["status"] == "inactive"
    sold_state = await investments_service.get_investment_summary(
        session, sold.id, household.id, today=TODAY
    )
    assert sold_state["monthly_plan"]["status"] == "inactive"


async def test_monthly_job_multiple_households_assets_and_failure_isolation(session, monkeypatch):
    h1 = await add_household(session, "Household 1")
    h2 = await add_household(session, "Household 2")
    nps = await add_investment_asset(session, h1.id, "NPS", category="nps", monthly_paise=10_000)
    epf = await add_investment_asset(session, h1.id, "EPF", category="epf", monthly_paise=20_000)
    mf = await add_investment_asset(
        session, h2.id, "Index fund", category="mutual_funds", monthly_paise=30_000
    )

    summary = await investments_service.run_monthly_investments(session, today=TODAY)
    assert summary.households == 2
    assert summary.assets_checked == 3
    assert summary.created == 3
    assert summary.errors == 0
    assert len(await monthly_transactions(session, nps.id)) == 1
    assert len(await monthly_transactions(session, epf.id)) == 1
    assert len(await monthly_transactions(session, mf.id)) == 1
    assert (await monthly_transactions(session, mf.id))[0].amount_paise == 30_000

    # Asset-level failure occurs after the ledger row is flushed and the asset is synced;
    # the savepoint must roll back both plus the audit marker while the other asset commits.
    h3 = await add_household(session, "Household 3")
    bad = await add_investment_asset(
        session, h3.id, "Broken", category="stocks", monthly_paise=15_000
    )
    good = await add_investment_asset(
        session, h3.id, "Good", category="stocks", monthly_paise=25_000
    )
    bad_id = bad.id
    good_id = good.id
    original_record_activity = investments_service.record_activity

    async def flaky_record_activity(session_arg, **kwargs):
        if kwargs.get("actor") == "scheduler" and kwargs.get("entity_id") == bad_id:
            raise RuntimeError("audit boom")
        return await original_record_activity(session_arg, **kwargs)

    monkeypatch.setattr(investments_service, "record_activity", flaky_record_activity)
    isolated = await investments_service.run_monthly_investments(session, today=TODAY)
    assert isolated.created == 1
    assert isolated.skipped == 3  # the first three assets already have this month's entry
    assert isolated.errors == 1
    assert await monthly_transactions(session, bad_id) == []
    await session.refresh(bad)
    assert bad.invested_paise == 100_000
    assert bad.current_value_paise == 100_000
    assert await auto_events(session, bad_id) == []
    assert len(await monthly_transactions(session, good_id)) == 1
    await session.refresh(good)
    assert good.invested_paise == 125_000
    assert good.current_value_paise == 125_000
    assert len(await auto_events(session, good_id)) == 1


async def test_monthly_job_household_commit_failure_rolls_back_and_does_not_count_created(
    session, monkeypatch
):
    household = await add_household(session)
    asset = await add_investment_asset(session, household.id, monthly_paise=35_000)
    asset_id = asset.id
    original_commit = type(session).commit
    calls = {"count": 0}

    async def flaky_commit(self):
        calls["count"] += 1
        if calls["count"] == 2:  # id-list commit succeeds; household commit fails
            raise RuntimeError("commit boom")
        return await original_commit(self)

    monkeypatch.setattr(type(session), "commit", flaky_commit)
    summary = await investments_service.run_monthly_investments(session, today=TODAY)
    monkeypatch.setattr(type(session), "commit", original_commit)

    assert summary.households == 1
    assert summary.created == 0
    assert summary.skipped == 0
    assert summary.errors == 1
    assert await monthly_transactions(session, asset_id) == []
    await session.refresh(asset)
    assert asset.invested_paise == 100_000
    assert asset.current_value_paise == 100_000
    assert await auto_events(session, asset_id) == []


async def test_monthly_job_after_redemption_and_ignores_archived(session):
    household = await add_household(session)
    stocks = await add_investment_asset(
        session, household.id, "Stocks", category="stocks", monthly_paise=20_000
    )
    await investments_service.add_investment_transaction(
        session,
        stocks.id,
        household.id,
        InvestmentTransactionCreate(
            kind="redemption",
            amount_paise=60_000,
            on=date(2026, 2, 5),
            note="Partial withdrawal",
        ),
    )
    archived = await add_investment_asset(
        session, household.id, "Old NPS", monthly_paise=50_000
    )
    archived.status = "archived"
    await session.commit()

    summary = await investments_service.run_monthly_investments(session, today=TODAY)
    assert summary.created == 1
    assert summary.assets_checked == 1
    assert await monthly_transactions(session, archived.id) == []
    state = await investments_service.get_investment_summary(
        session, stocks.id, household.id, today=TODAY
    )
    assert state["total_contributions_paise"] == 120_000
    assert state["total_redemptions_paise"] == 60_000
    assert state["invested_paise"] == 60_000
    assert state["current_value_paise"] == 60_000
    assert state["monthly_plan"]["status"] == "recorded"
    assert state["monthly_plan"]["source"] == "auto"


def test_household_lock_uses_select_for_update_on_postgres():
    statement = investments_service._household_lock_statement(42)
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "FOR UPDATE" in sql
    assert "households.id" in sql


async def test_monthly_investment_api_state_manual_and_auto(client, monkeypatch):
    monkeypatch.setattr(investments_service, "business_today", lambda: date(2026, 12, 15))
    await register(client)
    headers = csrf(client)

    created = await client.post(
        "/api/v1/assets",
        json={
            "category": "mutual_funds",
            "name": "Index fund",
            "invested_paise": 100_000,
            "current_value_paise": 100_000,
            "monthly_investment_paise": 25_000,
            "acquired_on": "2025-01-01",
        },
        headers=headers,
    )
    assert created.status_code == 200, created.text
    asset_id = created.json()["id"]

    pending = (await client.get(f"/api/v1/assets/{asset_id}/investment")).json()
    assert pending["monthly_plan"] == {
        "amount_paise": 25_000,
        "month": "2026-12",
        "status": "pending",
        "source": None,
        "recorded_transaction_id": None,
        "recorded_paise": None,
        "recorded_on": None,
    }

    manual = await client.post(
        f"/api/v1/assets/{asset_id}/investment-transactions",
        json={
            "kind": "investment",
            "amount_paise": 25_000,
            "on": "2026-12-15",
            "note": "Monthly investment",
        },
        headers=headers,
    )
    assert manual.status_code == 200, manual.text
    manual_id = manual.json()["id"]
    recorded_manual = (await client.get(f"/api/v1/assets/{asset_id}/investment")).json()
    assert recorded_manual["monthly_plan"]["status"] == "recorded"
    assert recorded_manual["monthly_plan"]["source"] == "manual"
    assert recorded_manual["monthly_plan"]["recorded_transaction_id"] == manual_id

    # Auto job run through a separate session marks a second asset auto-recorded.
    second = await client.post(
        "/api/v1/assets",
        json={
            "category": "nps",
            "name": "NPS Tier 1",
            "invested_paise": 200_000,
            "current_value_paise": 200_000,
            "monthly_investment_paise": 10_000,
            "acquired_on": "2025-01-01",
        },
        headers=headers,
    )
    assert second.status_code == 200, second.text
    second_id = second.json()["id"]
    async with session_factory()() as job_session:
        run = await investments_service.run_monthly_investments(
            job_session, today=date(2026, 12, 15)
        )
        assert run.created == 1  # first asset's manual entry is respected
        assert run.skipped == 1
    recorded_auto = (await client.get(f"/api/v1/assets/{second_id}/investment")).json()
    assert recorded_auto["monthly_plan"]["status"] == "recorded"
    assert recorded_auto["monthly_plan"]["source"] == "auto"
    assert recorded_auto["monthly_plan"]["recorded_paise"] == 10_000
    assert recorded_auto["monthly_plan"]["recorded_on"] == "2026-12-15"

    # Removing the auto entry leaves the month skipped for the job.
    auto_txn_id = recorded_auto["monthly_plan"]["recorded_transaction_id"]
    removed = await client.delete(
        f"/api/v1/assets/{second_id}/investment-transactions/{auto_txn_id}",
        headers=headers,
    )
    assert removed.status_code == 200, removed.text
    skipped = (await client.get(f"/api/v1/assets/{second_id}/investment")).json()
    assert skipped["monthly_plan"]["status"] == "skipped"
    async with session_factory()() as job_session:
        rerun = await investments_service.run_monthly_investments(
            job_session, today=date(2026, 12, 16)
        )
        assert rerun.created == 0

    # Unset and archived states are exposed on the summary.
    unset = await client.post(
        "/api/v1/assets",
        json={
            "category": "epf",
            "name": "EPF",
            "invested_paise": 50_000,
            "acquired_on": "2025-01-01",
        },
        headers=headers,
    )
    assert unset.status_code == 200, unset.text
    unset_plan = (await client.get(f"/api/v1/assets/{unset.json()['id']}/investment")).json()[
        "monthly_plan"
    ]
    assert unset_plan["status"] == "unset"
    assert unset_plan["amount_paise"] == 0

    archived = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"status": "archived"},
        headers=headers,
    )
    assert archived.status_code == 200, archived.text
    archived_plan = (await client.get(f"/api/v1/assets/{asset_id}/investment")).json()[
        "monthly_plan"
    ]
    # The archived asset keeps its recorded manual entry visible but the auto plan is not active.
    assert archived_plan["status"] == "recorded"

    inactive = await client.post(
        "/api/v1/assets",
        json={
            "category": "stocks",
            "name": "Archived plan",
            "invested_paise": 50_000,
            "monthly_investment_paise": 5_000,
            "acquired_on": "2025-01-01",
        },
        headers=headers,
    )
    assert inactive.status_code == 200, inactive.text
    await client.patch(
        f"/api/v1/assets/{inactive.json()['id']}",
        json={"status": "archived"},
        headers=headers,
    )
    inactive_plan = (await client.get(
        f"/api/v1/assets/{inactive.json()['id']}/investment"
    )).json()["monthly_plan"]
    assert inactive_plan["status"] == "inactive"


async def test_monthly_investment_job_wrapper_never_raises(monkeypatch):
    from wealthtracker.jobs import scheduler as scheduler_module

    async def failing_runner(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(
        scheduler_module.investments_service, "run_monthly_investments", failing_runner
    )
    await scheduler_module.run_monthly_investments()
