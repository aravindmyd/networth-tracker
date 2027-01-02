"""Alembic checks for the optional credit-card-bill liabilities toggle."""

from __future__ import annotations

import sqlite3

from alembic import command
from alembic.config import Config

from wealthtracker.resources import resolve_migrations_dir

PREVIOUS_HEAD = "b7e1c4d9a2f6"
HEAD = "d6e1f2a3b4c5"


def _config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(resolve_migrations_dir()))
    return config


def test_card_bills_liabilities_column_default_and_downgrade(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "credit-card-liabilities.db"
    monkeypatch.setenv("WT_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    config = _config()
    command.upgrade(config, "head")

    with sqlite3.connect(db_path) as connection:
        columns = {
            row[1]: row
            for row in connection.execute("PRAGMA table_info(households)")
        }
        connection.execute(
            "INSERT INTO households (name, timezone, financial_year_start_month, created_at) "
            "VALUES (?, ?, ?, ?)",
            ("Toggle default", "Asia/Kolkata", 4, "2026-12-28 00:00:00"),
        )
        default_value = connection.execute(
            "SELECT include_card_bills_in_liabilities FROM households WHERE name = ?",
            ("Toggle default",),
        ).fetchone()
        revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()

    assert revision == (HEAD,)
    assert "include_card_bills_in_liabilities" in columns
    assert columns["include_card_bills_in_liabilities"][3] == 1
    assert default_value == (0,)

    command.downgrade(config, PREVIOUS_HEAD)
    with sqlite3.connect(db_path) as connection:
        columns_after_downgrade = {
            row[1] for row in connection.execute("PRAGMA table_info(households)")
        }
        revision_after_downgrade = connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchone()
    assert "include_card_bills_in_liabilities" not in columns_after_downgrade
    assert revision_after_downgrade == (PREVIOUS_HEAD,)

    command.upgrade(config, "head")
    with sqlite3.connect(db_path) as connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == (HEAD,)

