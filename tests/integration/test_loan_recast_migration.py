"""Alembic migration checks for loan recast snapshots/base terms."""

from __future__ import annotations

import sqlite3

from alembic import command
from alembic.config import Config

from wealthtracker.resources import resolve_migrations_dir

PREVIOUS_HEAD = "9f4c2a7b1e5d"
HEAD = "b3f8a1c2d4e5"


def _config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(resolve_migrations_dir()))
    return config


def _columns(connection: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}


def test_loan_recast_migration_fresh_upgrade_downgrade_and_reupgrade(tmp_path, monkeypatch):
    db_path = tmp_path / "fresh.db"
    monkeypatch.setenv("WT_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    config = _config()
    command.upgrade(config, "head")

    with sqlite3.connect(db_path) as connection:
        revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        loan_columns = _columns(connection, "loans")
        payment_columns = _columns(connection, "loan_payments")
    assert revision == (HEAD,)
    assert {"base_tenure_months", "base_emi_paise"} <= loan_columns
    assert {"recast_snapshot", "split_explicit"} <= payment_columns

    command.downgrade(config, PREVIOUS_HEAD)
    with sqlite3.connect(db_path) as connection:
        downgraded_revision = connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchone()
        loan_columns = _columns(connection, "loans")
        payment_columns = _columns(connection, "loan_payments")
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = ?", ("table",)
            )
        }
    assert downgraded_revision == (PREVIOUS_HEAD,)
    assert "base_tenure_months" not in loan_columns
    assert "base_emi_paise" not in loan_columns
    assert "recast_snapshot" not in payment_columns
    assert "split_explicit" not in payment_columns
    assert {"households", "loans", "loan_payments", "loan_schedule_items"} <= tables

    command.upgrade(config, "head")
    with sqlite3.connect(db_path) as connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == (
            HEAD,
        )


def test_loan_recast_migration_preserves_existing_loan_and_payment_data(
    tmp_path, monkeypatch
):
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
            "INSERT INTO loans "
            "(id, household_id, type, name, lender, owner, principal_paise, "
            "annual_rate_pct, tenure_months, emi_paise, first_due_on, start_on, "
            "maturity_on, opening_paid_instalments, outstanding_principal_paise, "
            "remaining_total_paise, status, closed_on, closure_type, collateral, created_at) "
            "VALUES (1, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "personal",
                "Existing loan",
                None,
                None,
                1_200_000,
                "12.0000",
                10,
                100_000,
                "2026-01-05",
                None,
                None,
                2,
                900_000,
                800_000,
                "active",
                None,
                None,
                "{}",
                "2026-01-01 00:00:00",
            ),
        )
        connection.execute(
            "INSERT INTO loan_payments "
            "(id, loan_id, \"on\", amount_paise, principal_paise, interest_paise, "
            "fees_paise, mode, note, is_prepayment) "
            "VALUES (1, 1, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "2026-01-10",
                200_000,
                200_000,
                0,
                0,
                "reduce_tenure",
                "existing prepayment",
                1,
            ),
        )
        connection.commit()

    command.upgrade(config, "head")
    with sqlite3.connect(db_path) as connection:
        loan = connection.execute(
            "SELECT name, principal_paise, tenure_months, emi_paise, "
            "base_tenure_months, base_emi_paise FROM loans WHERE id = 1"
        ).fetchone()
        payment = connection.execute(
            "SELECT loan_id, \"on\", amount_paise, principal_paise, interest_paise, "
            "is_prepayment, recast_snapshot, split_explicit FROM loan_payments WHERE id = 1"
        ).fetchone()
        household = connection.execute(
            "SELECT name FROM households WHERE id = 1"
        ).fetchone()
    assert loan == ("Existing loan", 1_200_000, 10, 100_000, 10, 100_000)
    assert payment == (1, "2026-01-10", 200_000, 200_000, 0, 1, None, 0)
    assert household == ("Existing household",)

    # Downgrade keeps the loans/payments rows intact.
    command.downgrade(config, PREVIOUS_HEAD)
    with sqlite3.connect(db_path) as connection:
        loan = connection.execute(
            "SELECT name, principal_paise, tenure_months, emi_paise "
            "FROM loans WHERE id = 1"
        ).fetchone()
        payment = connection.execute(
            "SELECT amount_paise, is_prepayment FROM loan_payments WHERE id = 1"
        ).fetchone()
    assert loan == ("Existing loan", 1_200_000, 10, 100_000)
    assert payment == (200_000, 1)

    # Re-upgrading backfills base terms again without losing data.
    command.upgrade(config, "head")
    with sqlite3.connect(db_path) as connection:
        loan = connection.execute(
            "SELECT base_tenure_months, base_emi_paise FROM loans WHERE id = 1"
        ).fetchone()
    assert loan == (10, 100_000)


