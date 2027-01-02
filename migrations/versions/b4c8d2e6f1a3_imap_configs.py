"""imap_configs table

Revision ID: b4c8d2e6f1a3
Revises: a3b7c9d1e5f2
Create Date: 2027-01-02 16:10:00.000000
"""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "b4c8d2e6f1a3"
down_revision = "a3b7c9d1e5f2"
branch_labels = None
depends_on: dict[str, Any] | None = None


def upgrade() -> None:
    op.create_table(
        "imap_configs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("household_id", sa.Integer(), nullable=False),
        sa.Column(
            "enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("host", sa.String(length=255), nullable=False),
        sa.Column(
            "port",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("993"),
        ),
        sa.Column("username", sa.String(length=255), nullable=False),
        sa.Column("password_enc", sa.Text(), nullable=True),
        sa.Column(
            "folder",
            sa.String(length=120),
            nullable=False,
            server_default=sa.text("'INBOX'"),
        ),
        sa.Column(
            "poll_interval_minutes",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("15"),
        ),
        sa.Column(
            "lookback_days",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("7"),
        ),
        sa.Column("sender_allowlist", sa.String(length=1000), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.CheckConstraint("port >= 1 AND port <= 65535", name="ck_imap_configs_port"),
        sa.CheckConstraint(
            "poll_interval_minutes >= 5 AND poll_interval_minutes <= 1440",
            name="ck_imap_configs_poll_interval",
        ),
        sa.CheckConstraint(
            "lookback_days >= 1 AND lookback_days <= 30",
            name="ck_imap_configs_lookback_days",
        ),
        sa.ForeignKeyConstraint(
            ["household_id"],
            ["households.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("household_id"),
    )
    op.create_index(
        op.f("ix_imap_configs_household_id"),
        "imap_configs",
        ["household_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_imap_configs_household_id"), table_name="imap_configs")
    op.drop_table("imap_configs")
