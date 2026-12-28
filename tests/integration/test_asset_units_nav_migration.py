"""Alembic migration checks for assets/investment_transactions units + NAV columns."""

from __future__ import annotations

import contextlib
import io
import sqlite3

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.schema import CreateTable

from wealthtracker.resources import resolve_migrations_dir

PREVIOUS_HEAD = "e5b8c2a1f4d7"
HEAD = "e7c4a9b2f1d6"


def _config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(resolve_migrations_dir()))
    return config


def _table_names(connection: sqlite3.Connection) -> set[str]:
    return {
        row[0]
        for row in connection.execute("SELECT name FROM sqlite_master WHERE type = ?", ("table",))
    }


def _seed_legacy_ledger(connection: sqlite3.Connection) -> None:
    connection.execute(
        "INSERT INTO households "
        "(id, name, timezone, financial_year_start_month, created_at) "
        "VALUES (1, ?, ?, 4, ?)",
        ("Existing household", "Asia/Kolkata", "2026-01-01 00:00:00"),
    )
    connection.execute(
        "INSERT INTO assets "
        "(id, household_id, category, name, owner_allocations, acquired_on, invested_paise, "
        "current_value_paise, monthly_investment_paise, valuation_on, status, details, created_at) "
        "VALUES (1, 1, 'stocks', 'Legacy stock', '{}', '2026-01-02', 100000, 120000, 0, "
        "'2026-01-02', 'active', '{}', '2026-01-02 00:00:00')"
    )
    connection.execute(
        "INSERT INTO assets "
        "(id, household_id, category, name, owner_allocations, acquired_on, invested_paise, "
        "current_value_paise, monthly_investment_paise, valuation_on, status, details, created_at) "
        "VALUES (2, 1, 'mutual_funds', 'Legacy fund', '{}', '2026-01-02', 50000, 50000, 0, "
        "'2026-01-02', 'active', '{}', '2026-01-02 00:00:00')"
    )
    connection.execute(
        "INSERT INTO investment_transactions "
        "(id, asset_id, kind, \"on\", amount_paise, note, created_at) "
        "VALUES (1, 1, 'investment', '2026-01-02', 100000, 'Opening investment', "
        "'2026-01-02 00:00:00')"
    )
    connection.execute(
        "INSERT INTO investment_transactions "
        "(id, asset_id, kind, \"on\", amount_paise, note, created_at) "
        "VALUES (2, 1, 'value_update', '2026-06-01', 120000, 'Statement', "
        "'2026-06-01 00:00:00')"
    )
    connection.execute(
        "INSERT INTO investment_transactions "
        "(id, asset_id, kind, \"on\", amount_paise, note, created_at) "
        "VALUES (3, 2, 'investment', '2026-01-02', 50000, 'Opening investment', "
        "'2026-01-02 00:00:00')"
    )
    connection.commit()


def _columns(connection: sqlite3.Connection, table: str) -> dict[str, tuple]:
    return {row[1]: row for row in connection.execute(f"PRAGMA table_info({table})")}


def _table_ddl(connection: sqlite3.Connection, table: str) -> str:
    return connection.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
    ).fetchone()[0]


