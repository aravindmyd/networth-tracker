"""notification dismissals table for per-user bell dismissals

Revision ID: f9a3d1c2e7b4
Revises: c8f2a6d4e1b9
Create Date: 2026-12-28 05:30:00.000000
"""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "f9a3d1c2e7b4"
down_revision = "c8f2a6d4e1b9"
branch_labels = None
depends_on: dict[str, Any] | None = None


def upgrade() -> None:
    op.create_table(
        "notification_dismissals",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("item_key", sa.String(length=200), nullable=False),
        sa.Column(
            "dismissed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id",
            "item_key",
            name="uq_notification_dismissals_user_item_key",
        ),
    )
    op.create_index(
        op.f("ix_notification_dismissals_item_key"),
        "notification_dismissals",
        ["item_key"],
        unique=False,
    )
    op.create_index(
        op.f("ix_notification_dismissals_user_id"),
        "notification_dismissals",
        ["user_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_notification_dismissals_user_id"),
        table_name="notification_dismissals",
    )
    op.drop_index(
        op.f("ix_notification_dismissals_item_key"),
        table_name="notification_dismissals",
    )
    op.drop_table("notification_dismissals")
