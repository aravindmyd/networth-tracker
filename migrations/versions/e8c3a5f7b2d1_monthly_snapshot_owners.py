"""monthly_snapshot_owners table

Revision ID: e8c3a5f7b2d1
Revises: d4e8f1a2b9c3
Create Date: 2027-01-01 20:15:00.000000
"""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "e8c3a5f7b2d1"
down_revision = "d4e8f1a2b9c3"
branch_labels = None
depends_on: dict[str, Any] | None = None


def upgrade() -> None:
    op.create_table(
        "monthly_snapshot_owners",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("snapshot_id", sa.Integer(), nullable=False),
        sa.Column("household_id", sa.Integer(), nullable=False),
        sa.Column("month", sa.String(length=7), nullable=False),
        sa.Column("owner", sa.String(length=80), nullable=False),
        sa.Column("assets_paise", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "liabilities_paise", sa.BigInteger(), nullable=False, server_default=sa.text("0")
        ),
        sa.Column("net_worth_paise", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("invested_paise", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.ForeignKeyConstraint(["household_id"], ["households.id"]),
        sa.ForeignKeyConstraint(["snapshot_id"], ["monthly_snapshots.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "snapshot_id", "owner", name="uq_monthly_snapshot_owners_snapshot_owner"
        ),
    )
    op.create_index(
        op.f("ix_monthly_snapshot_owners_snapshot_id"),
        "monthly_snapshot_owners",
        ["snapshot_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_monthly_snapshot_owners_household_id"),
        "monthly_snapshot_owners",
        ["household_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_monthly_snapshot_owners_month"),
        "monthly_snapshot_owners",
        ["month"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_monthly_snapshot_owners_month"), table_name="monthly_snapshot_owners")
    op.drop_index(
        op.f("ix_monthly_snapshot_owners_household_id"), table_name="monthly_snapshot_owners"
    )
    op.drop_index(
        op.f("ix_monthly_snapshot_owners_snapshot_id"), table_name="monthly_snapshot_owners"
    )
    op.drop_table("monthly_snapshot_owners")
