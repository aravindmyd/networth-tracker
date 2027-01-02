"""backup_configs table

Revision ID: d6e1f2a3b4c5
Revises: c5d9e3f7a2b4
Create Date: 2027-01-02 17:30:00.000000
"""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "d6e1f2a3b4c5"
down_revision = "c5d9e3f7a2b4"
branch_labels = None
depends_on: dict[str, Any] | None = None


def upgrade() -> None:
    op.create_table(
        "backup_configs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("household_id", sa.Integer(), nullable=False),
        sa.Column(
            "enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("endpoint_url", sa.String(length=500), nullable=False),
        sa.Column(
            "region",
            sa.String(length=64),
            nullable=False,
            server_default=sa.text("'us-east-1'"),
        ),
        sa.Column("bucket", sa.String(length=255), nullable=False),
        sa.Column(
            "prefix",
            sa.String(length=255),
            nullable=False,
            server_default=sa.text("'wealth-tracker/backups'"),
        ),
        sa.Column("access_key_id", sa.String(length=255), nullable=False),
        sa.Column("secret_access_key_enc", sa.Text(), nullable=True),
        sa.Column(
            "schedule_time_ist",
            sa.String(length=5),
            nullable=False,
            server_default=sa.text("'02:00'"),
        ),
        sa.Column(
            "retention_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("14"),
        ),
        sa.Column(
            "include_media",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.CheckConstraint(
            "retention_count >= 1 AND retention_count <= 365",
            name="ck_backup_configs_retention_count",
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
        op.f("ix_backup_configs_household_id"),
        "backup_configs",
        ["household_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_backup_configs_household_id"), table_name="backup_configs")
    op.drop_table("backup_configs")
