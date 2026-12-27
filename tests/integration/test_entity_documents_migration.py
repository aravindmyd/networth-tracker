"""Alembic migration checks for entity_documents (assets, loans, insurance)."""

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

PREVIOUS_HEAD = "c4a7e2f1d9b3"
HEAD = "f4b1c9d2e7a3"


def _config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(resolve_migrations_dir()))
    return config


def _tables(connection: sqlite3.Connection) -> set[str]:
    return {
        row[0]
        for row in connection.execute("SELECT name FROM sqlite_master WHERE type = ?", ("table",))
    }


def _seed_existing_ledger(connection: sqlite3.Connection) -> None:
    connection.execute(
        "INSERT INTO households "
        "(id, name, timezone, financial_year_start_month, created_at) "
        "VALUES (1, ?, ?, 4, ?)",
        ("Existing household", "Asia/Kolkata", "2026-01-01 00:00:00"),
    )
    connection.execute(
        "INSERT INTO assets "
        "(id, household_id, category, name, owner_allocations, invested_paise, "
        "current_value_paise, monthly_investment_paise, status, details, created_at) "
        "VALUES (1, 1, 'jewellery', 'Existing ring', '{}', 100, 200, 0, 'active', '{}', "
        "'2026-01-01 00:00:00')"
    )
    connection.execute(
        "INSERT INTO loans "
        "(id, household_id, type, name, principal_paise, annual_rate_pct, tenure_months, "
        "emi_paise, opening_paid_instalments, base_tenure_months, base_emi_paise, "
        "outstanding_principal_paise, remaining_total_paise, status, collateral, created_at) "
        "VALUES (1, 1, 'personal', 'Existing loan', 1200000, 12, 12, 100000, 0, 12, "
        "100000, 1200000, 1200000, 'active', '{}', '2026-01-01 00:00:00')"
    )
    connection.execute(
        "INSERT INTO insurance_policies "
        "(id, household_id, category, name, premium_paise, frequency, due_rule, status) "
        "VALUES (1, 1, 'life', 'Existing policy', 100000, 'annual', '{}', 'active')"
    )
    connection.commit()


