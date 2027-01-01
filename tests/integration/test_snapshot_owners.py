"""Integration tests for per-owner monthly snapshots and scoped /api/v1/history."""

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
    MonthlySnapshotOwner,
    Owner,
)
from wealthtracker.services import history as history_service


def _alembic_config(db_path: Path) -> Config:
    root = Path(__file__).resolve().parents[2]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    return config


def test_monthly_snapshot_owners_migration_upgrade_and_downgrade(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "snapshot_owners.db"
    monkeypatch.setenv("WT_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    config = _alembic_config(db_path)

    command.upgrade(config, "d4e8f1a2b9c3")
    command.upgrade(config, "e8c3a5f7b2d1")

    conn = sqlite3.connect(db_path)
    try:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert "monthly_snapshot_owners" in tables
        cols = {
            row[1]
            for row in conn.execute("PRAGMA table_info(monthly_snapshot_owners)").fetchall()
        }
        assert {
            "id",
            "snapshot_id",
            "household_id",
            "month",
            "owner",
            "assets_paise",
            "liabilities_paise",
            "net_worth_paise",
            "invested_paise",
        }.issubset(cols)
    finally:
        conn.close()

    command.downgrade(config, "d4e8f1a2b9c3")
    conn = sqlite3.connect(db_path)
    try:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert "monthly_snapshot_owners" not in tables
    finally:
        conn.close()


async def test_generate_snapshot_persists_owner_rows_and_updates_unlocked(session):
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
                name="Alice Cash",
                category="cash",
                status="active",
                invested_paise=100_000,
                current_value_paise=120_000,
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
                name="Unassigned Gold",
                category="gold",
                status="active",
                invested_paise=50_000,
                current_value_paise=60_000,
                owner_allocations={},
            ),
        ]
    )
    session.add(
        Loan(
            household_id=1,
            name="Bob Car Loan",
            type="vehicle",
            status="active",
            owner="Bob",
            principal_paise=100_000,
            outstanding_principal_paise=70_000,
            remaining_total_paise=80_000,
            emi_paise=5_000,
            annual_rate_pct="9.0",
            tenure_months=24,
        )
    )
    await session.commit()

    snap = await history_service.generate_snapshot(session, 1, month="2026-11", source="manual")
    rows = list(
        (
            await session.execute(
                select(MonthlySnapshotOwner)
                .where(MonthlySnapshotOwner.snapshot_id == snap.id)
                .order_by(MonthlySnapshotOwner.owner)
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 2
    by_owner = {r.owner: r for r in rows}
    # Alice: 120,000 + 250,000 = 370,000 assets; 0 liabilities; 300,000 invested
    assert by_owner["Alice"].assets_paise == 370_000
    assert by_owner["Alice"].liabilities_paise == 0
    assert by_owner["Alice"].net_worth_paise == 370_000
    assert by_owner["Alice"].invested_paise == 300_000
    # Bob: 250,000 assets; 80,000 liabilities; 170,000 net worth; 200,000 invested
    assert by_owner["Bob"].assets_paise == 250_000
    assert by_owner["Bob"].liabilities_paise == 80_000
    assert by_owner["Bob"].net_worth_paise == 170_000
    assert by_owner["Bob"].invested_paise == 200_000

    # Update Alice's asset and re-record unlocked snapshot -> owner row updates in place
    alice_asset = await session.scalar(select(Asset).where(Asset.name == "Alice Cash"))
    assert alice_asset is not None
    alice_asset.current_value_paise = 200_000
    await session.commit()

    await history_service.generate_snapshot(session, 1, month="2026-11", source="manual")
    refreshed = await session.scalar(
        select(MonthlySnapshotOwner).where(
            MonthlySnapshotOwner.snapshot_id == snap.id,
            MonthlySnapshotOwner.owner == "Alice",
        )
    )
    assert refreshed is not None
    assert refreshed.assets_paise == 450_000
    assert refreshed.net_worth_paise == 450_000


async def test_snapshot_owner_cascade_delete(session):
    session.add(Household(id=1, name="Main"))
    session.add(Owner(household_id=1, name="Alice"))
    await session.commit()

    snap = await history_service.generate_snapshot(session, 1, month="2026-10", source="manual")
    before = list(
        (
            await session.execute(
                select(MonthlySnapshotOwner).where(MonthlySnapshotOwner.snapshot_id == snap.id)
            )
        )
        .scalars()
        .all()
    )
    assert len(before) == 1

    await session.execute(text("PRAGMA foreign_keys = ON"))
    await session.delete(await session.get(MonthlySnapshot, snap.id))
    await session.commit()

    after = list(
        (
            await session.execute(
                select(MonthlySnapshotOwner).where(MonthlySnapshotOwner.snapshot_id == snap.id)
            )
        )
        .scalars()
        .all()
    )
    assert after == []


async def test_history_api_scoped_by_owner_and_view(client, session):
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Home One",
            "name": "Alice",
            "email": "alice@example.com",
            "password": "TestPassword!123",
        },
    )
    assert reg.status_code == 200, reg.text
    hh_id = reg.json()["user"]["household_id"]

    other_hh = Household(name="Home Two")
    session.add(other_hh)
    await session.flush()

    session.add_all(
        [
            Owner(household_id=hh_id, name="Bob"),
            Owner(household_id=hh_id, name="Carol"),
        ]
    )
    view_ab = CustomView(household_id=hh_id, name="Alice + Bob", members=["Alice", "Bob"])
    view_other = CustomView(household_id=other_hh.id, name="Other Home", members=["Dan"])
    session.add_all([view_ab, view_other])
    session.add_all(
        [
            Asset(
                household_id=hh_id,
                name="Alice Savings",
                category="cash",
                status="active",
                invested_paise=100_000,
                current_value_paise=100_000,
                owner_allocations={"Alice": 100},
            ),
            Asset(
                household_id=hh_id,
                name="Bob Savings",
                category="cash",
                status="active",
                invested_paise=200_000,
                current_value_paise=200_000,
                owner_allocations={"Bob": 100},
            ),
            Asset(
                household_id=hh_id,
                name="Carol Savings",
                category="cash",
                status="active",
                invested_paise=999_000,
                current_value_paise=999_000,
                owner_allocations={"Carol": 100},
            ),
        ]
    )
    await session.commit()

    # Household-only legacy snapshot with no owner rows (must be omitted from scoped results).
    session.add(
        MonthlySnapshot(
            household_id=hh_id,
            month="2026-09",
            source="imported",
            assets_paise=500_000,
            liabilities_paise=0,
            net_worth_paise=500_000,
            invested_paise=500_000,
            locked=True,
        )
    )
    await session.commit()

    await history_service.generate_snapshot(session, hh_id, month="2026-10", source="manual")

    # Whole household sees both months.
    resp_all = await client.get("/api/v1/history")
    assert resp_all.status_code == 200
    assert [row["month"] for row in resp_all.json()] == ["2026-09", "2026-10"]

    # Single owner (case-insensitive) sees only months with owner rows.
    resp_owner = await client.get("/api/v1/history?owner=alice")
    assert resp_owner.status_code == 200
    owner_data = resp_owner.json()
    assert len(owner_data) == 1
    assert owner_data[0]["month"] == "2026-10"
    assert owner_data[0]["assets_paise"] == 100_000
    assert owner_data[0]["net_worth_paise"] == 100_000

    # Combined view sums Alice + Bob (excludes Carol).
    resp_view = await client.get(f"/api/v1/history?view_id={view_ab.id}")
    assert resp_view.status_code == 200
    view_data = resp_view.json()
    assert len(view_data) == 1
    assert view_data[0]["month"] == "2026-10"
    assert view_data[0]["assets_paise"] == 300_000
    assert view_data[0]["net_worth_paise"] == 300_000
    assert view_data[0]["invested_paise"] == 300_000

    # Mutually exclusive owner + view_id -> 400.
    resp_both = await client.get(f"/api/v1/history?owner=Alice&view_id={view_ab.id}")
    assert resp_both.status_code == 400

    # Cross-household view_id -> 404.
    resp_cross = await client.get(f"/api/v1/history?view_id={view_other.id}")
    assert resp_cross.status_code == 404

    # Non-existent view_id -> 404.
    resp_missing = await client.get("/api/v1/history?view_id=99999")
    assert resp_missing.status_code == 404
