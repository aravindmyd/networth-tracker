"""goals and goal_links tables

Revision ID: b7e1c4d9a2f6
Revises: a8d3e5f2c1b7
Create Date: 2026-12-28 16:00:00.000000
"""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "b7e1c4d9a2f6"
down_revision = "a8d3e5f2c1b7"
branch_labels = None
depends_on: dict[str, Any] | None = None


def upgrade() -> None:
    op.create_table(
        "goals",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("household_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("target_amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("target_date", sa.Date(), nullable=True),
        sa.Column("owner", sa.String(length=80), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default=sa.text("'active'")),
        sa.Column("notes", sa.String(length=500), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default=sa.text("0")),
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
        sa.CheckConstraint("target_amount_paise > 0", name="ck_goals_target_positive"),
        sa.CheckConstraint(
            "status IN ('active', 'achieved', 'paused', 'archived')",
            name="ck_goals_status",
        ),
        sa.ForeignKeyConstraint(["household_id"], ["households.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_goals_household_id"), "goals", ["household_id"], unique=False)

    op.create_table(
        "goal_links",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("household_id", sa.Integer(), nullable=False),
        sa.Column("goal_id", sa.Integer(), nullable=False),
        sa.Column("link_type", sa.String(length=16), nullable=False),
        sa.Column("asset_id", sa.Integer(), nullable=True),
        sa.Column("category", sa.String(length=40), nullable=True),
        sa.Column("allocation_pct", sa.Integer(), nullable=False, server_default=sa.text("100")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(link_type = 'asset' AND asset_id IS NOT NULL AND category IS NULL) OR "
            "(link_type = 'category' AND category IS NOT NULL AND asset_id IS NULL)",
            name="ck_goal_links_target",
        ),
        sa.CheckConstraint(
            "allocation_pct >= 1 AND allocation_pct <= 100",
            name="ck_goal_links_allocation_pct",
        ),
        sa.ForeignKeyConstraint(["household_id"], ["households.id"]),
        sa.ForeignKeyConstraint(["goal_id"], ["goals.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["asset_id"], ["assets.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_goal_links_household_id"), "goal_links", ["household_id"], unique=False
    )
    op.create_index(op.f("ix_goal_links_goal_id"), "goal_links", ["goal_id"], unique=False)
    op.create_index(op.f("ix_goal_links_asset_id"), "goal_links", ["asset_id"], unique=False)
    op.create_index(
        "uq_goal_links_goal_asset",
        "goal_links",
        ["goal_id", "asset_id"],
        unique=True,
        postgresql_where=sa.text("asset_id IS NOT NULL"),
        sqlite_where=sa.text("asset_id IS NOT NULL"),
    )
    op.create_index(
        "uq_goal_links_goal_category",
        "goal_links",
        ["goal_id", "category"],
        unique=True,
        postgresql_where=sa.text("category IS NOT NULL"),
        sqlite_where=sa.text("category IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_goal_links_goal_category", table_name="goal_links")
    op.drop_index("uq_goal_links_goal_asset", table_name="goal_links")
    op.drop_index(op.f("ix_goal_links_asset_id"), table_name="goal_links")
    op.drop_index(op.f("ix_goal_links_goal_id"), table_name="goal_links")
    op.drop_index(op.f("ix_goal_links_household_id"), table_name="goal_links")
    op.drop_table("goal_links")

    op.drop_index(op.f("ix_goals_household_id"), table_name="goals")
    op.drop_table("goals")