def test_loan_recast_schema_compiles_for_postgres_and_sqlite():
    from sqlalchemy.dialects import postgresql, sqlite
    from sqlalchemy.schema import CreateTable

    from wealthtracker import models  # noqa: F401
    from wealthtracker.db import Base

    loans = Base.metadata.tables["loans"]
    payments = Base.metadata.tables["loan_payments"]
    postgres_loans = str(CreateTable(loans).compile(dialect=postgresql.dialect()))
    sqlite_loans = str(CreateTable(loans).compile(dialect=sqlite.dialect()))
    postgres_payments = str(CreateTable(payments).compile(dialect=postgresql.dialect()))
    sqlite_payments = str(CreateTable(payments).compile(dialect=sqlite.dialect()))
    for ddl in (postgres_loans, sqlite_loans):
        assert "base_tenure_months" in ddl
        assert "base_emi_paise" in ddl
        assert "opening_paid_instalments" in ddl
    for ddl in (postgres_payments, sqlite_payments):
        assert "recast_snapshot" in ddl
        assert "split_explicit" in ddl
        assert "is_prepayment" in ddl
    assert "JSON" in postgres_payments
    assert "JSON" in sqlite_payments
    # Model types align with the migration: integer base tenure and bigint base EMI.
    assert loans.c.base_tenure_months.type.python_type is int
    assert loans.c.base_emi_paise.type.python_type is int
    assert payments.c.recast_snapshot.nullable is True
    assert payments.c.split_explicit.nullable is False
    assert payments.c.split_explicit.server_default is not None
    assert loans.c.base_tenure_months.nullable is False
    assert loans.c.base_emi_paise.nullable is False
    assert loans.c.base_tenure_months.server_default is not None
    assert loans.c.base_emi_paise.server_default is not None


async def _replay_after_split_backfill(db_path):
    from wealthtracker.db import get_engine, init_db, session_factory
    from wealthtracker.models import Loan, LoanPayment
    from wealthtracker.services import loans as loans_service

    init_db(f"sqlite+aiosqlite:///{db_path}")
    try:
        async with session_factory()() as session:
            # Remove the later auto payment: replay must keep the historical custom split.
            await loans_service.remove_loan_payment(session, 1, 2, 1)
            payment = await session.get(LoanPayment, 1)
            loan = await session.get(Loan, 1)
            assert payment is not None and loan is not None
            return (
                int(payment.principal_paise),
                int(payment.interest_paise),
                bool(payment.split_explicit),
                int(loan.outstanding_principal_paise),
                int(loan.remaining_total_paise),
            )
    finally:
        await get_engine().dispose()


