"""Alembic migration checks for goals and goal_links."""

from __future__ import annotations

import sqlite3

import pytest
from alembic import command
from alembic.config import Config

from wealthtracker.resources import resolve_migrations_dir

PREVIOUS_HEAD = "a8d3e5f2c1b7"
HEAD = "b7e1c4d9a2f6"


def _config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(resolve_migrations_dir()))
    return config


def _tables(connection: sqlite3.Connection) -> set[str]:
    return {
        row[0]
        for row in connection.execute("SELECT name FROM sqlite_master WHERE type = ?", ("table",))
    }


def _seed_household(connection: sqlite3.Connection) -> None:
    connection.execute(
        "INSERT INTO households "
        "(id, name, timezone, financial_year_start_month, created_at) "
        "VALUES (1, 'Goals household', 'Asia/Kolkata', 4, '2026-01-01 00:00:00')"
    )
    connection.execute(
        "INSERT INTO assets "
        "(id, household_id, category, name, owner_allocations, invested_paise, "
        "current_value_paise, monthly_investment_paise, status, details, created_at) "
        "VALUES (1, 1, 'stocks', 'Index fund', '{}', 100, 200, 0, 'active', '{}', "
        "'2026-01-01 00:00:00')"
    )
    connection.execute(
        "INSERT INTO goals (id, household_id, name, target_amount_paise, status, sort_order, "
        "created_at, updated_at) "
        "VALUES (1, 1, 'Emergency fund', 100000, 'active', 0, '2026-01-01 00:00:00', "
        "'2026-01-01 00:00:00')"
    )
    connection.commit()


def test_goals_migration_upgrade_constraints_and_downgrade(tmp_path, monkeypatch):
    db_path = tmp_path / "goals.db"
    monkeypatch.setenv("WT_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    config = _config()
    command.upgrade(config, PREVIOUS_HEAD)
    with sqlite3.connect(db_path) as connection:
        assert "goals" not in _tables(connection)

    command.upgrade(config, HEAD)
    with sqlite3.connect(db_path) as connection:
        tables = _tables(connection)
        assert {"goals", "goal_links"} <= tables
        revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        assert revision == (HEAD,)
        indexes = {
            row[1] for row in connection.execute("PRAGMA index_list(goal_links)")
        }
        assert {"uq_goal_links_goal_asset", "uq_goal_links_goal_category"} <= indexes
        _seed_household(connection)

        with pytest.raises(sqlite3.IntegrityError, match="ck_goals_target_positive"):
            connection.execute(
                "INSERT INTO goals (household_id, name, target_amount_paise, status, sort_order, "
                "created_at, updated_at) "
                "VALUES (1, 'Zero', 0, 'active', 0, '2026-01-01', '2026-01-01')"
            )
        with pytest.raises(sqlite3.IntegrityError, match="ck_goals_status"):
            connection.execute(
                "INSERT INTO goals (household_id, name, target_amount_paise, status, sort_order, "
                "created_at, updated_at) "
                "VALUES (1, 'Bad', 100, 'done', 0, '2026-01-01', '2026-01-01')"
            )
        with pytest.raises(sqlite3.IntegrityError, match="ck_goal_links_target"):
            connection.execute(
                "INSERT INTO goal_links (household_id, goal_id, link_type, asset_id, category, "
                "allocation_pct, created_at) "
                "VALUES (1, 1, 'asset', NULL, NULL, 100, '2026-01-01')"
            )
        with pytest.raises(sqlite3.IntegrityError, match="ck_goal_links_allocation_pct"):
            connection.execute(
                "INSERT INTO goal_links (household_id, goal_id, link_type, asset_id, category, "
                "allocation_pct, created_at) "
                "VALUES (1, 1, 'asset', 1, NULL, 101, '2026-01-01')"
            )
        connection.execute(
            "INSERT INTO goal_links (household_id, goal_id, link_type, asset_id, category, "
            "allocation_pct, created_at) "
            "VALUES (1, 1, 'asset', 1, NULL, 100, '2026-01-01')"
        )
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE constraint failed"):
            connection.execute(
                "INSERT INTO goal_links (household_id, goal_id, link_type, asset_id, category, "
                "allocation_pct, created_at) "
                "VALUES (1, 1, 'asset', 1, NULL, 10, '2026-01-01')"
            )
        connection.commit()

    command.downgrade(config, PREVIOUS_HEAD)
    with sqlite3.connect(db_path) as connection:
        tables = _tables(connection)
        assert "goals" not in tables
        assert "goal_links" not in tables

    command.upgrade(config, HEAD)
