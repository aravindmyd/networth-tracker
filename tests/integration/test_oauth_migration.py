"""Alembic migration checks for the OAuth tables."""

from __future__ import annotations

import sqlite3

from alembic import command
from alembic.config import Config

from wealthtracker.resources import resolve_migrations_dir

PREVIOUS_HEAD = "0475fd7ba6ba"
CURRENT_HEAD = "d2e8f4a1c6b9"  # latest head (OAuth + password reset + loan recast + documents)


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


def test_oauth_migration_fresh_upgrade_downgrade_and_reupgrade(tmp_path, monkeypatch):
    db_path = tmp_path / "fresh.db"
    monkeypatch.setenv("WT_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    config = _config()
    command.upgrade(config, "head")

    with sqlite3.connect(db_path) as connection:
        tables = _tables(connection)
        revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        code_info = {
            row[1]: row
            for row in connection.execute("PRAGMA table_info(oauth_auth_codes)")
        }
        token_info = {
            row[1]: row
            for row in connection.execute("PRAGMA table_info(oauth_tokens)")
        }
        client_info = {
            row[1]: row
            for row in connection.execute("PRAGMA table_info(oauth_clients)")
        }
        code_columns = set(code_info)
        token_columns = set(token_info)
        client_columns = set(client_info)
        token_indexes = {
            row[1]: row[2]
            for row in connection.execute("PRAGMA index_list(oauth_tokens)")
        }
        code_indexes = {
            row[1]: row[2]
            for row in connection.execute("PRAGMA index_list(oauth_auth_codes)")
        }
        code_fks = {
            row[2]
            for row in connection.execute("PRAGMA foreign_key_list(oauth_auth_codes)")
        }
        token_fks = {
            row[2]
            for row in connection.execute("PRAGMA foreign_key_list(oauth_tokens)")
        }
    assert {"oauth_clients", "oauth_auth_codes", "oauth_tokens"} <= tables
    assert revision == (CURRENT_HEAD,)
    assert {
        "client_id",
        "client_name",
        "redirect_uris",
        "grant_types",
        "scopes",
        "token_endpoint_auth_method",
        "created_at",
    } <= client_columns
    assert {
        "code_hash",
        "family_id",
        "client_id",
        "user_id",
        "household_id",
        "redirect_uri",
        "scopes",
        "audience",
        "code_challenge",
        "code_challenge_method",
        "expires_at",
        "used_at",
    } <= code_columns
    assert {
        "token_hash",
        "kind",
        "family_id",
        "client_id",
        "user_id",
        "household_id",
        "scopes",
        "audience",
        "expires_at",
        "revoked_at",
        "last_used_at",
    } <= token_columns
    assert any(value == 1 for value in token_indexes.values())
    assert any(value == 1 for value in code_indexes.values())
    assert "ix_oauth_tokens_family_id" in token_indexes
    assert "ix_oauth_auth_codes_family_id" in code_indexes
    assert code_info["code_hash"][3] == 1
    assert code_info["family_id"][3] == 0
    assert code_info["household_id"][3] == 1
    assert code_info["used_at"][3] == 0
    assert token_info["token_hash"][3] == 1
    assert token_info["household_id"][3] == 1
    assert token_info["revoked_at"][3] == 0
    assert token_info["last_used_at"][3] == 0
    assert client_info["redirect_uris"][3] == 1
    assert code_fks == {"oauth_clients", "users", "households"}
    assert token_fks == {"oauth_clients", "users", "households"}

    command.downgrade(config, PREVIOUS_HEAD)
    with sqlite3.connect(db_path) as connection:
        downgraded_tables = _tables(connection)
        downgraded_revision = connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchone()
    assert {"oauth_clients", "oauth_auth_codes", "oauth_tokens"}.isdisjoint(
        downgraded_tables
    )
    assert {"households", "users", "assets"} <= downgraded_tables
    assert downgraded_revision == (PREVIOUS_HEAD,)

    command.upgrade(config, "head")
    with sqlite3.connect(db_path) as connection:
        again = _tables(connection)
    assert {"oauth_clients", "oauth_auth_codes", "oauth_tokens"} <= again


def test_oauth_migration_upgrades_existing_data_without_loss(tmp_path, monkeypatch):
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
            ("existing@example.com", "Aravindh", "hash", "owner", "2026-01-01 00:00:00"),
        )
        connection.commit()
    command.upgrade(config, "head")
    with sqlite3.connect(db_path) as connection:
        household = connection.execute("SELECT name FROM households WHERE id = 1").fetchone()
        user = connection.execute("SELECT email FROM users WHERE id = 1").fetchone()
        tables = _tables(connection)
    assert household == ("Existing household",)
    assert user == ("existing@example.com",)
    assert {"oauth_clients", "oauth_auth_codes", "oauth_tokens"} <= tables


def test_oauth_models_compile_for_postgres_and_sqlite():
    from sqlalchemy.dialects import postgresql, sqlite
    from sqlalchemy.schema import CreateTable

    from wealthtracker import models  # noqa: F401
    from wealthtracker.db import Base

    for table_name in ("oauth_clients", "oauth_auth_codes", "oauth_tokens"):
        table = Base.metadata.tables[table_name]
        postgres_ddl = str(CreateTable(table).compile(dialect=postgresql.dialect()))
        sqlite_ddl = str(CreateTable(table).compile(dialect=sqlite.dialect()))
        assert f"CREATE TABLE {table_name}" in postgres_ddl
        assert f"CREATE TABLE {table_name}" in sqlite_ddl
        assert "JSON" in postgres_ddl
        if table_name != "oauth_clients":
            assert "FOREIGN KEY" in postgres_ddl
    from sqlalchemy.schema import CreateIndex

    token_table = Base.metadata.tables["oauth_tokens"]
    index_ddl = {
        index.name: str(CreateIndex(index).compile(dialect=postgresql.dialect()))
        for index in token_table.indexes
    }
    assert "ix_oauth_tokens_token_hash" in index_ddl
    assert "UNIQUE INDEX" in index_ddl["ix_oauth_tokens_token_hash"]
    assert "ix_oauth_tokens_family_id" in index_ddl
