"""cash_transactions table for bank/cash account ledger tracking

Revision ID: c3e6a1d4f9b2
Revises: b2d5f9c3e8a1
Create Date: 2026-12-28 11:10:00.000000
"""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "c3e6a1d4f9b2"
down_revision = "b2d5f9c3e8a1"
branch_labels = None
depends_on: dict[str, Any] | None = None


def upgrade() -> None:
    op.create_table(
        "cash_transactions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("asset_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("on", sa.Date(), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("counterparty", sa.String(length=120), nullable=True),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["asset_id"], ["assets.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_cash_transactions_asset_id"),
        "cash_transactions",
        ["asset_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_cash_transactions_asset_id"), table_name="cash_transactions")
    op.drop_table("cash_transactions")