def test_entity_documents_migration_fresh_upgrade_downgrade_and_reupgrade(tmp_path, monkeypatch):
    db_path = tmp_path / "fresh.db"
    monkeypatch.setenv("WT_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    config = _config()
    command.upgrade(config, "head")

    with sqlite3.connect(db_path) as connection:
        tables = _tables(connection)
        revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        columns = {
            row[1]: row for row in connection.execute("PRAGMA table_info(entity_documents)")
        }
        indexes = {
            row[1]: row[2] for row in connection.execute("PRAGMA index_list(entity_documents)")
        }
        fks = {
            row[2] for row in connection.execute("PRAGMA foreign_key_list(entity_documents)")
        }
        ddl = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'entity_documents'"
        ).fetchone()[0]
        _seed_existing_ledger(connection)
        connection.execute(
            "INSERT INTO entity_documents "
            "(id, household_id, asset_id, filename, original_name, content_type, "
            "size_bytes, uploaded_by, created_at) "
            "VALUES (1, 1, 1, ?, 'deed.pdf', 'application/pdf', 10, 'Asha', "
            "'2026-01-01 00:00:00')",
            ("a" * 32 + ".pdf",),
        )
        connection.commit()
        with pytest.raises(sqlite3.IntegrityError, match="ck_entity_documents_one_entity"):
            connection.execute(
                "INSERT INTO entity_documents "
                "(id, household_id, filename, original_name, content_type, size_bytes) "
                "VALUES (2, 1, ?, 'orphan.pdf', 'application/pdf', 1)",
                ("b" * 32 + ".pdf",),
            )
        with pytest.raises(sqlite3.IntegrityError, match="ck_entity_documents_one_entity"):
            connection.execute(
                "INSERT INTO entity_documents "
                "(id, household_id, asset_id, loan_id, filename, original_name, "
                "content_type, size_bytes) "
                "VALUES (3, 1, 1, 1, ?, 'two.pdf', 'application/pdf', 1)",
                ("c" * 32 + ".pdf",),
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO entity_documents "
                "(id, household_id, loan_id, filename, original_name, content_type, "
                "size_bytes) "
                "VALUES (4, 1, 1, ?, 'dup.pdf', 'application/pdf', 1)",
                ("a" * 32 + ".pdf",),
            )
        with pytest.raises(sqlite3.IntegrityError, match="ck_entity_documents_content_type"):
            connection.execute(
                "INSERT INTO entity_documents "
                "(id, household_id, asset_id, filename, original_name, content_type, "
                "size_bytes) "
                "VALUES (5, 1, 1, ?, 'bad.html', 'text/html', 1)",
                ("d" * 32 + ".pdf",),
            )
        with pytest.raises(sqlite3.IntegrityError, match="ck_entity_documents_size_positive"):
            connection.execute(
                "INSERT INTO entity_documents "
                "(id, household_id, asset_id, filename, original_name, content_type, "
                "size_bytes) "
                "VALUES (6, 1, 1, ?, 'zero.pdf', 'application/pdf', 0)",
                ("e" * 32 + ".pdf",),
            )
        with pytest.raises(sqlite3.IntegrityError, match="ck_entity_documents_size_positive"):
            connection.execute(
                "INSERT INTO entity_documents "
                "(id, household_id, asset_id, filename, original_name, content_type, "
                "size_bytes) "
                "VALUES (7, 1, 1, ?, 'negative.pdf', 'application/pdf', -1)",
                ("f" * 32 + ".pdf",),
            )
        connection.rollback()

    assert "entity_documents" in tables
    assert revision == (HEAD,)
    assert set(columns) == {
        "id",
        "household_id",
        "asset_id",
        "loan_id",
        "insurance_policy_id",
        "filename",
        "original_name",
        "content_type",
        "size_bytes",
        "uploaded_by",
        "created_at",
    }
    assert columns["household_id"][3] == 1
    assert columns["asset_id"][3] == 0
    assert columns["loan_id"][3] == 0
    assert columns["insurance_policy_id"][3] == 0
    assert columns["filename"][3] == 1
    assert columns["uploaded_by"][3] == 0
    assert columns["created_at"][3] == 1
    assert {
        "ix_entity_documents_household_id",
        "ix_entity_documents_asset_id",
        "ix_entity_documents_loan_id",
        "ix_entity_documents_insurance_policy_id",
    } <= set(indexes)
    assert fks == {"assets", "households", "insurance_policies", "loans"}
    assert "ck_entity_documents_one_entity" in ddl
    assert "ck_entity_documents_content_type" in ddl
    assert "ck_entity_documents_size_positive" in ddl
    assert "UNIQUE" in ddl

    command.downgrade(config, PREVIOUS_HEAD)
    with sqlite3.connect(db_path) as connection:
        downgraded_tables = _tables(connection)
        downgraded_revision = connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchone()
        preserved = {
            "households": connection.execute("SELECT name FROM households WHERE id = 1").fetchone(),
            "assets": connection.execute("SELECT name FROM assets WHERE id = 1").fetchone(),
            "loans": connection.execute("SELECT name FROM loans WHERE id = 1").fetchone(),
            "policies": connection.execute(
                "SELECT name FROM insurance_policies WHERE id = 1"
            ).fetchone(),
        }
    assert "entity_documents" not in downgraded_tables
    assert downgraded_revision == (PREVIOUS_HEAD,)
    assert preserved == {
        "households": ("Existing household",),
        "assets": ("Existing ring",),
        "loans": ("Existing loan",),
        "policies": ("Existing policy",),
    }

    command.upgrade(config, "head")
    with sqlite3.connect(db_path) as connection:
        assert "entity_documents" in _tables(connection)
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == (
            HEAD,
        )


