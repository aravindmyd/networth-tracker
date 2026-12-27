"""Alembic migration checks for household_invites (separate family member logins)."""

from __future__ import annotations

import contextlib
import io
import sqlite3

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.schema import CreateIndex, CreateTable

from wealthtracker.resources import resolve_migrations_dir

PREVIOUS_HEAD = "d2e8f4a1c6b9"
HEAD = "f4b1c9d2e7a3"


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


def _seed_existing_user(connection: sqlite3.Connection) -> None:
    connection.execute(
        "INSERT INTO households "
        "(id, name, timezone, financial_year_start_month, created_at) "
        "VALUES (1, ?, ?, 4, ?)",
        ("Existing household", "Asia/Kolkata", "2026-01-01 00:00:00"),
    )
    connection.execute(
        "INSERT INTO users "
        "(id, household_id, email, name, password_hash, role, active, created_at) "
        "VALUES (1, 1, ?, ?, ?, 'owner', 1, ?)",
        ("existing@example.com", "Aravindh", "hash", "2026-01-01 00:00:00"),
    )
    connection.commit()


def test_family_invites_migration_fresh_upgrade_downgrade_and_reupgrade(
    tmp_path, monkeypatch
):
    db_path = tmp_path / "fresh.db"
    monkeypatch.setenv("WT_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    config = _config()
    command.upgrade(config, "head")

    with sqlite3.connect(db_path) as connection:
        tables = _tables(connection)
        revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        columns = {
            row[1]: row
            for row in connection.execute("PRAGMA table_info(household_invites)")
        }
        indexes = {
            row[1]: row[2]
            for row in connection.execute("PRAGMA index_list(household_invites)")
        }
        fks = {
            row[2]
            for row in connection.execute("PRAGMA foreign_key_list(household_invites)")
        }
        ddl = connection.execute(
            "SELECT sql FROM sqlite_master "
            "WHERE type = 'table' AND name = 'household_invites'"
        ).fetchone()[0]
        agent_columns = {
            row[1]: row
            for row in connection.execute("PRAGMA table_info(agent_tokens)")
        }
        agent_indexes = {
            row[1]: row[2]
            for row in connection.execute("PRAGMA index_list(agent_tokens)")
        }
        agent_fks = {
            row[2] for row in connection.execute("PRAGMA foreign_key_list(agent_tokens)")
        }
        _seed_existing_user(connection)
        connection.execute(
            "INSERT INTO household_invites "
            "(id, household_id, email, role, token_hash, invited_by_user_id, "
            "expires_at, created_at) "
            "VALUES (1, 1, ?, 'member', ?, 1, ?, ?)",
            (
                "invitee@example.com",
                "a" * 64,
                "2026-01-08 00:00:00",
                "2026-01-01 00:00:00",
            ),
        )
        with pytest.raises(sqlite3.IntegrityError, match="ck_household_invites_role"):
            connection.execute(
                "INSERT INTO household_invites "
                "(id, household_id, email, role, token_hash, invited_by_user_id, "
                "expires_at, created_at) "
                "VALUES (2, 1, ?, 'admin', ?, 1, ?, ?)",
                (
                    "bad-role@example.com",
                    "b" * 64,
                    "2026-01-08 00:00:00",
                    "2026-01-01 00:00:00",
                ),
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO household_invites "
                "(id, household_id, email, role, token_hash, invited_by_user_id, "
                "expires_at, created_at) "
                "VALUES (3, 1, ?, 'member', ?, 1, ?, ?)",
                (
                    "duplicate-token@example.com",
                    "a" * 64,
                    "2026-01-08 00:00:00",
                    "2026-01-01 00:00:00",
                ),
            )
        connection.rollback()

    assert "household_invites" in tables
    assert revision == (HEAD,)
    assert set(columns) == {
        "id",
        "household_id",
        "email",
        "role",
        "token_hash",
        "invited_by_user_id",
        "expires_at",
        "accepted_at",
        "revoked_at",
        "created_at",
        "accepted_user_id",
    }
    for required in (
        "household_id",
        "email",
        "role",
        "token_hash",
        "invited_by_user_id",
        "expires_at",
        "created_at",
    ):
        assert columns[required][3] == 1
    for optional in ("accepted_at", "revoked_at", "accepted_user_id"):
        assert columns[optional][3] == 0
    assert {
        "ix_household_invites_household_id",
        "ix_household_invites_email",
        "ix_household_invites_expires_at",
        "ix_household_invites_invited_by_user_id",
        "ix_household_invites_accepted_user_id",
    } <= set(indexes)
    assert "ix_household_invites_token_hash" in indexes
    assert indexes["ix_household_invites_token_hash"] == 1
    assert fks == {"households", "users"}
    assert "ck_household_invites_role" in ddl
    assert "created_by_user_id" in agent_columns
    assert agent_columns["created_by_user_id"][3] == 0
    assert "ix_agent_tokens_created_by_user_id" in agent_indexes
    assert agent_fks == {"households", "users"}

    command.downgrade(config, PREVIOUS_HEAD)
    with sqlite3.connect(db_path) as connection:
        downgraded_tables = _tables(connection)
        downgraded_revision = connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchone()
        household = connection.execute(
            "SELECT name FROM households WHERE id = 1"
        ).fetchone()
        user = connection.execute("SELECT email FROM users WHERE id = 1").fetchone()
        downgraded_agent_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(agent_tokens)")
        }
        downgraded_agent_indexes = {
            row[1] for row in connection.execute("PRAGMA index_list(agent_tokens)")
        }
    assert "household_invites" not in downgraded_tables
    assert downgraded_revision == (PREVIOUS_HEAD,)
    assert household == ("Existing household",)
    assert user == ("existing@example.com",)
    assert "created_by_user_id" not in downgraded_agent_columns
    assert "ix_agent_tokens_created_by_user_id" not in downgraded_agent_indexes

    command.upgrade(config, "head")
    with sqlite3.connect(db_path) as connection:
        assert "household_invites" in _tables(connection)
        assert "created_by_user_id" in {
            row[1] for row in connection.execute("PRAGMA table_info(agent_tokens)")
        }
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == (
            HEAD,
        )


