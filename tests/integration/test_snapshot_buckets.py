"""Integration tests for monthly_snapshot_buckets and filtered /api/v1/history."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import select, text

from wealthtracker.models import (
    Asset,
    CustomView,
    Household,
    Loan,
    MonthlySnapshot,
    MonthlySnapshotBucket,
    Owner,
)
from wealthtracker.services import history as history_service


def _alembic_config(db_path: Path) -> Config:
    root = Path(__file__).resolve().parents[2]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    return config


def test_monthly_snapshot_buckets_migration_upgrade_and_downgrade(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "snapshot_buckets.db"
    monkeypatch.setenv("WT_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    config = _alembic_config(db_path)

    command.upgrade(config, "e8c3a5f7b2d1")
    command.upgrade(config, "f9a4b6c8d2e1")

    conn = sqlite3.connect(db_path)
    try:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert "monthly_snapshot_buckets" in tables
        cols = {
            row[1]
            for row in conn.execute("PRAGMA table_info(monthly_snapshot_buckets)").fetchall()
        }
        assert {
            "id",
            "snapshot_id",
            "household_id",
            "month",
            "owner",
            "kind",
            "bucket",
            "assets_paise",
            "invested_paise",
            "liabilities_paise",
        }.issubset(cols)
        indexes = {
            row[1]
            for row in conn.execute("PRAGMA index_list(monthly_snapshot_buckets)").fetchall()
        }
        assert "ix_monthly_snapshot_buckets_lookup" in indexes
    finally:
        conn.close()

    command.downgrade(config, "e8c3a5f7b2d1")
    conn = sqlite3.connect(db_path)
    try:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert "monthly_snapshot_buckets" not in tables
    finally:
        conn.close()


async def test_generate_snapshot_persists_household_and_owner_buckets(session):
    session.add(Household(id=1, name="Main"))
    session.add_all(
        [
            Owner(household_id=1, name="Alice"),
            Owner(household_id=1, name="Bob"),
        ]
    )
    session.add_all(
        [
            Asset(
                household_id=1,
                name="Alice Stocks",
                category="stocks",
                status="active",
                invested_paise=100_000,
                current_value_paise=150_000,
                owner_allocations={"Alice": 100},
            ),
            Asset(
                household_id=1,
                name="Shared Flat",
                category="real_estate",
                status="active",
                invested_paise=400_000,
                current_value_paise=500_000,
                owner_allocations={"Alice": 50, "Bob": 50},
            ),
            Asset(
                household_id=1,
                name="Overridden Other Asset",
                category="other",
                status="active",
                invested_paise=20_000,
                current_value_paise=25_000,
                details={"asset_class": "equity"},
                owner_allocations={"Bob": 100},
            ),
            Asset(
                household_id=1,
                name="Sold Gold",
                category="gold",
                status="sold",
                invested_paise=10_000,
                current_value_paise=12_000,
                owner_allocations={"Alice": 100},
            ),
        ]
    )
    session.add_all(
        [
            Loan(
                household_id=1,
                name="Alice Personal",
                type="personal",
                status="active",
                owner="Alice",
                principal_paise=100_000,
                outstanding_principal_paise=60_000,
                remaining_total_paise=70_000,
                emi_paise=5_000,
                annual_rate_pct="11.0",
                tenure_months=24,
            ),
            Loan(
                household_id=1,
                name="Bob Personal",
                type="personal",
                status="active",
                owner="Bob",
                principal_paise=50_000,
                outstanding_principal_paise=30_000,
                remaining_total_paise=35_000,
                emi_paise=2_500,
                annual_rate_pct="10.0",
                tenure_months=24,
            ),
            Loan(
                household_id=1,
                name="Bob Shop",
                type="shop",
                status="active",
                owner="Bob",
                principal_paise=80_000,
                outstanding_principal_paise=40_000,
                remaining_total_paise=45_000,
                emi_paise=3_000,
                annual_rate_pct="9.5",
                tenure_months=36,
            ),
            Loan(
                household_id=1,
                name="Closed Personal",
                type="personal",
                status="closed",
                owner="Alice",
                principal_paise=20_000,
                outstanding_principal_paise=0,
                remaining_total_paise=0,
                emi_paise=0,
                annual_rate_pct="10.0",
                tenure_months=12,
            ),
        ]
    )
    await session.commit()

    snap = await history_service.generate_snapshot(session, 1, month="2026-11", source="manual")
    rows = list(
        (
            await session.execute(
                select(MonthlySnapshotBucket).where(MonthlySnapshotBucket.snapshot_id == snap.id)
            )
        )
        .scalars()
        .all()
    )
    by_key = {(r.owner, r.kind, r.bucket): r for r in rows}

    # Household asset_group buckets (overridden other -> equity; sold gold excluded)
    assert by_key[(None, "asset_group", "equity")].assets_paise == 175_000
    assert by_key[(None, "asset_group", "equity")].invested_paise == 120_000
    assert by_key[(None, "asset_group", "real_estate")].assets_paise == 500_000
    assert by_key[(None, "asset_group", "real_estate")].invested_paise == 400_000
    assert (None, "asset_group", "coins") not in by_key

    # Per-owner asset_group buckets (including 50/50 split)
    assert by_key[("Alice", "asset_group", "equity")].assets_paise == 150_000
    assert by_key[("Bob", "asset_group", "equity")].assets_paise == 25_000
    assert by_key[("Alice", "asset_group", "real_estate")].assets_paise == 250_000
    assert by_key[("Bob", "asset_group", "real_estate")].assets_paise == 250_000

    # Household and per-owner loan_type buckets (closed loan excluded)
    assert by_key[(None, "loan_type", "personal")].liabilities_paise == 105_000
    assert by_key[(None, "loan_type", "shop")].liabilities_paise == 45_000
    assert by_key[("Alice", "loan_type", "personal")].liabilities_paise == 70_000
    assert by_key[("Bob", "loan_type", "personal")].liabilities_paise == 35_000
    assert by_key[("Bob", "loan_type", "shop")].liabilities_paise == 45_000

    # Closing a loan and re-generating unlocked snapshot removes stale bucket rows.
    bob_shop = await session.scalar(select(Loan).where(Loan.name == "Bob Shop"))
    assert bob_shop is not None
    bob_shop.status = "closed"
    await session.commit()

    await history_service.generate_snapshot(session, 1, month="2026-11", source="manual")
    refreshed = list(
        (
            await session.execute(
                select(MonthlySnapshotBucket).where(MonthlySnapshotBucket.snapshot_id == snap.id)
            )
        )
        .scalars()
        .all()
    )
    refreshed_keys = {(r.owner, r.kind, r.bucket) for r in refreshed}
    assert (None, "loan_type", "shop") not in refreshed_keys
    assert ("Bob", "loan_type", "shop") not in refreshed_keys


async def test_snapshot_bucket_cascade_delete(session):
    session.add(Household(id=1, name="Main"))
    session.add(Owner(household_id=1, name="Alice"))
    session.add(
        Asset(
            household_id=1,
            name="Alice Cash",
            category="cash",
            status="active",
            invested_paise=10_000,
            current_value_paise=10_000,
            owner_allocations={"Alice": 100},
        )
    )
    await session.commit()

    snap = await history_service.generate_snapshot(session, 1, month="2026-10", source="manual")
    before = list(
        (
            await session.execute(
                select(MonthlySnapshotBucket).where(MonthlySnapshotBucket.snapshot_id == snap.id)
            )
        )
        .scalars()
        .all()
    )
    assert len(before) == 2

    await session.execute(text("PRAGMA foreign_keys = ON"))
    await session.delete(await session.get(MonthlySnapshot, snap.id))
    await session.commit()

    after = list(
        (
            await session.execute(
                select(MonthlySnapshotBucket).where(MonthlySnapshotBucket.snapshot_id == snap.id)
            )
        )
        .scalars()
        .all()
    )
    assert after == []


async def test_history_api_filtered_by_loan_type_and_asset_group(client, session):
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Bucket Home",
            "name": "Alice",
            "email": "buckets@example.com",
            "password": "TestPassword!123",
        },
    )
    assert reg.status_code == 200, reg.text
    hh_id = reg.json()["user"]["household_id"]

    session.add_all(
        [
            Owner(household_id=hh_id, name="Bob"),
            Owner(household_id=hh_id, name="Carol"),
        ]
    )
    view_ab = CustomView(household_id=hh_id, name="Alice + Bob", members=["Alice", "Bob"])
    session.add(view_ab)
    session.add_all(
        [
            Asset(
                household_id=hh_id,
                name="Alice Mutual Fund",
                category="mutual_funds",
                status="active",
                invested_paise=100_000,
                current_value_paise=120_000,
                owner_allocations={"Alice": 100},
            ),
            Asset(
                household_id=hh_id,
                name="Bob Stocks",
                category="stocks",
                status="active",
                invested_paise=200_000,
                current_value_paise=250_000,
                owner_allocations={"Bob": 100},
            ),
            Asset(
                household_id=hh_id,
                name="Carol Stocks",
                category="stocks",
                status="active",
                invested_paise=500_000,
                current_value_paise=600_000,
                owner_allocations={"Carol": 100},
            ),
            Loan(
                household_id=hh_id,
                name="Alice Personal Loan",
                type="personal",
                status="active",
                owner="Alice",
                principal_paise=100_000,
                outstanding_principal_paise=50_000,
                remaining_total_paise=60_000,
                emi_paise=4_000,
                annual_rate_pct="11.0",
                tenure_months=24,
            ),
            Loan(
                household_id=hh_id,
                name="Bob Personal Loan",
                type="personal",
                status="active",
                owner="Bob",
                principal_paise=80_000,
                outstanding_principal_paise=40_000,
                remaining_total_paise=45_000,
                emi_paise=3_000,
                annual_rate_pct="10.5",
                tenure_months=24,
            ),
            Loan(
                household_id=hh_id,
                name="Carol Personal Loan",
                type="personal",
                status="active",
                owner="Carol",
                principal_paise=90_000,
                outstanding_principal_paise=70_000,
                remaining_total_paise=80_000,
                emi_paise=5_000,
                annual_rate_pct="12.0",
                tenure_months=24,
            ),
        ]
    )
    await session.commit()

    await history_service.generate_snapshot(session, hh_id, month="2026-11", source="manual")

    # Mutual exclusivity
    both = await client.get("/api/v1/history?loan_type=personal&asset_group=equity")
    assert both.status_code == 400

    # Household loan_type filter
    resp_loan = await client.get("/api/v1/history?loan_type=personal")
    assert resp_loan.status_code == 200
    assert len(resp_loan.json()) == 1
    assert resp_loan.json()[0]["liabilities_paise"] == 185_000
    assert resp_loan.json()[0]["assets_paise"] == 0
    assert resp_loan.json()[0]["invested_paise"] == 0

    # Owner + loan_type
    resp_loan_owner = await client.get("/api/v1/history?loan_type=personal&owner=alice")
    assert resp_loan_owner.status_code == 200
    assert resp_loan_owner.json()[0]["liabilities_paise"] == 60_000

    # View + loan_type (Alice + Bob, excludes Carol)
    resp_loan_view = await client.get(f"/api/v1/history?loan_type=personal&view_id={view_ab.id}")
    assert resp_loan_view.status_code == 200
    assert resp_loan_view.json()[0]["liabilities_paise"] == 105_000

    # Household asset_group filter
    resp_asset = await client.get("/api/v1/history?asset_group=equity")
    assert resp_asset.status_code == 200
    assert resp_asset.json()[0]["assets_paise"] == 970_000
    assert resp_asset.json()[0]["invested_paise"] == 800_000
    assert resp_asset.json()[0]["liabilities_paise"] == 0

    # Owner + asset_group
    resp_asset_owner = await client.get("/api/v1/history?asset_group=equity&owner=Bob")
    assert resp_asset_owner.status_code == 200
    assert resp_asset_owner.json()[0]["assets_paise"] == 250_000
    assert resp_asset_owner.json()[0]["invested_paise"] == 200_000

    # View + asset_group
    resp_asset_view = await client.get(f"/api/v1/history?asset_group=equity&view_id={view_ab.id}")
    assert resp_asset_view.status_code == 200
    assert resp_asset_view.json()[0]["assets_paise"] == 370_000
    assert resp_asset_view.json()[0]["invested_paise"] == 300_000

    # Non-existent bucket returns empty list
    resp_empty = await client.get("/api/v1/history?loan_type=shop")
    assert resp_empty.status_code == 200
    assert resp_empty.json() == []
