"""recurring_expenses table

Revision ID: c7a2e9f4b1d8
Revises: b3f8a1c2d4e5
Create Date: 2026-12-30 15:00:00.000000
"""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "c7a2e9f4b1d8"
down_revision = "b3f8a1c2d4e5"
branch_labels = None
depends_on: dict[str, Any] | None = None


def upgrade() -> None:
    op.create_table(
        "recurring_expenses",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("household_id", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(length=200), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=True),
        sa.Column("owner", sa.String(length=80), nullable=True),
        sa.Column("payment_method", sa.String(length=20), nullable=False, server_default=sa.text("'upi'")),
        sa.Column("credit_card_id", sa.Integer(), nullable=True),
        sa.Column("cadence", sa.String(length=20), nullable=False, server_default=sa.text("'monthly'")),
        sa.Column("day_of_month", sa.Integer(), nullable=False),
        sa.Column("next_due_date", sa.Date(), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_logged_on", sa.Date(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint("amount_paise > 0", name="ck_recurring_expenses_amount_positive"),
        sa.CheckConstraint(
            "cadence IN ('monthly', 'quarterly', 'yearly')",
            name="ck_recurring_expenses_cadence",
        ),
        sa.CheckConstraint(
            "day_of_month >= 1 AND day_of_month <= 31",
            name="ck_recurring_expenses_day_of_month",
        ),
        sa.ForeignKeyConstraint(["household_id"], ["households.id"]),
        sa.ForeignKeyConstraint(["category_id"], ["expense_categories.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["credit_card_id"], ["credit_cards.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_recurring_expenses_household_id"),
        "recurring_expenses",
        ["household_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_recurring_expenses_category_id"),
        "recurring_expenses",
        ["category_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_recurring_expenses_credit_card_id"),
        "recurring_expenses",
        ["credit_card_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_recurring_expenses_next_due_date"),
        "recurring_expenses",
        ["next_due_date"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_recurring_expenses_next_due_date"), table_name="recurring_expenses")
    op.drop_index(op.f("ix_recurring_expenses_credit_card_id"), table_name="recurring_expenses")
    op.drop_index(op.f("ix_recurring_expenses_category_id"), table_name="recurring_expenses")
    op.drop_index(op.f("ix_recurring_expenses_household_id"), table_name="recurring_expenses")
    op.drop_table("recurring_expenses")
