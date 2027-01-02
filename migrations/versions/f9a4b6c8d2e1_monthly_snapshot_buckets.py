"""monthly_snapshot_buckets table

Revision ID: f9a4b6c8d2e1
Revises: e8c3a5f7b2d1
Create Date: 2027-01-02 05:50:00.000000
"""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "f9a4b6c8d2e1"
down_revision = "e8c3a5f7b2d1"
branch_labels = None
depends_on: dict[str, Any] | None = None


def upgrade() -> None:
    op.create_table(
        "monthly_snapshot_buckets",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("snapshot_id", sa.Integer(), nullable=False),
        sa.Column("household_id", sa.Integer(), nullable=False),
        sa.Column("month", sa.String(length=7), nullable=False),
        sa.Column("owner", sa.String(length=80), nullable=True),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("bucket", sa.String(length=60), nullable=False),
        sa.Column("assets_paise", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("invested_paise", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "liabilities_paise", sa.BigInteger(), nullable=False, server_default=sa.text("0")
        ),
        sa.ForeignKeyConstraint(["household_id"], ["households.id"]),
        sa.ForeignKeyConstraint(["snapshot_id"], ["monthly_snapshots.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_monthly_snapshot_buckets_snapshot_id"),
        "monthly_snapshot_buckets",
        ["snapshot_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_monthly_snapshot_buckets_household_id"),
        "monthly_snapshot_buckets",
        ["household_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_monthly_snapshot_buckets_month"),
        "monthly_snapshot_buckets",
        ["month"],
        unique=False,
    )
    op.create_index(
        "ix_monthly_snapshot_buckets_lookup",
        "monthly_snapshot_buckets",
        ["household_id", "kind", "bucket", "month"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_monthly_snapshot_buckets_lookup", table_name="monthly_snapshot_buckets")
    op.drop_index(
        op.f("ix_monthly_snapshot_buckets_month"), table_name="monthly_snapshot_buckets"
    )
    op.drop_index(
        op.f("ix_monthly_snapshot_buckets_household_id"), table_name="monthly_snapshot_buckets"
    )
    op.drop_index(
        op.f("ix_monthly_snapshot_buckets_snapshot_id"), table_name="monthly_snapshot_buckets"
    )
    op.drop_table("monthly_snapshot_buckets")
