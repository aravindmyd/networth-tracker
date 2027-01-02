"""Alembic migration checks for credit_cards.closed_on."""

from __future__ import annotations

import contextlib
import io
import sqlite3

from alembic import command
from alembic.config import Config

from wealthtracker.resources import resolve_migrations_dir

PREVIOUS_HEAD = "5c9e2a7d4b18"
HEAD = "a3b7c9d1e5f2"


def _config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(resolve_migrations_dir()))
    return config


def test_credit_card_closed_on_migration_upgrade_downgrade_reupgrade(
    tmp_path, monkeypatch
) -> None:
    db_path = tmp_path / "credit-card-closed-on.db"
    monkeypatch.setenv("WT_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    config = _config()

    command.upgrade(config, PREVIOUS_HEAD)
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            "INSERT INTO households "
            "(id, name, timezone, financial_year_start_month, created_at) "
            "VALUES (1, 'Legacy household', 'Asia/Kolkata', 4, '2026-12-29 00:00:00')"
        )
        connection.execute(
            "INSERT INTO credit_cards "
            "(id, household_id, name, due_day, annual_fee_paise, status, created_at) "
            "VALUES (1, 1, 'Legacy Card', 12, 0, 'closed', '2026-12-29 00:00:00')"
        )
        connection.commit()

    command.upgrade(config, HEAD)
    with sqlite3.connect(db_path) as connection:
        columns = {
            row[1]: row for row in connection.execute("PRAGMA table_info(credit_cards)")
        }
        revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        legacy_row = connection.execute(
            "SELECT name, status, closed_on FROM credit_cards WHERE id = 1"
        ).fetchone()
        connection.execute(
            "UPDATE credit_cards SET closed_on = '2026-12-29' WHERE id = 1"
        )
        connection.commit()
        updated_row = connection.execute(
            "SELECT closed_on FROM credit_cards WHERE id = 1"
        ).fetchone()

    assert revision == (HEAD,)
    assert "closed_on" in columns
    assert columns["closed_on"][3] == 0  # nullable Date
    assert legacy_row == ("Legacy Card", "closed", None)
    assert updated_row == ("2026-12-29",)

    command.downgrade(config, PREVIOUS_HEAD)
    with sqlite3.connect(db_path) as connection:
        columns_down = {
            row[1] for row in connection.execute("PRAGMA table_info(credit_cards)")
        }
        revision_down = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        preserved = connection.execute(
            "SELECT name, status FROM credit_cards WHERE id = 1"
        ).fetchone()
    assert "closed_on" not in columns_down
    assert revision_down == (PREVIOUS_HEAD,)
    assert preserved == ("Legacy Card", "closed")

    command.upgrade(config, "head")
    with sqlite3.connect(db_path) as connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == (
            HEAD,
        )
        assert "closed_on" in {
            row[1] for row in connection.execute("PRAGMA table_info(credit_cards)")
        }


def test_credit_card_closed_on_migration_compiles_postgres_offline_sql(monkeypatch) -> None:
    monkeypatch.setenv(
        "WT_DATABASE_URL", "postgresql+asyncpg://user:pass@localhost/wealthtracker"
    )
    config = _config()
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        command.upgrade(config, f"{PREVIOUS_HEAD}:{HEAD}", sql=True)
    sql = output.getvalue()
    assert "ALTER TABLE credit_cards ADD COLUMN closed_on DATE" in sql

    downgrade_output = io.StringIO()
    with contextlib.redirect_stdout(downgrade_output):
        command.downgrade(config, f"{HEAD}:{PREVIOUS_HEAD}", sql=True)
    downgrade_sql = downgrade_output.getvalue()
    assert "ALTER TABLE credit_cards DROP COLUMN closed_on" in downgrade_sql
