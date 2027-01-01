"""Integration tests for itemized monthly income entries and income_records sync."""

from __future__ import annotations

import sqlite3

from alembic import command
from alembic.config import Config

from wealthtracker.resources import resolve_migrations_dir

PASSWORD = "WealthLedger#2026"


async def register(client, email: str = "a@example.com"):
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
    return {"x-csrf-token": token}


def _alembic_config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(resolve_migrations_dir()))
    return config


def test_income_entries_migration_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "income_entries_migration.db"
    monkeypatch.setenv("WT_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")

    config = _alembic_config()
    command.upgrade(config, "c7a2e9f4b1d8")

    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "INSERT INTO households (id, name, timezone, financial_year_start_month, created_at) "
            "VALUES (1, 'Home', 'Asia/Kolkata', 4, '2026-01-01 00:00:00')"
        )
        conn.execute(
            "INSERT INTO income_records (id, household_id, month, owner, take_home_paise) "
            "VALUES (1, 1, '2026-12', 'Asha', 10000000)"
        )
        conn.commit()
    finally:
        conn.close()

    command.upgrade(config, "d4e8f1a2b9c3")

    conn = sqlite3.connect(db_path)
    try:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert "income_entries" in tables
        legacy = conn.execute(
            "SELECT month, owner, take_home_paise FROM income_records WHERE id = 1"
        ).fetchone()
        assert legacy == ("2026-12", "Asha", 10000000)
    finally:
        conn.close()

    command.downgrade(config, "c7a2e9f4b1d8")

    conn = sqlite3.connect(db_path)
    try:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert "income_entries" not in tables
        legacy = conn.execute(
            "SELECT month, owner, take_home_paise FROM income_records WHERE id = 1"
        ).fetchone()
        assert legacy == ("2026-12", "Asha", 10000000)
    finally:
        conn.close()


