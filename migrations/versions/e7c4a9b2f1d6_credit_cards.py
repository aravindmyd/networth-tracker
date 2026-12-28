"""credit_cards, credit_card_bills, and credit_card_bill_splits tables

Revision ID: e7c4a9b2f1d6
Revises: d4f7b2e5a8c1
Create Date: 2026-12-28 13:05:00.000000
"""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "e7c4a9b2f1d6"
down_revision = "d4f7b2e5a8c1"
branch_labels = None
depends_on: dict[str, Any] | None = None


def upgrade() -> None:
    op.create_table(
        "credit_cards",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("household_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("issuer", sa.String(length=80), nullable=True),
        sa.Column("last4", sa.String(length=4), nullable=True),
        sa.Column("owner", sa.String(length=80), nullable=True),
        sa.Column("credit_limit_paise", sa.BigInteger(), nullable=True),
        sa.Column("statement_day", sa.Integer(), nullable=True),
        sa.Column("due_day", sa.Integer(), nullable=False),
        sa.Column("annual_fee_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("fee_waiver_spend_paise", sa.BigInteger(), nullable=True),
        sa.Column("fee_renewal_month", sa.Integer(), nullable=True),
        sa.Column("statement_password_enc", sa.Text(), nullable=True),
        sa.Column("notes", sa.String(length=500), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="active"),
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
        op.f("ix_credit_cards_household_id"), "credit_cards", ["household_id"], unique=False
    )

    op.create_table(
        "credit_card_bills",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("household_id", sa.Integer(), nullable=False),
        sa.Column("credit_card_id", sa.Integer(), nullable=False),
        sa.Column("billing_month", sa.String(length=7), nullable=False),
        sa.Column("statement_date", sa.Date(), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("statement_amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("paid_amount_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("paid_on", sa.Date(), nullable=True),
        sa.Column("paid_via_app", sa.String(length=80), nullable=True),
        sa.Column("paid_from_asset_id", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="unpaid"),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["credit_card_id"], ["credit_cards.id"]),
        sa.ForeignKeyConstraint(["household_id"], ["households.id"]),
        sa.ForeignKeyConstraint(["paid_from_asset_id"], ["assets.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "credit_card_id", "billing_month", name="uq_credit_card_bills_card_month"
        ),
    )
    op.create_index(
        op.f("ix_credit_card_bills_household_id"),
        "credit_card_bills",
        ["household_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_credit_card_bills_credit_card_id"),
        "credit_card_bills",
        ["credit_card_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_credit_card_bills_due_date"),
        "credit_card_bills",
        ["due_date"],
        unique=False,
    )

    op.create_table(
        "credit_card_bill_splits",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("bill_id", sa.Integer(), nullable=False),
        sa.Column("member_label", sa.String(length=80), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("reimbursed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("note", sa.String(length=200), nullable=True),
        sa.ForeignKeyConstraint(["bill_id"], ["credit_card_bills.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_credit_card_bill_splits_bill_id"),
        "credit_card_bill_splits",
        ["bill_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_credit_card_bill_splits_bill_id"), table_name="credit_card_bill_splits"
    )
    op.drop_table("credit_card_bill_splits")

    op.drop_index(op.f("ix_credit_card_bills_due_date"), table_name="credit_card_bills")
    op.drop_index(op.f("ix_credit_card_bills_credit_card_id"), table_name="credit_card_bills")
    op.drop_index(op.f("ix_credit_card_bills_household_id"), table_name="credit_card_bills")
    op.drop_table("credit_card_bills")

    op.drop_index(op.f("ix_credit_cards_household_id"), table_name="credit_cards")
    op.drop_table("credit_cards")