def test_family_invites_migration_upgrades_existing_data_without_loss(
    tmp_path, monkeypatch
):
    db_path = tmp_path / "existing.db"
    monkeypatch.setenv("WT_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    config = _config()
    command.upgrade(config, PREVIOUS_HEAD)
    with sqlite3.connect(db_path) as connection:
        _seed_existing_user(connection)
        connection.execute(
            "INSERT INTO users "
            "(id, household_id, email, name, password_hash, role, active, created_at) "
            "VALUES (2, 1, ?, ?, ?, 'owner', 0, ?)",
            (
                "inactive@example.com",
                "Inactive Owner",
                "hash2",
                "2026-01-01 00:00:00",
            ),
        )
        connection.execute(
            "INSERT INTO households "
            "(id, name, timezone, financial_year_start_month, created_at) "
            "VALUES (2, ?, ?, 4, ?)",
            ("No owner household", "Asia/Kolkata", "2026-01-01 00:00:00"),
        )
        connection.execute(
            "INSERT INTO agent_tokens "
            "(id, household_id, name, token_hash, scopes, revoked) "
            "VALUES (1, 1, 'Existing token', ?, 'wealth:read', 0)",
            ("x" * 64,),
        )
        connection.execute(
            "INSERT INTO agent_tokens "
            "(id, household_id, name, token_hash, scopes, revoked) "
            "VALUES (2, 2, 'Orphan token', ?, 'wealth:read', 0)",
            ("y" * 64,),
        )
        connection.commit()
        assert "household_invites" not in _tables(connection)

    command.upgrade(config, "head")
    with sqlite3.connect(db_path) as connection:
        assert "household_invites" in _tables(connection)
        assert connection.execute("SELECT name FROM households WHERE id = 1").fetchone() == (
            "Existing household",
        )
        assert connection.execute("SELECT email, role FROM users WHERE id = 1").fetchone() == (
            "existing@example.com",
            "owner",
        )
        tokens = connection.execute(
            "SELECT id, created_by_user_id FROM agent_tokens ORDER BY id"
        ).fetchall()
    # Backfill attributes existing tokens to the first active owner; households with no
    # active owner keep legacy NULL creator (tokens remain valid legacy tokens).
    assert tokens == [(1, 1), (2, None)]

    command.downgrade(config, PREVIOUS_HEAD)
    with sqlite3.connect(db_path) as connection:
        assert "created_by_user_id" not in {
            row[1] for row in connection.execute("PRAGMA table_info(agent_tokens)")
        }
        assert connection.execute("SELECT COUNT(*) FROM agent_tokens").fetchone() == (2,)
    command.upgrade(config, "head")
    with sqlite3.connect(db_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM users").fetchone() == (2,)
        assert "household_invites" in _tables(connection)
        tokens = connection.execute(
            "SELECT id, created_by_user_id FROM agent_tokens ORDER BY id"
        ).fetchall()
    assert tokens == [(1, 1), (2, None)]


def test_family_invites_models_compile_for_postgres_and_sqlite():
    from wealthtracker import models  # noqa: F401
    from wealthtracker.db import Base

    table = Base.metadata.tables["household_invites"]
    for dialect in (postgresql.dialect(), sqlite.dialect()):
        table_ddl = str(CreateTable(table).compile(dialect=dialect))
        assert "CREATE TABLE household_invites" in table_ddl
        assert "FOREIGN KEY" in table_ddl or "FOREIGN KEY(" in table_ddl
        assert "CHECK" in table_ddl
        assert "ck_household_invites_role" in table_ddl
        assert "role IN ('owner', 'member')" in table_ddl
        assert "created_at" in table_ddl
    postgres_ddl = str(CreateTable(table).compile(dialect=postgresql.dialect()))
    assert "TIMESTAMP WITH TIME ZONE" in postgres_ddl
    index_ddl = {
        index.name: str(CreateIndex(index).compile(dialect=postgresql.dialect()))
        for index in table.indexes
    }
    for name in (
        "ix_household_invites_household_id",
        "ix_household_invites_email",
        "ix_household_invites_expires_at",
        "ix_household_invites_invited_by_user_id",
        "ix_household_invites_accepted_user_id",
    ):
        assert name in index_ddl
        assert "CREATE INDEX" in index_ddl[name]
    assert "ix_household_invites_token_hash" in index_ddl
    assert "CREATE UNIQUE INDEX" in index_ddl["ix_household_invites_token_hash"]
    agent_table = Base.metadata.tables["agent_tokens"]
    for dialect in (postgresql.dialect(), sqlite.dialect()):
        agent_ddl = str(CreateTable(agent_table).compile(dialect=dialect))
        assert "created_by_user_id" in agent_ddl
        assert "FOREIGN KEY" in agent_ddl or "FOREIGN KEY(" in agent_ddl
    agent_indexes = {
        index.name: str(CreateIndex(index).compile(dialect=postgresql.dialect()))
        for index in agent_table.indexes
    }
    assert "ix_agent_tokens_created_by_user_id" in agent_indexes
    assert "CREATE INDEX" in agent_indexes["ix_agent_tokens_created_by_user_id"]


def test_family_invites_migration_compiles_postgres_offline_sql(monkeypatch):
    monkeypatch.setenv(
        "WT_DATABASE_URL", "postgresql+asyncpg://user:pass@localhost/wealthtracker"
    )
    config = _config()
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        command.upgrade(config, f"{PREVIOUS_HEAD}:{HEAD}", sql=True)
    sql = output.getvalue()
    assert "CREATE TABLE household_invites" in sql
    assert "CHECK" in sql
    assert "ck_household_invites_role" in sql
    assert "role IN ('owner', 'member')" in sql
    assert "FOREIGN KEY" in sql
    assert "CREATE INDEX ix_household_invites_household_id" in sql
    assert "CREATE UNIQUE INDEX ix_household_invites_token_hash" in sql
    assert "created_by_user_id" in sql
    assert "ix_agent_tokens_created_by_user_id" in sql
    assert "UPDATE agent_tokens" in sql
    downgrade_output = io.StringIO()
    with contextlib.redirect_stdout(downgrade_output):
        command.downgrade(config, f"{HEAD}:{PREVIOUS_HEAD}", sql=True)
    downgrade_sql = downgrade_output.getvalue()
    assert "DROP TABLE household_invites" in downgrade_sql
    assert "created_by_user_id" in downgrade_sql


def test_accept_invite_token_lock_compiles_for_postgres():
    from sqlalchemy import select
    from sqlalchemy.dialects import postgresql

    from wealthtracker.models import HouseholdInvite

    statement = (
        select(HouseholdInvite)
        .where(HouseholdInvite.token_hash == "hash")
        .with_for_update()
    )
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "FROM household_invites" in sql
    assert "FOR UPDATE" in sql