async def test_income_entries_crud_and_sync(client):
    await register(client)
    headers = csrf(client)

    # Note: register() already creates the initial owner "Asha".
    # Create two entries in the same month/owner bucket.
    salary_resp = await client.post(
        "/api/v1/income/entries",
        json={
            "month": "2026-12",
            "owner": "Asha",
            "label": "Salary",
            "category": "salary",
            "amount_paise": 10_000_000,
            "received_on": "2026-12-01",
            "note": "Monthly payroll",
        },
        headers=headers,
    )
    assert salary_resp.status_code == 201, salary_resp.text
    salary = salary_resp.json()
    assert salary["label"] == "Salary"
    assert salary["category"] == "salary"
    assert salary["amount_paise"] == 10_000_000
    assert salary["received_on"] == "2026-12-01"
    assert salary["note"] == "Monthly payroll"

    freelance_resp = await client.post(
        "/api/v1/income/entries",
        json={
            "month": "2026-12",
            "owner": "Asha",
            "label": "Freelance - Acme",
            "category": "freelance",
            "amount_paise": 2_500_000,
            "received_on": "2026-12-15",
        },
        headers=headers,
    )
    assert freelance_resp.status_code == 201, freelance_resp.text
    freelance = freelance_resp.json()

    # Filtered list returns both ordered by received_on desc.
    listed = (
        await client.get("/api/v1/income/entries", params={"month": "2026-12", "owner": "Asha"})
    ).json()
    assert [row["id"] for row in listed] == [freelance["id"], salary["id"]]

    # income_records and networth reflect the exact sum.
    income_rows = (await client.get("/api/v1/income")).json()
    assert income_rows == [{"month": "2026-12", "owner": "Asha", "take_home_paise": 12_500_000}]
    networth = (await client.get("/api/v1/networth")).json()
    assert networth["monthly_income_paise"] == 12_500_000

    # Update freelance amount and note.
    patched = await client.patch(
        f"/api/v1/income/entries/{freelance['id']}",
        json={"amount_paise": 3_000_000, "note": "Updated invoice"},
        headers=headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["amount_paise"] == 3_000_000
    assert patched.json()["note"] == "Updated invoice"

    income_rows = (await client.get("/api/v1/income")).json()
    assert income_rows == [{"month": "2026-12", "owner": "Asha", "take_home_paise": 13_000_000}]

    # Delete freelance entry -> syncs back to salary only.
    del_resp = await client.delete(f"/api/v1/income/entries/{freelance['id']}", headers=headers)
    assert del_resp.status_code == 204
    income_rows = (await client.get("/api/v1/income")).json()
    assert income_rows == [{"month": "2026-12", "owner": "Asha", "take_home_paise": 10_000_000}]

    # Delete last entry -> clears income_records row.
    del_last = await client.delete(f"/api/v1/income/entries/{salary['id']}", headers=headers)
    assert del_last.status_code == 204
    assert (await client.get("/api/v1/income")).json() == []
    assert (await client.get("/api/v1/income/entries")).json() == []


async def test_legacy_income_record_preserved_on_first_split(client):
    await register(client)
    headers = csrf(client)

    # register() already creates the initial owner "Asha".
    legacy = await client.put(
        "/api/v1/income/2026-11",
        json={"take_home_paise": 10_000_000, "owner": "Asha"},
        headers=headers,
    )
    assert legacy.status_code == 200, legacy.text

    added = await client.post(
        "/api/v1/income/entries",
        json={
            "month": "2026-11",
            "owner": "Asha",
            "label": "Freelance",
            "category": "freelance",
            "amount_paise": 2_500_000,
        },
        headers=headers,
    )
    assert added.status_code == 201, added.text

    entries = (
        await client.get("/api/v1/income/entries", params={"month": "2026-11", "owner": "Asha"})
    ).json()
    assert len(entries) == 2
    by_label = {row["label"]: row for row in entries}
    assert by_label["Base income"]["category"] == "salary"
    assert by_label["Base income"]["amount_paise"] == 10_000_000
    assert by_label["Freelance"]["category"] == "freelance"
    assert by_label["Freelance"]["amount_paise"] == 2_500_000

    income_rows = (await client.get("/api/v1/income")).json()
    assert income_rows == [{"month": "2026-11", "owner": "Asha", "take_home_paise": 12_500_000}]


async def test_moving_entry_across_month_and_owner_resyncs_both_buckets(client):
    await register(client)
    headers = csrf(client)

    await client.post("/api/v1/owners", json={"name": "Asha"}, headers=headers)
    await client.post("/api/v1/owners", json={"name": "Priya"}, headers=headers)

    e1 = (
        await client.post(
            "/api/v1/income/entries",
            json={
                "month": "2026-10",
                "owner": "Asha",
                "label": "Bonus",
                "category": "bonus",
                "amount_paise": 5_000_000,
            },
            headers=headers,
        )
    ).json()
    e2 = (
        await client.post(
            "/api/v1/income/entries",
            json={
                "month": "2026-10",
                "owner": "Asha",
                "label": "Salary",
                "category": "salary",
                "amount_paise": 8_000_000,
            },
            headers=headers,
        )
    ).json()
    assert e2["amount_paise"] == 8_000_000

    # Move bonus from (2026-10, Asha) to (2026-11, Priya).
    moved = await client.patch(
        f"/api/v1/income/entries/{e1['id']}",
        json={"month": "2026-11", "owner": "Priya"},
        headers=headers,
    )
    assert moved.status_code == 200, moved.text

    income_rows = (await client.get("/api/v1/income")).json()
    assert income_rows == [
        {"month": "2026-11", "owner": "Priya", "take_home_paise": 5_000_000},
        {"month": "2026-10", "owner": "Asha", "take_home_paise": 8_000_000},
    ]

    # Moving to unassigned (owner=None) clears owner and resyncs both buckets.
    to_shared = await client.patch(
        f"/api/v1/income/entries/{e1['id']}",
        json={"owner": None},
        headers=headers,
    )
    assert to_shared.status_code == 200, to_shared.text
    assert to_shared.json()["owner"] is None

    income_rows = (await client.get("/api/v1/income")).json()
    assert income_rows == [
        {"month": "2026-11", "owner": None, "take_home_paise": 5_000_000},
        {"month": "2026-10", "owner": "Asha", "take_home_paise": 8_000_000},
    ]


async def test_income_entries_validation_and_household_isolation(client):
    await register(client, email="one@example.com")
    headers_one = csrf(client)

    bad_month = await client.post(
        "/api/v1/income/entries",
        json={
            "month": "2026-13",
            "label": "Salary",
            "category": "salary",
            "amount_paise": 100,
        },
        headers=headers_one,
    )
    assert bad_month.status_code == 400

    bad_category = await client.post(
        "/api/v1/income/entries",
        json={
            "month": "2026-12",
            "label": "Salary",
            "category": "lottery",
            "amount_paise": 100,
        },
        headers=headers_one,
    )
    assert bad_category.status_code == 422

    bad_amount = await client.post(
        "/api/v1/income/entries",
        json={
            "month": "2026-12",
            "label": "Salary",
            "category": "salary",
            "amount_paise": 0,
        },
        headers=headers_one,
    )
    assert bad_amount.status_code == 422

    empty_label = await client.post(
        "/api/v1/income/entries",
        json={
            "month": "2026-12",
            "label": "   ",
            "category": "salary",
            "amount_paise": 100,
        },
        headers=headers_one,
    )
    assert empty_label.status_code == 400

    created = (
        await client.post(
            "/api/v1/income/entries",
            json={
                "month": "2026-12",
                "label": "Household dividend",
                "category": "dividend",
                "amount_paise": 500_000,
            },
            headers=headers_one,
        )
    ).json()

    # Verify cross-household isolation via service layer (public registration closes after 1st household).
    import pytest

    from wealthtracker.db import session_factory
    from wealthtracker.models import Household
    from wealthtracker.services import income as income_service
    from wealthtracker.services.errors import NotFoundError

    async with session_factory()() as session:
        other = Household(name="Other household")
        session.add(other)
        await session.commit()
        await session.refresh(other)

        assert await income_service.list_income_entries(session, other.id) == []
        with pytest.raises(NotFoundError):
            await income_service.update_income_entry(
                session, other.id, created["id"], amount_paise=100, fields_set={"amount_paise"}
            )
        with pytest.raises(NotFoundError):
            await income_service.delete_income_entry(session, other.id, created["id"])
