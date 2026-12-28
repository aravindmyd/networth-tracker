"""Alembic migration checks for the password_reset_tokens table."""

from __future__ import annotations

import sqlite3

from alembic import command
from alembic.config import Config

from wealthtracker.resources import resolve_migrations_dir

PREVIOUS_HEAD = "3c9f2a7b1d4e"
HEAD = "b2d5f9c3e8a1"  # latest head (adds stocks/MF units + NAV columns/checks)


def _config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(resolve_migrations_dir()))
    return config


def _tables(connection: sqlite3.Connection) -> set[str]:
    return {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = ?", ("table",)
        )
    }


def test_password_reset_migration_fresh_upgrade_downgrade_and_reupgrade(tmp_path, monkeypatch):
    db_path = tmp_path / "fresh.db"
    monkeypatch.setenv("WT_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    config = _config()
    command.upgrade(config, "head")

    with sqlite3.connect(db_path) as connection:
        tables = _tables(connection)
        revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        info = {
            row[1]: row
            for row in connection.execute("PRAGMA table_info(password_reset_tokens)")
        }
        indexes = {
            row[1]: row[2]
            for row in connection.execute("PRAGMA index_list(password_reset_tokens)")
        }
        fks = {
            row[2]
            for row in connection.execute("PRAGMA foreign_key_list(password_reset_tokens)")
        }
    assert "password_reset_tokens" in tables
    assert revision == (HEAD,)
    assert {
        "id",
        "token_hash",
        "user_id",
        "household_id",
        "expires_at",
        "used_at",
        "revoked_at",
        "created_at",
    } <= set(info)
    # token_hash is unique; token plaintext is never stored.
    assert "ix_password_reset_tokens_token_hash" in indexes
    assert info["token_hash"][3] == 1
    assert info["user_id"][3] == 1
    assert info["household_id"][3] == 1
    assert info["expires_at"][3] == 1
    assert info["used_at"][3] == 0
    assert info["revoked_at"][3] == 0
    assert fks == {"users", "households"}

    command.downgrade(config, PREVIOUS_HEAD)
    with sqlite3.connect(db_path) as connection:
        downgraded_tables = _tables(connection)
        downgraded_revision = connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchone()
    assert "password_reset_tokens" not in downgraded_tables
    assert {"households", "users", "oauth_tokens"} <= downgraded_tables
    assert downgraded_revision == (PREVIOUS_HEAD,)

    command.upgrade(config, "head")
    with sqlite3.connect(db_path) as connection:
        again = _tables(connection)
    assert "password_reset_tokens" in again


def test_password_reset_migration_upgrades_existing_data_without_loss(tmp_path, monkeypatch):
    db_path = tmp_path / "existing.db"
    monkeypatch.setenv("WT_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    config = _config()
    command.upgrade(config, PREVIOUS_HEAD)
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            "INSERT INTO households "
            "(id, name, timezone, financial_year_start_month, created_at) "
            "VALUES (1, ?, ?, 4, ?)",
            ("Existing household", "Asia/Kolkata", "2026-01-01 00:00:00"),
        )
        connection.execute(
            "INSERT INTO users "
            "(id, household_id, email, name, password_hash, role, active, created_at) "
            "VALUES (1, 1, ?, ?, ?, ?, 1, ?)",
            ("existing@example.com", "Asha", "hash", "owner", "2026-01-01 00:00:00"),
        )
        connection.commit()
    command.upgrade(config, "head")
    with sqlite3.connect(db_path) as connection:
        household = connection.execute("SELECT name FROM households WHERE id = 1").fetchone()
        user = connection.execute("SELECT email FROM users WHERE id = 1").fetchone()
        tables = _tables(connection)
    assert household == ("Existing household",)
    assert user == ("existing@example.com",)
    assert "password_reset_tokens" in tables


def test_password_reset_model_compiles_for_postgres_and_sqlite():
    from sqlalchemy.dialects import postgresql, sqlite
    from sqlalchemy.schema import CreateIndex, CreateTable

    from wealthtracker import models  # noqa: F401
    from wealthtracker.db import Base

    table = Base.metadata.tables["password_reset_tokens"]
    postgres_ddl = str(CreateTable(table).compile(dialect=postgresql.dialect()))
    sqlite_ddl = str(CreateTable(table).compile(dialect=sqlite.dialect()))
    assert "CREATE TABLE password_reset_tokens" in postgres_ddl
    assert "CREATE TABLE password_reset_tokens" in sqlite_ddl
    assert "FOREIGN KEY" in postgres_ddl
    assert "FOREIGN KEY" in sqlite_ddl
    assert "TIMESTAMP WITH TIME ZONE" in postgres_ddl
    index_ddl = {
        index.name: str(CreateIndex(index).compile(dialect=postgresql.dialect()))
        for index in table.indexes
    }
    assert "ix_password_reset_tokens_token_hash" in index_ddl
    assert "UNIQUE INDEX" in index_ddl["ix_password_reset_tokens_token_hash"]
    assert "ix_password_reset_tokens_user_id" in index_ddl
    assert "ix_password_reset_tokens_household_id" in index_ddl
    assert "ix_password_reset_tokens_expires_at" in index_ddl


def test_password_reset_confirm_token_lock_compiles_for_postgres():
    from sqlalchemy import select
    from sqlalchemy.dialects import postgresql

    from wealthtracker.models import PasswordResetToken

    statement = (
        select(PasswordResetToken)
        .where(PasswordResetToken.token_hash == "hash")
        .with_for_update()
    )
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "FROM password_reset_tokens" in sql
    assert "FOR UPDATE" in sql
