"""Alembic migration checks for the platinum rate column and asset_images metadata table."""

from __future__ import annotations

import sqlite3

from alembic import command
from alembic.config import Config
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.schema import CreateIndex, CreateTable

from wealthtracker.resources import resolve_migrations_dir

PREVIOUS_HEAD = "b6d1f4a9c8e2"
CURRENT_HEAD = "f9a4b6c8d2e1"


def _config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(resolve_migrations_dir()))
    return config


def test_jewellery_migration_upgrade_downgrade_and_reupgrade(tmp_path, monkeypatch):
    db_path = tmp_path / "jewellery.db"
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
            "INSERT INTO metal_rates "
            "(id, fetched_at, gold24k_per_gram, gold22k_per_gram, gold18k_per_gram, "
            "silver999_per_gram, source, override) "
            "VALUES (1, ?, 10000, 9160, 7500, 999, 'goodreturns.in Chennai', 0)",
            ("2026-01-01 10:00:00",),
        )
        connection.commit()

    command.upgrade(config, "head")
    with sqlite3.connect(db_path) as connection:
        revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        rate_columns = {
            row[1]: row for row in connection.execute("PRAGMA table_info(metal_rates)")
        }
        image_columns = {
            row[1]: row for row in connection.execute("PRAGMA table_info(asset_images)")
        }
        image_indexes = {
            row[1] for row in connection.execute("PRAGMA index_list(asset_images)")
        }
        image_fks = {
            row[2] for row in connection.execute("PRAGMA foreign_key_list(asset_images)")
        }
        existing_rate = connection.execute(
            "SELECT gold24k_per_gram, platinum999_per_gram FROM metal_rates WHERE id = 1"
        ).fetchone()
        household = connection.execute("SELECT name FROM households WHERE id = 1").fetchone()
    assert revision == (CURRENT_HEAD,)
    assert "platinum999_per_gram" in rate_columns
    assert rate_columns["platinum999_per_gram"][3] == 0  # nullable
    assert existing_rate == (10000, None)
    assert household == ("Existing household",)
    assert set(image_columns) == {
        "id",
        "asset_id",
        "household_id",
        "filename",
        "original_name",
        "content_type",
        "size_bytes",
        "sort_order",
        "created_at",
    }
    assert image_columns["asset_id"][3] == 1
    assert image_columns["household_id"][3] == 1
    assert "filename" in image_columns
    assert image_fks == {"assets", "households"}
    assert "ix_asset_images_asset_id" in image_indexes
    assert "ix_asset_images_household_id" in image_indexes

    # Insert metadata + verify downgrade/upgrade preserve remnants safely.
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            "INSERT INTO assets "
            "(id, household_id, category, name, owner_allocations, invested_paise, "
            "current_value_paise, monthly_investment_paise, status, details, created_at) "
            "VALUES (1, 1, 'jewellery', 'Ring', '{}', 100, 0, 0, 'active', '{}', "
            "'2026-01-01 00:00:00')"
        )
        connection.execute(
            "INSERT INTO asset_images "
            "(id, asset_id, household_id, filename, original_name, content_type, "
            "size_bytes, sort_order, created_at) "
            "VALUES (1, 1, 1, ?, 'ring.png', 'image/png', 10, 1, '2026-01-01 00:00:00')",
            ("a" * 32 + ".png",),
        )
        connection.commit()

    command.downgrade(config, PREVIOUS_HEAD)
    with sqlite3.connect(db_path) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = ?", ("table",)
            )
        }
        rate_columns_downgraded = {
            row[1] for row in connection.execute("PRAGMA table_info(metal_rates)")
        }
        asset_count = connection.execute("SELECT COUNT(*) FROM assets").fetchone()[0]
        rate_count = connection.execute("SELECT COUNT(*) FROM metal_rates").fetchone()[0]
        revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()
    assert "asset_images" not in tables
    assert "platinum999_per_gram" not in rate_columns_downgraded
    assert asset_count == 1
    assert rate_count == 1
    assert revision == (PREVIOUS_HEAD,)

    command.upgrade(config, "head")
    with sqlite3.connect(db_path) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = ?", ("table",)
            )
        }
        revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()
    assert "asset_images" in tables
    assert revision == (CURRENT_HEAD,)


def test_jewellery_models_compile_for_postgres_and_sqlite():
    from wealthtracker import models  # noqa: F401
    from wealthtracker.db import Base

    for dialect in (postgresql.dialect(), sqlite.dialect()):
        images_ddl = str(CreateTable(Base.metadata.tables["asset_images"]).compile(dialect=dialect))
        rates_ddl = str(CreateTable(Base.metadata.tables["metal_rates"]).compile(dialect=dialect))
        assert "CREATE TABLE asset_images" in images_ddl
        assert "FOREIGN KEY(asset_id)" in images_ddl or "FOREIGN KEY (asset_id)" in images_ddl
        assert "UNIQUE (filename)" in images_ddl or "UNIQUE(filename)" in images_ddl
        assert "platinum999_per_gram" in rates_ddl
        assert "NUMERIC(12, 2)" in rates_ddl

    images_table = Base.metadata.tables["asset_images"]
    index_ddl = {
        index.name: str(CreateIndex(index).compile(dialect=postgresql.dialect()))
        for index in images_table.indexes
    }
    assert "ix_asset_images_asset_id" in index_ddl
    assert "ix_asset_images_household_id" in index_ddl
