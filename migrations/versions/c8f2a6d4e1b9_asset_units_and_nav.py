"""asset units and NAV tracking for stocks and mutual funds

Revision ID: c8f2a6d4e1b9
Revises: e5b8c2a1f4d7
Create Date: 2026-12-27 06:00:00.000000
"""
from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "c8f2a6d4e1b9"
down_revision = "e5b8c2a1f4d7"
branch_labels = None
depends_on: dict[str, Any] | None = None


def upgrade() -> None:
    # Optional units + NAV tracking on stocks/mutual-fund assets, plus the per-value-update
    # snapshot on investment_transactions. Existing rows keep NULL (legacy rupee-only ledger)
    # and are not otherwise rewritten; no backfill is possible without a quantity/NAV basis.
    # SQLite has no exact fixed-point Decimal type, so store canonical decimal text there;
    # PostgreSQL uses NUMERIC(20,6)/(20,4). Positive checks cast to NUMERIC for TEXT columns.
    is_sqlite = op.get_bind().dialect.name == "sqlite"

    def units_type() -> sa.types.TypeEngine:
        return sa.String(40) if is_sqlite else sa.Numeric(20, 6)

    def nav_type() -> sa.types.TypeEngine:
        return sa.String(40) if is_sqlite else sa.Numeric(20, 4)

    with op.batch_alter_table("assets") as batch_op:
        batch_op.add_column(sa.Column("units", units_type(), nullable=True))
        batch_op.add_column(sa.Column("nav_paise", nav_type(), nullable=True))
        batch_op.create_check_constraint(
            "ck_assets_units_nav_pair",
            "(units IS NULL AND nav_paise IS NULL) OR "
            "(units IS NOT NULL AND nav_paise IS NOT NULL)",
        )
        batch_op.create_check_constraint(
            "ck_assets_units_positive",
            "units IS NULL OR CAST(units AS NUMERIC) > 0",
        )
        batch_op.create_check_constraint(
            "ck_assets_nav_paise_positive",
            "nav_paise IS NULL OR CAST(nav_paise AS NUMERIC) > 0",
        )
    with op.batch_alter_table("investment_transactions") as batch_op:
        batch_op.add_column(sa.Column("units", units_type(), nullable=True))
        batch_op.add_column(sa.Column("nav_paise", nav_type(), nullable=True))
        batch_op.create_check_constraint(
            "ck_investment_transactions_units_nav_pair",
            "(units IS NULL AND nav_paise IS NULL) OR "
            "(units IS NOT NULL AND nav_paise IS NOT NULL)",
        )
        batch_op.create_check_constraint(
            "ck_investment_transactions_units_positive",
            "units IS NULL OR CAST(units AS NUMERIC) > 0",
        )
        batch_op.create_check_constraint(
            "ck_investment_transactions_nav_paise_positive",
            "nav_paise IS NULL OR CAST(nav_paise AS NUMERIC) > 0",
        )


def downgrade() -> None:
    with op.batch_alter_table("investment_transactions") as batch_op:
        batch_op.drop_constraint(
            "ck_investment_transactions_nav_paise_positive", type_="check"
        )
        batch_op.drop_constraint(
            "ck_investment_transactions_units_positive", type_="check"
        )
        batch_op.drop_constraint(
            "ck_investment_transactions_units_nav_pair", type_="check"
        )
        batch_op.drop_column("nav_paise")
        batch_op.drop_column("units")
    with op.batch_alter_table("assets") as batch_op:
        batch_op.drop_constraint("ck_assets_nav_paise_positive", type_="check")
        batch_op.drop_constraint("ck_assets_units_positive", type_="check")
        batch_op.drop_constraint("ck_assets_units_nav_pair", type_="check")
        batch_op.drop_column("nav_paise")
        batch_op.drop_column("units")