def test_entity_documents_migration_upgrades_existing_data_without_loss(tmp_path, monkeypatch):
    db_path = tmp_path / "existing.db"
    monkeypatch.setenv("WT_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    config = _config()
    command.upgrade(config, PREVIOUS_HEAD)
    with sqlite3.connect(db_path) as connection:
        _seed_existing_ledger(connection)
        assert "entity_documents" not in _tables(connection)

    command.upgrade(config, "head")
    with sqlite3.connect(db_path) as connection:
        assert "entity_documents" in _tables(connection)
        rows = (
            connection.execute("SELECT name FROM households WHERE id = 1").fetchone(),
            connection.execute("SELECT name, current_value_paise FROM assets WHERE id = 1").fetchone(),
            connection.execute("SELECT name, principal_paise FROM loans WHERE id = 1").fetchone(),
            connection.execute("SELECT name, premium_paise FROM insurance_policies WHERE id = 1").fetchone(),
        )
    assert rows == (
        ("Existing household",),
        ("Existing ring", 200),
        ("Existing loan", 1200000),
        ("Existing policy", 100000),
    )

    command.downgrade(config, PREVIOUS_HEAD)
    command.upgrade(config, "head")
    with sqlite3.connect(db_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM assets").fetchone() == (1,)
        assert connection.execute("SELECT COUNT(*) FROM loans").fetchone() == (1,)
        assert connection.execute("SELECT COUNT(*) FROM insurance_policies").fetchone() == (1,)
        assert "entity_documents" in _tables(connection)


def test_entity_documents_models_compile_for_postgres_and_sqlite():
    from wealthtracker import models  # noqa: F401
    from wealthtracker.db import Base

    table = Base.metadata.tables["entity_documents"]
    for dialect in (postgresql.dialect(), sqlite.dialect()):
        table_ddl = str(CreateTable(table).compile(dialect=dialect))
        assert "CREATE TABLE entity_documents" in table_ddl
        assert "FOREIGN KEY" in table_ddl or "FOREIGN KEY(" in table_ddl
        assert "CHECK" in table_ddl
        assert "ck_entity_documents_one_entity" in table_ddl
        assert "ck_entity_documents_content_type" in table_ddl
        assert "ck_entity_documents_size_positive" in table_ddl
        assert "size_bytes > 0" in table_ddl
        assert "UNIQUE" in table_ddl
        assert "created_at" in table_ddl
    index_ddl = {
        index.name: str(CreateIndex(index).compile(dialect=postgresql.dialect()))
        for index in table.indexes
    }
    for name in (
        "ix_entity_documents_household_id",
        "ix_entity_documents_asset_id",
        "ix_entity_documents_loan_id",
        "ix_entity_documents_insurance_policy_id",
    ):
        assert name in index_ddl
        assert "CREATE INDEX" in index_ddl[name]


def test_entity_documents_migration_compiles_postgres_offline_sql(monkeypatch):
    monkeypatch.setenv("WT_DATABASE_URL", "postgresql+asyncpg://user:pass@localhost/wealthtracker")
    config = _config()
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        command.upgrade(config, f"{PREVIOUS_HEAD}:{HEAD}", sql=True)
    sql = output.getvalue()
    assert "CREATE TABLE entity_documents" in sql
    assert "CHECK" in sql
    assert "ck_entity_documents_one_entity" in sql
    assert "ck_entity_documents_content_type" in sql
    assert "ck_entity_documents_size_positive" in sql
    assert "FOREIGN KEY" in sql
    assert "CREATE INDEX ix_entity_documents_asset_id" in sql
    assert "CREATE INDEX ix_entity_documents_insurance_policy_id" in sql
    downgrade_output = io.StringIO()
    with contextlib.redirect_stdout(downgrade_output):
        command.downgrade(config, f"{HEAD}:{PREVIOUS_HEAD}", sql=True)
    downgrade_sql = downgrade_output.getvalue()
    assert "DROP TABLE entity_documents" in downgrade_sql
