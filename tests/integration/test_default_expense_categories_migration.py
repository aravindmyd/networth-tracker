"""Alembic checks for default expense category backfill."""

from __future__ import annotations

import contextlib
import io
import sqlite3

from alembic import command
from alembic.config import Config

from wealthtracker.resources import resolve_migrations_dir
from wealthtracker.services.expenses import DEFAULT_EXPENSE_CATEGORIES

PREVIOUS_HEAD = "24e55c2c7add"
HEAD = "c7a2e9f4b1d8"


def _config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(resolve_migrations_dir()))
    return config


def test_default_expense_categories_migration_backfills_idempotently(tmp_path, monkeypatch):
    db_path = tmp_path / "default-expense-categories.db"
    monkeypatch.setenv("WT_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    config = _config()

    command.upgrade(config, PREVIOUS_HEAD)
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            "INSERT INTO households "
            "(id, name, timezone, financial_year_start_month, created_at) "
            "VALUES (1, 'Fresh household', 'Asia/Kolkata', 4, '2026-12-28 00:00:00')"
        )
        connection.execute(
            "INSERT INTO households "
            "(id, name, timezone, financial_year_start_month, created_at) "
            "VALUES (2, 'Custom household', 'Asia/Kolkata', 4, '2026-12-28 00:00:00')"
        )
        connection.execute(
            "INSERT INTO expense_categories "
            "(id, household_id, name, bucket, sort_order) "
            "VALUES (10, 2, 'groceries', 'wants', 1)"
        )
        connection.execute(
            "INSERT INTO expense_categories "
            "(id, household_id, name, bucket, sort_order) "
            "VALUES (11, 2, 'Travel', 'excluded', 2)"
        )
        connection.commit()

    command.upgrade(config, "head")
    with sqlite3.connect(db_path) as connection:
        revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        fresh = connection.execute(
            "SELECT name, bucket, sort_order FROM expense_categories "
            "WHERE household_id = 1 ORDER BY sort_order, id"
        ).fetchall()
        custom = connection.execute(
            "SELECT id, name, bucket, sort_order FROM expense_categories "
            "WHERE household_id = 2 ORDER BY id"
        ).fetchall()
        duplicate_names = connection.execute(
            "SELECT household_id, lower(name), COUNT(*) FROM expense_categories "
            "GROUP BY household_id, lower(name) HAVING COUNT(*) > 1"
        ).fetchall()

    expected = [
        (spec["name"], spec["bucket"], spec["sort_order"]) for spec in DEFAULT_EXPENSE_CATEGORIES
    ]
    assert revision == (HEAD,)
    assert fresh == expected
    assert all(bucket != "loan" for _, bucket, _ in fresh)
    assert ("Investments", "investment", 90) in fresh

    # Existing custom categories are untouched; case-insensitive "groceries" suppresses the
    # default Groceries row while the remaining missing defaults are added.
    custom_names = {row[1].lower(): row for row in custom}
    assert custom[0] == (10, "groceries", "wants", 1)
    assert custom[1] == (11, "Travel", "excluded", 2)
    assert set(custom_names) == {name.lower() for name, _, _ in expected} | {"travel"}
    assert len(custom) == len(DEFAULT_EXPENSE_CATEGORIES) + 1
    assert duplicate_names == []

    # Downgrade preserves seeded categories (they are ordinary editable user data), and a
    # re-upgrade does not duplicate any rows.
    command.downgrade(config, PREVIOUS_HEAD)
    with sqlite3.connect(db_path) as connection:
        revision_down = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        count_down = connection.execute("SELECT COUNT(*) FROM expense_categories").fetchone()
    assert revision_down == (PREVIOUS_HEAD,)
    assert count_down == (len(expected) + len(custom),)

    command.upgrade(config, "head")
    with sqlite3.connect(db_path) as connection:
        revision_up = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        count_up = connection.execute("SELECT COUNT(*) FROM expense_categories").fetchone()
    assert revision_up == (HEAD,)
    assert count_up == count_down


def test_default_expense_categories_migration_compiles_postgres_offline_sql(monkeypatch):
    monkeypatch.setenv(
        "WT_DATABASE_URL", "postgresql+asyncpg://user:pass@localhost/wealthtracker"
    )
    config = _config()
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        command.upgrade(config, f"{PREVIOUS_HEAD}:{HEAD}", sql=True)
    sql = output.getvalue()
    assert "INSERT INTO expense_categories" in sql
    assert "lower(trim(c.name)) = lower('Housing')" in sql
    assert "lower(trim(c.name)) = lower('Investments')" in sql
    assert "'Investments', 'investment'" in sql
    assert "'loan'" not in sql