def test_asset_units_nav_migration_fresh_upgrade_downgrade_reupgrade(tmp_path, monkeypatch):
    db_path = tmp_path / "units_nav.db"
    monkeypatch.setenv("WT_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    config = _config()
    command.upgrade(config, HEAD)

    with sqlite3.connect(db_path) as connection:
        revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        tables = _table_names(connection)
        asset_columns = _columns(connection, "assets")
        txn_columns = _columns(connection, "investment_transactions")
        asset_ddl = _table_ddl(connection, "assets")
        txn_ddl = _table_ddl(connection, "investment_transactions")
        # Includes credit_cards, credit_card_bills, and credit_card_bill_splits added in e7c4a9b2f1d6.
        assert len(tables - {"alembic_version"}) == 34
        assert revision == (HEAD,)
        assert "units" in asset_columns and "nav_paise" in asset_columns
        assert asset_columns["units"][3] == 0 and asset_columns["nav_paise"][3] == 0
        assert asset_columns["units"][2] == "VARCHAR(40)"
        assert asset_columns["nav_paise"][2] == "VARCHAR(40)"
        assert "units" in txn_columns and "nav_paise" in txn_columns
        assert txn_columns["units"][3] == 0 and txn_columns["nav_paise"][3] == 0
        assert txn_columns["units"][2] == "VARCHAR(40)"
        assert txn_columns["nav_paise"][2] == "VARCHAR(40)"
        assert "ck_assets_units_nav_pair" in asset_ddl
        assert "ck_assets_units_positive" in asset_ddl
        assert "ck_assets_nav_paise_positive" in asset_ddl
        assert "CAST(units AS NUMERIC)" in asset_ddl
        assert "CAST(nav_paise AS NUMERIC)" in asset_ddl
        assert "ck_investment_transactions_units_nav_pair" in txn_ddl
        assert "ck_investment_transactions_units_positive" in txn_ddl
        assert "ck_investment_transactions_nav_paise_positive" in txn_ddl
        assert "CAST(units AS NUMERIC)" in txn_ddl
        assert "CAST(nav_paise AS NUMERIC)" in txn_ddl

        connection.execute(
            "INSERT INTO households "
            "(id, name, timezone, financial_year_start_month, created_at) "
            "VALUES (1, 'Household', 'Asia/Kolkata', 4, '2026-01-01 00:00:00')"
        )
        connection.execute(
            "INSERT INTO assets "
            "(id, household_id, category, name, owner_allocations, invested_paise, "
            "current_value_paise, monthly_investment_paise, units, nav_paise, status, details, "
            "created_at) "
            "VALUES (1, 1, 'stocks', 'Units stock', '{}', 100000, 105000, 0, 10.5, 10000, "
            "'active', '{}', '2026-01-01 00:00:00')"
        )
        connection.execute(
            "INSERT INTO investment_transactions "
            "(asset_id, kind, \"on\", amount_paise, units, nav_paise, note, created_at) "
            "VALUES (1, 'value_update', '2026-01-01', 105000, 10.5, 10000, 'Opening value', "
            "'2026-01-01 00:00:00')"
        )
        # NULL pair (legacy row) is valid.
        connection.execute(
            "INSERT INTO assets "
            "(id, household_id, category, name, owner_allocations, invested_paise, "
            "current_value_paise, monthly_investment_paise, status, details, created_at) "
            "VALUES (2, 1, 'nps', 'Legacy NPS', '{}', 50000, 50000, 0, 'active', '{}', "
            "'2026-01-01 00:00:00')"
        )
        # Pair and positivity CHECK constraints are enforced.
        with pytest.raises(sqlite3.IntegrityError, match="ck_assets_units_nav_pair"):
            connection.execute(
                "INSERT INTO assets "
                "(household_id, category, name, owner_allocations, invested_paise, "
                "current_value_paise, monthly_investment_paise, units, status, details, "
                "created_at) "
                "VALUES (1, 'stocks', 'Half pair', '{}', 0, 0, 0, 1, 'active', '{}', "
                "'2026-01-01 00:00:00')"
            )
        with pytest.raises(sqlite3.IntegrityError, match="ck_assets_units_positive"):
            connection.execute(
                "INSERT INTO assets "
                "(household_id, category, name, owner_allocations, invested_paise, "
                "current_value_paise, monthly_investment_paise, units, nav_paise, status, "
                "details, created_at) "
                "VALUES (1, 'stocks', 'Zero units', '{}', 0, 0, 0, 0, 100, 'active', '{}', "
                "'2026-01-01 00:00:00')"
            )
        with pytest.raises(sqlite3.IntegrityError, match="ck_assets_nav_paise_positive"):
            connection.execute(
                "INSERT INTO assets "
                "(household_id, category, name, owner_allocations, invested_paise, "
                "current_value_paise, monthly_investment_paise, units, nav_paise, status, "
                "details, created_at) "
                "VALUES (1, 'stocks', 'Zero nav', '{}', 0, 0, 0, 1, 0, 'active', '{}', "
                "'2026-01-01 00:00:00')"
            )
        with pytest.raises(
            sqlite3.IntegrityError, match="ck_investment_transactions_units_nav_pair"
        ):
            connection.execute(
                "INSERT INTO investment_transactions "
                "(asset_id, kind, \"on\", amount_paise, nav_paise, created_at) "
                "VALUES (1, 'value_update', '2026-01-01', 1, 1, '2026-01-01 00:00:00')"
            )
        connection.execute(
            "UPDATE assets SET units = '9223364999.999999', "
            "nav_paise = '1000000000.0001' WHERE id = 1"
        )
        connection.execute(
            "UPDATE investment_transactions SET units = '9223364999.999999', "
            "nav_paise = '1000000000.0001' WHERE id = 1"
        )
        stored_asset = connection.execute(
            "SELECT typeof(units), units, typeof(nav_paise), nav_paise "
            "FROM assets WHERE id = 1"
        ).fetchone()
        stored_txn = connection.execute(
            "SELECT typeof(units), units, typeof(nav_paise), nav_paise "
            "FROM investment_transactions WHERE id = 1"
        ).fetchone()
        connection.commit()
        assert stored_asset == (
            "text",
            "9223364999.999999",
            "text",
            "1000000000.0001",
        )
        assert stored_txn == (
            "text",
            "9223364999.999999",
            "text",
            "1000000000.0001",
        )

    command.downgrade(config, PREVIOUS_HEAD)
    with sqlite3.connect(db_path) as connection:
        revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        assert revision == (PREVIOUS_HEAD,)
        asset_columns = _columns(connection, "assets")
        txn_columns = _columns(connection, "investment_transactions")
        assert "units" not in asset_columns and "nav_paise" not in asset_columns
        assert "units" not in txn_columns and "nav_paise" not in txn_columns
        assert connection.execute("SELECT COUNT(*) FROM assets").fetchone() == (2,)
        assert connection.execute(
            "SELECT name, current_value_paise FROM assets WHERE id = 1"
        ).fetchone() == ("Units stock", 105000)
        assert connection.execute(
            "SELECT COUNT(*) FROM investment_transactions"
        ).fetchone() == (1,)

    command.upgrade(config, HEAD)
    with sqlite3.connect(db_path) as connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == (
            HEAD,
        )
        asset_columns = _columns(connection, "assets")
        assert "units" in asset_columns and "nav_paise" in asset_columns
        assert connection.execute(
            "SELECT name, current_value_paise, units, nav_paise FROM assets WHERE id = 1"
        ).fetchone() == ("Units stock", 105000, None, None)


def test_units_nav_migration_upgrades_seeded_legacy_data_without_loss(tmp_path, monkeypatch):
    db_path = tmp_path / "seeded.db"
    monkeypatch.setenv("WT_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    config = _config()
    command.upgrade(config, PREVIOUS_HEAD)
    with sqlite3.connect(db_path) as connection:
        _seed_legacy_ledger(connection)
        before_assets = connection.execute(
            "SELECT id, category, name, invested_paise, current_value_paise, valuation_on, "
            "status FROM assets ORDER BY id"
        ).fetchall()
        before_txns = connection.execute(
            "SELECT id, asset_id, kind, \"on\", amount_paise, note FROM investment_transactions "
            "ORDER BY id"
        ).fetchall()

    command.upgrade(config, HEAD)
    with sqlite3.connect(db_path) as connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == (
            HEAD,
        )
        after_assets = connection.execute(
            "SELECT id, category, name, invested_paise, current_value_paise, valuation_on, "
            "status FROM assets ORDER BY id"
        ).fetchall()
        after_txns = connection.execute(
            "SELECT id, asset_id, kind, \"on\", amount_paise, note FROM investment_transactions "
            "ORDER BY id"
        ).fetchall()
        assert after_assets == before_assets
        assert after_txns == before_txns
        # Existing stock/MF rows remain legacy rupee-only (NULL units/NAV) and safe.
        assert connection.execute(
            "SELECT units, nav_paise FROM assets ORDER BY id"
        ).fetchall() == [(None, None), (None, None)]
        assert connection.execute(
            "SELECT units, nav_paise FROM investment_transactions ORDER BY id"
        ).fetchall() == [(None, None), (None, None), (None, None)]

    command.downgrade(config, PREVIOUS_HEAD)
    with sqlite3.connect(db_path) as connection:
        assert connection.execute(
            "SELECT id, category, name, invested_paise, current_value_paise, valuation_on, "
            "status FROM assets ORDER BY id"
        ).fetchall() == before_assets
        assert connection.execute(
            "SELECT id, asset_id, kind, \"on\", amount_paise, note FROM investment_transactions "
            "ORDER BY id"
        ).fetchall() == before_txns
    command.upgrade(config, HEAD)
    with sqlite3.connect(db_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM assets").fetchone() == (2,)
        assert connection.execute("SELECT COUNT(*) FROM investment_transactions").fetchone() == (
            3,
        )


def test_units_nav_migration_models_compile_for_postgres_and_sqlite():
    from wealthtracker import models  # noqa: F401
    from wealthtracker.db import Base

    assert len(Base.metadata.tables) == 34
    for table_name in ("assets", "investment_transactions"):
        table = Base.metadata.tables[table_name]
        sqlite_ddl = str(CreateTable(table).compile(dialect=sqlite.dialect()))
        assert "units VARCHAR(40)" in sqlite_ddl
        assert "nav_paise VARCHAR(40)" in sqlite_ddl
        assert "CAST(units AS NUMERIC)" in sqlite_ddl
        assert "CAST(nav_paise AS NUMERIC)" in sqlite_ddl
        assert "CHECK" in sqlite_ddl
        assert "NUMERIC(20, 6)" not in sqlite_ddl
        assert "NUMERIC(20, 4)" not in sqlite_ddl
        postgres_ddl = str(CreateTable(table).compile(dialect=postgresql.dialect()))
        assert "units NUMERIC(20, 6)" in postgres_ddl
        assert "nav_paise NUMERIC(20, 4)" in postgres_ddl
        assert "CHECK" in postgres_ddl


def test_units_nav_migration_compiles_postgres_offline_sql(monkeypatch):
    monkeypatch.setenv(
        "WT_DATABASE_URL", "postgresql+asyncpg://user:pass@localhost/wealthtracker"
    )
    config = _config()
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        command.upgrade(config, f"{PREVIOUS_HEAD}:{HEAD}", sql=True)
    sql = output.getvalue()
    assert "ALTER TABLE assets ADD COLUMN units NUMERIC(20, 6)" in sql
    assert "ALTER TABLE assets ADD COLUMN nav_paise NUMERIC(20, 4)" in sql
    assert "ALTER TABLE investment_transactions ADD COLUMN units NUMERIC(20, 6)" in sql
    assert "ALTER TABLE investment_transactions ADD COLUMN nav_paise NUMERIC(20, 4)" in sql
    assert "ck_assets_units_nav_pair" in sql
    assert "ck_investment_transactions_units_nav_pair" in sql

    downgrade_output = io.StringIO()
    with contextlib.redirect_stdout(downgrade_output):
        command.downgrade(config, f"{HEAD}:{PREVIOUS_HEAD}", sql=True)
    downgrade_sql = downgrade_output.getvalue()
    assert "DROP CONSTRAINT ck_assets_units_nav_pair" in downgrade_sql
    assert "DROP COLUMN units" in downgrade_sql
    assert "DROP COLUMN nav_paise" in downgrade_sql
