"""income_entries table

Revision ID: d4e8f1a2b9c3
Revises: c7a2e9f4b1d8
Create Date: 2027-01-01 17:30:00.000000
"""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "d4e8f1a2b9c3"
down_revision = "c7a2e9f4b1d8"
branch_labels = None
depends_on: dict[str, Any] | None = None


def upgrade() -> None:
    op.create_table(
        "income_entries",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("household_id", sa.Integer(), nullable=False),
        sa.Column("month", sa.String(length=7), nullable=False),
        sa.Column("owner", sa.String(length=80), nullable=True),
        sa.Column("label", sa.String(length=120), nullable=False),
        sa.Column("category", sa.String(length=40), nullable=False, server_default=sa.text("'salary'")),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("received_on", sa.Date(), nullable=True),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint("amount_paise > 0", name="ck_income_entries_amount_positive"),
        sa.CheckConstraint(
            "category IN ('salary', 'freelance', 'bonus', 'rental', 'dividend', 'interest', 'gift', 'other')",
            name="ck_income_entries_category",
        ),
        sa.ForeignKeyConstraint(["household_id"], ["households.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_income_entries_household_id"),
        "income_entries",
        ["household_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_income_entries_month"),
        "income_entries",
        ["month"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_income_entries_month"), table_name="income_entries")
    op.drop_index(op.f("ix_income_entries_household_id"), table_name="income_entries")
    op.drop_table("income_entries")
