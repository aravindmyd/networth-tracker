"""pending_transactions table

Revision ID: a3b7c9d1e5f2
Revises: f9a4b6c8d2e1
Create Date: 2027-01-02 15:55:00.000000
"""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "a3b7c9d1e5f2"
down_revision = "f9a4b6c8d2e1"
branch_labels = None
depends_on: dict[str, Any] | None = None


def upgrade() -> None:
    op.create_table(
        "pending_transactions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("household_id", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("bank", sa.String(length=40), nullable=True),
        sa.Column("sender", sa.String(length=160), nullable=True),
        sa.Column("subject", sa.String(length=240), nullable=True),
        sa.Column("occurred_on", sa.Date(), nullable=False),
        sa.Column("direction", sa.String(length=10), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("merchant", sa.String(length=200), nullable=False),
        sa.Column("account_hint", sa.String(length=32), nullable=True),
        sa.Column(
            "payment_method",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'upi'"),
        ),
        sa.Column("suggested_category_id", sa.Integer(), nullable=True),
        sa.Column(
            "confidence",
            sa.String(length=12),
            nullable=False,
            server_default=sa.text("'medium'"),
        ),
        sa.Column(
            "status",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'pending'"),
        ),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("raw_snippet", sa.String(length=300), nullable=True),
        sa.Column("linked_expense_id", sa.Integer(), nullable=True),
        sa.Column("linked_income_entry_id", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "amount_paise > 0",
            name="ck_pending_transactions_amount_positive",
        ),
        sa.CheckConstraint(
            "source IN ('email', 'sms')",
            name="ck_pending_transactions_source",
        ),
        sa.CheckConstraint(
            "direction IN ('debit', 'credit')",
            name="ck_pending_transactions_direction",
        ),
        sa.CheckConstraint(
            "confidence IN ('high', 'medium', 'low')",
            name="ck_pending_transactions_confidence",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'confirmed', 'ignored')",
            name="ck_pending_transactions_status",
        ),
        sa.ForeignKeyConstraint(["household_id"], ["households.id"]),
        sa.ForeignKeyConstraint(
            ["suggested_category_id"],
            ["expense_categories.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["linked_expense_id"],
            ["expenses.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["linked_income_entry_id"],
            ["income_entries.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "household_id",
            "fingerprint",
            name="uq_pending_transactions_household_fingerprint",
        ),
    )
    op.create_index(
        op.f("ix_pending_transactions_household_id"),
        "pending_transactions",
        ["household_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_pending_transactions_occurred_on"),
        "pending_transactions",
        ["occurred_on"],
        unique=False,
    )
    op.create_index(
        op.f("ix_pending_transactions_status"),
        "pending_transactions",
        ["status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_pending_transactions_fingerprint"),
        "pending_transactions",
        ["fingerprint"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_pending_transactions_fingerprint"),
        table_name="pending_transactions",
    )
    op.drop_index(
        op.f("ix_pending_transactions_status"),
        table_name="pending_transactions",
    )
    op.drop_index(
        op.f("ix_pending_transactions_occurred_on"),
        table_name="pending_transactions",
    )
    op.drop_index(
        op.f("ix_pending_transactions_household_id"),
        table_name="pending_transactions",
    )
    op.drop_table("pending_transactions")