def test_loan_recast_migration_backfills_historical_explicit_splits_for_replay(
    tmp_path, monkeypatch
):
    import asyncio

    db_path = tmp_path / "legacy-splits.db"
    monkeypatch.setenv("WT_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    config = _config()
    command.upgrade(config, PREVIOUS_HEAD)
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            "INSERT INTO households "
            "(id, name, timezone, financial_year_start_month, created_at) "
            "VALUES (1, ?, ?, 4, ?)",
            ("Legacy household", "Asia/Kolkata", "2026-01-01 00:00:00"),
        )
        # Scheduled 0% loan with one historical custom split and one auto split.
        connection.execute(
            "INSERT INTO loans "
            "(id, household_id, type, name, lender, owner, principal_paise, "
            "annual_rate_pct, tenure_months, emi_paise, first_due_on, start_on, "
            "maturity_on, opening_paid_instalments, outstanding_principal_paise, "
            "remaining_total_paise, status, closed_on, closure_type, collateral, created_at) "
            "VALUES (1, 1, ?, ?, NULL, NULL, ?, ?, ?, ?, ?, NULL, NULL, ?, ?, ?, ?, NULL, NULL, ?, ?)",
            (
                "personal",
                "Legacy split loan",
                1_200_000,
                "0.0000",
                12,
                100_000,
                "2026-01-05",
                0,
                1_020_000,
                1_000_000,
                "active",
                "{}",
                "2026-01-01 00:00:00",
            ),
        )
        for number in range(1, 13):
            connection.execute(
                "INSERT INTO loan_schedule_items "
                "(loan_id, number, due_on, emi_paise, principal_paise, interest_paise, balance_paise) "
                "VALUES (1, ?, ?, 100000, 100000, 0, ?)",
                (number, f"2026-{number:02d}-05", 1_200_000 - number * 100_000),
            )
        connection.execute(
            'INSERT INTO loan_payments '
            '(id, loan_id, "on", amount_paise, principal_paise, interest_paise, fees_paise, mode, note, is_prepayment) '
            "VALUES (1, 1, ?, 100000, 80000, 20000, 0, NULL, NULL, 0)",
            ("2026-01-05",),
        )
        connection.execute(
            'INSERT INTO loan_payments '
            '(id, loan_id, "on", amount_paise, principal_paise, interest_paise, fees_paise, mode, note, is_prepayment) '
            "VALUES (2, 1, ?, 100000, 100000, 0, 0, NULL, NULL, 0)",
            ("2026-02-05",),
        )
        # Gold loan: split marker is ignored (remains false even when stored splits differ).
        connection.execute(
            "INSERT INTO loans "
            "(id, household_id, type, name, lender, owner, principal_paise, "
            "annual_rate_pct, tenure_months, emi_paise, first_due_on, start_on, "
            "maturity_on, opening_paid_instalments, outstanding_principal_paise, "
            "remaining_total_paise, status, closed_on, closure_type, collateral, created_at) "
            "VALUES (2, 1, ?, ?, NULL, NULL, ?, ?, 0, 0, NULL, ?, NULL, 0, ?, ?, ?, NULL, NULL, ?, ?)",
            (
                "gold",
                "Gold loan",
                500_000,
                "11.0000",
                "2026-01-01",
                400_000,
                400_000,
                "active",
                "{}",
                "2026-01-01 00:00:00",
            ),
        )
        connection.execute(
            'INSERT INTO loan_payments '
            '(id, loan_id, "on", amount_paise, principal_paise, interest_paise, fees_paise, mode, note, is_prepayment) '
            "VALUES (3, 2, ?, 100000, 60000, 40000, 0, NULL, NULL, 0)",
            ("2026-03-01",),
        )
        # Bullet loan without schedule: auto split is principal-only, custom differs.
        connection.execute(
            "INSERT INTO loans "
            "(id, household_id, type, name, lender, owner, principal_paise, "
            "annual_rate_pct, tenure_months, emi_paise, first_due_on, start_on, "
            "maturity_on, opening_paid_instalments, outstanding_principal_paise, "
            "remaining_total_paise, status, closed_on, closure_type, collateral, created_at) "
            "VALUES (3, 1, ?, ?, NULL, NULL, ?, ?, 0, 0, NULL, NULL, NULL, 0, ?, ?, ?, NULL, NULL, ?, ?)",
            (
                "personal",
                "Bullet loan",
                250_000,
                "0.0000",
                150_000,
                150_000,
                "active",
                "{}",
                "2026-01-01 00:00:00",
            ),
        )
        connection.execute(
            'INSERT INTO loan_payments '
            '(id, loan_id, "on", amount_paise, principal_paise, interest_paise, fees_paise, mode, note, is_prepayment) '
            "VALUES (4, 3, ?, 100000, 60000, 40000, 0, NULL, NULL, 0)",
            ("2026-03-02",),
        )
        # Loan with a prepayment is skipped by the backfill (legacy guard protects it).
        connection.execute(
            "INSERT INTO loans "
            "(id, household_id, type, name, lender, owner, principal_paise, "
            "annual_rate_pct, tenure_months, emi_paise, first_due_on, start_on, "
            "maturity_on, opening_paid_instalments, outstanding_principal_paise, "
            "remaining_total_paise, status, closed_on, closure_type, collateral, created_at) "
            "VALUES (4, 1, ?, ?, NULL, NULL, ?, ?, 12, ?, ?, NULL, NULL, 0, ?, ?, ?, NULL, NULL, ?, ?)",
            (
                "personal",
                "Prepaid legacy loan",
                1_200_000,
                "0.0000",
                100_000,
                "2026-01-05",
                1_000_000,
                1_000_000,
                "active",
                "{}",
                "2026-01-01 00:00:00",
            ),
        )
        connection.execute(
            'INSERT INTO loan_payments '
            '(id, loan_id, "on", amount_paise, principal_paise, interest_paise, fees_paise, mode, note, is_prepayment) '
            "VALUES (5, 4, ?, 100000, 80000, 20000, 0, NULL, NULL, 0)",
            ("2026-01-05",),
        )
        connection.execute(
            'INSERT INTO loan_payments '
            '(id, loan_id, "on", amount_paise, principal_paise, interest_paise, fees_paise, mode, note, is_prepayment) '
            "VALUES (6, 4, ?, 100000, 100000, 0, 0, ?, NULL, 1)",
            ("2026-01-10", "reduce_tenure"),
        )
        connection.commit()

    command.upgrade(config, "head")
    with sqlite3.connect(db_path) as connection:
        flags = dict(
            connection.execute("SELECT id, split_explicit FROM loan_payments ORDER BY id").fetchall()
        )
    assert flags == {1: 1, 2: 0, 3: 0, 4: 1, 5: 0, 6: 0}

    # A real replay after migration preserves the historical custom split/principal.
    assert asyncio.run(_replay_after_split_backfill(db_path)) == (
        80_000,
        20_000,
        True,
        1_120_000,
        1_100_000,
    )

    # Downgrade/upgrade remains lossless for the stored splits.
    command.downgrade(config, PREVIOUS_HEAD)
    command.upgrade(config, "head")
    with sqlite3.connect(db_path) as connection:
        flags_after = dict(
            connection.execute("SELECT id, split_explicit FROM loan_payments ORDER BY id").fetchall()
        )
    assert flags_after == {1: 1, 3: 0, 4: 1, 5: 0, 6: 0}
