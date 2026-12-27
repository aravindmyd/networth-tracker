"""Alembic migration checks for agent_tokens.expires_at."""

from __future__ import annotations

import contextlib
import io
import sqlite3

from alembic import command
from alembic.config import Config

from wealthtracker.resources import resolve_migrations_dir

PREVIOUS_HEAD = "f4b1c9d2e7a3"
HEAD = "c8f2a6d4e1b9"


def _config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(resolve_migrations_dir()))
    return config


def _seed_agent_token(connection: sqlite3.Connection) -> None:
    connection.execute(
        "INSERT INTO households "
        "(id, name, timezone, financial_year_start_month, created_at) "
        "VALUES (1, ?, ?, 4, ?)",
        ("Existing household", "Asia/Kolkata", "2026-01-01 00:00:00"),
    )
    connection.execute(
        "INSERT INTO agent_tokens "
        "(id, household_id, name, token_hash, scopes, revoked) "
        "VALUES (1, 1, 'Legacy Agent', ?, 'wealth:read', 0)",
        ("a" * 64,),
    )
    connection.commit()


def test_agent_token_expires_at_migration_upgrade_downgrade_and_reupgrade(
    tmp_path, monkeypatch
):
    db_path = tmp_path / "agent_tokens.db"
    monkeypatch.setenv("WT_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    config = _config()

    command.upgrade(config, PREVIOUS_HEAD)
    with sqlite3.connect(db_path) as connection:
        _seed_agent_token(connection)
        columns_before = {
            row[1] for row in connection.execute("PRAGMA table_info(agent_tokens)")
        }
    assert "expires_at" not in columns_before

    command.upgrade(config, "head")
    with sqlite3.connect(db_path) as connection:
        revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        columns_after = {
            row[1]: row for row in connection.execute("PRAGMA table_info(agent_tokens)")
        }
        indexes_after = {
            row[1] for row in connection.execute("PRAGMA index_list(agent_tokens)")
        }
        row = connection.execute(
            "SELECT name, expires_at, revoked FROM agent_tokens WHERE id = 1"
        ).fetchone()
    assert revision == (HEAD,)
    assert "expires_at" in columns_after
    assert columns_after["expires_at"][3] == 0  # nullable
    assert "ix_agent_tokens_expires_at" in indexes_after
    assert row == ("Legacy Agent", None, 0)

    command.downgrade(config, PREVIOUS_HEAD)
    with sqlite3.connect(db_path) as connection:
        revision_down = connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchone()
        columns_down = {
            row[1] for row in connection.execute("PRAGMA table_info(agent_tokens)")
        }
        indexes_down = {
            row[1] for row in connection.execute("PRAGMA index_list(agent_tokens)")
        }
        preserved = connection.execute(
            "SELECT name, revoked FROM agent_tokens WHERE id = 1"
        ).fetchone()
    assert revision_down == (PREVIOUS_HEAD,)
    assert "expires_at" not in columns_down
    assert "ix_agent_tokens_expires_at" not in indexes_down
    assert preserved == ("Legacy Agent", 0)

    command.upgrade(config, "head")
    with sqlite3.connect(db_path) as connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == (
            HEAD,
        )
        assert "expires_at" in {
            row[1] for row in connection.execute("PRAGMA table_info(agent_tokens)")
        }


def test_agent_token_expires_at_migration_compiles_postgres_offline_sql(monkeypatch):
    monkeypatch.setenv(
        "WT_DATABASE_URL", "postgresql+asyncpg://user:pass@localhost/wealthtracker"
    )
    config = _config()
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        command.upgrade(config, f"{PREVIOUS_HEAD}:{HEAD}", sql=True)
    sql = output.getvalue()
    assert "ALTER TABLE agent_tokens ADD COLUMN expires_at TIMESTAMP WITH TIME ZONE" in sql
    assert "CREATE INDEX ix_agent_tokens_expires_at ON agent_tokens (expires_at)" in sql

    downgrade_output = io.StringIO()
    with contextlib.redirect_stdout(downgrade_output):
        command.downgrade(config, f"{HEAD}:{PREVIOUS_HEAD}", sql=True)
    downgrade_sql = downgrade_output.getvalue()
    assert "DROP INDEX ix_agent_tokens_expires_at" in downgrade_sql
    assert "ALTER TABLE agent_tokens DROP COLUMN expires_at" in downgrade_sql
