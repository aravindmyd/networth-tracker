"""expense_categories and expenses tables

Revision ID: a8d3e5f2c1b7
Revises: e7c4a9b2f1d6
Create Date: 2026-12-28 13:15:00.000000
"""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "a8d3e5f2c1b7"
down_revision = "e7c4a9b2f1d6"
branch_labels = None
depends_on: dict[str, Any] | None = None


def upgrade() -> None:
    op.create_table(
        "expense_categories",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("household_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("bucket", sa.String(length=20), nullable=False),
        sa.Column("color", sa.String(length=16), nullable=True),
        sa.Column("monthly_budget_paise", sa.BigInteger(), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["household_id"], ["households.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_expense_categories_household_id"),
        "expense_categories",
        ["household_id"],
        unique=False,
    )
    op.create_index(
        "uq_expense_categories_household_lower_name",
        "expense_categories",
        ["household_id", sa.text("lower(name)")],
        unique=True,
    )

    op.create_table(
        "expenses",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("household_id", sa.Integer(), nullable=False),
        sa.Column("on", sa.Date(), nullable=False),
        sa.Column("label", sa.String(length=200), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=True),
        sa.Column("owner", sa.String(length=80), nullable=True),
        sa.Column("payment_method", sa.String(length=20), nullable=False, server_default=sa.text("'upi'")),
        sa.Column("asset_id", sa.Integer(), nullable=True),
        sa.Column("credit_card_id", sa.Integer(), nullable=True),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("source", sa.String(length=20), nullable=False, server_default=sa.text("'web'")),
        sa.Column("external_ref", sa.String(length=120), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["asset_id"], ["assets.id"]),
        sa.ForeignKeyConstraint(["category_id"], ["expense_categories.id"]),
        sa.ForeignKeyConstraint(["credit_card_id"], ["credit_cards.id"]),
        sa.ForeignKeyConstraint(["household_id"], ["households.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_expenses_household_id"),
        "expenses",
        ["household_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_expenses_on"),
        "expenses",
        ["on"],
        unique=False,
    )
    op.create_index(
        op.f("ix_expenses_category_id"),
        "expenses",
        ["category_id"],
        unique=False,
    )
    op.create_index(
        "uq_expenses_household_source_external_ref",
        "expenses",
        ["household_id", "source", "external_ref"],
        unique=True,
        postgresql_where=sa.text("external_ref IS NOT NULL"),
        sqlite_where=sa.text("external_ref IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_expenses_household_source_external_ref", table_name="expenses")
    op.drop_index(op.f("ix_expenses_category_id"), table_name="expenses")
    op.drop_index(op.f("ix_expenses_on"), table_name="expenses")
    op.drop_index(op.f("ix_expenses_household_id"), table_name="expenses")
    op.drop_table("expenses")

    op.drop_index(
        "uq_expense_categories_household_lower_name", table_name="expense_categories"
    )
    op.drop_index(op.f("ix_expense_categories_household_id"), table_name="expense_categories")
    op.drop_table("expense_categories")
